import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.agent import AgentError
from harness.core import fingerprint, load_manifest, project_status
from harness.spec import run_init, validate_spec


REPO = Path(__file__).resolve().parents[1]


def specification(outcome="continue", question=""):
    return {
        "outcome": outcome, "summary": "A value function", "question": question,
        "title": "Value project", "design": "Expose src.value.app.value() returning the integer 2. No arguments or dependencies.",
        "domains": [{"id": "DOM-VALUE", "description": "Value lookup", "code_paths": ["src/value"]}],
        "requirements": [{"id": "REQ-VALUE", "domain": "DOM-VALUE", "description": "Return the value 2"}],
        "scenarios": [{"id": "SCN-VALUE", "requirement": "REQ-VALUE",
                       "given": "The application is available", "when": "value() is called", "then": "It returns 2"}],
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


def spec_review(verdict="approved", question=""):
    return {"verdict": verdict, "summary": "Specification review", "question": question,
            "findings": ([{"target": "REQ-VALUE", "issue": "Missing boundary", "change": "Add a scenario"}]
                         if verdict == "changes_requested" else [])}


class InitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.brief = self.base / "request.txt"
        self.brief.write_text("값 2를 반환하는 함수를 만들어 주세요.", encoding="utf-8")

    def run_with(self, claude=None, codex=None, reviewer=None):
        def build(root, context, *args):
            if context["phase"] == "spec_review":
                return (reviewer or (lambda *a: spec_review()))(root, context, *args)
            if isinstance(codex, Exception):
                raise codex
            return (codex or scaffold)(root, context, *args)
        with patch("harness.spec.invoke_claude", side_effect=claude or (lambda *args: specification())) as designer, \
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

    def test_spec_review_rejection_limit_stops_before_scaffold(self):
        result, claude, codex = self.run_with(reviewer=lambda *args: spec_review("changes_requested"))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["reason"], "spec_rejected")
        self.assertTrue(result["findings"])
        self.assertEqual(claude.call_count, 3)
        self.assertNotIn("scaffold", [call.args[1]["phase"] for call in codex.call_args_list])
        self.assertFalse((self.root / "harness.json").exists())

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
            response = scaffold(root, context, directory, timeout)
            (root / APP).write_text("raise NotImplementedError\n", encoding="utf-8")
            return response
        result, _, _ = self.run_with(codex=broken)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "scaffold_not_red")
        self.assertFalse((self.root / "harness.json").exists())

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


if __name__ == "__main__":
    unittest.main()
