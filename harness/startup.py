"""Collect human-selected model settings before creating a project or invoking a CLI."""

import sys

from .core import EFFORTS, TIERS, HarnessError, read_settings_file, require, validate_models
from .providers import ROLE_ITEMS, model_defaults


WORKFLOWS = ("claude-codex", "codex-claude")
ROLES = tuple("·".join(name + ("(상위권장)" if tier == "upper" else "") for name, tier, _ in items) + " 담당"
              for items in ROLE_ITEMS)
TIER_NAMES = {"upper": "상위권장 항목", "other": "그 외 항목"}
NAMES = {"claude": "Claude", "codex": "Codex"}
# Claude Code accepts these aliases; Codex takes model IDs only.
MODEL_PROMPTS = {"claude": "모델 ID 또는 별칭 (예: opus, sonnet, haiku)", "codex": "모델 ID"}


def add_startup_options(parser):
    parser.add_argument("--interactive", action="store_true", help="select workflow and models in a terminal")
    parser.add_argument("--workflow", choices=WORKFLOWS)
    for provider, efforts in EFFORTS.items():
        for tier in TIERS:
            parser.add_argument(f"--{provider}-{tier}-model", metavar="MODEL")
            parser.add_argument(f"--{provider}-{tier}-effort", choices=efforts)


def ask(prompt):
    print(prompt, end=" ", file=sys.stderr, flush=True)
    try:
        return input().strip()
    except (EOFError, KeyboardInterrupt):
        raise HarnessError("Start cancelled.") from None


def interactive_options():
    require(sys.stdin.isatty() and sys.stderr.isatty() and sys.stdout.isatty(),
            "--interactive requires a terminal; use model flags in chat or automation")
    while True:
        choice = ask(f"[1] Claude {ROLES[0]} / Codex {ROLES[1]}\n"
                     f"[2] Codex {ROLES[0]} / Claude {ROLES[1]}\n배치 선택 [Enter=1]")
        if choice not in ("", "1", "2"):
            print("1 또는 2를 입력하세요 (Enter=1)", file=sys.stderr)
            continue
        workflow = "codex-claude" if choice == "2" else "claude-codex"
        models = {}
        summary = []
        for provider, role, items in zip(workflow.split("-"), ROLES, ROLE_ITEMS):
            defaults = model_defaults(workflow, provider)
            model_default = defaults.get("model", "CLI 기본값")
            effort_default = defaults.get("effort", "CLI 기본값")
            print(f"\n{NAMES[provider]} — {role}", file=sys.stderr)
            for tier in TIERS:
                names = "·".join(name for name, item_tier, _ in items if item_tier == tier)
                print(f"{TIER_NAMES[tier]} — {names}", file=sys.stderr)
                while True:
                    model = ask(f"{MODEL_PROMPTS[provider]} [Enter={model_default}]")
                    if not model.startswith("-"):
                        break
                    print("모델 ID는 '-'로 시작할 수 없습니다", file=sys.stderr)
                while True:
                    effort = ask(f"effort ({', '.join(EFFORTS[provider])}) [Enter={effort_default}]")
                    if not effort or effort in EFFORTS[provider]:
                        break
                    print(f"지원하지 않는 effort입니다: {effort}", file=sys.stderr)
                options = {k: v for k, v in (("model", model), ("effort", effort)) if v}
                if options:
                    models.setdefault(provider, {})[tier] = options
                summary.append(f"{NAMES[provider]} {TIER_NAMES[tier]} ({names}) — "
                               f"{model or model_default} / {effort or effort_default}")
        validate_models(models)
        print("\n" + "\n".join(summary), file=sys.stderr)
        while True:
            action = ask("[Enter] 시작  [1] 다시 선택  [Q] 취소").lower()
            if not action:
                return workflow, models
            if action == "q":
                raise HarnessError("Start cancelled.")
            if action == "1":
                break
            print("Enter, 1, Q 중 하나를 입력하세요", file=sys.stderr)


def startup_options(args):
    models = {}
    for provider in EFFORTS:
        for tier in TIERS:
            options = {key: getattr(args, f"{provider}_{tier}_{key}") for key in ("model", "effort")
                       if getattr(args, f"{provider}_{tier}_{key}") is not None}
            if options:
                models.setdefault(provider, {})[tier] = options
    workflow = args.workflow
    if not (workflow or models or args.interactive):
        return {}
    require(args.brief is not None, "Startup options for auto require --brief")
    settings = read_settings_file(args.environment) if args.environment else {}
    if args.interactive:
        require(not (workflow or models or "workflow" in settings or settings.get("models")),
                "--interactive supplies workflow and models; remove those file settings and flags")
        workflow, models = interactive_options()
    if workflow:
        require("workflow" not in settings, "Duplicate setting: workflow")
        settings["workflow"] = workflow
    validate_models(models)
    for provider, tiers in models.items():
        for tier, options in tiers.items():
            existing = settings.setdefault("models", {}).setdefault(provider, {}).setdefault(tier, {})
            for key, value in options.items():
                require(key not in existing, f"Duplicate setting: models.{provider}.{tier}.{key}")
                existing[key] = value
    return {"settings": settings}
