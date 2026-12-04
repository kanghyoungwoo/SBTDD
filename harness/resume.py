"""Re-enter a stopped command with its original options and fresh verification."""

from datetime import datetime, timezone
from hashlib import sha256
import time
from pathlib import Path

from .agent import run_agent, write_json
from .auto import run_auto
from .core import is_text, load_manifest, read_json, require
from .guard import check_integrity, plain_path, replace_bytes
from .spec import run_init


def latest_run(root):
    records = []
    for command in ("init", "agent", "auto", "wiki"):
        for path in (root / ".harness" / (command + "-runs")).glob("*/run.json"):
            plain_path(path)
            record = read_json(path)
            require(path == root / record["record"] and record["command"] == command,
                    f"Unexpected run record at {path}")
            records.append(record)
    require(records, "No Harness run to resume.")
    return max(records, key=lambda record: record.get("finished_at") or record["started_at"])


def insert_answer(content, answer, after):
    require(is_text(answer), "--answer needs the user's nonempty text")
    newline = "\r\n" if "\r\n" in content else "\n"
    if after is None:
        gap = "" if not content or content.endswith(newline * 2) else newline if content.endswith(newline) else newline * 2
        return content + gap + answer + newline
    lines = content.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.rstrip("\r\n").removeprefix("\ufeff") == after]
    require(is_text(after) and len(matches) == 1, "--after must match exactly one complete line in the brief")
    i = matches[0] + 1
    before = "".join(lines[:i])
    return before + ("" if before.endswith(("\n", "\r")) else newline) + answer + newline + "".join(lines[i:])


def apply_answer(root, record, target, original, answer, after):
    plain_path(target)
    receipt = (root / record["record"]).with_name("answer.json")
    plain_path(receipt)
    existing = target.read_bytes() if target.exists() else None
    current = existing if existing is not None else original
    digest = sha256(current).hexdigest()
    if receipt.exists():
        saved = read_json(receipt)
        require((answer, after, target.name) == (saved["answer"], saved["after"], saved["file"]),
                "A different answer was already recorded for this question.")
        if digest == saved["result_sha256"] and target.is_file():
            return
        require(digest == saved["source_sha256"], "The brief changed after recording the answer.")
    updated = insert_answer(current.decode("utf-8"), answer, after).encode("utf-8")
    write_json(receipt, {"question": record["question"], "answer": answer, "after": after, "file": target.name,
                         "source_sha256": digest, "result_sha256": sha256(updated).hexdigest()})
    require((target.read_bytes() if target.exists() else None) == existing, "The brief changed while recording the answer.")
    replace_bytes(target, updated)


def run_resume(root, answer=None, after=None, wait=False):
    check_integrity(root)
    record = latest_run(root)
    require(record.get("status") == "needs_input", "The latest run is not waiting for input or quota.")
    limited = record["reason"] == "usage_limit"
    if limited:
        require(answer is None and after is None, "Usage-limit resume takes no brief answer.")
        reset = record.get("retry_at")
        require(reset or not wait, "The provider supplied no reset time. Run resume when quota returns.")
        if reset:
            delay = (datetime.fromisoformat(reset) - datetime.now(timezone.utc)).total_seconds()
            if delay > 0 and not wait:
                return record
            if delay > 0:
                time.sleep(delay)
                require(latest_run(root)["record"] == record["record"], "A newer run started while waiting.")
    else:
        require(record["reason"] in ("agent_question", "qa_question", "repeated_finding", "review_scope") and is_text(record.get("question")),
                "The latest run has no pending brief question.")
        require(answer is not None and not wait, "Resume this question with --answer.")
    command = record["command"]
    timeout = record.get("timeout_seconds", 300)
    if command == "wiki":
        from .wiki import run_wiki
        return run_wiki(root, timeout)
    attempts = record.get("max_attempts", 3)
    new_project = not (root / "harness.json").exists()
    target = root / "BRIEF.md"
    original = b""
    if new_project:
        init = read_json(root / record["init_record"]) if command == "auto" else record
        require(init["command"] == "init", "The stopped run has no initialization brief.")
        source = Path(init["brief_source"])
        if source.parent == root or limited:
            target = source
        draft = (root / init["record"]).parent / "draft" / "BRIEF.md"
        plain_path(draft)
        original = draft.read_bytes()
        if not limited and source.parent != root and target.exists():
            require(target.read_bytes() == original or (root / record["record"]).with_name("answer.json").exists(),
                    "A different BRIEF.md already exists in this project.")
    else:
        manifest = load_manifest(root)
        if not limited:
            require(any(target.is_relative_to(root / path) for path in manifest["inputs"]),
                    "A brief answer requires BRIEF.md in the project inputs.")
    if not limited:
        apply_answer(root, record, target, original, answer, after)
    if command == "init":
        return run_init(root, target, timeout, settings=init.get("settings"),
                        resume_from=root / init["record"] if limited else None)
    if command == "auto":
        return run_auto(root, target if new_project else None, attempts, timeout,
                        settings=init.get("settings") if new_project else None, wiki=record.get("wiki", False),
                        jobs=record.get("jobs", 1), resume_init=root / init["record"] if new_project and limited else None)
    return run_agent(root, manifest, record["requirement"], attempts, timeout)
