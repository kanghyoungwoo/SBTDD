"""Develop independent requirements in Git worktrees built from the current project bytes."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .agent import AgentError, run_agent, verification_cli, write_json
from .core import input_files, load_manifest, prepare_environment
from .guard import plain_path, replace_bytes


def batches(requirements, jobs):
    done = set()
    while len(done) < len(requirements):
        batch, domains = [], set()
        for item in requirements:
            if item["id"] in done or item.get("domain") in domains or not set(item.get("depends_on", [])) <= done:
                continue
            batch.append(item)
            domains.add(item.get("domain"))
            if len(batch) == jobs:
                break
        yield batch
        done.update(item["id"] for item in batch)


def contents(root, manifest):
    return {p.relative_to(root): p.read_bytes() for p in input_files(root, manifest)}


def put(root, path, content):
    dest = root / path
    plain_path(dest)
    if content is None:
        dest.unlink()
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        replace_bytes(dest, content)


def git(root, *args):
    process = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false",
                              "-c", "user.name=Harness", "-c", "user.email=harness@localhost", *args],
                             cwd=root, capture_output=True, text=True, errors="replace", timeout=120)
    if process.returncode:
        raise AgentError("worktree_setup", process.stderr, status="needs_input")


def develop_batch(root, manifest, items, directory, previous, defects, attempts, timeout):
    if not shutil.which("git"):
        raise AgentError("worktree_setup", "Parallel worktrees require Git on PATH.", status="needs_input")
    directory.mkdir()
    before = contents(root, manifest)
    baseline = verification_cli(root, manifest, "run")
    if not baseline["stable"]:
        raise AgentError("inputs_changed", "The batch baseline is stale.", status="needs_input")
    passed = {r["id"] for r in baseline["results"] if r["status"] == "passed"}
    with TemporaryDirectory(prefix="harness-worktrees-") as name:
        temp = Path(name)
        seed = temp / "base"
        seed.mkdir()
        for path, data in before.items():
            put(seed, path, data)
            shutil.copymode(root / path, seed / path)
        for path in (Path("AGENTS.md"), Path("CLAUDE.md")):
            if path not in before and (root / path).is_file():
                shutil.copyfile(root / path, seed / path)
        git(seed, "init", "--quiet")
        git(seed, "config", "core.hooksPath", str(temp / "empty-hooks"))
        git(seed, "add", "--force", ".")
        git(seed, "commit", "--quiet", "-m", "Verified worktree base")
        lanes = []
        for i, item in enumerate(items):
            lane = temp / f"lane-{i + 1}"
            git(seed, "worktree", "add", "--quiet", "--detach", str(lane), "HEAD")
            # Git attributes may transform bytes on checkout. The evidence covers the actual inputs.
            for path, data in before.items():
                if (lane / path).read_bytes() != data:
                    put(lane, path, data)
            for entry in manifest["inputs"] + manifest["agent"]["test_paths"] + [
                    p for d in manifest["domains"] for p in d["code_paths"]]:
                if (root / entry).is_dir():
                    (lane / entry).mkdir(parents=True, exist_ok=True)
                    (seed / entry).mkdir(parents=True, exist_ok=True)
            lanes.append(lane)

        def worker(pair):
            lane, item = pair
            req = item["id"]
            return run_agent(lane, load_manifest(lane), req, attempts, timeout,
                             previous=previous.get(req), qa_defects=defects[req])

        with ThreadPoolExecutor(max_workers=len(items)) as pool:
            results = list(pool.map(worker, zip(lanes, items)))

        changes = {}
        entries = []
        for i, (lane, item, result) in enumerate(zip(lanes, items, results), 1):
            archive = directory / f"lane-{i}"
            shutil.copytree(lane / ".harness", archive / ".harness")
            entries.append({"id": item["id"], "cause": "development", "status": result["status"],
                            "reason": result["reason"], "record": (archive / result["record"]).relative_to(root).as_posix()})
        write_json(directory / "lanes.json", entries)
        for result in results:
            if result["status"] != "passed":
                return entries, result
        for lane, item in zip(lanes, items):
            after = contents(lane, manifest)
            paths = next(d["code_paths"] for d in manifest["domains"] if d["id"] == item["domain"])
            for path in before.keys() | after.keys():
                if before.get(path) == after.get(path):
                    continue
                source = any(path.is_relative_to(p) for p in paths)
                new_test = path not in before and any(path.is_relative_to(p) for p in manifest["agent"]["test_paths"])
                if not (source or new_test) or path in changes or any(
                        path.is_relative_to(other) or other.is_relative_to(path) for other in changes):
                    raise AgentError("parallel_conflict", f"Conflicting worktree change: {path}",
                                     status="needs_input", changed_files=[path.as_posix()])
                changes[path] = after.get(path)
        for path, data in changes.items():
            put(seed, path, data)
        if "environment" in manifest and prepare_environment(seed, manifest["environment"])["status"] != "passed":
            raise AgentError("environment_setup", "Parallel integration environment setup failed.", status="needs_input")
        integrated = verification_cli(seed, manifest, "run")
        write_json(directory / "integration.json", integrated)
        scenarios = {s["id"] for s in manifest["scenarios"] if any(s["requirement"] == r["id"] for r in items)}
        required = passed | {c["id"] for c in manifest["checks"] if scenarios.intersection(c["scenarios"])}
        green = {r["id"] for r in integrated["results"] if r["status"] == "passed"}
        if not integrated["stable"] or not required <= green:
            raise AgentError("parallel_regression", f"Combined worktrees failed checks: {sorted(required - green)}",
                             status="needs_input")
        if contents(root, manifest) != before:
            raise AgentError("inputs_changed", "Project inputs changed during parallel development.", status="needs_input")
        applied = []
        try:
            for path, data in changes.items():
                put(root, path, data)
                applied.append(path)
        except OSError:
            for path in reversed(applied):
                put(root, path, before.get(path))
            raise
        # Publish the original approvals only after integration. Final review covers the common fingerprint.
        for i, (lane, result) in enumerate(zip(lanes, results)):
            for kind in ("agent-runs", "runs", "setup-runs"):
                for evidence in (lane / ".harness" / kind).glob("*"):
                    dest = root / ".harness" / kind / evidence.name
                    plain_path(dest)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if evidence.is_dir():
                        shutil.copytree(evidence, dest)
                    else:
                        shutil.copyfile(evidence, dest)
            entries[i]["record"] = result["record"]
        return entries, None
