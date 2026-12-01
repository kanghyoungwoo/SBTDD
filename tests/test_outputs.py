import json
import unittest

from harness.core import is_output
from tests import test_agent, test_auto, test_cli


class OutputContractTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli

    def setUp(self):
        test_cli.HarnessTests.setUp(self)

    def test_outputs_are_validated(self):
        for outputs in ([], [""], ["../outside"], ["/abs"], ["data\\cache"], [".venv"], [".harness/runs"], [".git"]):
            with self.subTest(outputs=outputs):
                self.manifest["outputs"] = outputs
                self.save()
                self.assertEqual(self.cli("check", expected=2)["status"], "error")
        self.manifest["outputs"] = ["data", "*.log"]
        self.save()
        self.assertEqual(self.cli("check")["status"], "valid")

    def test_output_matching_never_covers_tracked_or_protected_paths(self):
        manifest = {"inputs": ["src", "tests"], "outputs": ["data", "*.log", "src/**", "harness.json"]}
        self.assertTrue(is_output(manifest, "data"))
        self.assertTrue(is_output(manifest, "data/notes/a.json"))
        self.assertTrue(is_output(manifest, "logs/run.log"))
        for name in ("src/app.py", "tests/test_a.py", "src/debug.log", "harness.json", "other.txt"):
            with self.subTest(name=name):
                self.assertFalse(is_output(manifest, name))


class OutputAgentTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    run_with = test_agent.AgentTests.run_with

    def setUp(self):
        test_agent.AgentTests.setUp(self)

    def implement_with_data(self, root, context, directory, timeout):
        if context["phase"] == "implement":
            (root / "logic.py").write_text("VALUE = 2\n", encoding="utf-8")
            (root / "data").mkdir(exist_ok=True)
            (root / "data" / "cache.json").write_text("{}", encoding="utf-8")
        return test_agent.response()

    def test_declared_outputs_do_not_count_as_scope_changes(self):
        self.manifest["outputs"] = ["data"]
        self.save()
        result, agent = self.run_with(self.implement_with_data)
        self.assertEqual(result["status"], "passed", result)
        implement = next(p for p in result["phases"] if p.get("phase") == "implement")
        self.assertEqual(implement["changed_files"], ["logic.py"])
        self.assertEqual(agent.call_args.args[1]["outputs"], ["data"])

    def test_undeclared_generated_files_still_stop(self):
        result, _ = self.run_with(self.implement_with_data)
        self.assertEqual(result["reason"], "scope_changed")
        self.assertIn("data/cache.json", result["changed_files"])


class OutputAutoTests(unittest.TestCase):
    def setUp(self):
        test_auto.AutoTests.setUp(self)

    def run_auto(self, fake, **kwargs):
        return test_auto.AutoTests.run_auto(self, fake, **kwargs)

    def qa_writing(self, statement):
        tests = {"REQ-VALUE": test_auto.module(
            "import pathlib, tempfile\n        " + statement + "\n        self.assertEqual(value(), 2)")}
        return lambda slot: tests.get(slot["requirement"], test_auto.GOOD[slot["requirement"]])

    def test_qa_may_use_a_temporary_directory(self):
        fake = test_auto.FakeAI(self, implementation=test_auto.FIXED, qa=self.qa_writing(
            "with tempfile.TemporaryDirectory() as folder: pathlib.Path(folder, 'a.txt').write_text('2')"))
        result = self.run_auto(fake, brief_path=self.brief)
        self.assertEqual(result["status"], "passed", result)
        self.assertIn("CHK-QA-001", test_auto.AutoTests.qa_checks(self))

    def test_qa_may_write_declared_outputs(self):
        settings = self.root.parent / "settings.json"
        settings.write_text(json.dumps({"outputs": ["data"]}), encoding="utf-8")
        fake = test_auto.FakeAI(self, implementation=test_auto.FIXED, qa=self.qa_writing(
            "pathlib.Path('data').mkdir(exist_ok=True); pathlib.Path('data', 'notes.txt').write_text('2')"))
        result = self.run_auto(fake, brief_path=self.brief, environment_path=settings)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(test_auto.load_manifest(self.root)["outputs"], ["data"])
        self.assertNotIn("environment", test_auto.load_manifest(self.root))
        self.assertEqual(fake.contexts("qa")[0]["outputs"], ["data"])

    def test_instructions_allow_temporary_and_declared_files_only(self):
        from harness.agent import INSTRUCTIONS, SCAFFOLD_INSTRUCTIONS
        from harness.auto import QA_INSTRUCTIONS
        from harness.spec import SPEC_INSTRUCTIONS
        for text in (INSTRUCTIONS, SCAFFOLD_INSTRUCTIONS, QA_INSTRUCTIONS):
            with self.subTest(text=text[:40]):
                self.assertIn("tempfile.TemporaryDirectory()", text)
                self.assertIn("outputs", text)
                self.assertNotIn("external state", text)
                self.assertNotIn("files outside the module", text)
        self.assertIn("take the path as a parameter", SPEC_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
