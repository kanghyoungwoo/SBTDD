import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from harness.agent import AgentError
from harness.core import HarnessError, fingerprint, load_manifest, project_status, validate_models
from harness.providers import selection
from harness.spec import run_init, validate_spec
from harness.startup import interactive_options, startup_options


REPO = Path(__file__).resolve().parents[1]


def specification(outcome="continue", question=""):
    return {
        "outcome": outcome, "summary": "A value function", "question": question,
        "title": "Value project", "design": "Expose src.value.app.value() returning the integer 2. No arguments or dependencies.",
        "domains": [{"id": "DOM-VALUE", "description": "Value lookup", "code_paths": ["src/value"]}],
        "requirements": [{"id": "REQ-VALUE", "route": "2", "route_reason": "Ordinary behavior", "domain": "DOM-VALUE", "description": "Return the value 2"}],
        "scenarios": [{"id": "SCN-VALUE", "requirement": "REQ-VALUE",
                       "given": "The application is available", "when": "value() is called", "then": "It returns 2"}],
        "decisions": [],
    }


APP = Path("src", "value", "app.py")


def scaffold(root, context, directory, timeout, package="value"):
    (root / "src" / package).mkdir(exist_ok=True)
    (root / "src" / package / "app.py").write_text("def value():\n    raise NotImplementedError\n", encoding="utf-8")
    (root / "tests" / "test_scenario_001.py").write_text(
        f"import unittest\nfrom src.{package}.app import value\n"
        "class ValueTests(unittest.TestCase):\n"
        "    def test_value(self):\n        self.assertEqual(value(), 2)\n", encoding="utf-8")
    return {"outcome": "continue", "summary": "Created API stub and business assertion",
            "question": "", "red_check_ids": ["CHK-001"]}


def unchanged(context):
    return {"outcome": "continue", "summary": "No change", "question": "", "red_check_ids": ["CHK-001"]}


# A second test that only checks the Given passes against the stub, so the check is not Red.
GIVEN_ONLY = ("import unittest\nfrom src.value.app import value\n"
              "class ValueTests(unittest.TestCase):\n"
              "    def test_value(self):\n        self.assertEqual(value(), 2)\n"
              "    def test_given(self):\n        self.assertTrue(callable(value))\n")


def assertion_review(context):
    return {"rows": [{"id": "", "result": context["scenario"]["then"], "line": 1, "finding": ""}]}


VALUE_BRIEF = "값 2를 반환하는 함수를 만들어 주세요."


def coverage(context):
    """The reviewer's trace: each scenario's Then against the brief (this double quotes the whole brief)."""
    return [{"kind": "expected_result", "quote": context["brief"], "result": s["then"], "scenario": s["id"]}
            for s in context["spec"]["scenarios"]]


def spec_review(verdict="approved", question="", context=None):
    return {"verdict": verdict, "summary": "Specification review", "question": question,
            "findings": ([{"id": "S-1", "target": "REQ-VALUE", "issue": "Missing boundary", "change": "Add a scenario"}]
                         if verdict == "changes_requested" else []),
            "coverage": coverage(context or {"brief": VALUE_BRIEF, "spec": specification()})}


DERIVED = {"kind": "derived_from_brief", "decision": "value()는 정수 2를 반환한다", "basis": "값 2를 반환하는 함수"}
REPRESENTATION = {"kind": "api_representation", "decision": "인자 없는 함수 value()로 노출한다",
                  "basis": "이름과 호출 형태만 정하며 반환값 2는 그대로다"}
VALUE_RESULT = {"kind": "expected_result", "quote": "값 2를 반환하는 함수", "result": "2를 반환한다", "scenario": "SCN-VALUE"}


ORDER_BRIEF = ("주문 도메인은 주문의 확정 여부를 관리한다. 재고 도메인은 가용 재고 관리와 예약 가능 여부 판단을 맡는다. "
               "미확정 주문의 수량이 3개이고 가용 재고가 5개이면 주문을 확정하고 가용 재고는 2개가 된다. "
               "가용 재고가 2개이면 요청을 거절하고, 주문은 미확정으로 남고, 가용 재고는 2개 그대로다.")
REJECT_THEN = "요청을 거절하고, 주문은 미확정으로 남고, 가용 재고는 2개 그대로다"


def order_specification(revised=True):
    """The order/stock draft: the first one gives the stock rule to the order domain and ends the
    rejection at 'rejected'; the revision follows the brief's ownership and keeps every result."""
    stock = {"id": "DOM-STOCK", "code_paths": ["src/stock"],
             "description": "가용 재고를 소유하고 예약 가능 여부를 판단한다. 공개 API: Stock.reserve(quantity), Stock.available"}
    order = {"id": "DOM-ORDER", "code_paths": ["src/order"],
             "description": ("주문의 확정 여부를 소유한다. 확정할 때 재고 도메인의 Stock.reserve(quantity)를 호출한다."
                             if revised else "주문을 확정하고 재고 수량을 직접 차감하며 예약 가능 여부를 스스로 판단한다.")}
    return {
        "outcome": "continue", "summary": "Order confirmation with stock reservation", "question": "",
        "title": "Order project",
        "design": ("src.order.api.confirm(order, stock)는 stock.reserve(order.quantity)의 결과로 확정 여부를 정한다. "
                   "재고 판단과 차감은 src.stock.api.Stock이 맡는다." if revised else
                   "src.order.api.confirm(order, stock)가 stock.available을 직접 비교하고 차감한다."),
        "domains": [order, stock] if revised else [order],
        "requirements": [
            {"id": "REQ-ORDER-CONFIRM", "route": "2", "route_reason": "Ordinary behavior", "domain": "DOM-ORDER", "description": "미확정 주문을 재고 예약 결과에 따라 확정한다",
             **({"depends_on": ["REQ-STOCK-RESERVE"]} if revised else {})},
            {"id": "REQ-STOCK-RESERVE", "route": "2", "route_reason": "Ordinary behavior", "domain": "DOM-STOCK" if revised else "DOM-ORDER",
             "description": "가용 재고가 충분할 때만 수량을 예약해 차감한다"}],
        "scenarios": [
            {"id": "SCN-CONFIRM", "requirement": "REQ-ORDER-CONFIRM", "given": "수량 3인 미확정 주문과 가용 재고 5개가 있다",
             "when": "주문 확정을 요청한다", "then": "확정 결과를 반환하고, 주문은 확정되고, 가용 재고는 2개가 된다"},
            {"id": "SCN-REJECT", "requirement": "REQ-ORDER-CONFIRM", "given": "수량 3인 미확정 주문과 가용 재고 2개가 있다",
             "when": "주문 확정을 요청한다", "then": REJECT_THEN if revised else "예약을 거절한다"},
            {"id": "SCN-RESERVE", "requirement": "REQ-STOCK-RESERVE", "given": "가용 재고가 5개다",
             "when": "3개 예약을 요청한다", "then": "예약이 승인되고 가용 재고는 2개가 된다"}],
        "decisions": [],
    }


ORDER_FINDINGS = [
    {"id": "S-1", "target": "REQ-STOCK-RESERVE", "issue": "brief는 예약 가능 여부 판단과 가용 재고 관리를 재고 도메인에 주었는데 "
                                          "초안은 주문 도메인이 재고를 직접 차감하고 판단한다",
     "change": "REQ-STOCK-RESERVE를 재고 도메인에 두고 주문은 재고의 공개 예약 API를 호출하게 한다"},
    {"id": "S-2", "target": "SCN-REJECT", "issue": "거절만 확인하고 brief가 요구한 주문 미확정과 가용 재고 2개 유지를 누락했다",
     "change": "같은 거절 경로의 Then에 주문 미확정과 가용 재고 2개 유지를 명시한다"}]

STOCK_API = ("class Stock:\n    def __init__(self, available):\n        self.available = available\n\n"
             "    def reserve(self, quantity):\n        raise NotImplementedError\n")
ORDER_API = ("class Order:\n    def __init__(self, quantity):\n        self.quantity = quantity\n        self.confirmed = False\n\n\n"
             "def confirm(order, stock):\n    raise NotImplementedError\n")
# The scenario tests a scaffold writes: the scenario's request, then every result its Then states,
# read through the public API (the returned result, the order's state and the available stock).
CONFIRM_TEST = ("import unittest\nfrom src.order.api import Order, confirm\nfrom src.stock.api import Stock\n\n\n"
                "class ConfirmTests(unittest.TestCase):\n    def test_confirmation_reserves_stock(self):\n"
                "        stock, order = Stock(5), Order(3)\n        result = confirm(order, stock)\n"
                "        self.assertEqual((result, order.confirmed, stock.available), ('confirmed', True, 2))\n")
REJECT_TEST = ("import unittest\nfrom src.order.api import Order, confirm\nfrom src.stock.api import Stock\n\n\n"
               "class RejectTests(unittest.TestCase):\n    def test_rejection_keeps_order_and_stock(self):\n"
               "        stock, order = Stock(2), Order(3)\n        result = confirm(order, stock)\n"
               "        self.assertEqual((result, order.confirmed, stock.available), ('rejected', False, 2))\n")
RESERVE_TEST = ("import unittest\nfrom src.stock.api import Stock\n\n\n"
                "class ReserveTests(unittest.TestCase):\n    def test_reservation_deducts_stock(self):\n"
                "        stock = Stock(5)\n"
                "        self.assertEqual((stock.reserve(3), stock.available), (True, 2))\n")


def order_scaffold(root, context, directory, timeout):
    for package, source in (("order", ORDER_API), ("stock", STOCK_API)):
        (root / "src" / package / "api.py").write_text(source, encoding="utf-8")
    modules = {"SCN-CONFIRM": CONFIRM_TEST, "SCN-REJECT": REJECT_TEST, "SCN-RESERVE": RESERVE_TEST}
    for slot in context["test_files"]:
        (root / slot["path"]).write_text(modules[slot["scenario"]], encoding="utf-8")
    return {"outcome": "continue", "summary": "Order and stock stubs", "question": "",
            "red_check_ids": ["CHK-001", "CHK-002", "CHK-003"]}


class InitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.brief = self.base / "request.txt"
        self.brief.write_text(VALUE_BRIEF, encoding="utf-8")

    def run_with(self, claude=None, codex=None, reviewer=None, mapping=assertion_review, author=None):
        designer = Mock(side_effect=claude or (lambda *args: specification()))
        def route(root, context, *args):
            if context["phase"] == "assertion_review":
                return mapping(context)
            if context["phase"] == "acceptance_author":
                return author(context)
            return designer(root, context, *args)
        def build(root, context, *args):
            if context["phase"] == "spec_review":
                return (reviewer or (lambda root, context, *a: spec_review(context=context)))(root, context, *args)
            if context["phase"] == "acceptance_review":
                return mapping(context)
            if isinstance(codex, Exception):
                raise codex
            return (codex or scaffold)(root, context, *args)
        with patch("harness.spec.invoke_claude", side_effect=route), \
                patch("harness.spec.invoke_codex", side_effect=build) as builder:
            result = run_init(self.root, self.brief)
        self.assertEqual(json.loads((self.root / result["record"]).read_text(encoding="utf-8")), result)
        return result, designer, builder

    def test_brief_to_contract_scaffold_and_observed_red(self):
        result, claude, codex = self.run_with()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["red_check_ids"], ["CHK-001"])
        self.assertEqual(claude.call_args.args[1]["phase"], "spec")
        self.assertIn("값 2", claude.call_args.args[1]["brief"])
        self.assertEqual(codex.call_args.args[1]["phase"], "scaffold")
        manifest = load_manifest(self.root)
        self.assertEqual(manifest["agent"]["workflow"], "claude-codex")
        self.assertEqual(manifest["checks"][0]["command"],
                         ["{python}", "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_scenario_001.py"])
        self.assertIn("REQ-VALUE", (self.root / "SPEC.md").read_text(encoding="utf-8"))
        self.assertIn("SCN-VALUE", (self.root / "SPEC.md").read_text(encoding="utf-8"))
        self.assertEqual((self.root / "BRIEF.md").read_text(encoding="utf-8"), self.brief.read_text(encoding="utf-8"))
        self.assertEqual(project_status(self.root, manifest, fingerprint(self.root, manifest))["status"], "failed")
        self.assertEqual(result["next_command"][-2:], ["--requirement", "REQ-VALUE"])

    def test_model_settings_are_part_of_the_fingerprint(self):
        self.run_with()
        path = self.root / "harness.json"
        contract = json.loads(path.read_text(encoding="utf-8"))
        fingerprints = []
        for models in ({}, {"codex": {"other": {"effort": "medium"}}}, {"codex": {"other": {"effort": "high"}}}):
            contract["agent"]["models"] = models
            path.write_text(json.dumps(contract), encoding="utf-8")
            fingerprints.append(fingerprint(self.root, load_manifest(self.root)))
        self.assertEqual(len(set(fingerprints)), 3)

    def test_mixed_routes_have_separate_authors_and_real_red(self):
        spec = order_specification()
        spec["requirements"][0].update(route="3", route_reason="Observe order and stock after confirmation")

        def author(context):
            content = {"SCN-CONFIRM": CONFIRM_TEST, "SCN-REJECT": REJECT_TEST}[context["scenario"]["id"]]
            return {"content": content, "question": ""}

        def build(root, context, *args):
            self.assertEqual([f["scenario"] for f in context["test_files"]], ["SCN-RESERVE"])
            self.assertEqual((root / "tests/test_scenario_002.py").read_text(encoding="utf-8"), REJECT_TEST)
            (root / "src/order/api.py").write_text(ORDER_API, encoding="utf-8")
            (root / "src/stock/api.py").write_text(STOCK_API, encoding="utf-8")
            (root / "tests/test_scenario_003.py").write_text(RESERVE_TEST, encoding="utf-8")
            return {"outcome": "continue", "summary": "Created stubs and reserve test", "question": "",
                    "red_check_ids": ["CHK-001", "CHK-002", "CHK-003"]}

        result, _, _ = self.run_with(claude=lambda *args: spec, author=author, codex=build)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual([(p["phase"], p.get("provider")) for p in result["phases"]],
                         [("spec", "claude"), ("spec-review-1", "codex"), ("author-CHK-001", "claude"),
                          ("author-CHK-002", "claude"), ("scaffold", "codex"), ("assertions-CHK-001-1", "codex"),
                          ("assertions-CHK-002-1", "codex"), ("assertions-CHK-003-1", "claude"), ("red", None)])
        self.assertEqual(load_manifest(self.root)["requirements"][0]["route"], "3")

    def test_codex_cannot_replace_claude_acceptance_file(self):
        spec = specification()
        spec["requirements"][0]["route"] = "3"
        result, _, _ = self.run_with(claude=lambda *args: spec,
                                     author=lambda _: {"content": "# original", "question": ""})
        self.assertEqual(result["reason"], "scope_changed")
        self.assertFalse((self.root / "harness.json").exists())

    def test_missing_assertion_returns_to_codex_before_red(self):
        missing = {"id": "A-1", "result": "Returns 2", "line": 0, "finding": "Assert the returned value"}

        def build(root, context, *args):
            response = scaffold(root, context, *args)
            if "review_findings" in context:
                self.assertEqual(context["review_findings"], [missing])
            else:
                (root / context["test_files"][0]["path"]).write_text("# missing assertion", encoding="utf-8")
            return response

        def inspect(context):
            if "assertEqual" in context["source"]:
                return {"rows": [{"id": "", "result": "Returns 2", "line": 5, "finding": ""}]}
            return {"rows": [missing]}

        result, _, _ = self.run_with(codex=build, mapping=inspect)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual([p["phase"] for p in result["phases"]][-4:],
                         ["assertions-CHK-001-1", "correct-CHK-001-1", "assertions-CHK-001-2", "red"])

    def test_acceptance_review_findings_return_to_the_author(self):
        spec = specification()
        spec["requirements"][0]["route"] = "3"
        missing = {"id": "A-1", "result": "Returns 2", "line": 0, "finding": "Assert the returned value"}
        unasserted = ("import unittest\nfrom src.value.app import value\n"
                      "class ValueTests(unittest.TestCase):\n    def test_value(self):\n        value()\n")
        requests = []

        def author(context):
            requests.append(context)
            if "review_findings" in context:
                return {"content": GIVEN_ONLY.split("    def test_given")[0], "question": ""}
            return {"content": unasserted, "question": ""}

        def inspect(context):
            if "assertEqual" in context["source"]:
                return {"rows": [{"id": "", "result": "Returns 2", "line": 5, "finding": ""}]}
            return {"rows": [missing]}

        def stubs(root, context, *args):
            (root / "src" / "value").mkdir(exist_ok=True)
            (root / APP).write_text("def value():\n    raise NotImplementedError\n", encoding="utf-8")
            return unchanged(context)

        result, _, _ = self.run_with(claude=lambda *args: spec, author=author, codex=stubs, mapping=inspect)
        self.assertEqual(result["status"], "ready", result.get("message"))
        self.assertEqual([(p["phase"], p.get("provider")) for p in result["phases"]][3:],
                         [("scaffold", "codex"), ("assertions-CHK-001-1", "codex"), ("author-CHK-001-1", "claude"),
                          ("assertions-CHK-001-2", "codex"), ("red", None)])
        self.assertEqual((requests[1]["review_findings"], requests[1]["previous_content"]), ([missing], unasserted))
        self.assertIn("assertEqual", (self.root / "tests" / "test_scenario_001.py").read_text(encoding="utf-8"))

    def test_red_failure_returns_to_the_scaffold_test_writer(self):
        failures = []

        def build(root, context, *args):
            response = scaffold(root, context, *args)
            if "red_failure" in context:
                self.assertEqual([slot["check"] for slot in context["test_files"]], ["CHK-001"])
                failures.append(context["red_failure"])
            else:
                (root / "tests" / "test_scenario_001.py").write_text(GIVEN_ONLY, encoding="utf-8")
            return response

        result, _, _ = self.run_with(codex=build)
        self.assertEqual(result["status"], "ready", result.get("message"))
        self.assertEqual([p["phase"] for p in result["phases"]][-5:],
                         ["assertions-CHK-001-1", "red", "correct-CHK-001-red-1", "assertions-CHK-001-red-1-1", "red"])
        self.assertEqual(failures[0]["check"], "CHK-001")
        self.assertIn("Ran 2 tests", failures[0]["output"])
        self.assertIn("NotImplementedError", failures[0]["rule"])
        self.assertNotIn(str(self.root), failures[0]["output"])

    def test_red_failure_returns_to_the_acceptance_author(self):
        spec = specification()
        spec["requirements"][0]["route"] = "3"
        requests = []

        def author(context):
            requests.append(context)
            if "red_failure" in context:
                self.assertEqual(context["previous_content"], GIVEN_ONLY)
                return {"content": GIVEN_ONLY.split("    def test_given")[0], "question": ""}
            return {"content": GIVEN_ONLY, "question": ""}

        def stubs(root, context, *args):
            (root / "src" / "value").mkdir(exist_ok=True)
            (root / APP).write_text("def value():\n    raise NotImplementedError\n", encoding="utf-8")
            return unchanged(context)

        result, _, _ = self.run_with(claude=lambda *args: spec, author=author, codex=stubs)
        self.assertEqual(result["status"], "ready", result.get("message"))
        self.assertEqual([p["phase"] for p in result["phases"]],
                         ["spec", "spec-review-1", "author-CHK-001", "scaffold", "assertions-CHK-001-1", "red",
                          "author-CHK-001-red-1", "assertions-CHK-001-red-1-1", "red"])
        self.assertEqual(requests[1]["red_failure"]["check"], "CHK-001")
        self.assertNotIn("test_given", (self.root / "tests" / "test_scenario_001.py").read_text(encoding="utf-8"))

    def test_red_failure_that_is_never_fixed_stops_initialization(self):
        def build(root, context, *args):
            if "red_failure" in context:
                return unchanged(context)
            response = scaffold(root, context, *args)
            (root / "tests" / "test_scenario_001.py").write_text(GIVEN_ONLY, encoding="utf-8")
            return response

        result, _, _ = self.run_with(codex=build)
        self.assertEqual(result["reason"], "scaffold_not_red")
        phases = [p["phase"] for p in result["phases"]]
        self.assertEqual(phases.count("red"), 3)
        self.assertEqual([p for p in phases if p.startswith("correct-")], ["correct-CHK-001-red-1", "correct-CHK-001-red-2"])
        self.assertFalse((self.root / "harness.json").exists())

    def test_repeated_missing_assertions_stop_before_red(self):
        result, _, _ = self.run_with(mapping=lambda _: {"rows": [
            {"id": "A-1", "result": "Returns 2", "line": 0, "finding": "Missing result assertion"}]})
        self.assertEqual((result["reason"], result["repeated_ids"]), ("repeated_finding", ["A-1"]))
        self.assertNotIn("red", [p["phase"] for p in result["phases"]])
        self.assertFalse((self.root / "harness.json").exists())

    def test_generated_project_enters_existing_agent_workflow(self):
        from harness.agent import run_agent
        from tests.test_roles import design, review
        self.run_with()
        def implement(root, context, *args):
            if context["phase"] == "implement":
                (root / APP).write_text("def value():\n    return 2\n", encoding="utf-8")
            return {"outcome": "continue", "summary": "Implement the value contract",
                    "question": "", "red_check_ids": ["CHK-001"]}
        with patch("harness.agent.invoke_codex", side_effect=implement), \
                patch("harness.claude.invoke_claude", side_effect=lambda root, context, *args:
                      design() if context["phase"] == "design" else review()):
            result = run_agent(self.root, load_manifest(self.root))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["review_status"], "approved")

    def test_resume_inserts_the_confirmed_words_and_preserves_the_source(self):
        from harness.resume import run_resume
        stopped, _, _ = self.run_with(claude=lambda *args: specification("needs_input", "At zero?"))
        self.assertEqual(stopped["reason"], "agent_question")
        before = self.brief.read_bytes()
        anchor = before.decode("utf-8").splitlines()[0]
        words = "0일 때는 그대로 둔다.\n공백도  그대로 둔다."
        with patch("harness.spec.invoke_claude", side_effect=lambda root, context, *args:
                   assertion_review(context) if context["phase"] == "assertion_review" else specification()), \
                patch("harness.spec.invoke_codex", side_effect=lambda root, context, *args:
                      spec_review(context=context) if context["phase"] == "spec_review" else scaffold(root, context, *args)):
            resumed = run_resume(self.root, words, after=anchor)
        self.assertEqual(resumed["status"], "ready", resumed)
        self.assertIn(anchor + "\n" + words, (self.root / "BRIEF.md").read_text(encoding="utf-8"))
        self.assertEqual(self.brief.read_bytes(), before)

    def test_spec_question_does_not_publish_project(self):
        result, _, codex = self.run_with(claude=lambda *args: specification("needs_input", "Which value is required?"))
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["question"], "Which value is required?")
        self.assertFalse((self.root / "harness.json").exists())
        codex.assert_not_called()

    def test_invalid_references_are_rejected_before_scaffolding(self):
        def invalid(*args):
            value = specification()
            value["scenarios"][0]["requirement"] = "REQ-MISSING"
            return value
        result, _, codex = self.run_with(claude=invalid)
        self.assertEqual(result["status"], "error")
        self.assertFalse((self.root / "harness.json").exists())
        codex.assert_not_called()

    def test_scaffold_question_preserves_draft(self):
        def question(*args):
            return {"outcome": "needs_input", "summary": "Ambiguous API", "question": "Which return type?", "red_check_ids": []}
        result, _, _ = self.run_with(codex=question)
        self.assertEqual(result["status"], "needs_input")
        self.assertFalse((self.root / "harness.json").exists())
        self.assertTrue((self.root / result["draft"] / "SPEC.md").exists())

    def test_scaffold_cannot_rewrite_generated_contract(self):
        def change(root, context, directory, timeout):
            result = scaffold(root, context, directory, timeout)
            (root / "SPEC.md").write_text("Weaken the requirement", encoding="utf-8")
            return result
        result, _, _ = self.run_with(codex=change)
        self.assertEqual(result["reason"], "scope_changed")
        self.assertFalse((self.root / "src").exists())

    def test_missing_tests_and_already_implemented_scaffolds_are_rejected(self):
        for kind in ("no_tests", "implemented", "import_error", "fake_failure", "test_only_error"):
            with self.subTest(kind=kind):
                def broken(root, context, directory, timeout):
                    if "red_failure" in context:
                        return unchanged(context)
                    response = scaffold(root, context, directory, timeout)
                    if kind == "no_tests":
                        (root / "tests" / "test_scenario_001.py").write_text("# No tests\n", encoding="utf-8")
                    elif kind == "implemented":
                        (root / APP).write_text("def value():\n    return 2\n", encoding="utf-8")
                    elif kind == "import_error":
                        (root / APP).write_text("import missing_dependency_for_harness_test\n", encoding="utf-8")
                    elif kind == "test_only_error":
                        (root / "tests" / "test_scenario_001.py").write_text(
                            "import unittest\nclass EmptyTests(unittest.TestCase):\n"
                            "    def test_placeholder(self):\n        raise NotImplementedError\n", encoding="utf-8")
                    else:
                        (root / "tests" / "test_scenario_001.py").write_text(
                            "import unittest\nclass EmptyTests(unittest.TestCase):\n"
                            "    def test_placeholder(self):\n        self.fail('TODO')\n", encoding="utf-8")
                    return response
                result, _, _ = self.run_with(codex=broken)
                self.assertEqual(result["status"], "needs_input")
                self.assertEqual(result["reason"], "scaffold_not_red")
                self.assertFalse((self.root / "harness.json").exists())

    def test_wrong_red_ids_cannot_complete_initialization(self):
        def wrong(root, context, directory, timeout):
            response = scaffold(root, context, directory, timeout)
            response["red_check_ids"] = ["CHK-MISSING"]
            return response
        result, _, _ = self.run_with(codex=wrong)
        self.assertEqual(result["reason"], "scaffold_not_red")

    def test_preexisting_project_is_never_overwritten(self):
        existing = self.root / "user.py"
        existing.write_text("important = True\n", encoding="utf-8")
        with patch("harness.spec.invoke_claude") as claude, self.assertRaises(ValueError):
            run_init(self.root, self.brief)
        self.assertEqual(existing.read_text(encoding="utf-8"), "important = True\n")
        claude.assert_not_called()

    def test_brief_can_already_be_in_empty_project(self):
        self.brief = self.root / "BRIEF.md"
        self.brief.write_text("Return 2", encoding="utf-8")
        result, _, _ = self.run_with()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(self.brief.read_text(encoding="utf-8"), "Return 2")

    def test_concurrent_user_file_prevents_publication(self):
        def concurrent(root, context, directory, timeout):
            (self.root / "keep.txt").write_text("User work", encoding="utf-8")
            return scaffold(root, context, directory, timeout)
        result, _, _ = self.run_with(codex=concurrent)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "project_changed")
        self.assertFalse((self.root / "harness.json").exists())
        self.assertEqual((self.root / "keep.txt").read_text(encoding="utf-8"), "User work")

    def test_changed_brief_prevents_publication(self):
        def concurrent(root, context, directory, timeout):
            self.brief.write_text("Return 3 instead", encoding="utf-8")
            return scaffold(root, context, directory, timeout)
        result, _, _ = self.run_with(codex=concurrent)
        self.assertEqual(result["reason"], "brief_changed")
        self.assertFalse((self.root / "harness.json").exists())

    def test_claude_cannot_write_project_files(self):
        def change(root, *args):
            (root / "unexpected.py").write_text("pass\n", encoding="utf-8")
            return specification()
        result, _, codex = self.run_with(claude=change)
        self.assertEqual(result["reason"], "scope_changed")
        codex.assert_not_called()
        self.assertFalse((self.root / "unexpected.py").exists())

    def test_provider_error_is_preserved_without_publishing(self):
        result, _, _ = self.run_with(codex=AgentError("agent_exit", "Usage limit reached"))
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["reason"], "agent_exit")
        self.assertFalse((self.root / "harness.json").exists())

    def test_init_cli_does_not_require_existing_manifest(self):
        empty = self.base / "empty.txt"
        empty.write_text("   ", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "harness", "--root", str(self.root), "init", "--brief", str(empty)],
            cwd=REPO, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("brief", json.loads(result.stdout)["error"].lower())
        self.assertNotIn("harness.json", result.stdout)

    def test_spec_schema_rejects_missing_information(self):
        for value in (dict(specification(), requirements=[]), dict(specification(), design=""),
                      specification("needs_input", ""), dict(specification(), extra=True)):
            with self.subTest(value=value), self.assertRaises(AgentError):
                validate_spec(value)

    def test_spec_decisions_follow_the_outcome(self):
        invalid = {"open decision on continue": [dict(DERIVED, kind="needs_input")],
                   "unknown kind": [dict(DERIVED, kind="design_choice")], "empty basis": [dict(REPRESENTATION, basis=" ")]}
        for name, decisions in invalid.items():
            with self.subTest(case=name), self.assertRaises(AgentError):
                validate_spec(dict(specification(), decisions=decisions))
        # An open business decision belongs with the question.
        validate_spec(dict(specification("needs_input", "Which value?"), decisions=[dict(DERIVED, kind="needs_input")]))

    def test_design_decisions_are_published_with_their_basis(self):
        spec = dict(specification(), decisions=[DERIVED, REPRESENTATION])
        result, _, _ = self.run_with(claude=lambda *args: spec)
        self.assertEqual(result["status"], "ready", result.get("message"))
        published = (self.root / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("## 설계 결정", published)
        self.assertIn("- brief에서 도출: value()는 정수 2를 반환한다 (근거: 값 2를 반환하는 함수)", published)
        self.assertIn("- API 표현 선택: 인자 없는 함수 value()로 노출한다 (근거: 이름과 호출 형태만 정하며 반환값 2는 그대로다)",
                      published)

    def test_derived_decision_must_quote_the_brief(self):
        spec = dict(specification(), decisions=[dict(DERIVED, basis="값 2를 돌려주는 함수")])
        result, _, codex = self.run_with(claude=lambda *args: spec)
        self.assertEqual(result["reason"], "invalid_response")
        self.assertIn("not a clause of the brief", result["message"])
        codex.assert_not_called()

    def test_spec_schema_rejects_invalid_domains(self):
        def changed(update):
            value = specification()
            update(value)
            return value
        for value in (changed(lambda v: v.update(domains=[])),
                      changed(lambda v: v["domains"][0].update(id="VALUE")),
                      changed(lambda v: v["requirements"][0].pop("domain")),
                      *(changed(lambda v, p=path: v["domains"][0].update(code_paths=[p]))
                        for path in ("src", "tests/value", "src/../value", "../value", "src\\value", "src/value/")),
                      changed(lambda v: v["domains"][0].update(code_paths=[]))):
            with self.subTest(value=value), self.assertRaises(AgentError):
                validate_spec(value)

    def test_domains_are_published_with_contract_and_spec(self):
        result, _, codex = self.run_with()
        self.assertEqual(result["status"], "ready")
        manifest = load_manifest(self.root)
        self.assertEqual(manifest["domains"], specification()["domains"])
        self.assertEqual(manifest["requirements"][0]["domain"], "DOM-VALUE")
        self.assertEqual(codex.call_args.args[1]["contract"]["domains"][0]["code_paths"], ["src/value"])
        spec = (self.root / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("DOM-VALUE", spec)
        self.assertIn("src/value", spec)

    def test_spec_review_requests_revision_until_approved(self):
        reviews = iter([spec_review("changes_requested"), spec_review()])
        drafts = []
        def reviewer(root, context, *args):
            self.assertIn("값 2", context["brief"])
            drafts.append((root / "SPEC.md").read_text(encoding="utf-8"))
            self.assertTrue((root / "harness.json").exists())
            return next(reviews)
        result, claude, codex = self.run_with(reviewer=reviewer)
        self.assertEqual(result["status"], "ready")
        contexts = [call.args[1] for call in claude.call_args_list]
        self.assertEqual(len(contexts), 2)
        self.assertNotIn("review", contexts[0])
        self.assertEqual(contexts[1]["review"]["verdict"], "changes_requested")
        self.assertEqual(contexts[1]["previous_spec"], specification())
        self.assertEqual(len(drafts), 2)
        self.assertIn("REQ-VALUE", drafts[0])
        self.assertEqual(codex.call_args.args[1]["phase"], "scaffold")

    def test_order_stock_findings_reach_the_rewrite_and_the_published_spec(self):
        self.brief.write_text(ORDER_BRIEF, encoding="utf-8")
        drafts = iter([order_specification(revised=False), order_specification()])
        reviews = iter([dict(spec_review("changes_requested"), findings=ORDER_FINDINGS), spec_review()])
        codex_phases = []

        def reviewer(root, context, *args):
            codex_phases.append(context["phase"])
            self.assertEqual(context["brief"], ORDER_BRIEF)
            return dict(next(reviews), coverage=coverage(context))

        def build(root, context, *args):
            codex_phases.append(context["phase"])
            return order_scaffold(root, context, *args)

        result, claude, _ = self.run_with(claude=lambda *args: next(drafts), reviewer=reviewer, codex=build)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(codex_phases, ["spec_review", "spec_review", "scaffold"])
        rewrite = claude.call_args_list[1].args[1]
        self.assertEqual(rewrite["brief"], ORDER_BRIEF)
        self.assertEqual(rewrite["review"]["findings"], ORDER_FINDINGS)
        self.assertEqual(rewrite["previous_spec"], order_specification(revised=False))
        manifest = load_manifest(self.root)
        self.assertEqual({r["id"]: r["domain"] for r in manifest["requirements"]},
                         {"REQ-ORDER-CONFIRM": "DOM-ORDER", "REQ-STOCK-RESERVE": "DOM-STOCK"})
        self.assertEqual(next(s for s in manifest["scenarios"] if s["id"] == "SCN-REJECT")["then"], REJECT_THEN)
        published = (self.root / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("### REQ-STOCK-RESERVE → DOM-STOCK", published)
        self.assertIn(f"- Then: {REJECT_THEN}", published)

    def test_reject_then_detects_wrong_order_and_wrong_stock(self):
        stock = ("class Stock:\n    def __init__(self, available):\n        self.available = available\n\n"
                 "    def reserve(self, quantity):\n{body}")
        order = ("class Order:\n    def __init__(self, quantity):\n        self.quantity = quantity\n"
                 "        self.confirmed = False\n\n\ndef confirm(order, stock):\n{body}")
        enough = "        if quantity > self.available:\n            return False\n"
        implementations = {
            "correct": (enough + "        self.available -= quantity\n        return True\n",
                        "    if not stock.reserve(order.quantity):\n        return 'rejected'\n"
                        "    order.confirmed = True\n    return 'confirmed'\n"),
            "confirms the order": (enough + "        self.available -= quantity\n        return True\n",
                                   "    order.confirmed = True\n"
                                   "    return 'confirmed' if stock.reserve(order.quantity) else 'rejected'\n"),
            "deducts the stock": ("        ok = quantity <= self.available\n        self.available -= quantity\n"
                                  "        return ok\n",
                                  "    if not stock.reserve(order.quantity):\n        return 'rejected'\n"
                                  "    order.confirmed = True\n    return 'confirmed'\n"),
        }
        # A test of the incomplete Then ('rejects the request') passes all three implementations.
        rejection_only = REJECT_TEST.replace("(result, order.confirmed, stock.available), ('rejected', False, 2)",
                                             "result, 'rejected'")
        for name, (reserve, decide) in implementations.items():
            with self.subTest(implementation=name), tempfile.TemporaryDirectory() as folder:
                project = Path(folder)
                for package, source in (("stock", stock.format(body=reserve)), ("order", order.format(body=decide))):
                    (project / "src" / package).mkdir(parents=True)
                    (project / "src" / package / "api.py").write_text(source, encoding="utf-8")
                (project / "tests").mkdir()
                (project / "tests" / "test_reject.py").write_text(REJECT_TEST, encoding="utf-8")
                (project / "tests" / "test_rejection_only.py").write_text(rejection_only, encoding="utf-8")

                def run(pattern):
                    return subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests",
                                           "-p", pattern], cwd=project, capture_output=True, text=True)
                full = run("test_reject.py")
                self.assertEqual(full.returncode, 0 if name == "correct" else 1, full.stderr)
                if name != "correct":
                    self.assertIn("AssertionError", full.stderr)
                self.assertEqual(run("test_rejection_only.py").returncode, 0)

    def test_instructions_carry_ownership_and_complete_then_rules(self):
        from harness.acceptance import AUTHOR
        from harness.agent import SCAFFOLD_INSTRUCTIONS
        from harness.claude import INSTRUCTIONS as REVIEW_INSTRUCTIONS
        from harness.spec import SPEC_INSTRUCTIONS, SPEC_REVIEW_INSTRUCTIONS
        rules = {
            "spec ownership": (SPEC_INSTRUCTIONS, "Do not assign the same rule to several domains"),
            "spec results": (SPEC_INSTRUCTIONS, "states that must stay unchanged"),
            "spec restraint": (SPEC_INSTRUCTIONS, "does not become a new rejection duty"),
            "spec decisions": (SPEC_INSTRUCTIONS, "that the brief does not state in its own words"),
            "review decisions": (SPEC_REVIEW_INSTRUCTIONS, "must leave every result the brief states unchanged"),
            "review reads the brief first": (SPEC_REVIEW_INSTRUCTIONS, "before reading the draft"),
            "review ownership": (SPEC_REVIEW_INSTRUCTIONS, "depends_on is development order, not ownership"),
            "review then": (SPEC_REVIEW_INSTRUCTIONS, "only in the design and not in that scenario's Then"),
            "review coverage": (SPEC_REVIEW_INSTRUCTIONS, "copies the brief clause it comes from verbatim"),
            "scaffold": (SCAFFOLD_INSTRUCTIONS, "every result its Then states"),
            "acceptance findings": (AUTHOR, "If review_findings is supplied"),
            "code review": (REVIEW_INSTRUCTIONS, "each result in a scenario's Then"),
        }
        for name, (instructions, rule) in rules.items():
            with self.subTest(rule=name):
                self.assertIn(rule, " ".join(instructions.split()))

    def test_approved_coverage_is_published_with_the_spec(self):
        self.brief.write_text(VALUE_BRIEF + " 호출자는 인자를 넘기지 않는다.", encoding="utf-8")
        rows = [VALUE_RESULT, {"kind": "precondition_or_exclusion", "quote": "호출자는 인자를 넘기지 않는다",
                               "result": "인자 없이 호출한다", "scenario": ""}]
        result, _, _ = self.run_with(reviewer=lambda *args: dict(spec_review(), coverage=rows))
        self.assertEqual(result["status"], "ready", result.get("message"))
        published = (self.root / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("| 값 2를 반환하는 함수 | 2를 반환한다 | SCN-VALUE |", published)
        self.assertIn("- 호출자는 인자를 넘기지 않는다 — 인자 없이 호출한다", published)
        review = next(p for p in result["phases"] if p["phase"] == "spec-review-1")
        self.assertEqual(review["response"]["coverage"], rows)

    def test_coverage_must_quote_the_brief_and_name_a_draft_scenario(self):
        cases = {"paraphrase": ({"quote": "값 2를 돌려주는 함수"}, "not a clause of the brief"),
                 "too short": ({"quote": "값 2를"}, "not a clause of the brief"),
                 "unknown scenario": ({"scenario": "SCN-OTHER"}, "unknown scenario")}
        for name, (change, message) in cases.items():
            with self.subTest(case=name):
                result, _, codex = self.run_with(
                    reviewer=lambda *args: dict(spec_review(), coverage=[{**VALUE_RESULT, **change}]))
                self.assertEqual(result["reason"], "invalid_response")
                self.assertIn(message, result["message"])
                self.assertEqual([c.args[1]["phase"] for c in codex.call_args_list], ["spec_review"])
                self.assertFalse((self.root / "harness.json").exists())

    def test_spec_review_coverage_rows_follow_the_verdict(self):
        from harness.spec import validate_spec_review
        condition = {"kind": "precondition_or_exclusion", "quote": "함수를 만들어 주세요", "result": "범위", "scenario": ""}
        invalid = {"no expected result": [condition], "unmapped result": [dict(VALUE_RESULT, scenario="")],
                   "precondition with a scenario": [dict(condition, scenario="SCN-VALUE")],
                   "unknown kind": [dict(VALUE_RESULT, kind="note")], "empty quote": [dict(VALUE_RESULT, quote=" ")]}
        for name, rows in invalid.items():
            with self.subTest(case=name), self.assertRaises(AgentError):
                validate_spec_review(dict(spec_review(), coverage=rows))
        # A result no scenario states is how a reviewer shows what changes_requested must add.
        validate_spec_review(dict(spec_review("changes_requested"), coverage=[dict(VALUE_RESULT, scenario="")]))

    def test_spec_review_rejection_limit_stops_before_scaffold(self):
        def different_finding(root, context, *args):
            review = spec_review("changes_requested")
            review["findings"][0]["id"] = f"S-{context['attempt']}"
            return review
        result, claude, codex = self.run_with(reviewer=different_finding)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "spec_rejected")
        self.assertTrue(result["findings"])
        self.assertEqual(claude.call_count, 3)
        self.assertNotIn("scaffold", [call.args[1]["phase"] for call in codex.call_args_list])
        self.assertFalse((self.root / "harness.json").exists())

    def test_quota_resume_restores_scaffold_and_runs_only_the_unfinished_review(self):
        from harness.resume import run_resume
        def limited(_):
            raise AgentError("usage_limit", "quota", status="needs_input", retry_at=None)
        result, _, _ = self.run_with(mapping=limited)
        self.assertEqual(result["reason"], "usage_limit")
        with patch("harness.spec.invoke_claude", side_effect=lambda root, context, *args: assertion_review(context)) as reviewer, \
                patch("harness.spec.invoke_codex", side_effect=AssertionError("completed phase repeated")):
            result = run_resume(self.root)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual(reviewer.call_count, 1)
        self.assertEqual([p["phase"] for p in result["phases"] if p.get("reused_from")],
                         ["spec", "spec-review-1", "scaffold"])

    def test_same_spec_finding_stops_before_a_third_draft(self):
        result, designer, _ = self.run_with(reviewer=lambda *args: spec_review("changes_requested"))
        self.assertEqual((result["reason"], result["repeated_ids"]), ("repeated_finding", ["S-1"]))
        self.assertEqual(designer.call_count, 2)

    def test_spec_review_question_stops_before_scaffold(self):
        result, _, codex = self.run_with(reviewer=lambda *args: spec_review("needs_input", "Which value is required?"))
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "agent_question")
        self.assertEqual(result["question"], "Which value is required?")
        self.assertEqual(codex.call_count, 1)

    def test_spec_reviewer_cannot_modify_draft(self):
        def reviewer(root, *args):
            (root / "SPEC.md").write_text("Weakened requirement", encoding="utf-8")
            return spec_review()
        result, _, _ = self.run_with(reviewer=reviewer)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "scope_changed")
        self.assertFalse((self.root / "harness.json").exists())

    def test_codex_spec_review_is_read_only(self):
        from harness.agent import invoke_codex
        directory = self.root / "logs"
        directory.mkdir()
        process = Mock(returncode=0)
        process.communicate.return_value = (json.dumps(spec_review()), "")
        with patch("harness.agent.shutil.which", return_value="codex.exe"), \
                patch("harness.agent.subprocess.Popen", return_value=process) as launch:
            result = invoke_codex(self.root, {"phase": "spec_review", "brief": "Return 2",
                                              "spec": specification()}, directory, 30)
        self.assertEqual(result["verdict"], "approved")
        command = launch.call_args.args[0]
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        schema = json.loads((directory / "schema.json").read_text(encoding="utf-8"))
        self.assertIn("verdict", schema["properties"])
        self.assertIn("Review a draft specification", process.communicate.call_args.kwargs["input"])

    def test_spec_review_schema_rejects_inconsistent_verdicts(self):
        from harness.spec import validate_spec_review
        for value in (dict(spec_review(), findings=spec_review("changes_requested")["findings"]),
                      dict(spec_review("changes_requested"), findings=[]),
                      spec_review("needs_input", ""), dict(spec_review(), extra=True)):
            with self.subTest(value=value), self.assertRaises(AgentError):
                validate_spec_review(value)

    def test_stub_red_must_come_from_scenario_domain(self):
        result, _, _ = self.run_with(codex=lambda *args: scaffold(*args, package="other"))
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "scaffold_not_red")
        self.assertFalse((self.root / "harness.json").exists())


    def test_module_import_failure_is_not_a_source_stub_red(self):
        def broken(root, context, directory, timeout):
            if "red_failure" in context:
                return unchanged(context)
            response = scaffold(root, context, directory, timeout)
            (root / APP).write_text("raise NotImplementedError\n", encoding="utf-8")
            return response
        result, _, _ = self.run_with(codex=broken)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "scaffold_not_red")
        self.assertFalse((self.root / "harness.json").exists())

    def test_stub_reached_inside_a_no_exception_assertion_is_red(self):
        """A Then that says no exception is raised gets asserted by catching it; the stub is still reached."""
        guarded = ("    def test_value(self):\n        try:\n            result = value()\n"
                   "        except Exception as error:\n            self.fail(f'value() must not raise: {error!r}')\n"
                   "        self.assertEqual(result, 2)\n")
        unreached = "    def test_other(self):\n        self.fail('TODO')\n"
        for kind, body, expected in (("guarded", guarded, "ready"),
                                     ("guarded_and_unreached", guarded + unreached, "needs_input")):
            with self.subTest(kind=kind):
                self.root = self.base / kind
                self.root.mkdir()

                def written(root, context, directory, timeout):
                    response = scaffold(root, context, directory, timeout)
                    (root / "tests" / "test_scenario_001.py").write_text(
                        "import unittest\nfrom src.value.app import value\n"
                        "class ValueTests(unittest.TestCase):\n" + body, encoding="utf-8")
                    return response
                result, _, _ = self.run_with(codex=written)
                self.assertEqual(result["status"], expected, result.get("message"))
                if expected == "needs_input":
                    self.assertEqual(result["reason"], "scaffold_not_red")
                    self.assertFalse((self.root / "harness.json").exists())
                else:
                    self.assertEqual(result["red_check_ids"], ["CHK-001"])

    def test_reserved_brief_name_is_rejected_before_generation(self):
        self.brief = self.root / "SPEC.md"
        self.brief.write_text("Return 2", encoding="utf-8")
        with patch("harness.spec.invoke_claude") as claude, self.assertRaisesRegex(ValueError, "reserved"):
            run_init(self.root, self.brief)
        claude.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [self.brief])

    def test_claude_spec_uses_spec_schema_and_instructions(self):
        from harness.claude import invoke_claude
        directory = self.root / "logs"
        directory.mkdir()
        process = Mock(returncode=0)
        process.communicate.return_value = (json.dumps({"type": "result", "subtype": "success",
                                                      "is_error": False, "structured_output": specification()}), "")
        with patch("harness.claude.shutil.which", return_value="claude.exe"), \
                patch("harness.agent.subprocess.Popen", return_value=process) as launch:
            result = invoke_claude(self.root, {"phase": "spec", "brief": "Return 2"}, directory, 30)
        self.assertEqual(result["requirements"][0]["id"], "REQ-VALUE")
        command = launch.call_args.args[0]
        schema = json.loads(command[command.index("--json-schema") + 1])
        self.assertIn("requirements", schema["properties"])
        self.assertNotIn("verdict", schema["properties"])
        self.assertIn("NEW Python project", process.communicate.call_args.kwargs["input"])

    def test_codex_scaffold_uses_stub_instructions(self):
        from harness.agent import invoke_codex
        directory = self.root / "logs"
        directory.mkdir()
        process = Mock(returncode=0)
        process.communicate.return_value = (json.dumps({"outcome": "continue", "summary": "Stub ready",
                                                      "question": "", "red_check_ids": ["CHK-001"]}), "")
        with patch("harness.agent.shutil.which", return_value="codex.exe"), \
                patch("harness.agent.subprocess.Popen", return_value=process):
            result = invoke_codex(self.root, {"phase": "scaffold"}, directory, 30)
        self.assertEqual(result["red_check_ids"], ["CHK-001"])
        self.assertIn("Do not implement business behavior yet", process.communicate.call_args.kwargs["input"])

    def test_ready_is_successful_in_public_cli(self):
        from harness.__main__ import main
        with patch("sys.argv", ["harness", "--root", str(self.root), "init", "--brief", str(self.brief)]), \
                patch("harness.__main__.run_init", return_value={"status": "ready"}) as initialize, \
                patch("harness.__main__.load_manifest", side_effect=AssertionError("Must not load an existing contract")), \
                patch("builtins.print"):
            self.assertEqual(main(), 0)
        initialize.assert_called_once_with(self.root, self.brief, 300, None)


DESIGNER = "명세(상위권장)·인수 테스트(상위권장)·단언 검토(상위권장)·설계·리뷰(상위권장)·QA(상위권장) 담당"
IMPLEMENTER = "명세 검수(상위권장)·인수 테스트 검토(상위권장)·테스트·구현 담당"
DEFAULTS = ("",) * 8


def startup_args(**values):
    flags = {f"{provider}_{tier}_{key}": None for provider in ("codex", "claude")
             for tier in ("upper", "other") for key in ("model", "effort")}
    return argparse.Namespace(**{"interactive": False, "workflow": None, "brief": Path("BRIEF.md"),
                                 "environment": None, **flags, **values})


class StartupTests(unittest.TestCase):
    def interact(self, *answers, terminal=True):
        class Screen(io.StringIO):
            def isatty(self):
                return terminal
        screen = Screen()
        with patch("harness.startup.sys", SimpleNamespace(stdin=screen, stdout=screen, stderr=screen)), \
                patch("builtins.input", side_effect=list(answers)):
            result = interactive_options()
        return result, screen.getvalue()

    def test_enter_uses_pinned_workflow_defaults(self):
        result, screen = self.interact("", *DEFAULTS, "")
        self.assertEqual(result, ("claude-codex", {}))
        self.assertIn(f"[1] Claude {DESIGNER} / Codex {IMPLEMENTER}", screen)
        self.assertIn(f"[2] Codex {DESIGNER} / Claude {IMPLEMENTER}", screen)
        self.assertIn(f"\nClaude — {DESIGNER}\n상위권장 항목 — 명세·인수 테스트·단언 검토·리뷰·QA\n"
                      "모델 ID 또는 별칭 (예: opus, sonnet, haiku) [Enter=claude-opus-5-5]", screen)
        self.assertIn("그 외 항목 — 설계\n모델 ID 또는 별칭", screen)
        self.assertIn(f"\nCodex — {IMPLEMENTER}\n상위권장 항목 — 명세 검수·인수 테스트 검토\n모델 ID [Enter=gpt-6.2-astra]", screen)
        self.assertIn("그 외 항목 — 테스트·구현\n모델 ID [Enter=gpt-6.2-astra]", screen)
        self.assertIn("[Enter=high]", screen)
        self.assertIn("[Enter=medium]", screen)
        self.assertIn("Claude 상위권장 항목 (명세·인수 테스트·단언 검토·리뷰·QA) — claude-opus-5-5 / high", screen)
        self.assertIn("Codex 그 외 항목 (테스트·구현) — gpt-6.2-astra / medium", screen)

    def test_first_layout_fills_only_blank_fields(self):
        (workflow, models), screen = self.interact("1", "sonnet", "", "", "low", *DEFAULTS[4:], "")
        settings = {"workflow": workflow, "models": models}
        self.assertEqual(selection(settings, "spec"), {"provider": "claude", "model": "sonnet", "effort": "high"})
        self.assertEqual(selection(settings, "design"),
                         {"provider": "claude", "model": "claude-opus-5-5", "effort": "low"})
        self.assertIn("sonnet / high", screen)
        self.assertIn("claude-opus-5-5 / low", screen)
        self.assertEqual(selection({"workflow": "codex-claude"}, "spec"), {"provider": "codex"})
        self.assertEqual(selection({}, "implement"), {"provider": "codex"})

    def test_swapped_roles_take_each_tier_model_and_effort(self):
        result, screen = self.interact("2", "first", *DEFAULTS[1:], "1",
                                       "2", "gpt-upper", "turbo", "high", "gpt-other", "medium",
                                       "opus", "high", "sonnet", "", "")
        self.assertEqual(result, ("codex-claude", {
            "codex": {"upper": {"model": "gpt-upper", "effort": "high"}, "other": {"model": "gpt-other", "effort": "medium"}},
            "claude": {"upper": {"model": "opus", "effort": "high"}, "other": {"model": "sonnet"}}}))
        self.assertIn("Codex 상위권장 항목 (명세·인수 테스트·단언 검토·리뷰·QA) — gpt-upper / high", screen)
        self.assertIn("Codex 그 외 항목 (설계) — gpt-other / medium", screen)
        self.assertIn("Claude 상위권장 항목 (명세 검수·인수 테스트 검토) — opus / high", screen)
        self.assertIn("Claude 그 외 항목 (테스트·구현) — sonnet / CLI 기본값", screen)
        self.assertEqual(screen.count("지원하지 않는 effort입니다: turbo"), 1)

    def test_invalid_layout_model_and_confirmation_are_explained(self):
        result, screen = self.interact("3", "", "-x", *DEFAULTS, "y", "")
        self.assertEqual(result, ("claude-codex", {}))
        for message in ("1 또는 2를 입력하세요 (Enter=1)", "모델 ID는 '-'로 시작할 수 없습니다",
                        "Enter, 1, Q 중 하나를 입력하세요"):
            self.assertEqual(screen.count(message), 1, message)

    def test_interactive_needs_a_terminal_and_can_be_cancelled(self):
        with self.assertRaisesRegex(HarnessError, "requires a terminal"):
            self.interact(terminal=False)
        with self.assertRaisesRegex(HarnessError, "Start cancelled"):
            self.interact("", *DEFAULTS, "q")

    def test_interactive_rejects_file_workflow_or_models(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder, "settings.json")
            settings.write_text(json.dumps({"models": {"codex": {"upper": {"effort": "high"}}}}), encoding="utf-8")
            with patch("harness.startup.interactive_options", side_effect=AssertionError("Must not prompt")), \
                    self.assertRaisesRegex(HarnessError, "--interactive supplies workflow and models"):
                startup_options(startup_args(interactive=True, environment=settings))

    def test_models_are_set_per_tier(self):
        with self.assertRaisesRegex(HarnessError, r"models\.codex: unknown fields \['model'\]"):
            validate_models({"codex": {"model": "gpt-test"}})
        with self.assertRaisesRegex(HarnessError, r"models\.claude\.other\.effort must be one of"):
            validate_models({"claude": {"other": {"effort": "ultra"}}})
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder, "settings.json")
            settings.write_text(json.dumps({"models": {"codex": {"upper": {"model": "file"}}}}), encoding="utf-8")
            self.assertEqual(startup_options(startup_args(environment=settings, codex_other_model="flag"))["settings"]["models"],
                             {"codex": {"upper": {"model": "file"}, "other": {"model": "flag"}}})
            with self.assertRaisesRegex(HarnessError, r"Duplicate setting: models\.codex\.upper\.model"):
                startup_options(startup_args(environment=settings, codex_upper_model="flag"))

if __name__ == "__main__":
    unittest.main()
