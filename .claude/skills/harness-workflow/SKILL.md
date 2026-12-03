---
name: harness-workflow
description: Prepare a testable brief and operate this SDD/BDD/TDD Harness through init, agent, verification and failure diagnosis. Use for requests to start or develop a project with Harness, or explain a Harness run result.
---

Use the common Harness CLI as the source of execution evidence. This skill coordinates the
outer conversation; read the project's workflow to identify the designer and implementer. The default is Claude design/review and Codex implementation. For reversed roles or model/effort selection, use the [settings example](../../../examples/swapped-models.json) with `--environment` at init, or the existing manifest's `agent` settings. From chat, pass the user's choices with `--workflow` and `--{codex|claude}-{upper|other}-{model|effort}`, where `upper` covers the items marked (상위권장) and `other` the rest; `--interactive` needs a real terminal, so suggest it only when the user runs the command themselves. Changing models or effort later makes recorded results stale and requires new reviews.

## Establish the task

Identify the target project and whether the user wants planning, a new project, implementation,
or diagnosis of an existing run. Use existing authorization; do not repeatedly ask to execute
work the user already requested. A request for explanation alone does not authorize model runs.

Run commands from the Harness checkout containing `harness/__main__.py` (three directories
above this skill), with an absolute target path after `--root` and before the subcommand.
Read the relevant command section in [README.md](../../../README.md) when needed.

## New project

Write a UTF-8 brief from the user's stated requirements. Include concrete input/output examples,
error behavior or caller preconditions, and exclusions when known. Keep original language and
intent. Do not require a particular heading format or invent business rules to fill gaps.
Ask a focused question when an unresolved decision changes observable behavior. For example,
an ASCII output separator does not determine how non-ASCII input whitespace should behave.

The target must be empty or contain only the original brief and `.harness` history. Do not
put this skill or other setup files inside a new target before `init`.

```text
python -B -m harness --root PROJECT doctor
python -B -m harness --root PROJECT init --brief ABSOLUTE_BRIEF_PATH
```

For spec route selection, Then-to-assertion review (2), or Claude-authored acceptance modules (3),
follow the [Claude acceptance instructions](acceptance.md).

Inspect `status`, `reason`, `question`, `record` and `draft`. `ready` means every declared check
reached an unimplemented source stub; it is not completed implementation. Read the generated
BRIEF.md, SPEC.md and scenario assertions for unconfirmed assumptions before starting `agent`.
If implementation was requested and the contract matches the user intent, continue with the
returned `next_command`. With multiple requirements, process the selected IDs one at a time in
development order: `depends_on` prerequisites first, otherwise contract order. `next_command`
already selects the first of them.

## End to end

When the user wants the whole job done from a brief, run `auto` instead of `init` plus `agent`:

```text
python -B -m harness --root PROJECT doctor
python -B -m harness --root PROJECT auto --brief ABSOLUTE_BRIEF_PATH
```

`auto` runs init with the Codex spec review, every requirement through `agent`, independent
Claude QA that never sees the implementation, and a read-only Claude judgment of each QA failure
based on the brief. To keep one human checkpoint, run `init`, let the user confirm SPEC.md, then
run `auto` without `--brief`. After a stop, rerun `auto` without `--brief`; it re-verifies the
current files and continues. Never edit QA modules, discarded tests or judgments to get a pass.

If the program needs third-party packages, agree on them with the user and write an environment
file with pinned versions, then pass it with `--environment`:

```json
{"setup": [["{python}", "-m", "pip", "install", "PACKAGE==VERSION"]], "network": false}
```

Never pick or add packages the user did not approve. Enable `network` only when the user
explicitly allows Codex network access. Agent and auto rebuild `.venv` once per session.
If the program must write data inside the project, add the user-approved paths as `outputs`
(for example `"outputs": ["data"]`); tests otherwise use temporary directories.

## Existing project

```text
python -B -m harness --root PROJECT doctor
python -B -m harness --root PROJECT check
python -B -m harness --root PROJECT agent --requirement REQUIREMENT_ID
```

Use `doctor --provider codex` for a Codex-only workflow. Doctor is a local preflight; it does
not confirm remaining usage or perform a model request. Do not install tools, change models,
or log in on the user's behalf merely because doctor reports a problem.

For Claude design and review the manifest uses `agent.workflow = "claude-codex"`. Respect
`code_paths`, `test_paths` and the contract. When the contract defines `domains`, the
selected requirement's domain `code_paths` bound implementation and review. Do not edit tests, evidence or commands to obtain
a pass. Do not start simultaneous runs in the same project. Harness has no resume operation;
a new invocation starts with fresh verification of the current files.

## Read results and choose the next action

| Result or reason | Response |
| --- | --- |
| `passed` | Report the selected requirement, `project_status`, `review_status` and record path. A target pass can coexist with pre-existing unrelated failures. |
| `agent_question` | Present the question with the specific conflicting requirement; apply the user's answer to the brief/contract only within their authorized scope. |
| `red_not_observed`, `scaffold_not_red` | Compare expected, declared and observed Red IDs, `check_diagnostics` and `verification_record`. `scaffold_not_red` comes after init already returned each non-Red check to its test writer twice. Do not manufacture failing tests. |
| `scope_changed`, `contract_changed` | Show `changed_files`; review the actual diff. Do not silently restore source or weaken the allowed scope. |
| `evidence_changed` | Stop trusting history. Inspect `integrity_record`, changed evidence and preserved incident logs. Repair or quarantine affected records before removing the marker and rerunning checks. Never delete the marker just to continue. |
| `interrupted` | Inspect changes and saved phase status before a fresh run. No automatic rollback or session resume is implied. |
| `invalid_response` | One format-only repair has already been attempted. Inspect original logs and `repair/`; do not blindly repeat implementation. In init it also means a spec-review `coverage` quote or a `derived_from_brief` decision basis is not in the brief, or coverage names an unknown SCN. |
| `agent_exit`, `agent_timeout`, `verification_setup` | Read phase logs or the verification record, then use doctor for local setup issues. Do not loop on authentication, usage limits or timeouts. |
| `no_progress`, `attempt_limit`, `review_rejected` | Explain remaining failed checks or actionable review findings; do not keep extending the attempt limit without addressing the cause. |
| `spec_rejected` | Show the last spec review findings and clarify the brief with the user before a new init. |
| `qa_question` | Present the judge's question with the related brief text; after the user clarifies BRIEF.md, rerun `auto`. |
| `qa_rejected` | Show the discarded QA modules and the quoted brief sentences; QA and the brief disagreed twice, so ask the user. |
| `qa_rollback_limit`, `final_verification` | Explain the remaining QA failures and judgments; do not raise `--max-attempts` without addressing the cause. |
| `inputs_changed` | Show `changed_files` and find what changed files during the run before rerunning. |
| `environment_setup` | Show the failing setup step and its output from `.harness/setup-runs/`; fix the setup with the user, not by editing tests. |

Exit codes are 0 for success/ready, 1 for incomplete work or needed input, and 2 for errors.
`status` reports historical test evidence, not a fresh independent QA verdict. Run checks again
after editing files; previous review approval applies only to its recorded fingerprint.
