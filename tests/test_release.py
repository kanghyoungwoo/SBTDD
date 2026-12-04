"""Release verification for multi-domain development: the order/stock example from its brief through the real
init, auto and verification CLI paths. Only the Claude and Codex processes are test doubles; the harness writes
every prompt, schema and response, runs the tests and records the contract and history, so the general suite
repeats this without calling a model."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from harness.__main__ import main
from tests import test_cli, test_roles
from tests.test_init import CONFIRM_TEST, REJECT_TEST, assertion_review, order_scaffold, order_specification, spec_review


REPO = Path(__file__).resolve().parents[1]
BRIEF = REPO / "examples" / "order_stock" / "brief.md"
CONFIRM_QUOTE = "미확정 주문의 수량이 3개이고 가용 재고가 5개이면 주문을 확정하고 가용 재고는 2개가 된다."
MARKER = "order-confirm-implementation-line"
STOCK = ("class Stock:\n    def __init__(self, available):\n        self.available = available\n\n"
         "    def reserve(self, quantity):\n        if quantity > self.available:\n            return False\n"
         "        self.available -= quantity\n        return True\n")
ORDER = ("class Order:\n    def __init__(self, quantity):\n        self.quantity = quantity\n"
         "        self.confirmed = False\n\n\ndef confirm(order, stock):\n"
         f"    if not stock.reserve(order.quantity):  # {MARKER}\n        return 'rejected'\n"
         "    order.confirmed = True\n    return 'confirmed'\n")
IMPLEMENTATIONS = {"src/stock": ("src/stock/api.py", STOCK), "src/order": ("src/order/api.py", ORDER)}
# Each one returns the right result and breaks one state that the scenario's Then names.
WRONG = {
    "rejects but confirms the order": ("CHK-002", "('rejected', True, 2)", {"src/order/api.py": ORDER.replace(
        "    if not stock.reserve", "    order.confirmed = True\n    if not stock.reserve")}),
    "rejects but deducts the stock": ("CHK-002", "('rejected', False, -1)", {"src/stock/api.py": STOCK.replace(
        "        if quantity > self.available:\n            return False\n        self.available -= quantity\n",
        "        enough = quantity <= self.available\n        self.available -= quantity\n"
        "        if not enough:\n            return False\n")}),
    "confirms but leaves the order open": ("CHK-001", "('confirmed', False, 2)", {"src/order/api.py": ORDER.replace(
        "    order.confirmed = True\n", "")}),
    "confirms but keeps the stock": ("CHK-001", "('confirmed', True, 5)", {"src/stock/api.py": STOCK.replace(
        "        self.available -= quantity\n", "")}),
}
EXPECTED = {"CHK-001": "('confirmed', True, 2)", "CHK-002": "('rejected', False, 2)"}
ORDER_QA = ("import unittest\nfrom src.order.api import Order, confirm\nfrom src.stock.api import Stock\n\n\n"
            "class OrderAcceptance(unittest.TestCase):\n"
            "    def test_enough_stock_confirms_the_order(self):\n"
            "        order, stock = Order(3), Stock(5)\n"
            "        self.assertEqual((confirm(order, stock), order.confirmed, stock.available), ('confirmed', True, 2))\n\n"
            "    def test_short_stock_changes_nothing(self):\n"
            "        order, stock = Order(3), Stock(2)\n"
            "        self.assertEqual((confirm(order, stock), order.confirmed, stock.available), ('rejected', False, 2))\n")
SWAPPED_QA = ORDER_QA.replace("confirm(order, stock)", "confirm(stock, order)", 1)  # misuses the API once
STOCK_QA = ("import unittest\nfrom src.stock.api import Stock\n\n\n"
            "class StockAcceptance(unittest.TestCase):\n"
            "    def test_reservation_within_stock(self):\n"
            "        stock = Stock(5)\n"
            "        self.assertEqual((stock.reserve(3), stock.available), (True, 2))\n\n"
            "    def test_reservation_beyond_stock(self):\n"
            "        stock = Stock(2)\n"
            "        self.assertEqual((stock.reserve(3), stock.available), (False, 2))\n")


class Models:
    """Answers in place of the Claude and Codex processes. The first order QA module swaps the API's arguments,
    so every run sends one QA failure through the judge."""

    def __init__(self, review=None, stop=None):
        self.review = review or (lambda context: test_roles.review())
        self.stop = stop or (lambda context: False)
        self.calls = []

    def contexts(self, phase):
        return [context for _, name, context in self.calls if name == phase]

    def __call__(self, root, command, prompt, directory, timeout, label):
        provider, context = Path(command[0]).name, json.loads(prompt.partition("\nContext:\n")[2])
        self.calls.append((provider, context["phase"], context))
        if self.stop(context):
            raise KeyboardInterrupt
        builder = context["phase"] in ("spec_review", "scaffold", "tests", "implement")
        answer = self.codex(Path(root), context) if builder else self.claude(context)
        if provider == "codex":
            return json.dumps(answer)
        return json.dumps({"type": "result", "subtype": "success", "is_error": False,
                           "structured_output": answer})

    def claude(self, context):
        phase = context["phase"]
        if phase in ("assertion_review", "acceptance_review"):
            return assertion_review(context)
        if phase == "spec":
            spec = order_specification()
            if context["provider"] == "codex":
                spec["requirements"][0].update(route="3", route_reason="Order confirmation is observed through the API")
            return spec
        if phase == "acceptance_author":
            content = {"SCN-CONFIRM": CONFIRM_TEST, "SCN-REJECT": REJECT_TEST}[context["scenario"]["id"]]
            return {"content": content, "question": ""}
        if phase == "design":
            return test_roles.design()
        if phase == "review":
            return self.review(context)
        if phase == "qa":
            modules = {"REQ-STOCK-RESERVE": lambda slot: STOCK_QA,
                       "REQ-ORDER-CONFIRM": lambda slot: ORDER_QA if "previous" in slot else SWAPPED_QA}
            return {"outcome": "continue", "summary": "Black-box QA from the brief", "question": "",
                    "tests": [{"requirement": slot["requirement"], "content": modules[slot["requirement"]](slot)}
                              for slot in context["slots"]]}
        return {"summary": "Judged the failed QA", "question": "",
                "verdicts": [{"check": failure["check"], "verdict": "qa_error", "brief_quote": CONFIRM_QUOTE,
                              "reason": "The module passes the stock where the API takes the order first."}
                             for failure in context["failures"]]}

    def codex(self, root, context):
        phase = context["phase"]
        if phase == "spec_review":
            return spec_review(context=context)
        if phase == "scaffold":
            return order_scaffold(root, context, None, None)
        if phase == "implement":
            path, source = IMPLEMENTATIONS[context["code_paths"][0]]
            (root / path).write_text(source, encoding="utf-8")
        return {"outcome": "continue", "summary": "Done", "question": "",
                "red_check_ids": [f["id"] for f in context["failures"]] if phase == "tests" else []}


class OrderStockReleaseTests(unittest.TestCase):
    cli = test_cli.HarnessTests.cli

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "project"

    def harness(self, models, *arguments):
        """One CLI command in this process, so only the model processes are replaced."""
        with patch("sys.argv", ["harness", "--root", str(self.root), *arguments]), \
                patch("builtins.print") as output, \
                patch("harness.agent.shutil.which", side_effect=lambda name: name), \
                patch("harness.agent.run_process", side_effect=models), \
                patch("harness.claude.run_process", side_effect=models):
            code = main()
        result = json.loads(output.call_args.args[0])
        self.assertEqual(code, 0 if result["status"] in ("ready", "passed") else 1, result)
        return result

    def record(self, path):
        return json.loads((self.root / path).read_text(encoding="utf-8"))

    def develop(self, models):
        """The example's documented path: init from the brief, then auto."""
        ready = self.harness(models, "init", "--brief", str(BRIEF))
        self.assertEqual(ready["status"], "ready", ready)
        return ready, self.harness(models, "auto")

    def test_default_workflow_passes_pinned_models_and_effort_to_both_clis(self):
        models, commands = Models(), []

        def invoke(root, command, prompt, directory, timeout, label):
            commands.append(command)
            return models(root, command, prompt, directory, timeout, label)

        result = self.harness(invoke, "auto", "--brief", str(BRIEF))
        self.assertEqual(result["reason"], "qa_verified", result)
        self.assertTrue({"spec", "spec_review", "design", "implement", "qa"} <= {p for _, p, _ in models.calls})
        for (provider, phase, _), command in zip(models.calls, commands):
            with self.subTest(phase=phase):
                self.assertIn("--model", command)
                model = "claude-opus-5-5" if provider == "claude" else "gpt-6.2-astra"
                self.assertEqual(command[command.index("--model") + 1], model)
                if provider == "claude":
                    self.assertEqual(command[command.index("--effort") + 1], "high")
                else:
                    self.assertIn('model_reasoning_effort="medium"', command)

    def test_swapped_workflow_from_brief_through_qa(self):
        settings = {"workflow": "codex-claude", "models": {
            "codex": {"upper": {"model": "codex-upper", "effort": "high"},
                      "other": {"model": "codex-other", "effort": "medium"}},
            "claude": {"upper": {"model": "claude-upper", "effort": "high"},
                       "other": {"model": "claude-other", "effort": "low"}}}}
        options = self.root.parent / "settings.json"
        options.write_text(json.dumps({"models": {"claude": {"upper": {"model": "claude-upper"}}}}), encoding="utf-8")
        models = Models()
        commands = []

        def invoke(root, command, prompt, directory, timeout, label):
            commands.append(command)
            return models(root, command, prompt, directory, timeout, label)

        result = self.harness(invoke, "auto", "--brief", str(BRIEF), "--environment", str(options),
                              "--workflow", "codex-claude", "--codex-upper-model", "codex-upper",
                              "--codex-upper-effort", "high", "--codex-other-model", "codex-other",
                              "--codex-other-effort", "medium", "--claude-upper-effort", "high",
                              "--claude-other-model", "claude-other", "--claude-other-effort", "low")
        self.assertEqual(result["reason"], "qa_verified", result)
        self.assertEqual(self.record("harness.json")["agent"]["models"], settings["models"])
        expected = {"spec": "codex", "spec_review": "claude", "scaffold": "claude", "assertion_review": "codex",
                    "acceptance_author": "codex", "acceptance_review": "claude", "design": "codex", "tests": "claude",
                    "implement": "claude", "review": "codex", "qa": "codex", "qa_judge": "codex"}
        other = {"design", "scaffold", "tests", "implement"}
        self.assertEqual({phase: provider for provider, phase, _ in models.calls}, expected)
        for (provider, phase, _), command in zip(models.calls, commands):
            self.assertEqual(provider, expected[phase])
            chosen = settings["models"][provider]["other" if phase in other else "upper"]
            self.assertEqual(command[command.index("--model") + 1], chosen["model"], phase)
            if provider == "codex":
                self.assertIn(f'model_reasoning_effort="{chosen["effort"]}"', command)
                self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
            else:
                self.assertEqual(command[command.index("--effort") + 1], chosen["effort"], phase)
                self.assertEqual("Edit" in command[command.index("--tools") + 1],
                                 phase not in ("spec_review", "acceptance_review"), phase)

    def test_example_runs_stock_before_order_through_judged_qa(self):
        models = Models()
        ready, auto = self.develop(models)
        self.assertEqual((auto["status"], auto["reason"], auto["project_status"]), ("passed", "qa_verified", "passed"),
                         auto)

        # 1. The contract lists the order first; development follows depends_on, each in its own domain.
        self.assertEqual(ready["next_command"][-2:], ["--requirement", "REQ-STOCK-RESERVE"])
        self.assertEqual([(r["id"], r["cause"], r["status"]) for r in auto["requirements"]],
                         [("REQ-STOCK-RESERVE", "development", "passed"), ("REQ-ORDER-CONFIRM", "development", "passed"),
                          ("REQ-ORDER-CONFIRM", "final_review", "passed"), ("REQ-STOCK-RESERVE", "final_review", "passed")])
        for entry, path in zip(auto["requirements"], ("src/stock/api.py", "src/order/api.py")):
            agent = self.record(entry["record"])
            self.assertEqual([p["changed_files"] for p in agent["phases"] if p["phase"] == "implement"], [[path]])
            self.assertEqual(agent["review_status"], "approved")
        self.assertEqual([context["code_paths"] for context in models.contexts("implement")],
                         [["src/stock"], ["src/order"]])
        manifest = self.record("harness.json")
        self.assertEqual([(r["id"], r["domain"], r.get("depends_on")) for r in manifest["requirements"]],
                         [("REQ-ORDER-CONFIRM", "DOM-ORDER", ["REQ-STOCK-RESERVE"]),
                          ("REQ-STOCK-RESERVE", "DOM-STOCK", None)])
        self.assertEqual(auto["qa_slots"], {"REQ-ORDER-CONFIRM": "CHK-QA-001", "REQ-STOCK-RESERVE": "CHK-QA-002"})
        self.assertEqual({c["id"]: c["scenarios"] for c in manifest["checks"] if c["kind"] == "qa"},
                         {"CHK-QA-001": ["SCN-CONFIRM", "SCN-REJECT"], "CHK-QA-002": ["SCN-RESERVE"]})

        # 2. The first Red reached each scenario's domain stub, and the same checks end Green.
        init = self.record(ready["record"])
        red = self.record(f".harness/runs/{next(p['run_id'] for p in init['phases'] if p['phase'] == 'red')}.json")
        self.assertEqual({r["id"]: [(o["outcome"], o["exception"], o["file"]) for o in r["test_outcomes"]]
                          for r in red["results"]},
                         {"CHK-001": [("error", "NotImplementedError", "src/order/api.py")],
                          "CHK-002": [("error", "NotImplementedError", "src/order/api.py")],
                          "CHK-003": [("error", "NotImplementedError", "src/stock/api.py")]})
        final = {r["id"]: r["status"] for r in self.record(auto["verification_record"])["results"]}
        self.assertEqual({key: final[key] for key in ("CHK-001", "CHK-002", "CHK-003")}, dict.fromkeys(
            ("CHK-001", "CHK-002", "CHK-003"), "passed"))

        # 3. Both QA modules ran; the failing one went through the real judge call with structured outcomes only.
        first, second = auto["qa_rounds"]
        self.assertEqual([(r["id"], r["status"], r["tests"]["run"], r["tests"]["passed"]) for r in first["results"]],
                         [("CHK-QA-001", "failed", 2, 1), ("CHK-QA-002", "passed", 2, 2)])
        self.assertEqual([(r["id"], r["status"], r["tests"]["run"], r["tests"]["passed"]) for r in second["results"]],
                         [("CHK-QA-001", "passed", 2, 2)])
        self.assertEqual([(v["check"], v["verdict"]) for v in first["verdicts"]], [("CHK-QA-001", "qa_error")])
        self.assertEqual((first["registered"], second["registered"]), (["CHK-QA-002"], ["CHK-QA-001"]))
        self.assertIn("confirm(stock, order)", (self.root / first["discarded"][0]["file"]).read_text(encoding="utf-8"))
        folder = self.root / ".harness" / "auto-runs" / auto["session_id"] / "qa-1"
        raw = {r["id"]: r for r in json.loads((folder / "results.json").read_text(encoding="utf-8"))}
        self.assertIn(MARKER, raw["CHK-QA-001"]["stderr"])
        prompt = (folder / "judge" / "prompt.txt").read_text(encoding="utf-8")
        self.assertNotIn(MARKER, prompt)
        failure, = json.loads(prompt.partition("\nContext:\n")[2])["failures"]
        self.assertEqual(failure["outcomes"], [{
            "test": "test_qa_001.OrderAcceptance.test_enough_stock_confirms_the_order", "outcome": "error",
            "exception": "AttributeError", "message": "'Order' object has no attribute 'reserve'",
            "file": "src/order/api.py", "line": 9}])
        self.assertEqual(json.loads((folder / "judge" / "response.json").read_text(encoding="utf-8"))["verdicts"],
                         first["verdicts"])

        # 2. The same scenario test catches each wrong implementation through the verification CLI.
        for name, (check, observed, files) in WRONG.items():
            with self.subTest(implementation=name):
                for path, source in files.items():
                    (self.root / path).write_text(source, encoding="utf-8")
                results = {r["id"]: r for r in self.cli("run", "--requirement", "REQ-ORDER-CONFIRM", expected=1)["results"]}
                self.assertEqual([(o["exception"], o["expected"], o["observed"]) for o in results[check]["test_outcomes"]],
                                 [("AssertionError", EXPECTED[check], observed)])
                self.assertEqual(results[({"CHK-001", "CHK-002"} - {check}).pop()]["status"], "passed")
                for path, source in IMPLEMENTATIONS.values():
                    (self.root / path).write_text(source, encoding="utf-8")
        self.assertEqual(self.cli("run")["status"], "passed")
        self.assertEqual(self.cli("status")["status"], "passed")

    def test_final_review_rejection_blocks_completion_and_survives_an_interrupted_resume(self):
        rejection = test_roles.review("changes_requested", path="src/order/api.py")

        def reject_the_final_order_review(context):
            final = "diff_since" in context and context["requirement"]["id"] == "REQ-ORDER-CONFIRM"
            return rejection if final else test_roles.review()

        _, auto = self.develop(Models(review=reject_the_final_order_review))
        self.assertEqual((auto["status"], auto["reason"], auto["requirement"], auto["project_status"]),
                         ("failed", "review_rejected", "REQ-ORDER-CONFIRM", "passed"), auto)
        earlier = self.record(auto["requirements"][1]["record"])
        self.assertEqual((earlier["requirement"], earlier["review_status"]), ("REQ-ORDER-CONFIRM", "approved"))
        self.assertEqual(self.cli("status")["status"], "passed")  # every check is Green, yet auto did not complete

        interrupted = Models(stop=lambda context: context["phase"] == "design")
        self.assertEqual(self.harness(interrupted, "auto")["reason"], "interrupted")
        self.assertEqual(interrupted.contexts("design")[0]["previous_review"], rejection)

        resumed = Models()
        result = self.harness(resumed, "auto")
        self.assertEqual((result["status"], result["reason"], result["requirement"]),
                         ("needs_input", "red_not_observed", "REQ-ORDER-CONFIRM"), result)
        self.assertEqual(resumed.contexts("design")[0]["previous_review"], rejection)
        self.assertEqual(resumed.contexts("tests")[0]["review"], rejection)
        self.assertEqual(resumed.contexts("implement"), [])

    def test_review_interrupted_while_green_completes_against_the_final_fingerprint(self):
        def final_order_review(context):
            return (context["phase"] == "review" and "diff_since" in context
                    and context["requirement"]["id"] == "REQ-ORDER-CONFIRM")

        _, auto = self.develop(Models(stop=final_order_review))
        self.assertEqual((auto["status"], auto["reason"], auto["project_status"]),
                         ("needs_input", "interrupted", "passed"), auto)

        resumed = Models()
        result = self.harness(resumed, "auto")
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual([(r["id"], r["cause"], r["status"]) for r in result["requirements"]],
                         [("REQ-STOCK-RESERVE", "development", "already_completed"),
                          ("REQ-ORDER-CONFIRM", "development", "passed"),
                          ("REQ-STOCK-RESERVE", "final_review", "passed")])
        self.assertEqual({(provider, phase) for provider, phase, _ in resumed.calls},
                         {("claude", "design"), ("claude", "review")})
        fixed = self.record(result["verification_record"])["fingerprint_after"]
        self.assertEqual([(a["requirement"], a["review_status"], a["review_fingerprint"])
                          for a in (self.record(r["record"]) for r in result["requirements"][1:])],
                         [("REQ-ORDER-CONFIRM", "approved", fixed), ("REQ-STOCK-RESERVE", "approved", fixed)])
        status = self.cli("status")
        self.assertEqual((status["status"], status["fingerprint"]), ("passed", fixed))


class InventoryCompatibilityTests(unittest.TestCase):
    cli = test_cli.HarnessTests.cli

    def test_contract_without_depends_on_or_runner_keeps_its_status_flow(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "inventory"
        self.root.mkdir()
        for name in ("harness.json", "inventory.py", "test_inventory.py"):  # the example's tracked files
            shutil.copyfile(REPO / "examples" / "inventory" / name, self.root / name)
        manifest = json.loads((self.root / "harness.json").read_text(encoding="utf-8"))
        self.assertFalse(any("depends_on" in requirement for requirement in manifest["requirements"]))
        self.assertFalse(any("runner" in check for check in manifest["checks"]))

        self.assertEqual(self.cli("check")["status"], "valid")
        self.assertEqual(self.cli("status", expected=1)["status"], "unverified")
        run = self.cli("run")
        self.assertEqual(run["status"], "passed")
        self.assertFalse(any("tests" in result for result in run["results"]))  # judged by exit code alone
        self.assertEqual(self.cli("status")["status"], "passed")
        with (self.root / "inventory.py").open("a", encoding="utf-8") as source:
            source.write("# changed after the run\n")
        stale = self.cli("status", expected=1)
        self.assertEqual((stale["status"], {check["last_result"] for check in stale["checks"]}), ("stale", {"passed"}))


if __name__ == "__main__":
    unittest.main()
