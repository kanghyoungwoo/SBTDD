import json
import unittest
from unittest.mock import patch

from tests import test_agent, test_auto, test_cli, test_roles
from harness.agent import AgentError, run_agent
from harness.core import requirement_order
from harness.spec import make_manifest, render_spec, validate_spec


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

    def test_independent_worktrees_merge_uncommitted_inputs_and_verify_together(self):
        from threading import Barrier
        from harness.parallel import develop_batch
        (self.root / "other.py").write_text("VALUE = 3\n", encoding="utf-8")
        barrier = Barrier(2)
        def build(lane, context, *args):
            self.assertTrue((lane / ".git").is_file())
            if context["phase"] == "tests":
                return test_agent.response(red_check_ids=[c["id"] for c in context["checks"]])
            barrier.wait(timeout=30)
            (lane / context["code_paths"][0]).write_text("VALUE = 2\n", encoding="utf-8")
            return test_agent.response()
        folder = self.root / ".harness" / "batch"
        folder.parent.mkdir(exist_ok=True)
        with patch("harness.agent.invoke_codex", side_effect=build):
            entries, stop = develop_batch(self.root, self.manifest, self.manifest["requirements"], folder, {},
                                         {"REQ-1": [], "REQ-2": []}, 3, 60)
        self.assertIsNone(stop, stop)
        self.assertEqual(len(entries), 2)
        self.assertTrue(all((self.root / e["record"]).is_file() for e in entries))
        self.assertEqual(self.cli("run")["status"], "passed")
        self.assertFalse((self.root / ".git").exists())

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


class RequirementDependencyTests(unittest.TestCase):
    save = test_cli.HarnessTests.save
    cli = test_cli.HarnessTests.cli
    add_other_requirement = test_agent.AgentTests.add_other_requirement

    def setUp(self):
        DomainContractTests.setUp(self)

    def test_dependency_on_another_requirement_is_valid(self):
        self.manifest["requirements"][0]["depends_on"] = ["REQ-2"]
        self.save()
        self.assertEqual(self.cli("check")["status"], "valid")

    def test_invalid_dependencies_are_reported_before_development(self):
        cases = {
            "unknown requirement REQ-MISSING": {"REQ-1": ["REQ-MISSING"]},
            "cannot depend on itself": {"REQ-1": ["REQ-1"]},
            "cycle: REQ-1 -> REQ-2 -> REQ-1": {"REQ-1": ["REQ-2"], "REQ-2": ["REQ-1"]},
            "duplicate": {"REQ-1": ["REQ-2", "REQ-2"]},
            "nonempty array": {"REQ-1": []},
        }
        for expected, links in cases.items():
            with self.subTest(expected=expected):
                for requirement in self.manifest["requirements"]:
                    requirement.pop("depends_on", None)
                    if requirement["id"] in links:
                        requirement["depends_on"] = links[requirement["id"]]
                self.save()
                self.assertIn(expected, self.cli("check", expected=2)["error"])

    def test_order_puts_prerequisites_first_and_keeps_contract_order_otherwise(self):
        def ids(requirements):
            return [r["id"] for r in requirement_order(requirements)]
        plain = [{"id": "A"}, {"id": "B"}, {"id": "C"}]
        self.assertEqual(ids(plain), ["A", "B", "C"])
        self.assertEqual(ids([{"id": "A", "depends_on": ["C"]}, {"id": "B"}, {"id": "C"}]), ["B", "C", "A"])
        self.assertEqual(ids([{"id": "ORDER", "depends_on": ["STOCK"]}, {"id": "STOCK"}]), ["STOCK", "ORDER"])

    def test_spec_dependencies_reach_the_contract_and_are_validated(self):
        spec = test_auto.specification()
        spec["requirements"][0]["depends_on"] = ["REQ-DOUBLE"]
        spec["requirements"][1]["depends_on"] = []
        validate_spec(spec)
        manifest = make_manifest(spec)
        self.assertEqual([r.get("depends_on") for r in manifest["requirements"]], [["REQ-DOUBLE"], None])
        self.assertIn("선행 요구사항: REQ-DOUBLE", render_spec(spec))
        spec["requirements"][1]["depends_on"] = ["REQ-VALUE"]
        with self.assertRaises(AgentError) as raised:
            validate_spec(spec)
        self.assertEqual(raised.exception.reason, "invalid_response")
        self.assertIn("cycle", str(raised.exception))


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
