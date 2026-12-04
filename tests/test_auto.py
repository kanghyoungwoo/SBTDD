import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.agent import AgentError
from harness.auto import run_auto, validate_judgment, validate_qa
from harness.claude import invoke_claude as claude_adapter
from harness.core import load_manifest
from tests import test_cli, test_roles
from tests.test_init import assertion_review, spec_review


BRIEF = "value()는 2를 반환한다.\ndouble(x)는 x의 두 배를 반환하며 음수도 두 배로 반환한다.\n"
VALUE_QUOTE = "value()는 2를 반환한다."
NEGATIVE_QUOTE = "음수도 두 배로 반환한다"
APP = Path("src", "value", "app.py")
STUB = "def value():\n    raise NotImplementedError\n\n\ndef double(x):\n    raise NotImplementedError\n"
BUGGY = "def value():\n    return 2\n\n\ndef double(x):\n    return abs(x) * 2\n"
FIXED = "def value():\n    return 2\n\n\ndef double(x):\n    return x * 2\n"
RAISES = ("def value():\n    return 2\n\n\ndef double(x):\n    if x < 0:\n"
          "        raise TypeError('negative input')\n    return x * 2\n")


def specification():
    return {
        "outcome": "continue", "summary": "Value and double", "question": "", "title": "Value project",
        "design": "src.value.app exposes value() returning 2 and double(x) returning x * 2.",
        "domains": [{"id": "DOM-VALUE", "description": "Values", "code_paths": ["src/value"]}],
        "requirements": [
            {"id": "REQ-VALUE", "route": "2", "route_reason": "Ordinary behavior", "domain": "DOM-VALUE", "description": "value()는 2를 반환한다"},
            {"id": "REQ-DOUBLE", "route": "2", "route_reason": "Ordinary behavior", "domain": "DOM-VALUE", "description": "double(x)는 x의 두 배를 반환한다"}],
        "scenarios": [
            {"id": "SCN-VALUE", "requirement": "REQ-VALUE",
             "given": "앱이 있다", "when": "value()를 호출한다", "then": "2를 반환한다"},
            {"id": "SCN-DOUBLE", "requirement": "REQ-DOUBLE",
             "given": "x가 2다", "when": "double(2)를 호출한다", "then": "4를 반환한다"}],
        "decisions": [],
    }


def module(assertion):
    return ("import unittest\nfrom src.value.app import double, value\n"
            "class Tests(unittest.TestCase):\n"
            f"    def test_behavior(self):\n        {assertion}\n")


GOOD = {"REQ-VALUE": module("self.assertEqual(value(), 2)"),
        "REQ-DOUBLE": module("self.assertEqual(double(-3), -6)")}
WRONG_VALUE = module("self.assertEqual(value(), 3)")
SKIPPED = module("self.skipTest('later')")
EXPECTED_FAILURE = ("import unittest\nfrom src.value.app import double, value\n"
                    "class Tests(unittest.TestCase):\n    @unittest.expectedFailure\n"
                    "    def test_behavior(self):\n        self.assertEqual(double(-3), 6)\n")
EMPTY = "import unittest\nfrom src.value.app import double, value\n"
SKIP_AND_FAIL = (module("self.skipTest('later')")
                 + "    def test_other(self):\n        self.assertEqual(double(-3), 6)\n")


def verdict(check, kind, quote=""):
    return {"check": check, "verdict": kind, "brief_quote": quote, "reason": "Compared the test with the brief"}


class FakeAI:
    """Routes every Claude and Codex phase; QA and judge calls must only see the independent workspace."""

    def __init__(self, test, qa=None, judge=None, implementation=BUGGY, review=None, spec=None, judge_prompt=False):
        self.test = test
        self.expected_brief = BRIEF
        self.spec = spec or specification()
        self.qa = qa or (lambda slot: GOOD[slot["requirement"]])
        self.judge = judge or (lambda failure: verdict(failure["check"], "implementation_defect", NEGATIVE_QUOTE))
        self.review = review or (lambda context: test_roles.review())
        self.implementation = implementation
        self.judge_prompt = judge_prompt
        self.calls = []

    def phases(self, provider):
        return [phase for name, phase, _ in self.calls if name == provider]

    def contexts(self, phase):
        return [context for _, name, context in self.calls if name == phase]

    def claude(self, root, context, directory, timeout):
        phase = context["phase"]
        self.calls.append(("claude", phase, context))
        if phase == "assertion_review":
            return assertion_review(context)
        if phase == "spec":
            return self.spec
        if phase == "design":
            return test_roles.design()
        if phase == "review":
            return self.review(context)
        self.test.assertEqual((root / "BRIEF.md").read_text(encoding="utf-8"), self.expected_brief)
        self.test.assertEqual((root / APP).read_text(encoding="utf-8"), STUB)
        self.test.assertFalse((root / "tests").exists())
        if phase == "qa":
            # Like the real Claude call, leave the request in the call's evidence.
            (directory / "prompt.txt").write_text("QA instructions\nContext:\n" + json.dumps(context, ensure_ascii=False),
                                                  encoding="utf-8")
            return {"outcome": "continue", "summary": "QA modules", "question": "",
                    "tests": [{"requirement": slot["requirement"], "content": self.qa(slot)}
                              for slot in context["slots"]]}
        for failure in context["failures"]:
            self.test.assertTrue((root / failure["test"]).exists())
        verdicts = [self.judge(failure) for failure in context["failures"]]
        question = "Which behavior is intended?" if any(v["verdict"] == "needs_input" for v in verdicts) else ""
        judgment = {"summary": "Judged QA failures", "question": question, "verdicts": verdicts}
        if not self.judge_prompt:
            return judgment
        # The real adapter writes the judge's prompt.txt, schema.json and response.json; only Claude is replaced.
        envelope = {"type": "result", "subtype": "success", "is_error": False, "structured_output": judgment}
        with patch("harness.claude.shutil.which", return_value="claude.exe"), \
                patch("harness.claude.run_process", return_value=json.dumps(envelope)):
            return claude_adapter(root, context, directory, timeout)

    def codex(self, root, context, directory, timeout):
        phase = context["phase"]
        self.calls.append(("codex", phase, context))
        if phase == "spec_review":
            return spec_review(context=context)
        if phase == "scaffold":
            (root / APP).write_text(STUB, encoding="utf-8")
            for index, assertion in enumerate(("self.assertEqual(value(), 2)", "self.assertEqual(double(2), 4)"), 1):
                (root / "tests" / f"test_scenario_{index:03}.py").write_text(module(assertion), encoding="utf-8")
            return {"outcome": "continue", "summary": "Stubs and tests", "question": "",
                    "red_check_ids": ["CHK-001", "CHK-002"]}
        if phase == "implement":
            qa_failure = any(f["id"].startswith("CHK-QA-") for f in context["failures"])
            (root / APP).write_text(FIXED if qa_failure else self.implementation, encoding="utf-8")
        result = {"outcome": "continue", "summary": "Done", "question": "",
                  "red_check_ids": [f["id"] for f in context["failures"]]}
        if phase == "implement" and (context.get("review") or {}).get("findings"):
            result["resolutions"] = [{"id": finding["id"], "action": "Restored the specified return value"}
                                     for finding in context["review"]["findings"]]
        return result


class AutoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / "project"
        self.brief = base / "request.md"
        self.brief.write_text(BRIEF, encoding="utf-8")

    def run_auto(self, fake, **kwargs):
        with patch("harness.spec.invoke_claude", side_effect=fake.claude), \
                patch("harness.claude.invoke_claude", side_effect=fake.claude), \
                patch("harness.auto.invoke_claude", side_effect=fake.claude), \
                patch("harness.spec.invoke_codex", side_effect=fake.codex), \
                patch("harness.agent.invoke_codex", side_effect=fake.codex):
            result = run_auto(self.root, **kwargs)
        self.assertEqual(json.loads((self.root / result["record"]).read_text(encoding="utf-8")), result)
        return result

    def qa_checks(self):
        return {c["id"]: c for c in load_manifest(self.root)["checks"] if c["kind"] == "qa"}

    def verdicts(self, result):
        return [(v["check"], v["verdict"]) for round in result["qa_rounds"] for v in round["verdicts"]]

    def test_brief_to_verified_project_with_judged_rollback(self):
        fake = FakeAI(self)
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["reason"], "qa_verified")
        self.assertEqual(result["project_status"], "passed")
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), FIXED)
        self.assertEqual(fake.phases("codex").count("spec_review"), 1)
        # REQ-VALUE was approved before QA registration; the rollback approved REQ-DOUBLE at the final state.
        self.assertEqual([(r["id"], r["cause"], r["status"]) for r in result["requirements"]],
                         [("REQ-VALUE", "development", "passed"), ("REQ-DOUBLE", "development", "passed"),
                          ("REQ-DOUBLE", "CHK-QA-002", "passed"), ("REQ-VALUE", "final_review", "passed")])
        self.assertEqual(self.verdicts(result), [("CHK-QA-002", "implementation_defect")])
        self.assertEqual(result["qa_rollbacks"], 1)
        judge = fake.contexts("qa_judge")[0]["failures"][0]
        self.assertNotIn("stderr", judge)
        self.assertEqual([(o["outcome"], o["expected"], o["observed"]) for o in judge["outcomes"]],
                         [("failure", "-6", "6")])
        self.assertIn("CHK-QA-002", [f["id"] for f in fake.contexts("implement")[-1]["failures"]])
        checks = self.qa_checks()
        self.assertEqual(sorted(checks), ["CHK-QA-001", "CHK-QA-002"])
        self.assertEqual(checks["CHK-QA-002"]["scenarios"], ["SCN-DOUBLE"])
        self.assertIn("qa", load_manifest(self.root)["inputs"])

    def test_browser_qa_uses_selected_slots_and_reports_an_unavailable_app(self):
        fake = FakeAI(self, implementation=FIXED)
        config = {"start": ["no-such-harness-browser-app"], "requirements": ["REQ-DOUBLE"]}
        result = self.run_auto(fake, brief_path=self.brief, settings={"browser_qa": config})
        self.assertEqual(result["reason"], "browser_setup", result)
        slots = fake.contexts("qa")[0]["slots"]
        self.assertEqual([s["requirement"] for s in slots if s.get("browser")], ["REQ-DOUBLE"])
        self.assertEqual(result["check"], "CHK-QA-002")
        self.assertEqual(fake.contexts("qa_judge"), [])

    def test_wiki_checks_claims_and_publishes_without_changing_the_final_fingerprint(self):
        from harness.core import HarnessError, fingerprint
        from harness.wiki import run_wiki
        result = self.run_auto(FakeAI(self), brief_path=self.brief)
        before = fingerprint(self.root, load_manifest(self.root))
        calls = []
        def author(root, context, *args):
            calls.append(context)
            check = "CHK-UNKNOWN" if len(calls) == 1 else "CHK-QA-002"
            return {"decisions": "See REQ-DOUBLE.", "retrospective": "Regression check " + check}
        with patch("harness.wiki.invoke_codex", side_effect=author), \
                patch("harness.wiki.invoke_claude", return_value={"verdict": "approved", "feedback": ""}):
            wiki = run_wiki(self.root)
        self.assertEqual(wiki["reason"], "wiki_published", wiki)
        self.assertIn("CHK-UNKNOWN", calls[1]["feedback"])
        self.assertEqual(wiki["auto_record"], result["record"])
        self.assertIn("CHK-QA-002", (self.root / wiki["path"]).read_text(encoding="utf-8"))
        self.assertTrue(any(record.get("diff") for record in calls[0]["history"]))
        self.assertEqual(fingerprint(self.root, load_manifest(self.root)), before)
        (self.root / APP).write_text(BUGGY, encoding="utf-8")
        with self.assertRaisesRegex(HarnessError, "stale"):
            run_wiki(self.root)

    def test_qa_error_is_discarded_with_evidence_and_rewritten(self):
        fake = FakeAI(self, implementation=FIXED,
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" and "previous" not in slot
                      else GOOD[slot["requirement"]],
                      judge=lambda failure: verdict(failure["check"], "qa_error", VALUE_QUOTE))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["qa_rollbacks"], 0)
        discarded = result["qa_rounds"][0]["discarded"]
        self.assertEqual([item["check"] for item in discarded], ["CHK-QA-001"])
        self.assertEqual(discarded[0]["verdict"]["brief_quote"], VALUE_QUOTE)
        self.assertIn("value(), 3", (self.root / discarded[0]["file"]).read_text(encoding="utf-8"))
        self.assertIn("value(), 2", (self.root / "qa" / "test_qa_001.py").read_text(encoding="utf-8"))
        rewrite = fake.contexts("qa")[1]["slots"]
        self.assertEqual([slot["requirement"] for slot in rewrite], ["REQ-VALUE"])
        self.assertEqual(rewrite[0]["judgment"]["verdict"], "qa_error")
        self.assertIn("value(), 3", rewrite[0]["previous"])
        self.assertEqual(sorted(self.qa_checks()), ["CHK-QA-001", "CHK-QA-002"])

    def test_same_qa_test_judged_wrong_twice_stops(self):
        fake = FakeAI(self, implementation=FIXED,
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]],
                      judge=lambda failure: verdict(failure["check"], "qa_error", VALUE_QUOTE))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "qa_rejected")
        self.assertEqual(result["check"], "CHK-QA-001")
        self.assertEqual(self.verdicts(result), [("CHK-QA-001", "qa_error")] * 2)
        self.assertNotIn("CHK-QA-001", self.qa_checks())
        self.assertFalse((self.root / "qa" / "test_qa_001.py").exists())

    def test_judge_question_stops_and_rerun_resumes_from_judgment(self):
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "qa_question")
        self.assertEqual(result["question"], "Which behavior is intended?")
        self.assertNotIn("CHK-QA-002", self.qa_checks())
        self.assertTrue((self.root / "qa" / "test_qa_002.py").exists())
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), BUGGY)

        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r["status"] for r in result["requirements"][:2]], ["already_completed"] * 2)
        self.assertEqual(resumed.phases("claude")[0], "qa_judge")
        self.assertNotIn("qa", resumed.phases("claude"))
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), FIXED)

    def test_qa_answer_reaches_the_judge_verbatim_and_rechecks_the_project(self):
        from harness.resume import run_resume
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"))
        self.assertEqual(self.run_auto(fake, brief_path=self.brief)["reason"], "qa_question")
        clarified = FakeAI(self)
        answer = "음수 입력도 반드시 두 배로 반환한다."
        clarified.expected_brief = BRIEF + "\n" + answer + "\n"
        with patch("harness.auto.invoke_claude", side_effect=clarified.claude), \
                patch("harness.claude.invoke_claude", side_effect=clarified.claude), \
                patch("harness.agent.invoke_codex", side_effect=clarified.codex):
            result = run_resume(self.root, answer)
        self.assertEqual(result["reason"], "qa_verified", result)
        self.assertIn("qa_judge", clarified.phases("claude"))
        self.assertEqual((self.root / "BRIEF.md").read_text(encoding="utf-8"), clarified.expected_brief)

    def reverse_requirements(self):
        manifest = json.loads((self.root / "harness.json").read_text(encoding="utf-8"))
        manifest["requirements"].reverse()
        (self.root / "harness.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_pending_qa_modules_keep_their_owner_when_the_contract_is_reordered(self):
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"),
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["reason"], "qa_question", result)
        self.assertEqual(result["qa_slots"], {"REQ-VALUE": "CHK-QA-001", "REQ-DOUBLE": "CHK-QA-002"})
        self.reverse_requirements()

        resumed = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"))
        result = self.run_auto(resumed)
        self.assertEqual(result["reason"], "qa_question", result)
        self.assertNotIn("qa", resumed.phases("claude"))
        failures = resumed.contexts("qa_judge")[0]["failures"]
        self.assertEqual(sorted((f["check"], f["requirement"], f["test"]) for f in failures),
                         [("CHK-QA-001", "REQ-VALUE", "qa/test_qa_001.py"),
                          ("CHK-QA-002", "REQ-DOUBLE", "qa/test_qa_002.py")])
        self.assertEqual((self.root / "qa" / "test_qa_001.py").read_text(encoding="utf-8"), WRONG_VALUE)

    def test_registered_qa_keeps_its_requirement_when_the_contract_is_reordered(self):
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["reason"], "qa_question", result)
        self.assertEqual(list(self.qa_checks()), ["CHK-QA-001"])
        self.reverse_requirements()

        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertNotIn("qa", resumed.phases("claude"))
        self.assertEqual([(f["check"], f["requirement"]) for f in resumed.contexts("qa_judge")[0]["failures"]],
                         [("CHK-QA-002", "REQ-DOUBLE")])
        self.assertEqual({key: check["scenarios"] for key, check in self.qa_checks().items()},
                         {"CHK-QA-001": ["SCN-VALUE"], "CHK-QA-002": ["SCN-DOUBLE"]})
        self.assertEqual([r["id"] for r in load_manifest(self.root)["requirements"]], ["REQ-DOUBLE", "REQ-VALUE"])

    def legacy_pending_qa(self):
        """Two QA modules wait for judgment in a record from before qa_slots; then the contract is reordered."""
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"),
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["reason"], "qa_question", result)
        record = self.root / result["record"]
        legacy = json.loads(record.read_text(encoding="utf-8"))
        del legacy["qa_slots"]
        record.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        self.reverse_requirements()
        return record.parent

    def test_legacy_pending_qa_owner_is_restored_from_the_writer_request(self):
        self.legacy_pending_qa()
        resumed = FakeAI(self, judge=lambda failure: verdict(failure["check"], "needs_input"))
        result = self.run_auto(resumed)
        self.assertEqual(result["reason"], "qa_question", result)
        self.assertNotIn("qa", resumed.phases("claude"))
        self.assertEqual(sorted((f["check"], f["requirement"]) for f in resumed.contexts("qa_judge")[0]["failures"]),
                         [("CHK-QA-001", "REQ-VALUE"), ("CHK-QA-002", "REQ-DOUBLE")])

    def test_legacy_pending_qa_without_an_owner_stops_and_keeps_the_modules(self):
        for prompt in self.legacy_pending_qa().glob("qa-*/writer/prompt.txt"):
            prompt.unlink()
        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "qa_owner_unknown"), result)
        self.assertEqual(result["qa_files"], ["qa/test_qa_001.py", "qa/test_qa_002.py"])
        self.assertEqual(resumed.phases("claude"), [])
        self.assertEqual((self.root / "qa" / "test_qa_001.py").read_text(encoding="utf-8"), WRONG_VALUE)
        self.assertEqual((self.root / "qa" / "test_qa_002.py").read_text(encoding="utf-8"), GOOD["REQ-DOUBLE"])

    def test_cut_short_writer_request_is_no_owner_evidence(self):
        cuts = {"before Context": lambda text: text[:text.index("\nContext:\n")],
                "inside the JSON": lambda text: text[:text.index("\nContext:\n") + 20]}
        for name, cut in cuts.items():
            with self.subTest(cut=name):
                self.setUp()
                for prompt in self.legacy_pending_qa().glob("qa-*/writer/prompt.txt"):
                    prompt.write_text(cut(prompt.read_text(encoding="utf-8")), encoding="utf-8")
                resumed = FakeAI(self)
                result = self.run_auto(resumed)
                self.assertEqual((result["status"], result["reason"]), ("needs_input", "qa_owner_unknown"), result)
                self.assertEqual(result["qa_files"], ["qa/test_qa_001.py", "qa/test_qa_002.py"])
                self.assertEqual(resumed.phases("claude"), [])
                self.assertEqual((self.root / "qa" / "test_qa_001.py").read_text(encoding="utf-8"), WRONG_VALUE)

    def test_check_named_like_qa_does_not_stand_in_for_independent_qa(self):
        self.assertEqual(self.run_auto(FakeAI(self, implementation=FIXED), brief_path=self.brief)["reason"],
                         "qa_verified")
        manifest = json.loads((self.root / "harness.json").read_text(encoding="utf-8"))
        manifest["checks"] = [check for check in manifest["checks"] if check["id"] != "CHK-QA-001"]
        next(check for check in manifest["checks"] if check["id"] == "CHK-001")["id"] = "CHK-QA-001"
        (self.root / "harness.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        rerun = FakeAI(self, implementation=FIXED)
        result = self.run_auto(rerun)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual([(s["requirement"], s["path"]) for context in rerun.contexts("qa") for s in context["slots"]],
                         [("REQ-VALUE", "qa/test_qa_003.py")])
        self.assertEqual({c["id"]: (c["kind"], c["scenarios"]) for c in load_manifest(self.root)["checks"]
                          if c["id"].startswith("CHK-QA-")},
                         {"CHK-QA-001": ("acceptance", ["SCN-VALUE"]), "CHK-QA-002": ("qa", ["SCN-DOUBLE"]),
                          "CHK-QA-003": ("qa", ["SCN-VALUE"])})

    def test_qa_defects_are_reworked_in_dependency_order(self):
        spec = specification()
        spec["requirements"][0]["depends_on"] = ["REQ-DOUBLE"]
        fake = FakeAI(self, spec=spec,
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(self.verdicts(result), [("CHK-QA-001", "implementation_defect"),
                                                 ("CHK-QA-002", "implementation_defect")])
        reworks = [(r["id"], r["cause"]) for r in result["requirements"] if r["cause"].startswith("CHK-QA-")]
        self.assertEqual(reworks[0], ("REQ-DOUBLE", "CHK-QA-002"), result["requirements"])

    def test_prerequisites_are_developed_first_without_moving_contract_or_qa_ids(self):
        spec = specification()
        spec["requirements"][0]["depends_on"] = ["REQ-DOUBLE"]  # listed first, built second
        fake = FakeAI(self, implementation=FIXED, spec=spec)
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual([r["id"] for r in result["requirements"] if r["cause"] == "development"],
                         ["REQ-DOUBLE", "REQ-VALUE"])
        manifest = load_manifest(self.root)
        self.assertEqual([(r["id"], r.get("depends_on")) for r in manifest["requirements"]],
                         [("REQ-VALUE", ["REQ-DOUBLE"]), ("REQ-DOUBLE", None)])
        self.assertEqual({key: check["scenarios"] for key, check in self.qa_checks().items()},
                         {"CHK-QA-001": ["SCN-VALUE"], "CHK-QA-002": ["SCN-DOUBLE"]})
        self.assertEqual({tuple(context["code_paths"]) for context in fake.contexts("implement")}, {("src/value",)})

    def test_qa_registration_needs_only_final_review_and_same_rerun_calls_no_model(self):
        fake = FakeAI(self, implementation=FIXED)
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual([(r["id"], r["cause"]) for r in result["requirements"]][2:],
                         [("REQ-VALUE", "final_review"), ("REQ-DOUBLE", "final_review")])
        first_qa = next(i for i, (_, phase, _) in enumerate(fake.calls) if phase == "qa")
        self.assertEqual([phase for _, phase, _ in fake.calls[first_qa:]], ["qa", "review", "review"])
        for context in fake.contexts("review")[-2:]:
            self.assertIn(".harness/agent-runs/", context["diff_since"])
            self.assertEqual(context["previous_review"]["verdict"], "approved")
            self.assertIn("harness.json", context["changed_files"])
            self.assertIn("qa/test_qa_001.py", context["changed_files"])
            self.assertNotIn(APP.as_posix(), context["changed_files"])

        rerun = FakeAI(self)
        again = self.run_auto(rerun)
        self.assertEqual((again["status"], again["reason"]), ("passed", "qa_verified"), again)
        self.assertEqual(rerun.calls, [])
        self.assertEqual([r["status"] for r in again["requirements"]], ["already_completed"] * 2)

    def test_rejected_latest_review_with_green_tests_is_not_completed(self):
        def review(context):
            if "diff_since" in context and context["requirement"]["id"] == "REQ-VALUE":
                return test_roles.review("changes_requested", path=APP.as_posix())
            return test_roles.review()

        result = self.run_auto(FakeAI(self, implementation=FIXED, review=review), brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("failed", "review_rejected"), result)
        self.assertEqual(result["requirement"], "REQ-VALUE")
        self.assertEqual(result["project_status"], "passed")

        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "red_not_observed"))
        rejection = test_roles.review("changes_requested", path=APP.as_posix())
        self.assertEqual(resumed.contexts("tests")[0]["review"], rejection)
        self.assertEqual(resumed.contexts("review"), [])

        interrupted = FakeAI(self)
        with patch.object(interrupted, "claude", side_effect=KeyboardInterrupt):
            self.assertEqual(self.run_auto(interrupted)["reason"], "interrupted")
        again = FakeAI(self)
        self.assertEqual(self.run_auto(again)["reason"], "red_not_observed")
        self.assertEqual(again.contexts("design")[0]["previous_review"], rejection)
        self.assertEqual(again.contexts("tests")[0]["review"], rejection)

        # A real Red allows the carried finding to reach implementation and a new review.
        (self.root / APP).write_text(FIXED.replace("return 2", "return 1"), encoding="utf-8")
        corrected = FakeAI(self, implementation=FIXED)
        self.assertEqual(self.run_auto(corrected)["reason"], "qa_verified")
        self.assertEqual(corrected.contexts("implement")[0]["review"], rejection)
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), FIXED)

    def test_inputs_changed_after_final_verification_with_reused_approvals(self):
        from harness import auto
        self.assertEqual(self.run_auto(FakeAI(self, implementation=FIXED),
                                       brief_path=self.brief)["reason"], "qa_verified")
        verify = auto.verification_cli
        runs = []

        def change_after_final(root, manifest, command):
            result = verify(root, manifest, command)
            runs.append(command)
            if runs == ["run", "run"]:
                (root / APP).write_text(BUGGY, encoding="utf-8")
            return result

        resumed = FakeAI(self)
        with patch("harness.auto.verification_cli", side_effect=change_after_final):
            result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"))
        self.assertEqual(result["project_status"], "stale")
        self.assertEqual(resumed.calls, [])

    def interrupt_after_defect_registration(self, fake):
        from harness import auto
        develop = auto.run_agent

        def interrupted(root, manifest, *args, **kwargs):
            if any(check["id"] == "CHK-QA-002" for check in manifest["checks"]):
                raise KeyboardInterrupt
            return develop(root, manifest, *args, **kwargs)

        with patch("harness.auto.run_agent", side_effect=interrupted):
            result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["reason"], "interrupted")
        self.assertIn("CHK-QA-002", self.qa_checks())
        self.assertEqual(self.verdicts(result), [("CHK-QA-002", "implementation_defect")])

    def test_resume_after_defect_registration_repairs_without_rejudging(self):
        self.interrupt_after_defect_registration(FakeAI(self, implementation=RAISES))
        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertNotIn("qa_judge", resumed.phases("claude"))
        self.assertNotIn("qa", resumed.phases("claude"))
        self.assertEqual([(r["id"], r["cause"], r["status"]) for r in result["requirements"][:2]],
                         [("REQ-VALUE", "development", "already_completed"),
                          ("REQ-DOUBLE", "development", "passed")])
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), FIXED)

    def test_resume_does_not_restore_a_defect_for_a_changed_qa_module(self):
        self.interrupt_after_defect_registration(FakeAI(self, implementation=RAISES))
        module = self.root / "qa" / "test_qa_002.py"
        module.write_text(module.read_text(encoding="utf-8") + "# edited after the judgment\n", encoding="utf-8")
        result = self.run_auto(FakeAI(self))
        self.assertEqual((result["status"], result["reason"], result["requirement"]),
                         ("needs_input", "red_not_observed", "REQ-DOUBLE"))
        self.assertNotIn("QA judged", result["message"])

    def test_resume_does_not_restore_a_defect_when_the_check_definition_changed(self):
        from harness.auto import unresolved_defects
        self.interrupt_after_defect_registration(FakeAI(self, implementation=RAISES))
        self.assertEqual(unresolved_defects(self.root, load_manifest(self.root), "REQ-DOUBLE"), ("CHK-QA-002",))
        # Same check ID and an untouched judged module, but the check now runs another module.
        (self.root / "qa" / "test_qa_other.py").write_text(GOOD["REQ-DOUBLE"], encoding="utf-8")
        manifest = json.loads((self.root / "harness.json").read_text(encoding="utf-8"))
        next(c for c in manifest["checks"] if c["id"] == "CHK-QA-002")["command"][-1] = "test_qa_other.py"
        (self.root / "harness.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        self.assertEqual(unresolved_defects(self.root, load_manifest(self.root), "REQ-DOUBLE"), ())
        result = self.run_auto(FakeAI(self))
        self.assertEqual((result["status"], result["reason"], result["requirement"]),
                         ("needs_input", "red_not_observed", "REQ-DOUBLE"))
        self.assertNotIn("QA judged", result["message"])

    def test_qa_module_changed_while_judged_stops_before_registration(self):
        module = self.root / "qa" / "test_qa_002.py"
        edited = GOOD["REQ-DOUBLE"] + "# saved by the user while the judge was reading\n"

        def judge(failure):
            module.write_text(edited, encoding="utf-8")
            return verdict(failure["check"], "implementation_defect", NEGATIVE_QUOTE)

        result = self.run_auto(FakeAI(self, implementation=RAISES, judge=judge), brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"), result)
        self.assertEqual(result["changed_files"], ["qa/test_qa_002.py"])
        self.assertNotIn("CHK-QA-002", self.qa_checks())
        self.assertEqual((result["qa_defects"], result["qa_rollbacks"]), ([], 0))
        self.assertEqual(module.read_text(encoding="utf-8"), edited)

    def test_qa_error_module_changed_while_judged_is_kept_in_place(self):
        module = self.root / "qa" / "test_qa_001.py"
        edited = WRONG_VALUE + "# saved by the user while the judge was reading\n"

        def judge(failure):
            module.write_text(edited, encoding="utf-8")
            return verdict(failure["check"], "qa_error", VALUE_QUOTE)

        fake = FakeAI(self, implementation=FIXED, judge=judge,
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" and "previous" not in slot
                      else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"), result)
        self.assertEqual(result["changed_files"], ["qa/test_qa_001.py"])
        self.assertEqual(module.read_text(encoding="utf-8"), edited)
        self.assertEqual(result["qa_rounds"][0]["discarded"], [])
        self.assertEqual(len(fake.contexts("qa")), 1)
        self.assertNotIn("CHK-QA-001", self.qa_checks())

    def test_mixed_round_discards_nothing_when_a_judged_module_changed(self):
        value_module, double_module = (self.root / "qa" / f"test_qa_{index:03}.py" for index in (1, 2))
        edited = GOOD["REQ-DOUBLE"] + "# saved by the user while the judge was reading\n"

        def judge(failure):
            if failure["check"] == "CHK-QA-001":
                return verdict("CHK-QA-001", "qa_error", VALUE_QUOTE)
            double_module.write_text(edited, encoding="utf-8")
            return verdict("CHK-QA-002", "implementation_defect", NEGATIVE_QUOTE)

        fake = FakeAI(self, judge=judge,
                      qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"), result)
        self.assertEqual(result["changed_files"], ["qa/test_qa_002.py"])
        self.assertEqual(self.verdicts(result), [("CHK-QA-001", "qa_error"), ("CHK-QA-002", "implementation_defect")])
        self.assertEqual(result["qa_rounds"][0]["discarded"], [])
        self.assertEqual(value_module.read_text(encoding="utf-8"), WRONG_VALUE)
        self.assertEqual(double_module.read_text(encoding="utf-8"), edited)
        self.assertEqual((result["qa_defects"], result["qa_rollbacks"]), ([], 0))

    def test_harness_rejected_module_changed_during_judgment_is_kept(self):
        skipped = self.root / "qa" / "test_qa_001.py"

        def judge(failure):
            skipped.write_text(GOOD["REQ-VALUE"], encoding="utf-8")  # the user fixes the skipped module meanwhile
            return verdict(failure["check"], "implementation_defect", NEGATIVE_QUOTE)

        fake = FakeAI(self, judge=judge,
                      qa=lambda slot: SKIPPED if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"), result)
        self.assertEqual(result["changed_files"], ["qa/test_qa_001.py"])
        self.assertEqual(skipped.read_text(encoding="utf-8"), GOOD["REQ-VALUE"])
        self.assertEqual(result["qa_rounds"][0]["discarded"], [])
        self.assertEqual((result["qa_defects"], result["qa_rollbacks"]), ([], 0))

    def test_judge_copy_differing_from_the_run_stops_before_judgment(self):
        module = self.root / "qa" / "test_qa_001.py"
        copy = shutil.copyfile

        def copy_while_edited(source, target, *args, **kwargs):
            if Path(source) != module:
                return copy(source, target, *args, **kwargs)
            ran = module.read_bytes()  # A -> B -> A: the copy gets B, the project ends with A again
            module.write_text(GOOD["REQ-VALUE"], encoding="utf-8")
            try:
                return copy(source, target, *args, **kwargs)
            finally:
                module.write_bytes(ran)

        fake = FakeAI(self, qa=lambda slot: WRONG_VALUE if slot["requirement"] == "REQ-VALUE"
                      else GOOD[slot["requirement"]])
        with patch("harness.auto.shutil.copyfile", copy_while_edited):
            result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("needs_input", "inputs_changed"), result)
        self.assertEqual(result["changed_files"], ["qa/test_qa_001.py"])
        self.assertEqual(fake.contexts("qa_judge"), [])
        self.assertEqual(module.read_text(encoding="utf-8"), WRONG_VALUE)
        self.assertEqual((result["qa_rounds"][0]["verdicts"], result["qa_rounds"][0]["discarded"]), ([], []))
        self.assertEqual((result["qa_defects"], result["qa_rollbacks"]), ([], 0))
        self.assertNotIn("CHK-QA-001", self.qa_checks())

    def test_interruption_right_after_defect_registration_requires_approval(self):
        self.interrupt_after_defect_registration(FakeAI(self))
        (self.root / APP).write_text(FIXED, encoding="utf-8")  # fixed outside the harness

        resumed = FakeAI(self)
        result = self.run_auto(resumed)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual(resumed.phases("codex"), [])
        self.assertEqual([(r["id"], r["cause"]) for r in result["requirements"]][2:],
                         [("REQ-VALUE", "final_review"), ("REQ-DOUBLE", "final_review")])
        self.assertIn(APP.as_posix(), resumed.contexts("review")[1]["changed_files"])

    def test_skipped_or_expected_failure_qa_is_rewritten_not_registered(self):
        invalid = {"REQ-VALUE": SKIPPED, "REQ-DOUBLE": EXPECTED_FAILURE}
        fake = FakeAI(self, implementation=FIXED,
                      qa=lambda slot: GOOD[slot["requirement"]] if "previous" in slot else invalid[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        first = result["qa_rounds"][0]
        self.assertEqual(first["registered"], [])
        self.assertEqual([(item["check"], item["verdict"]["by"]) for item in first["discarded"]],
                         [("CHK-QA-001", "harness"), ("CHK-QA-002", "harness")])
        self.assertEqual([r["reason"] for r in first["results"]], ["test_integrity"] * 2)
        self.assertNotIn("qa_judge", fake.phases("claude"))
        rewrite = {slot["requirement"]: slot for slot in fake.contexts("qa")[1]["slots"]}
        self.assertIn("skipped", rewrite["REQ-VALUE"]["judgment"]["reason"])
        self.assertIn("expected failure", rewrite["REQ-DOUBLE"]["judgment"]["reason"])
        self.assertEqual(sorted(self.qa_checks()), ["CHK-QA-001", "CHK-QA-002"])

        # The registered check keeps the rule: a later skip is not Green in a full run.
        from harness.agent import verification_cli
        (self.root / "qa" / "test_qa_001.py").write_text(SKIPPED, encoding="utf-8")
        run = verification_cli(self.root, load_manifest(self.root), "run")
        qa = next(r for r in run["results"] if r["id"] == "CHK-QA-001")
        self.assertEqual((qa["status"], qa["reason"], qa["tests"]["run"], qa["tests"]["skipped"]),
                         ("failed", "test_integrity", 1, 1))

    def test_empty_or_partly_skipped_qa_is_rewritten_whatever_the_exit_code(self):
        invalid = {"REQ-VALUE": EMPTY, "REQ-DOUBLE": SKIP_AND_FAIL}
        fake = FakeAI(self, implementation=FIXED,
                      qa=lambda slot: GOOD[slot["requirement"]] if "previous" in slot else invalid[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertNotIn("qa_judge", fake.phases("claude"))
        first = result["qa_rounds"][0]
        self.assertEqual(first["registered"], [])
        # An empty module exits 5 on Python 3.12+ (0 on 3.11); the skip plus failure exits 1.
        self.assertEqual([r["reason"] for r in first["results"]], ["test_integrity"] * 2)
        self.assertEqual(first["results"][1]["exit_code"], 1)
        self.assertEqual([item["verdict"]["by"] for item in first["discarded"]], ["harness"] * 2)
        rewrite = {slot["requirement"]: slot for slot in fake.contexts("qa")[1]["slots"]}
        self.assertIn("no test ran", rewrite["REQ-VALUE"]["judgment"]["reason"])
        self.assertIn("1 skipped", rewrite["REQ-DOUBLE"]["judgment"]["reason"])
        self.assertEqual(sorted(self.qa_checks()), ["CHK-QA-001", "CHK-QA-002"])
        for index, requirement in enumerate(("REQ-VALUE", "REQ-DOUBLE"), 1):
            self.assertEqual((self.root / "qa" / f"test_qa_{index:03}.py").read_text(encoding="utf-8"), GOOD[requirement])

    def test_qa_import_error_still_goes_to_the_judge(self):
        broken = "import unittest\nfrom src.value.app import missing\n"
        fake = FakeAI(self, implementation=FIXED,
                      qa=lambda slot: broken if slot["requirement"] == "REQ-VALUE" and "previous" not in slot
                      else GOOD[slot["requirement"]],
                      judge=lambda failure: verdict(failure["check"], "qa_error", VALUE_QUOTE))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["qa_rounds"][0]["results"][0]["reason"], "exit_code")
        self.assertEqual(result["qa_rounds"][0]["results"][0]["tests"]["load_errors"], 1)
        self.assertEqual(self.verdicts(result), [("CHK-QA-001", "qa_error")])

    def test_judged_qa_defect_raising_in_domain_code_is_repaired(self):
        fake = FakeAI(self, implementation=RAISES)
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        self.assertEqual(self.verdicts(result), [("CHK-QA-002", "implementation_defect")])
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), FIXED)
        failure = next(f for f in fake.contexts("implement")[-1]["failures"] if f["id"] == "CHK-QA-002")
        self.assertEqual([(o["exception"], o["file"]) for o in failure["test_outcomes"]],
                         [("TypeError", APP.as_posix())])

    def test_judge_reads_structured_outcomes_not_the_raw_output(self):
        marker = "IMPLEMENTATION-SOURCE-LINE"
        raising = RAISES.replace("raise TypeError('negative input')", f"raise TypeError('negative input')  # {marker}")
        result = self.run_auto(FakeAI(self, implementation=raising, judge_prompt=True), brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        folder = self.root / ".harness" / "auto-runs" / result["session_id"] / "qa-1"
        raw = {r["id"]: r for r in json.loads((folder / "results.json").read_text(encoding="utf-8"))}
        self.assertIn(marker, raw["CHK-QA-002"]["stderr"])  # the traceback quotes the implementation's line
        prompt = (folder / "judge" / "prompt.txt").read_text(encoding="utf-8")
        self.assertNotIn(marker, prompt)
        self.assertNotIn("Traceback", prompt)
        failure, = json.loads(prompt.partition("\nContext:\n")[2])["failures"]
        self.assertEqual({key: failure[key] for key in ("check", "requirement", "test", "reason", "exit_code")},
                         {"check": "CHK-QA-002", "requirement": "REQ-DOUBLE", "test": "qa/test_qa_002.py",
                          "reason": "exit_code", "exit_code": 1})
        self.assertEqual((failure["tests"]["run"], failure["tests"]["errors"]), (1, 1))
        # Everything the verdict needs, and no expected value: the test never reached its assertion.
        self.assertEqual(failure["outcomes"], [{"test": "test_qa_002.Tests.test_behavior", "outcome": "error",
                                                "exception": "TypeError", "message": "negative input",
                                                "file": APP.as_posix(), "line": 5}])

    def test_judge_never_sees_a_traceback_inside_an_exception_message(self):
        marker = "WRAPPED-SOURCE-LINE"
        # The domain wraps a lower exception in RuntimeError(traceback.format_exc()), so the message itself quotes the
        # commented source line and the project's absolute path. Scenario checks never pass a negative; QA does.
        wrapping = ("import traceback\n\n\ndef value():\n    return 2\n\n\ndef double(x):\n    try:\n"
                    f"        if x < 0:\n            {{}}['negative']  # {marker}\n"
                    "    except KeyError:\n        raise RuntimeError(traceback.format_exc())\n    return x * 2\n")
        result = self.run_auto(FakeAI(self, implementation=wrapping, judge_prompt=True), brief_path=self.brief)
        self.assertEqual((result["status"], result["reason"]), ("passed", "qa_verified"), result)
        folder = self.root / ".harness" / "auto-runs" / result["session_id"] / "qa-1"
        raw = {r["id"]: r for r in json.loads((folder / "results.json").read_text(encoding="utf-8"))}["CHK-QA-002"]
        roots = {form.casefold() for path in (self.root, self.root.resolve()) for form in (str(path), path.as_posix())}
        # The evidence keeps everything: the raw traceback and the runner's full message.
        self.assertIn(marker, raw["stderr"])
        self.assertTrue(any(root in raw["stderr"].casefold() for root in roots), raw["stderr"])
        self.assertIn(marker, raw["test_outcomes"][0]["message"])

        # Compare decoded strings: in the prompt's JSON text a Windows path is escaped and would never match.
        context = json.loads((folder / "judge" / "prompt.txt").read_text(encoding="utf-8").partition("\nContext:\n")[2])

        def strings(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield key
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)
            elif isinstance(value, str):
                yield value

        texts = list(strings(context))
        self.assertEqual([text for text in texts if marker in text], [], "the judge input quotes the implementation line")
        self.assertEqual([text for text in texts if "Traceback" in text], [])
        self.assertEqual([text for text in texts if any(root in text.casefold() for root in roots)], [])
        failure, = context["failures"]
        self.assertEqual((failure["check"], failure["reason"], failure["tests"]["errors"]), ("CHK-QA-002", "exit_code", 1))
        self.assertEqual(failure["outcomes"], [{"test": "test_qa_002.Tests.test_behavior", "outcome": "error",
                                                "exception": "RuntimeError", "file": APP.as_posix(), "line": 5}])

    def test_generated_check_red_needs_behavior_failure_not_import_error(self):
        self.assertEqual(self.run_auto(FakeAI(self, implementation=FIXED),
                                       brief_path=self.brief)["reason"], "qa_verified")
        (self.root / APP).write_text("def double(x):\n    return x * 2\n", encoding="utf-8")
        missing = FakeAI(self, implementation=FIXED)
        result = self.run_auto(missing)
        self.assertEqual((result["status"], result["reason"], result["requirement"]),
                         ("needs_input", "red_not_observed", "REQ-VALUE"))
        self.assertEqual(missing.contexts("implement"), [])
        agent = json.loads((self.root / result["requirements"][-1]["record"]).read_text(encoding="utf-8"))
        self.assertEqual(agent["observed_red_check_ids"], [])
        diagnostics = {c["id"]: c for c in agent["check_diagnostics"]}
        self.assertEqual(diagnostics["CHK-001"]["tests"]["load_errors"], 1)

        (self.root / APP).write_text(FIXED.replace("return 2", "return 1"), encoding="utf-8")
        mismatch = FakeAI(self, implementation=FIXED)
        self.assertEqual(self.run_auto(mismatch)["reason"], "qa_verified")
        failures = {f["id"]: f for f in mismatch.contexts("implement")[0]["failures"]}
        self.assertEqual(failures["CHK-001"]["tests"]["failures"], 1)

    def test_judgment_must_quote_the_brief(self):
        fake = FakeAI(self, judge=lambda failure: verdict(failure["check"], "implementation_defect", "음수는 거부한다"))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["reason"], "invalid_response")
        self.assertIn("CHK-QA-002", result["message"])
        self.assertEqual(result["qa_rollbacks"], 0)
        self.assertEqual((self.root / APP).read_text(encoding="utf-8"), BUGGY)

    def test_qa_rollback_limit(self):
        def qa(slot):
            if slot["requirement"] == "REQ-VALUE":
                return module("self.assertEqual(value(), 22)") if "previous" in slot else WRONG_VALUE
            return GOOD[slot["requirement"]]

        def judge(failure):
            if failure["check"] == "CHK-QA-001" and failure["outcomes"][0].get("expected") == "3":
                return verdict(failure["check"], "qa_error", VALUE_QUOTE)
            quote = VALUE_QUOTE if failure["check"] == "CHK-QA-001" else NEGATIVE_QUOTE
            return verdict(failure["check"], "implementation_defect", quote)

        result = self.run_auto(FakeAI(self, qa=qa, judge=judge), brief_path=self.brief, max_attempts=1)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "qa_rollback_limit")
        self.assertEqual(result["qa_rollbacks"], 1)
        self.assertEqual(self.verdicts(result), [("CHK-QA-001", "qa_error"), ("CHK-QA-002", "implementation_defect"),
                                                 ("CHK-QA-001", "implementation_defect")])

    def test_qa_tests_cannot_change_project_files(self):
        tamper = module("open('src/value/extra.py', 'w').close(); self.assertEqual(value(), 2)")
        fake = FakeAI(self, qa=lambda slot: tamper if slot["requirement"] == "REQ-VALUE" else GOOD[slot["requirement"]])
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "inputs_changed")
        self.assertIn("src/value/extra.py", result["changed_files"])
        self.assertNotIn("qa_judge", fake.phases("claude"))

    def test_init_stop_is_reported(self):
        def designer(root, context, *args):
            return dict(specification(), outcome="needs_input", question="Which value?")
        fake = FakeAI(self)
        fake.claude = designer
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["question"], "Which value?")
        self.assertFalse((self.root / "harness.json").exists())


class AutoContractTests(unittest.TestCase):
    cli = test_cli.HarnessTests.cli

    def test_brief_is_required_only_for_a_new_project(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.assertIn("--brief", self.cli("auto", expected=2)["error"])
        (self.root / "harness.json").write_text("{}", encoding="utf-8")
        self.assertIn("--brief", self.cli("auto", "--brief", "request.md", expected=2)["error"])

    def test_runner_marks_only_python_unittest_commands(self):
        from harness.spec import make_manifest
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in ("BRIEF.md", "SPEC.md"):
            (root / name).write_text("x", encoding="utf-8")
        for name in ("src", "tests"):
            (root / name).mkdir()
        manifest = make_manifest(specification())
        self.assertEqual({check.get("runner") for check in manifest["checks"]}, {"unittest"})
        for change in ({"runner": "pytest"}, {"command": ["{python}", "-m", "pytest"]},
                       {"command": ["python", "-m", "unittest"]}):
            with self.subTest(change=change):
                (root / "harness.json").write_text(json.dumps(dict(manifest, checks=[
                    dict(check, **change) for check in manifest["checks"]])), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_manifest(root)

    def test_red_rule_accepts_domain_exceptions_only_for_judged_defects(self):
        from harness.agent import behavioral_red

        def check(*outcomes):
            return {"runner": "unittest", "test_outcomes": [
                {"test": "t", "outcome": kind, "exception": name, "file": path} for kind, name, path in outcomes]}

        domain = ["src/value"]
        assertion = ("failure", "AssertionError", "qa/test_qa_002.py")
        stub = ("error", "NotImplementedError", "src/value/app.py")
        raised = ("error", "TypeError", "src/value/app.py")
        in_test = ("error", "TypeError", "qa/test_qa_002.py")
        loading = ("load_error", "ImportError", "qa/test_qa_002.py")
        cases = [((assertion,), True, True), ((stub,), True, True), ((raised,), False, True),
                 ((assertion, raised), False, True), ((in_test,), False, False), ((loading,), False, False),
                 ((raised, loading), False, False), ((), False, False)]
        for outcomes, general, judged in cases:
            with self.subTest(outcomes=outcomes):
                self.assertEqual(behavioral_red(check(*outcomes), domain), general)
                self.assertEqual(behavioral_red(check(*outcomes), domain, judged_defect=True), judged)
        self.assertTrue(behavioral_red({"status": "failed"}, domain))

    def test_runner_states_expected_and_observed_only_from_a_literal(self):
        from harness.core import execute_check
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name, text in {"src/app.py": "def value():\n    return 2\n\n\ndef broken():\n    raise KeyError('missing')\n",
                           "tests/test_mixed.py": (
                               "import unittest\nfrom src.app import broken, value\n\nEXPECTED = 3\n\n\n"
                               "class MixedTests(unittest.TestCase):\n"
                               "    def test_literal_second(self):\n        self.assertEqual(value(), 3)\n\n"
                               "    def test_literal_first(self):\n        self.assertEqual(-6, value() * -2)\n\n"
                               "    def test_named_expectation(self):\n        self.assertEqual(value(), EXPECTED)\n\n"
                               "    def test_error(self):\n        broken()\n")}.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        arguments = ["discover", "-s", "tests", "-p", "test_mixed.py"]
        result = execute_check(root, {"id": "CHK-MIXED", "runner": "unittest",
                                      "command": ["{python}", "-B", "-m", "unittest", *arguments]})
        failure = {"outcome": "failure", "exception": "AssertionError", "file": "tests/test_mixed.py"}
        self.assertEqual({o["test"].rsplit(".", 1)[-1]: o for o in result["test_outcomes"]}, {
            "test_literal_second": {"test": "test_mixed.MixedTests.test_literal_second", **failure,
                                    "message": "2 != 3", "line": 9, "expected": "3", "observed": "2"},
            "test_literal_first": {"test": "test_mixed.MixedTests.test_literal_first", **failure,
                                   "message": "-6 != -4", "line": 12, "expected": "-6", "observed": "-4"},
            # Neither argument is a literal, so the runner does not decide which one was expected.
            "test_named_expectation": {"test": "test_mixed.MixedTests.test_named_expectation", **failure,
                                       "message": "2 != 3", "line": 15},
            "test_error": {"test": "test_mixed.MixedTests.test_error", "outcome": "error", "exception": "KeyError",
                           "message": "'missing'", "file": "src/app.py", "line": 18}})
        # The runner only observes: the output is the one plain unittest prints.
        plain = subprocess.run([sys.executable, "-B", "-m", "unittest", *arguments], cwd=root, capture_output=True,
                               text=True, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))

        def untimed(text):
            return re.sub(r"(Ran \d+ tests?) in [\d.]+s", r"\1", text)

        self.assertEqual((result["exit_code"], result["stdout"], untimed(result["stderr"])),
                         (plain.returncode, plain.stdout, untimed(plain.stderr)))

    def test_validators_reject_inconsistent_responses(self):
        judgment = {"summary": "Judged", "question": "", "verdicts": [verdict("CHK-QA-001", "qa_error", VALUE_QUOTE)]}
        for value in (dict(judgment, verdicts=[]), dict(judgment, verdicts=[verdict("CHK-QA-001", "qa_error")]),
                      dict(judgment, verdicts=[verdict("CHK-QA-001", "needs_input")]),
                      dict(judgment, question="Why?"), dict(judgment, verdicts=[verdict("CHK-QA-001", "maybe", "x")])):
            with self.subTest(value=value), self.assertRaises(AgentError):
                validate_judgment(value)
        qa = {"outcome": "continue", "summary": "QA", "question": "",
              "tests": [{"requirement": "REQ-VALUE", "content": GOOD["REQ-VALUE"]}]}
        for value in (dict(qa, tests=[]), dict(qa, outcome="needs_input"),
                      dict(qa, tests=[{"requirement": "REQ-VALUE", "content": ""}])):
            with self.subTest(value=value), self.assertRaises(AgentError):
                validate_qa(value)

    def test_claude_qa_phases_are_read_only_with_their_schemas(self):
        from harness.claude import invoke_claude
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        responses = {"qa": ({"outcome": "continue", "summary": "QA", "question": "",
                             "tests": [{"requirement": "REQ-VALUE", "content": GOOD["REQ-VALUE"]}]}, "tests",
                            "independent QA author"),
                     "qa_judge": ({"summary": "Judged", "question": "",
                                   "verdicts": [verdict("CHK-QA-001", "qa_error", VALUE_QUOTE)]}, "verdicts",
                                  "read-only judge")}
        for phase, (response, key, marker) in responses.items():
            with self.subTest(phase=phase):
                directory = root / phase
                directory.mkdir()
                process = Mock(returncode=0)
                process.communicate.return_value = (json.dumps({"type": "result", "subtype": "success",
                                                              "is_error": False, "structured_output": response}), "")
                with patch("harness.claude.shutil.which", return_value="claude.exe"), \
                        patch("harness.agent.subprocess.Popen", return_value=process) as launch:
                    self.assertEqual(invoke_claude(root, {"phase": phase}, directory, 30), response)
                command = launch.call_args.args[0]
                self.assertIn(key, json.loads(command[command.index("--json-schema") + 1])["properties"])
                self.assertEqual(command[command.index("--tools") + 1], "Read,Glob,Grep")
                self.assertIn(marker, process.communicate.call_args.kwargs["input"])


if __name__ == "__main__":
    unittest.main()
