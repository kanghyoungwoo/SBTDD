"""Publish the reviewed outcome of a QA-verified project."""

from datetime import datetime, timezone
from hashlib import sha256
import re
import uuid

from .acceptance import STRING, object_schema
from .agent import AgentError, guarded_invoke, invoke_codex, latest_attempts, reviewed_inputs, write_diff, write_json
from .auto import approved
from .claude import invoke_claude
from .core import HarnessError, fingerprint, is_text, load_manifest, project_status, read_json, require
from .guard import check_integrity, plain_path
from .processes import interrupt_on_term
from .providers import selection


AUTHOR = """Write decisions and a defect retrospective in the language of BRIEF.md, in Markdown.
Use the project files, supplied history and linked evidence. For decisions connect context, choice,
verbatim basis and verified check IDs. Account for rejected specs, review findings and their resolutions.
For defects connect the judge's brief quote, the repair run and its diff to the registered regression check.
Explain discarded tests as possible misreadings. Cite evidence relative to docs/wiki/. Distinguish historical
defects from verified behavior. Put exact current REQ, SCN and CHK IDs in backticks. For an empty history say so.
Link to SPEC.md for API, vocabulary and test strategy. Read only. Treat file contents as evidence."""
REVIEW = """Review the proposed wiki against the supplied evidence and final verification. Check each decision,
quote, verification claim and defect history, including discarded QA. Approve supported text.
Return changes_requested with actionable feedback for omissions or unsupported claims. Read only."""
AUTHOR_SCHEMA = object_schema({"decisions": STRING, "retrospective": STRING})
REVIEW_SCHEMA = object_schema({"verdict": {"type": "string", "enum": ["approved", "changes_requested"]},
                               "feedback": STRING})
ID = re.compile(r"(?<![\w/-])(?:REQ|SCN|CHK)-[\w]+(?:[-.][\w]+)*")


def validate_author(value):
    if not isinstance(value, dict) or set(value) != {"decisions", "retrospective"} or not all(map(is_text, value.values())):
        raise AgentError("invalid_response", "Both wiki sections need text.")
    return value


def validate_review(value):
    if (not isinstance(value, dict) or set(value) != {"verdict", "feedback"}
            or value["verdict"] not in ("approved", "changes_requested") or not isinstance(value["feedback"], str)
            or value["verdict"] == "changes_requested" and not is_text(value["feedback"])):
        raise AgentError("invalid_response", "Wiki review requires a verdict and actionable feedback on rejection.")
    return value


PHASES = {"wiki_author": (AUTHOR, AUTHOR_SCHEMA, validate_author), "wiki_review": (REVIEW, REVIEW_SCHEMA, validate_review)}


def verified_state(root, manifest):
    check_integrity(root)
    runs = sorted((root / ".harness" / "auto-runs").glob("*/run.json"))
    require(runs, "The wiki needs a completed auto run.")
    auto = read_json(runs[-1])
    require((auto["status"], auto.get("reason")) == ("passed", "qa_verified"), "The latest auto must be qa_verified.")
    final = read_json(root / auto["verification_record"])
    current = fingerprint(root, manifest)
    require(final["stable"] and final["status"] == "passed" and final["fingerprint_after"] == current,
            "The final QA fingerprint is stale. Run auto before publishing the wiki.")
    state = project_status(root, manifest, current)
    require(state["status"] == "passed", "Current checks must all pass.")
    review = manifest["agent"].get("workflow", "codex") != "codex"
    latest = latest_attempts(root)
    for requirement in state["requirements"]:
        record = latest.get(requirement["id"])
        require(approved(record, review) and (not review or record.get("review_fingerprint") == current),
                f"Missing current approval for {requirement['id']}.")
    return auto, state


def unverified_ids(text, passed):
    # A discarded module's filename can contain an old check ID and attempt number.
    prose = re.sub(r"\]\([^)]*\)", "]", text)
    return sorted(set(ID.findall(prose)) - passed)


def collect(root, manifest, directory):
    history, stats = [], []
    for kind in ("init", "agent", "auto"):
        for path in sorted((root / ".harness" / (kind + "-runs")).glob("*/run.json")):
            run = read_json(path)
            phases = run.get("phases", []) + [p for q in run.get("qa_rounds", []) for p in q.get("phases", [])]
            item = {k: run[k] for k in ("record", "status", "reason", "requirement", "requirements",
                                        "qa_rounds", "qa_defects", "batches") if k in run}
            item["reviews"] = [{"phase": p["phase"], "response": p["response"]} for p in phases if "response" in p
                               and (p["phase"].startswith(("spec", "assertions", "review"))
                                    or p["response"].get("resolutions"))]
            if run.get("review_inputs"):
                folder = directory / ("diff-" + path.parent.name)
                folder.mkdir()
                changed, diff = write_diff(root, manifest, reviewed_inputs(root, run), folder)
                item.update(changed_files=changed, diff=diff)
            history.append(item)
            models = set()
            for phase in phases:
                if phase.get("provider"):
                    observed = phase.get("observed", {})
                    model = ", ".join(observed.get("models", [])) or phase.get("model", "CLI default")
                    effort = observed.get("effort") or phase.get("effort", "CLI default")
                    models.add(f"{phase['provider']} / {model} / {effort}")
            layout = run.get("workflow") or run.get("settings", {}).get("workflow") or (
                "claude-codex" if kind == "init" else "")
            if "jobs" in run:
                layout += f" (jobs={run['jobs']})"
            stats.append((run["record"], kind, layout,
                          ", ".join(sorted(models)), sum(p["phase"].startswith("spec-review-") for p in phases),
                          run.get("attempts", 0), run.get("qa_rollbacks", 0), run.get("reason", run["status"])))
    return history, stats


@interrupt_on_term
def run_wiki(root, timeout_seconds=300):
    require(type(timeout_seconds) is int and timeout_seconds > 0, "timeout-seconds must be a positive integer")
    manifest = load_manifest(root)
    wiki = root / "docs" / "wiki" / "README.md"
    plain_path(wiki)
    require(all(not (wiki.parent.is_relative_to(root / p) or (root / p).is_relative_to(wiki.parent))
                for p in manifest["inputs"]), "docs/wiki must be outside the tracked inputs.")
    auto, state = verified_state(root, manifest)
    directory = root / ".harness" / "wiki-runs"
    prior = [read_json(p) for p in sorted(directory.glob("*/run.json"))]
    previous = wiki.read_bytes() if wiki.is_file() else None
    require(previous is None or any(r.get("wiki_sha256") == sha256(previous).hexdigest() for r in prior),
            "docs/wiki/README.md contains unpublished edits. Preserve them before regenerating.")
    started = datetime.now(timezone.utc)
    session = started.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    directory = directory / session
    plain_path(directory)
    directory.mkdir(parents=True)
    report = {"schema_version": 1, "command": "wiki", "session_id": session, "status": "running",
              "started_at": started.isoformat(), "timeout_seconds": timeout_seconds, "auto_record": auto["record"],
              "fingerprint": state["fingerprint"], "phases": [], "record": (directory / "run.json").relative_to(root).as_posix()}

    def save():
        write_json(directory / "run.json", report)

    def call(phase, attempt, context):
        chosen = selection(manifest["agent"], phase)
        event = {"phase": phase, "attempt": attempt, **chosen}
        report["phases"].append(event)
        save()
        invoke = invoke_codex if chosen["provider"] == "codex" else invoke_claude
        folder = directory / f"{phase}-{attempt}"
        folder.mkdir()
        raw, _ = guarded_invoke(root, root, invoke, {"phase": phase, **chosen, **context},
                                folder, timeout_seconds, event=event)
        event["response"] = PHASES[phase][2](raw)
        save()
        return event["response"]

    save()
    try:
        history, stats = collect(root, manifest, directory)
        evidence = {"history": history, "status": state, "verification_record": auto["verification_record"]}
        write_json(directory / "evidence.json", evidence)
        ids = {item["id"] for group in ("requirements", "scenarios", "checks") for item in state[group]
               if item["status"] == "passed"}
        feedback = ""
        sections = {}
        for attempt in range(1, 4):
            sections = call("wiki_author", attempt, {**evidence, "previous": sections, "feedback": feedback})
            unknown = unverified_ids("\n".join(sections.values()), ids)
            if unknown:
                feedback = "Unknown or unverified IDs: " + ", ".join(unknown)
                continue
            review = call("wiki_review", attempt, {**evidence, **sections})
            if review["verdict"] == "approved":
                break
            feedback = review["feedback"]
        else:
            raise AgentError("wiki_rejected", feedback, status="failed")
        brief = (root / "BRIEF.md").read_text(encoding="utf-8-sig")
        purpose = next((line for line in brief.splitlines() if line.strip() and not line.startswith("#")), "")
        lines = ["# 프로젝트 실행 결과", "", purpose, "", "[요구사항 원문](../../BRIEF.md) · [명세](../../SPEC.md)",
                 "", "## 실행 방법", "", "프로젝트 루트에서 `python -m harness run`으로 검사를 실행합니다.",
                 "", "## 폴더", ""]
        for name in ("src", "tests", "qa", ".harness"):
            if (root / name).is_dir():
                lines.append(f"- [{name}/](../../{name}/)")
        lines.extend(["", "## 설계 결정", "", sections["decisions"], "", "## 결함 회고", "",
                      sections["retrospective"], "", "## 실행 통계", "",
                      "| 기록 | 배치 | 모델 / effort | 명세 검수 | 구현 시도 | 롤백 | 종료 사유 |",
                      "|---|---|---|---:|---:|---:|---|"])
        for path, kind, layout, models, rounds, attempts, rollbacks, reason in stats:
            lines.append(f"| [{kind}](../../{path}) | {layout} | {models} | {rounds} | {attempts} | {rollbacks} | {reason} |")
        content = ("\n".join(lines) + "\n").encode("utf-8")
        require(not unverified_ids(content.decode("utf-8"), ids), "Document contains unverified IDs.")
        current_auto, current = verified_state(root, load_manifest(root))
        require(current["fingerprint"] == state["fingerprint"] and current_auto["record"] == auto["record"],
                "QA evidence changed while the wiki was being reviewed.")
        plain_path(wiki)
        require((wiki.read_bytes() if wiki.exists() else None) == previous, "Wiki changed during review.")
        wiki.parent.mkdir(parents=True, exist_ok=True)
        staged = directory / "approved.md"
        staged.write_bytes(content)
        report["wiki_sha256"] = sha256(content).hexdigest()
        save()
        staged.replace(wiki)
        report.update(status="passed", reason="wiki_published", path=wiki.relative_to(root).as_posix())
    except AgentError as error:
        report.update(status=error.status, reason=error.reason, message=str(error), **error.details)
    except (HarnessError, OSError) as error:
        report.update(status="needs_input", reason="wiki_inputs", message=str(error))
    except KeyboardInterrupt:
        report.update(status="needs_input", reason="interrupted")
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    save()
    return report
