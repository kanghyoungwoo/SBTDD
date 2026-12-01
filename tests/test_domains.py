import json
import unittest
from unittest.mock import patch

from tests import test_agent, test_cli, test_roles
from harness.agent import run_agent


class DomainContractTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    add_other_requirement = test_agent.AgentTests.add_other_requirement

    def setUp(self):
        test_agent.AgentTests.setUp(self)
        self.add_other_requirement()
        self.manifest["domains"] = [
            {"id": "DOM-LOGIC", "description": "값 계산", "code_paths": ["logic.py"]},
            {"id": "DOM-OTHER", "description": "다른 값", "code_paths": ["other.py"]},
        ]
        self.manifest["requirements"][0]["domain"] = "DOM-LOGIC"
        self.manifest["requirements"][1]["domain"] = "DOM-OTHER"
        self.save()

    def test_domains_are_valid(self):
        self.assertEqual(self.cli("check")["status"], "valid")

    def test_contract_without_domains_stays_valid(self):
        del self.manifest["domains"]
        for requirement in self.manifest["requirements"]:
            del requirement["domain"]
        self.save()
        self.assertEqual(self.cli("check")["status"], "valid")

    def test_invalid_domain_links(self):
        cases = {
            "DOM-MISSING": lambda m: m["requirements"][0].update(domain="DOM-MISSING"),
            "missing domain": lambda m: m["requirements"][0].pop("domain"),
            "no requirements": lambda m: m["domains"].append(
                {"id": "DOM-EMPTY", "description": "빈 도메인", "code_paths": ["test_logic.py"]}),
        }
        original = json.loads(json.dumps(self.manifest))
        for expected, change in cases.items():
            with self.subTest(expected=expected):
                self.manifest = json.loads(json.dumps(original))
                change(self.manifest)
                self.save()
                self.assertIn(expected, self.cli("check", expected=2)["error"])

    def test_domain_requires_domains_section(self):
        del self.manifest["domains"]
        self.save()
        self.assertIn("unknown domain", self.cli("check", expected=2)["error"])

    def test_domain_code_paths_are_validated(self):
        for paths in [["logic.py", "logic.py"], ["other.py"], ["test_logic.py"], ["../outside"], ["missing.py"], []]:
            with self.subTest(paths=paths):
                self.manifest["domains"][0]["code_paths"] = paths
                self.save()
                self.assertEqual(self.cli("check", expected=2)["status"], "error")

    def test_domain_paths_without_agent_are_still_project_paths(self):
        del self.manifest["agent"]
        self.manifest["domains"][0]["code_paths"] = ["../outside"]
        self.save()
        self.assertEqual(self.cli("check", expected=2)["status"], "error")


class DomainAgentTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    fix = test_agent.AgentTests.fix
    run_with = test_agent.AgentTests.run_with
    add_other_requirement = test_agent.AgentTests.add_other_requirement

    def setUp(self):
        DomainContractTests.setUp(self)

    def test_implementation_is_limited_to_requirement_domain(self):
        def change(root, context, directory, timeout):
            if context["phase"] == "implement":
                (root / "logic.py").write_text("VALUE = 2\n", encoding="utf-8")
                (root / "other.py").write_text("VALUE = 2  # edited outside the domain\n", encoding="utf-8")
            return test_agent.response()
        result, agent = self.run_with(change, requirement="REQ-1")
        self.assertEqual(result["reason"], "scope_changed")
        self.assertEqual(result["changed_files"], ["other.py"])
        self.assertEqual(result["domain"], "DOM-LOGIC")
        context = agent.call_args.args[1]
        self.assertEqual(context["code_paths"], ["logic.py"])
        self.assertEqual(context["domain"]["id"], "DOM-LOGIC")

    def test_domain_implementation_passes(self):
        result, _ = self.run_with(self.fix, requirement="REQ-1")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["domain"], "DOM-LOGIC")

    def test_requirement_without_domain_uses_agent_scope(self):
        del self.manifest["domains"]
        for requirement in self.manifest["requirements"]:
            del requirement["domain"]
        self.save()
        result, agent = self.run_with(self.fix, requirement="REQ-1")
        self.assertEqual(result["status"], "passed")
        self.assertIsNone(result["domain"])
        self.assertEqual(agent.call_args.args[1]["code_paths"], ["logic.py", "other.py"])


class DomainReviewTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    fix = test_agent.AgentTests.fix
    run_with = test_roles.RoleWorkflowTests.run_with
    add_other_requirement = test_agent.AgentTests.add_other_requirement

    def setUp(self):
        DomainContractTests.setUp(self)
        self.manifest["agent"]["workflow"] = "claude-codex"
        self.save()

    def test_claude_receives_domain_scope(self):
        result, _, claude = self.run_with(requirement="REQ-1")
        self.assertEqual(result["status"], "passed")
        for call in claude.call_args_list:
            self.assertEqual(call.args[1]["code_paths"], ["logic.py"])
            self.assertEqual(call.args[1]["domain"]["id"], "DOM-LOGIC")

    def test_review_cannot_request_changes_in_another_domain(self):
        def assess(root, context, *args):
            if context["phase"] == "design":
                return test_roles.design()
            return test_roles.review("changes_requested", path="other.py")
        result, _, _ = self.run_with(claude=assess, requirement="REQ-1")
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["reason"], "review_scope")
        self.assertEqual(result["changed_files"], ["other.py"])


if __name__ == "__main__":
    unittest.main()
