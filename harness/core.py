from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timezone
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import venv

from .guard import changed_paths, check_integrity, mark_integrity_violation, plain_path, tree_snapshot
from .processes import interrupt_on_term, run_command


EXCLUDED = {".git", ".harness", ".venv", "__pycache__", ".pytest_cache"}
STATES = ("failed", "stale", "unverified", "passed")
NEVER_OUTPUTS = {".git", ".harness", ".venv"}
VENV_WITH_PIP = True
DISTRIBUTIONS = ("import importlib.metadata as m; print('\\n'.join(sorted("
                 "'%s==%s' % (d.metadata['Name'], d.version) for d in m.distributions())))")

# Runs exactly like 'python -m unittest ARGS' (same output and exit code) and also writes every
# test outcome to HARNESS_UNITTEST_REPORT: the exception type and message, the file that raised it
# and the failing line of the test module. A failed assertEqual also states its expected and
# observed values when exactly one argument of the test's call is a literal; nothing else is
# labeled. The runner only observes: it reads frames and the test's source, and prints nothing.
UNITTEST_RUNNER = r"""
import ast, json, os, sys, traceback, unittest
from pathlib import Path
from unittest.util import safe_repr

EQUAL = unittest.TestCase.assertEqual.__code__

def origin(err):
    frames = traceback.extract_tb(err[2])
    if not frames:
        return None
    path = Path(frames[-1].filename).resolve()
    try:
        return path.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path)

def message(err, loading):
    try:
        text = str(err[1])
    except Exception:
        return "<exception str() failed>"
    # unittest wraps an import failure in an ImportError whose message holds the whole traceback; keep its last line.
    lines = text.strip().splitlines()
    return (lines[-1] if loading and lines else text)[:2000]

def test_line(test, tb):
    module = getattr(sys.modules.get(type(getattr(test, "test_case", test)).__module__), "__file__", None)
    if module is None:
        return None
    module = Path(module).resolve()
    lines = [frame.lineno for frame in traceback.extract_tb(tb) if Path(frame.filename).resolve() == module]
    return lines[-1] if lines else None

def literal(node):
    try:
        ast.literal_eval(node)
    except Exception:
        return False
    return True

def stated(tb):
    # A failed assertEqual states its expectation when exactly one argument of the test's call is a literal;
    # the other argument is the observed value. Anything else stays unlabeled.
    try:
        caller = None
        while tb is not None and tb.tb_frame.f_code is not EQUAL:
            caller, tb = tb, tb.tb_next
        if tb is None or caller is None:
            return {}
        tree = ast.parse(Path(caller.tb_frame.f_code.co_filename).read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and len(node.args) >= 2
                 and isinstance(node.func, ast.Attribute) and node.func.attr == "assertEqual"
                 and node.lineno <= caller.tb_lineno <= node.end_lineno]
        if len(calls) != 1:
            return {}
        first, second = (literal(node) for node in calls[0].args[:2])
        if first == second:
            return {}
        values = tb.tb_frame.f_locals
        expected, observed = (values["first"], values["second"]) if first else (values["second"], values["first"])
        return {"expected": safe_repr(expected)[:1000], "observed": safe_repr(observed)[:1000]}
    except Exception:
        return {}

class Result(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = []
    def startTest(self, test):
        super().startTest(test)
        global active_test_id
        active_test_id = test.id()
    def note(self, test, outcome, err=None, values=None):
        item = {"test": test.id(), "outcome": outcome}
        if err is not None:
            item.update(exception=err[0].__name__, file=origin(err), message=message(err, outcome == "load_error"),
                        **(values or {}))
            line = None if outcome == "load_error" else test_line(test, err[2])
            if line is not None:
                item["line"] = line
        self.outcomes.append(item)
    def addSuccess(self, test):
        super().addSuccess(test); self.note(test, "passed")
    def addFailure(self, test, err):
        values = stated(err[2])  # before unittest trims the assertion frames from the traceback
        super().addFailure(test, err); self.note(test, "failure", err, values)
    def addError(self, test, err):
        super().addError(test, err)
        loading = type(test).__name__ in ("_FailedTest", "_ErrorHolder")
        self.note(test, "load_error" if loading else "error", err)
    def addSubTest(self, test, subtest, err):
        failed = err is not None and issubclass(err[0], test.failureException)
        values = stated(err[2]) if failed else None
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.note(subtest, "failure" if failed else "error", err, values)
    def addSkip(self, test, reason):
        super().addSkip(test, reason); self.note(test, "skipped")
    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err); self.note(test, "expected_failure")
    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test); self.note(test, "unexpected_success")

class Runner(unittest.TextTestRunner):
    resultclass = Result
    def run(self, test):
        result = super().run(test)
        with open(os.environ["HARNESS_UNITTEST_REPORT"], "w", encoding="utf-8") as report:
            json.dump({"run": result.testsRun, "outcomes": result.outcomes,
                       "unexercised": [o["test"] for o in result.outcomes if o["outcome"] == "passed"
                                       and o["test"] not in browser_tests] if "browser_tests" in globals() else []}, report)
        return result

unittest.main(module=None, argv=["python -m unittest", *sys.argv[1:]], testRunner=Runner)
"""
TEST_COUNTS = {"passed": "passed", "failure": "failures", "error": "errors", "load_error": "load_errors",
               "skipped": "skipped", "expected_failure": "expected_failures",
               "unexpected_success": "unexpected_successes"}


class HarnessError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise HarnessError(message)


def fields(value, required, optional, label):
    require(isinstance(value, dict), f"{label} must be an object")
    require(required <= value.keys(), f"{label}: missing fields {sorted(required - value.keys())}")
    require(value.keys() <= required | optional,
            f"{label}: unknown fields {sorted(value.keys() - required - optional)}")


def is_text(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def compact(text):
    return re.sub(r"\s+", "", text)


def quoted(brief, quote):
    return compact(quote) in compact(brief)


def text_list(value, label):
    require(isinstance(value, list) and bool(value) and all(is_text(v) for v in value),
            f"{label} must be a nonempty array of nonempty strings")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeError) as error:
        raise HarnessError(f"Invalid JSON in {path.name}: {error}") from error


def validate_environment(environment):
    fields(environment, {"setup"}, {"timeout_seconds"}, "environment")
    require(isinstance(environment["setup"], list) and bool(environment["setup"]),
            "environment.setup must be a nonempty array of commands")
    for command in environment["setup"]:
        text_list(command, "environment.setup command")
    timeout = environment.get("timeout_seconds", 600)
    require(type(timeout) is int and timeout > 0, "environment.timeout_seconds must be a positive integer")


def validate_browser(config):
    fields(config, {"start"}, {"path", "requirements", "channel", "timeout_seconds"}, "browser_qa")
    text_list(config["start"], "browser_qa.start")
    path = config.get("path", "/")
    require(is_text(path) and path.startswith("/") and not path.startswith("//") and "\\" not in path,
            "browser_qa.path must be an absolute local URL path")
    if "requirements" in config:
        text_list(config["requirements"], "browser_qa.requirements")
    if "channel" in config:
        require(config["channel"] in ("chromium", "chrome", "msedge"), "Unknown Chromium channel")
    timeout = config.get("timeout_seconds", 30)
    require(type(timeout) is int and timeout > 0, "browser_qa.timeout_seconds must be a positive integer")


def validate_outputs(outputs):
    text_list(outputs, "outputs")
    for pattern in outputs:
        path = Path(pattern)
        require(not path.is_absolute() and not path.drive and ".." not in path.parts and "\\" not in pattern
                and not pattern.startswith("/") and path.parts[0] not in NEVER_OUTPUTS,
                f"outputs: expected a project-relative pattern outside .git, .harness and .venv: {pattern}")


def is_output(manifest, name):
    """True for a generated path the human declared in outputs; tracked inputs are never outputs."""
    path = Path(name)
    if name == "harness.json" or path.parts[0] in NEVER_OUTPUTS or any(
            path == Path(entry) or path.is_relative_to(Path(entry)) for entry in manifest["inputs"]):
        return False
    candidates = [path.as_posix(), *(parent.as_posix() for parent in path.parents if parent != Path("."))]
    return any(fnmatchcase(candidate, pattern) for candidate in candidates for pattern in manifest.get("outputs", []))


def validate_dependencies(requirements):
    """depends_on lists other requirements that must be developed first; it never forms a cycle."""
    known = {r["id"] for r in requirements}
    for requirement in requirements:
        if "depends_on" not in requirement:
            continue
        label = f"{requirement['id']}.depends_on"
        text_list(requirement["depends_on"], label)
        require(len(set(requirement["depends_on"])) == len(requirement["depends_on"]), f"{label}: duplicate requirement")
        for target in requirement["depends_on"]:
            require(target != requirement["id"], f"{label}: a requirement cannot depend on itself")
            require(target in known, f"{label}: unknown requirement {target}")
    links = {r["id"]: r.get("depends_on", []) for r in requirements}
    finished = set()

    def visit(current, path):
        if current in finished:
            return
        if current in path:
            raise HarnessError("requirement depends_on cycle: " + " -> ".join(path[path.index(current):] + [current]))
        for target in links[current]:
            visit(target, path + [current])
        finished.add(current)

    for requirement in requirements:
        visit(requirement["id"], [])


def requirement_order(requirements):
    """Development order: prerequisites first; requirements that do not depend on each other keep contract order."""
    order, done = [], set()
    while len(order) < len(requirements):
        ready = next(r for r in requirements if r["id"] not in done and set(r.get("depends_on", [])) <= done)
        order.append(ready)
        done.add(ready["id"])
    return order


def load_manifest(root):
    data = read_json(root / "harness.json")
    fields(data, {"version", "inputs", "requirements", "scenarios", "checks"},
           {"agent", "domains", "environment", "outputs", "browser_qa"}, "harness.json")
    if "environment" in data:
        validate_environment(data["environment"])
    if "outputs" in data:
        validate_outputs(data["outputs"])
    require(type(data["version"]) is int and data["version"] == 1, "version must be 1")
    text_list(data["inputs"], "inputs")
    definitions = {
        "domains": ({"id", "description", "code_paths"}, set()),
        "requirements": ({"id", "description"}, {"domain", "depends_on", "route", "route_reason"}),
        "scenarios": ({"id", "requirement", "given", "when", "then"}, set()),
        "checks": ({"id", "kind", "scenarios", "command"}, {"timeout_seconds", "runner", "browser"}),
    }
    indexes = {}
    all_ids = set()
    for name, (required, optional) in definitions.items():
        if name not in data:  # only domains is optional
            continue
        require(isinstance(data[name], list) and bool(data[name]), f"{name} must be a nonempty array")
        indexes[name] = {}
        for item in data[name]:
            fields(item, required, optional, name)
            for key in required - {"scenarios", "command", "code_paths"}:
                require(is_text(item[key]), f"{name}.{key} must be a nonempty string")
            if name == "requirements" and ("route" in item or "route_reason" in item):
                require(item.get("route") in ("2", "3") and is_text(item.get("route_reason")),
                        "Invalid acceptance route or missing route reason")
            require(item["id"] not in all_ids, f"duplicate ID: {item['id']}")
            all_ids.add(item["id"])
            indexes[name][item["id"]] = item
    if "browser_qa" in data:
        validate_browser(data["browser_qa"])
        require(set(data["browser_qa"].get("requirements", [])) <= indexes["requirements"].keys(),
                "browser_qa references an unknown requirement")
    for scenario in data["scenarios"]:
        require(scenario["requirement"] in indexes["requirements"],
                f"{scenario['id']}: unknown requirement {scenario['requirement']}")
    for check in data["checks"]:
        require(check["kind"] in {"acceptance", "unit", "qa"}, f"{check['id']}: invalid kind")
        text_list(check["scenarios"], f"{check['id']}.scenarios")
        text_list(check["command"], f"{check['id']}.command")
        timeout = check.get("timeout_seconds", 30)
        require(type(timeout) is int and timeout > 0, f"{check['id']}: timeout_seconds must be a positive integer")
        if "browser" in check:
            require(check["browser"] is True and check["kind"] == "qa" and check.get("runner") == "unittest"
                    and "browser_qa" in data, "Browser checks require browser_qa and the QA unittest runner")
        if "runner" in check:
            require(check["runner"] == "unittest", f"{check['id']}: runner must be unittest")
            require(check["command"][0] == "{python}" and unittest_module(check["command"]) is not None,
                    f"{check['id']}: the unittest runner needs a '{{python}} ... -m unittest' command")
        for scenario_id in check["scenarios"]:
            require(scenario_id in indexes["scenarios"], f"{check['id']}: unknown scenario {scenario_id}")
    for requirement in data["requirements"]:
        require(any(s["requirement"] == requirement["id"] for s in data["scenarios"]),
                f"{requirement['id']}: no scenarios")
    for scenario in data["scenarios"]:
        require(any(c["kind"] == "acceptance" and scenario["id"] in c["scenarios"] for c in data["checks"]),
                f"{scenario['id']}: no acceptance check")
    for requirement in data["requirements"]:
        require("domains" not in data or "domain" in requirement, f"{requirement['id']}: missing domain")
        if "domain" in requirement:
            require(is_text(requirement["domain"]) and requirement["domain"] in indexes.get("domains", {}),
                    f"{requirement['id']}: unknown domain {requirement['domain']}")
    for domain in data.get("domains", []):
        require(any(r.get("domain") == domain["id"] for r in data["requirements"]),
                f"{domain['id']}: no requirements")
    validate_dependencies(data["requirements"])
    inputs =[root / value for value in data["inputs"]]

    def scope_paths(values, label):
        text_list(values, label)
        paths = []
        for value in values:
            relative = Path(value)
            require(not relative.is_absolute() and not relative.drive and ".." not in relative.parts,
                    f"{label}: expected a project-relative path: {value}")
            require(not EXCLUDED.intersection(relative.parts), f"{label}: excluded path: {value}")
            path = root / relative
            require(path.exists() and not path.is_symlink() and path.resolve().is_relative_to(root),
                    f"{label}: invalid path: {value}")
            require(any(path == entry or entry.is_dir() and path.is_relative_to(entry) for entry in inputs),
                    f"{label}: path must be tracked by inputs: {value}")
            require(not (root / "harness.json").is_relative_to(path),
                    f"{label}: harness.json must remain protected")
            paths.append(path)
        return paths

    scopes = {}
    if "agent" in data:
        settings = data["agent"]
        fields(settings, {"code_paths", "test_paths"}, {"workflow", "network", "models"}, "agent")
        require(settings.get("workflow", "codex") in ("codex", "claude-codex", "codex-claude"),
                "agent.workflow must be codex, claude-codex or codex-claude")
        validate_models(settings.get("models", {}))
        require(type(settings.get("network", False)) is bool, "agent.network must be true or false")
        for name in ("code_paths", "test_paths"):
            scopes[name] = scope_paths(settings[name], f"agent.{name}")
        require(not any(code.is_relative_to(test) or test.is_relative_to(code)
                        for code in scopes["code_paths"] for test in scopes["test_paths"]),
                "agent.code_paths and agent.test_paths must not overlap")
    owned = []
    for domain in data.get("domains", []):
        label = f"{domain['id']}.code_paths"
        for path in scope_paths(domain["code_paths"], label):
            require("code_paths" not in scopes or any(path.is_relative_to(code) for code in scopes["code_paths"]),
                    f"{label}: path must be inside agent.code_paths: {path.relative_to(root).as_posix()}")
            require(not any(path.is_relative_to(other) or other.is_relative_to(path) for other in owned),
                    f"{label}: paths must not overlap another domain: {path.relative_to(root).as_posix()}")
            owned.append(path)
    return data


def input_files(root, manifest):
    files = {root / "harness.json"}

    def validate_path(path):
        require(not path.is_symlink(), f"Input symlinks are unsupported: {path}")
        require(path.resolve().is_relative_to(root), f"Input outside project: {path}")

    def walk_error(error):
        raise error

    for value in manifest["inputs"]:
        relative = Path(value)
        require(not relative.is_absolute() and not relative.drive and ".." not in relative.parts,
                f"Input must be a project-relative path: {value}")
        require(not EXCLUDED.intersection(relative.parts), f"Input uses an excluded directory: {value}")
        path = root
        for part in relative.parts:
            path = path / part
            validate_path(path)
        require(path.exists(), f"Input does not exist: {value}")
        if path.is_file():
            files.add(path)
        else:
            require(path.is_dir(), f"Input is not a file or directory: {value}")
            for directory, dirs, names in os.walk(path, onerror=walk_error):
                dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
                for name in dirs + names:
                    validate_path(Path(directory) / name)
                files.update(Path(directory) / name for name in names)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def fingerprint(root, manifest):
    digest = hashlib.sha256()
    for path in input_files(root, manifest):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def aggregate(states):
    return next(state for state in STATES if state in states)


def venv_python(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def environment_python(root, manifest):
    if "environment" not in manifest:
        return sys.executable
    require(venv_python(root).is_file(), "The project environment is not prepared; run "
            "'python -m harness --root PROJECT setup' (agent and auto prepare it automatically).")
    return str(venv_python(root))


def installed_packages(python):
    process = run_command([str(python), "-I", "-c", DISTRIBUTIONS], text=True, encoding="utf-8",
                          errors="replace", timeout=120)
    require(process.returncode == 0, f"Cannot list installed packages: {process.stderr[-2000:]}")
    return process.stdout.splitlines()


def environment_state(root, manifest):
    """Hash of the installed package list; a different hash makes earlier results stale."""
    if "environment" not in manifest:
        return None
    if not venv_python(root).is_file():
        return "unprepared"
    return hashlib.sha256("\n".join(installed_packages(venv_python(root))).encode("utf-8")).hexdigest()


def prepare_environment(root, environment):
    """Rebuild .venv from scratch and run the human-defined setup commands in it."""
    started = datetime.now(timezone.utc)
    run_id = started.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    path = root / ".venv"
    plain_path(path)
    if path.exists():
        shutil.rmtree(path)
    venv.EnvBuilder(with_pip=VENV_WITH_PIP).create(path)
    steps = []
    for index, command in enumerate(environment["setup"], 1):
        steps.append(execute_check(root, {"id": f"SETUP-{index}", "command": command,
                                          "timeout_seconds": environment.get("timeout_seconds", 600)},
                                   str(venv_python(root))))
        if steps[-1]["status"] != "passed":
            break
    passed = all(step["status"] == "passed" for step in steps)
    directory = root / ".harness" / "setup-runs"
    plain_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    record = {"schema_version": 1, "command": "setup", "run_id": run_id, "started_at": started.isoformat(),
              "finished_at": datetime.now(timezone.utc).isoformat(), "status": "passed" if passed else "failed",
              "steps": steps, "packages": installed_packages(venv_python(root)) if passed else [],
              "record": f".harness/setup-runs/{run_id}.json"}
    (directory / f"{run_id}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


def setup_summary(record):
    return {"status": record["status"], "record": record["record"],
            "steps": [{key: step[key] for key in ("id", "status", "reason", "exit_code")} for step in record["steps"]]}


EFFORTS = {
    "codex": ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"),
    "claude": ("low", "medium", "high", "xhigh", "max"),
}


TIERS = ("upper", "other")


def validate_models(models):
    fields(models, set(), {"codex", "claude"}, "models")
    for provider, tiers in models.items():
        fields(tiers, set(), set(TIERS), f"models.{provider}")
        for tier, options in tiers.items():
            name = f"models.{provider}.{tier}"
            fields(options, set(), {"model", "effort"}, name)
            if "model" in options:
                require(is_text(options["model"]) and not options["model"].startswith("-"),
                        f"{name}.model must be a model ID or alias")
            if "effort" in options:
                levels = EFFORTS[provider]
                require(options["effort"] in levels, f"{name}.effort must be one of {', '.join(levels)}")


def read_settings_file(path):
    """Human-written environment and model settings for init and auto."""
    data = read_json(path)
    fields(data, set(), {"setup", "timeout_seconds", "network", "outputs", "workflow", "models", "browser_qa"}, "settings file")
    require(bool(data), "settings file: provide at least one setting")
    settings = {"network": data.get("network", False)}
    require(type(settings["network"]) is bool, "settings file: network must be true or false")
    if "workflow" in data:
        require(data["workflow"] in ("claude-codex", "codex-claude"), "init requires a two-provider workflow")
        settings["workflow"] = data["workflow"]
    if "models" in data:
        validate_models(data["models"])
        settings["models"] = data["models"]
    if "browser_qa" in data:
        validate_browser(data["browser_qa"])
        settings["browser_qa"] = data["browser_qa"]
    if "setup" in data or "timeout_seconds" in data:
        settings["environment"] = {key: data[key] for key in ("setup", "timeout_seconds") if key in data}
        validate_environment(settings["environment"])
    if "outputs" in data:
        validate_outputs(data["outputs"])
        settings["outputs"] = data["outputs"]
    return settings


def unittest_module(command):
    return next((i for i in range(1, len(command) - 1) if command[i:i + 2] == ["-m", "unittest"]), None)


def unittest_report(path):
    text = path.read_text(encoding="utf-8")
    path.unlink()
    if not text:
        return None
    data = json.loads(text)
    counts = Counter(item["outcome"] for item in data["outcomes"])
    tests = {"run": data["run"], **{key: counts[outcome] for outcome, key in TEST_COUNTS.items()}}
    if data.get("unexercised"):
        tests["unexercised"] = len(data["unexercised"])
    return tests, [item for item in data["outcomes"] if item["outcome"] != "passed"]


def execute_check(root, check, python=None):
    command = [python or sys.executable if part == "{python}" else part for part in check["command"]]
    result = {"id": check["id"], "command": command, "status": "failed", "exit_code": None,
              "stdout": "", "stderr": "", "reason": "exit_code"}
    executed, environment, report = command, dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1"), None
    if check.get("runner") == "unittest":
        # Harness-generated checks: the same unittest run, plus per-test outcomes written outside the project.
        index = unittest_module(command)
        runner = UNITTEST_RUNNER
        if check.get("browser"):
            from .browser import BOOTSTRAP
            runner = runner.replace("unittest.main(module=None", BOOTSTRAP + "\nunittest.main(module=None")
        executed = [*command[:index], "-c", runner, *command[index + 2:]]
        handle, name = tempfile.mkstemp(prefix="harness-unittest-", suffix=".json")
        os.close(handle)
        report = Path(name)
        environment["HARNESS_UNITTEST_REPORT"] = name
        result["runner"] = "unittest"
    started = time.monotonic()
    try:
        server = nullcontext({})
        if check.get("browser"):
            from .browser import application
            server = application(root, read_json(root / "harness.json")["browser_qa"], python or sys.executable)
        with server as browser_env:
            process = run_command(executed, cwd=root, text=True, encoding="utf-8", errors="replace",
                                  timeout=check.get("timeout_seconds", 30), env={**environment, **browser_env})
        result.update(exit_code=process.returncode, stdout=process.stdout, stderr=process.stderr,
                      status="passed" if process.returncode == 0 else "failed")
    except subprocess.TimeoutExpired as error:
        def decode(value):
            return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
        result.update(reason="timeout", stdout=decode(error.stdout), stderr=decode(error.stderr))
    except OSError as error:
        result.update(reason="browser_setup" if check.get("browser") else "launch_error", stderr=str(error))
    if check.get("browser") and result["exit_code"] == 2 and "HARNESS_BROWSER_SETUP:" in result["stderr"]:
        result["reason"] = "browser_setup"
    result["duration_seconds"] = round(time.monotonic() - started, 3)
    if report is not None:
        summary = unittest_report(report)
        if summary is not None:
            result["tests"], result["test_outcomes"] = summary
        # Empty discovery, skips, expected failures and unexpected successes break the rules for generated
        # tests whatever the exit code; load errors stay ordinary failures. Exit 0 without a report is not Green.
        if result["reason"] == "exit_code" and (
                integrity_broken(summary[0]) if summary is not None else result["status"] == "passed"):
            result.update(status="failed", reason="test_integrity")
    return result


def integrity_broken(tests):
    empty = tests["run"] == 0 and not tests["load_errors"] and not tests["errors"]
    return bool(empty or tests.get("unexercised") or tests["skipped"] or tests["expected_failures"] or tests["unexpected_successes"])


@interrupt_on_term
def run_checks(root, manifest, before, requirement=None):
    try:
        check_integrity(root)
    except ValueError as error:
        raise HarnessError(str(error)) from error
    if requirement is not None:
        require(any(r["id"] == requirement for r in manifest["requirements"]),
                f"Unknown requirement: {requirement}")
    scenario_ids = {s["id"] for s in manifest["scenarios"]
                    if requirement is None or s["requirement"] == requirement}
    checks = [c for c in manifest["checks"] if scenario_ids.intersection(c["scenarios"])]
    python = environment_python(root, manifest)
    environment = environment_state(root, manifest)
    started = datetime.now(timezone.utc)
    run_id = started.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    evidence = root / ".harness"
    evidence_before = tree_snapshot(evidence)
    results = []
    interrupted = None
    for index, check in enumerate(checks):
        try:
            results.append(execute_check(root, check, python))
        except KeyboardInterrupt as error:
            interrupted = getattr(error, "signal_name", "SIGINT")
            for pending in checks[index:]:
                results.append({"id": pending["id"], "command": pending["command"], "status": "failed",
                                "exit_code": None, "stdout": "", "stderr": "Execution interrupted.",
                                "reason": "interrupted", "duration_seconds": 0})
            break
    evidence_changes = changed_paths(evidence_before, tree_snapshot(evidence))
    if evidence_changes:
        mark_integrity_violation(evidence, evidence_changes)
    snapshot_error = None
    try:
        after = fingerprint(root, manifest)
        environment_after = environment_state(root, manifest)
    except (HarnessError, OSError) as error:
        after = environment_after = None
        snapshot_error = str(error)
    stable = before == after and environment == environment_after and not interrupted and not evidence_changes
    record = {
        "schema_version": 1, "command": "run", "run_id": run_id,
        "started_at": started.isoformat(), "finished_at": datetime.now(timezone.utc).isoformat(),
        "fingerprint": before, "fingerprint_after": after, "environment": environment, "stable": stable,
        "status": aggregate([r["status"] for r in results]) if stable else "stale",
        "results": results,
    }
    if interrupted:
        record.update(status="needs_input", reason="interrupted", signal=interrupted)
    if evidence_changes:
        record.update(status="error", reason="evidence_changed", changed_files=evidence_changes,
                      error="Evidence changed during test execution; inspect .harness/integrity-violation.json.")
    if snapshot_error is not None:
        record["snapshot_error"] = snapshot_error
    directory = root / ".harness" / "runs"
    plain_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f"{run_id}.tmp"
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(directory / f"{run_id}.json")
    return record


def read_record(path):
    record = read_json(path)
    require(isinstance(record, dict), f"Invalid run record: {path.name}")
    require(record.get("schema_version") == 1 and is_text(record.get("run_id"))
            and is_text(record.get("fingerprint")) and type(record.get("stable")) is bool
            and isinstance(record.get("results"), list) and bool(record["results"]),
            f"Invalid run record: {path.name}")
    seen = set()
    for result in record["results"]:
        require(isinstance(result, dict) and is_text(result.get("id"))
                and result.get("status") in ("passed", "failed"), f"Invalid result in record: {path.name}")
        require(result["id"] not in seen, f"Duplicate result in record: {path.name}")
        seen.add(result["id"])
    return record


def project_status(root, manifest, current):
    try:
        check_integrity(root)
    except ValueError as error:
        raise HarnessError(str(error)) from error
    latest = {}
    for path in sorted((root / ".harness" / "runs").glob("*.json")):
        record = read_record(path)
        for result in record["results"]:
            latest[result["id"]] = (record, result)
    return status_from_latest(manifest, current, latest, environment_state(root, manifest))


def status_from_latest(manifest, current, latest, environment=None):
    checks = []
    for check in manifest["checks"]:
        item = {"id": check["id"], "kind": check["kind"], "status": "unverified",
                "run_id": None, "last_result": None}
        if check["id"] in latest:
            record, result = latest[check["id"]]
            fresh = record["fingerprint"] == current and record.get("environment") == environment
            state = result["status"] if record["stable"] and fresh else "stale"
            item.update(status=state, run_id=record["run_id"], last_result=result["status"])
        checks.append(item)
    check_states = {c["id"]: c["status"] for c in checks}
    scenarios = []
    for scenario in manifest["scenarios"]:
        ids = [c["id"] for c in manifest["checks"] if scenario["id"] in c["scenarios"]]
        scenarios.append({"id": scenario["id"], "requirement": scenario["requirement"],
                          "checks": ids, "status": aggregate([check_states[key] for key in ids])})
    requirements = []
    for requirement in manifest["requirements"]:
        linked = [s for s in scenarios if s["requirement"] == requirement["id"]]
        requirements.append({"id": requirement["id"], "scenarios": [s["id"] for s in linked],
                             "status": aggregate([s["status"] for s in linked])})
    return {"schema_version": 1, "command": "status", "fingerprint": current,
            "status": aggregate(list(check_states.values())), "requirements": requirements,
            "scenarios": scenarios, "checks": checks}
