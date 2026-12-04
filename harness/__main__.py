import argparse
import json
from pathlib import Path
import sys

from .core import HarnessError, fingerprint, load_manifest, prepare_environment, project_status, require, run_checks
from .agent import run_agent
from .auto import run_auto
from .spec import run_init
from .doctor import run_doctor
from .resume import run_resume
from .wiki import run_wiki
from .startup import add_startup_options, startup_options


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise HarnessError(message)


def main():
    parser = Parser(description="Verify requirements, scenarios, and test evidence.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project containing harness.json")
    commands = parser.add_subparsers(dest="command", required=True)
    initializer = commands.add_parser("init", help="create a new Python project contract and TDD scaffold from a brief")
    initializer.add_argument("--brief", type=Path, required=True, help="UTF-8 requirements file, relative to the current directory")
    initializer.add_argument("--timeout-seconds", type=int, default=300, help="timeout for each AI invocation")
    initializer.add_argument("--environment", type=Path, help="JSON file with workflow, models, setup commands and network")
    doctor = commands.add_parser("doctor", help="check local CLIs, login and project setup without model calls")
    doctor.add_argument("--provider", choices=("all", "codex", "claude"), default="all")
    commands.add_parser("check", help="validate the project contract without running tests")
    runner = commands.add_parser("run", help="run checks and save evidence")
    runner.add_argument("--requirement", help="run only checks linked to this requirement")
    commands.add_parser("status", help="compare recorded results with current inputs")
    commands.add_parser("setup", help="rebuild .venv and run the contract's environment.setup commands")
    agent = commands.add_parser("agent", help="develop one requirement with the configured AI workflow and verify the result")
    agent.add_argument("--requirement", help="target requirement; defaults to the first failing requirement")
    agent.add_argument("--max-attempts", type=int, default=3, help="maximum implementation attempts")
    agent.add_argument("--timeout-seconds", type=int, default=300, help="timeout for each AI invocation")
    auto = commands.add_parser("auto", help="develop every requirement, then run independent QA and judgment to completion")
    auto.add_argument("--brief", type=Path, help="start a new project from this UTF-8 requirements file")
    auto.add_argument("--max-attempts", type=int, default=3, help="maximum implementation attempts and QA rollbacks")
    auto.add_argument("--timeout-seconds", type=int, default=300, help="timeout for each AI invocation")
    auto.add_argument("--environment", type=Path, help="with --brief: JSON file with workflow, models, setup commands and network")
    auto.add_argument("--jobs", type=int, default=1, help="maximum independent domain worktrees per batch")
    auto.add_argument("--wiki", action="store_true", help="publish the reviewed wiki after final QA")
    wiki = commands.add_parser("wiki", help="write the wiki from current QA-verified evidence")
    wiki.add_argument("--timeout-seconds", type=int, default=300)
    resume = commands.add_parser("resume", help="continue a stopped run with a confirmed brief answer")
    resume.add_argument("--wait", action="store_true", help="wait for a provider's reported quota reset before resuming")
    resume.add_argument("--answer", help="verbatim text to incorporate into the brief")
    resume.add_argument("--after", help="insert the answer after this unique complete line")
    for subcommand in (initializer, auto):
        add_startup_options(subcommand)
    try:
        args = parser.parse_args()
        options = startup_options(args) if args.command in ('init', 'auto') else {}
        root = args.root.resolve()
        if args.command == "doctor":
            result = run_doctor(root, args.provider)
        elif args.command == "init":
            result = run_init(root, args.brief, args.timeout_seconds, args.environment, **options)
        elif args.command == "auto":
            result = run_auto(root, args.brief, args.max_attempts, args.timeout_seconds, args.environment,
                              wiki=args.wiki, jobs=args.jobs, **options)
        elif args.command == "wiki":
            result = run_wiki(root, args.timeout_seconds)
        elif args.command == "resume":
            result = run_resume(root, args.answer, args.after, args.wait)
        else:
            manifest = load_manifest(root)
            current = fingerprint(root, manifest)
        if args.command == "check":
            result = {"schema_version": 1, "command": "check", "status": "valid",
                      "fingerprint": current,
                      "counts": {key: len(manifest[key]) for key in ("requirements", "scenarios", "checks")}}
        elif args.command == "run":
            result = run_checks(root, manifest, current, args.requirement)
        elif args.command == "agent":
            result = run_agent(root, manifest, args.requirement, args.max_attempts, args.timeout_seconds)
        elif args.command == "status":
            result = project_status(root, manifest, current)
        elif args.command == "setup":
            require("environment" in manifest, "harness.json has no environment.setup to prepare")
            result = prepare_environment(root, manifest["environment"])
        exit_code = 0 if result["status"] in ("valid", "passed", "ready") else 2 if result["status"] == "error" else 1
    except (HarnessError, OSError) as error:
        result = {"schema_version": 1, "status": "error", "error": str(error)}
        exit_code = 2
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
