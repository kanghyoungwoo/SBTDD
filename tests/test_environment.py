import json
from pathlib import Path
import sysconfig
import tempfile
import unittest
from unittest.mock import Mock, patch

from harness.agent import invoke_codex, run_agent
from harness.core import load_manifest
from tests import test_agent, test_auto, test_cli


# Installs a package without network: the setup command writes a module and its metadata into the venv.
INSTALL = ["{python}", "-c",
           "import pathlib, sysconfig; site = pathlib.Path(sysconfig.get_paths()['purelib']); "
           "(site / 'fakepkg.py').write_text('VALUE = 2\\n'); info = site / 'fakepkg-1.0.dist-info'; "
           "info.mkdir(); (info / 'METADATA').write_text('Metadata-Version: 2.1\\nName: fakepkg\\nVersion: 1.0\\n')"]
TEST = ("import unittest\nfrom fakepkg import VALUE as EXPECTED\nfrom logic import VALUE\n"
        "class LogicTests(unittest.TestCase):\n    def test_value(self):\n        self.assertEqual(VALUE, EXPECTED)\n")


def site_packages(root):
    venv = root / ".venv"
    return Path(sysconfig.get_path("purelib", vars={"base": str(venv), "platbase": str(venv)}))


class EnvironmentTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    fix = test_agent.AgentTests.fix
    run_with = test_agent.AgentTests.run_with

    def setUp(self):
        test_agent.AgentTests.setUp(self)
        (self.root / "test_logic.py").write_text(TEST, encoding="utf-8")
        self.manifest["environment"] = {"setup": [INSTALL]}
        self.save()
        without_pip = patch("harness.core.VENV_WITH_PIP", False)
        without_pip.start()
        self.addCleanup(without_pip.stop)

    def setup_command(self):
        from harness.__main__ import main
        with patch("sys.argv", ["harness", "--root", str(self.root), "setup"]), patch("builtins.print") as output:
            code = main()
        return code, json.loads(output.call_args.args[0])

    def test_setup_rebuilds_environment_and_checks_use_it(self):
        (self.root / "logic.py").write_text("VALUE = 2\n", encoding="utf-8")
        code, result = self.setup_command()
        self.assertEqual((code, result["status"]), (0, "passed"), result)
        marker = self.root / ".venv" / "stale-marker"
        marker.write_text("old", encoding="utf-8")
        code, result = self.setup_command()
        self.assertEqual(code, 0)
        self.assertFalse(marker.exists())
        self.assertTrue((self.root / result["record"]).exists())
        self.assertEqual(self.cli("run")["status"], "passed")

    def test_run_requires_a_prepared_environment(self):
        self.assertIn("setup", self.cli("run", expected=2)["error"])

    def test_environment_drift_makes_results_stale(self):
        (self.root / "logic.py").write_text("VALUE = 2\n", encoding="utf-8")
        self.setup_command()
        self.assertEqual(self.cli("run")["status"], "passed")
        self.assertEqual(self.cli("status")["status"], "passed")
        info = site_packages(self.root) / "extra-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: extra\nVersion: 1.0\n", encoding="utf-8")
        self.assertEqual(self.cli("status", expected=1)["status"], "stale")

    def test_environment_and_network_are_validated(self):
        original = json.loads(json.dumps(self.manifest))
        for change in (lambda m: m.update(environment={"setup": []}),
                       lambda m: m.update(environment={"setup": [[]]}),
                       lambda m: m.update(environment={"setup": [INSTALL], "unknown": 1}),
                       lambda m: m.update(environment={"setup": [INSTALL], "timeout_seconds": 0}),
                       lambda m: m["agent"].update(network="yes")):
            with self.subTest(change=change):
                self.manifest = json.loads(json.dumps(original))
                change(self.manifest)
                self.save()
                self.assertEqual(self.cli("check", expected=2)["status"], "error")

    def test_agent_session_rebuilds_environment_once(self):
        (self.root / ".venv").mkdir()
        (self.root / ".venv" / "stale-marker").write_text("old", encoding="utf-8")
        from harness import core
        with patch("harness.agent.prepare_environment", side_effect=core.prepare_environment) as prepare:
            result, _ = self.run_with(self.fix)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(prepare.call_count, 1)
        self.assertEqual(result["environment"]["status"], "passed")
        self.assertFalse((self.root / ".venv" / "stale-marker").exists())

    def test_failed_setup_stops_agent_before_ai(self):
        self.manifest["environment"] = {"setup": [["{python}", "-c", "raise SystemExit(3)"]]}
        self.save()
        result, agent = self.run_with(self.fix)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "environment_setup")
        self.assertEqual(result["environment"]["steps"][0]["exit_code"], 3)
        agent.assert_not_called()


class NetworkTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def command(self, context):
        directory = self.root / context["phase"] / str(context.get("network"))
        directory.mkdir(parents=True)
        process = Mock(returncode=0)
        response = ({"verdict": "approved", "summary": "Fine", "question": "", "findings": []}
                    if context["phase"] == "spec_review" else test_agent.response())
        process.communicate.return_value = (json.dumps(response), "")
        with patch("harness.agent.shutil.which", return_value="codex.exe"), \
                patch("harness.agent.subprocess.Popen", return_value=process) as launch:
            invoke_codex(self.root, context, directory, 30)
        return launch.call_args.args[0]

    def test_network_is_enabled_only_when_the_contract_allows_it(self):
        allowed = self.command({"phase": "implement", "network": True})
        self.assertEqual(allowed[allowed.index("-c") + 1], "sandbox_workspace_write.network_access=true")
        self.assertNotIn("-c", self.command({"phase": "implement", "network": False}))
        self.assertNotIn("-c", self.command({"phase": "spec_review", "network": True}))


class AutoEnvironmentTests(unittest.TestCase):
    def setUp(self):
        test_auto.AutoTests.setUp(self)
        self.environment = self.root.parent / "environment.json"
        self.environment.write_text(json.dumps({"setup": [INSTALL], "network": True}), encoding="utf-8")
        without_pip = patch("harness.core.VENV_WITH_PIP", False)
        without_pip.start()
        self.addCleanup(without_pip.stop)

    def test_brief_with_environment_runs_one_setup_per_session(self):
        from harness import core
        fake = test_auto.FakeAI(self, implementation=test_auto.FIXED)
        with patch("harness.spec.prepare_environment", side_effect=core.prepare_environment) as init_setup, \
                patch("harness.auto.prepare_environment", side_effect=core.prepare_environment) as auto_setup, \
                patch("harness.agent.prepare_environment", side_effect=core.prepare_environment) as agent_setup:
            result = test_auto.AutoTests.run_auto(self, fake, brief_path=self.brief, environment_path=self.environment)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual((init_setup.call_count, auto_setup.call_count, agent_setup.call_count), (1, 1, 0))
        manifest = load_manifest(self.root)
        self.assertEqual(manifest["environment"], {"setup": [INSTALL]})
        self.assertIs(manifest["agent"]["network"], True)
        self.assertIn("fakepkg==1.0", fake.contexts("spec")[0]["available_packages"])
        self.assertIn("fakepkg==1.0", fake.contexts("scaffold")[0]["available_packages"])
        self.assertFalse(list((self.root / ".harness" / "init-runs").glob("*/draft/.venv")))


if __name__ == "__main__":
    unittest.main()
