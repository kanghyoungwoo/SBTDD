"""Choose a CLI by workflow and keep phase contracts independent of the CLI."""
from copy import deepcopy
import json
import re

WRITE_PHASES = {"scaffold", "tests", "implement"}
CLAUDE_CODEX_MODELS = {
    "claude": {"model": "claude-opus-5-5", "effort": "high"},
    "codex": {"model": "gpt-6.2-astra", "effort": "medium"},
}
# Start-screen items of the designer and the implementer roles. "upper" marks phases whose
# mistakes no later phase catches; each tier takes its own model and effort.
ROLE_ITEMS = (
    (("명세", "upper", ("spec",)), ("인수 테스트", "upper", ("acceptance_author",)),
     ("단언 검토", "upper", ("assertion_review",)), ("설계", "other", ("design",)),
     ("리뷰", "upper", ("review",)), ("QA", "upper", ("qa", "qa_judge"))),
    (("명세 검수", "upper", ("spec_review",)), ("인수 테스트 검토", "upper", ("acceptance_review",)),
     ("테스트", "other", ("scaffold", "tests")), ("구현", "other", ("implement",))),
)
ASSIGNMENT = {phase: (role, tier) for role, items in enumerate(ROLE_ITEMS)
              for _, tier, phases in items for phase in phases}


ASSIGNMENT.update(wiki_author=(1, "other"), wiki_review=(0, "upper"))


def model_defaults(workflow, provider):
    return CLAUDE_CODEX_MODELS[provider] if workflow == "claude-codex" else {}


def selection(settings, phase):
    role, tier = ASSIGNMENT[phase]
    workflow = settings.get("workflow")
    provider = (("codex", "claude") if workflow == "codex-claude" else ("claude", "codex"))[role]
    options = settings.get("models", {}).get(provider, {}).get(tier, {})
    return {"provider": provider, **model_defaults(workflow, provider), **options}


def observed_settings(provider, directory):
    observed = {"models": [], "effort": None}
    if provider == "codex":
        path = directory / "stderr.log"
        if path.is_file():
            with path.open(encoding="utf-8", errors="replace") as stream:
                header = re.search(r"(?ms)^OpenAI Codex[^\n]*\n-+\n(.*?)^-+\s*$", stream.read(16384))
            if header:
                values = dict(re.findall(r"(?m)^(model|reasoning effort):[ \t]*(\S[^\n]*)$", header[1]))
                if values.get("model"):
                    observed["models"] = [values["model"].strip()]
                observed["effort"] = values.get("reasoning effort")
    else:
        path = directory / "stdout.log"
        if path.is_file():
            try:
                envelope = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                return observed
            if isinstance(envelope, dict) and envelope.get("type") == "result":
                usage = envelope.get("modelUsage")
                if isinstance(usage, dict):
                    observed["models"] = sorted(usage)
                effort = envelope.get("effort")
                if isinstance(effort, str):
                    observed["effort"] = effort
    return observed


def phase_contract(phase, provider, context=None):
    if phase in WRITE_PHASES:
        from . import agent
        review = (context or {}).get("review") or {}
        if phase == "implement" and review.get("verdict") == "changes_requested":
            prompt = agent.INSTRUCTIONS + ("Report each open finding ID exactly once in resolutions. "
                                           "Describe what changed or why it remains unresolved.")
            return prompt, agent.REWORK_SCHEMA, lambda v: agent.validate_rework(v, review["findings"])
        prompt = agent.SCAFFOLD_INSTRUCTIONS if phase == "scaffold" else agent.INSTRUCTIONS
        return prompt, agent.RESPONSE_SCHEMA, agent.validate_response
    if phase == "spec_review":
        from . import spec
        return spec.SPEC_REVIEW_INSTRUCTIONS, spec.SPEC_REVIEW_SCHEMA, spec.validate_spec_review
    if phase == "spec":
        from . import spec
        prompt, schema = spec.SPEC_INSTRUCTIONS, spec.SPEC_SCHEMA
        if provider == "codex":
            # Strict structured outputs require every property to be required.
            schema = deepcopy(schema)
            schema["properties"]["requirements"]["items"]["required"].append("depends_on")
            prompt = prompt.replace("Omit depends_on otherwise", "Use an empty depends_on array otherwise")
        return prompt, schema, spec.validate_spec
    if phase in ("acceptance_author", "assertion_review", "acceptance_review"):
        from .acceptance import PHASES
        return PHASES[phase]
    if phase in ("wiki_author", "wiki_review"):
        from .wiki import PHASES
        return PHASES[phase]
    if phase in ("qa", "qa_judge"):
        from .auto import PHASES
        return PHASES[phase]
    from . import claude
    if phase == "design":
        return claude.INSTRUCTIONS, claude.DESIGN_SCHEMA, claude.validate_design
    if phase == "review":
        return claude.INSTRUCTIONS, claude.REVIEW_SCHEMA, claude.validate_review
    raise ValueError(f"Unknown AI phase: {phase}")
