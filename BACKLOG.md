# Backlog

[AgentWorkflow](https://github.com/kanghyoungwoo/AgentWorkflow)와 라운드 운영 방식을 비교하며 정리한 추가 후보입니다(2026-12-03). 확정한 도입 순서는 1·4 → 2·3 → 5 → 6 → 7입니다. 1~7번을 구현했고, 8번은 개발 AI의 현재 brief 접근을 유지한 채 보류합니다.

## 목록 (최초 제안 순위)

| 순위 | 항목 | 내용 | 규모 |
|---|---|---|---|
| 1 | Master 인터뷰 | `init` 전에 Claude가 질문해 모호함을 줄이고 답을 BRIEF.md에 반영 | 중 |
| 2 | 검토 지적 ID + 반복 감지 | `agent` 검토 지적에 ID를 붙이고 같은 ID가 두 번 나오면 멈춤. 이후 명세 검수와 단언 검토로 확대 | 소 |
| 3 | 지적별 처리 보고 | 개발 AI가 지적 ID마다 처리 내용을 답함 | 소 |
| 4 | 사람 답변 주입 | `needs_input`에 대한 답을 다음 실행에 반영하는 경로 | 중 |
| 5 | 사용량 한도 구분과 재개 | `agent_exit`에서 사용량 한도를 따로 구분하고 한도가 풀린 뒤 이어서 실행 | 중 |
| 6 | 위키·문서화 단계 | 무엇을 왜 바꿨는지 정리하는 문서 단계 | 중 |
| 7 | 병렬 개발, 브라우저 QA | 도메인별 worktree 병렬 개발, Playwright 기반 QA | 대 |
| 8 | (결정 필요) 개발 AI에게 BRIEF.md 숨기기 | 도입 여부부터 결정 | 소 |

Linux 시그널 처리 보강은 이 목록과 별도로 보류 중입니다.

재개는 `resume`, 위키 발행은 `wiki` 또는 `auto --wiki`, 병렬 개발은 `auto --jobs N`, 브라우저 QA는 `browser_qa`로 사용합니다. 사용 예시는 [README](README.md)에 있습니다.

## 도입 전 비교 메모

### 1. Master 인터뷰

- 답은 별도 목록이 아니라 BRIEF.md 본문에 사용자의 말 그대로 넣습니다. 명세 검수의 `coverage`와 QA 판정의 `brief_quote`가 BRIEF.md 원문을 인용해 대조하기 때문입니다.
- Master가 업무 규칙을 지어내 빈칸을 채우지 않습니다. 사람이 고른 답만 넣고, 완성된 brief를 사람이 최종 확인합니다.
- 질문 기준은 명세 검수 지침(`harness/spec.py`)이 brief에서 뽑는 항목과 맞춥니다: 조건별 기대 결과, 경계값, 오류 처리, 전제 조건, 범위 제외.
- 인터뷰는 나중 질문(`init` 질문, `qa_question`)을 줄이는 것이지 없애는 것이 아닙니다. 4번과 함께 "brief를 관리하는 유일한 대화 창구"로 설계합니다.
- 출발점: `.claude/skills/harness-workflow/SKILL.md`의 "New project" 절이 이미 미결정 사항을 질문하도록 안내합니다.

### 2·3. 검토 지적 ID와 반복 감지

- 현재 `claude.py`의 검토 `findings`는 `path`, `issue`, `change`만 있고 ID가 없습니다.
- 현재 반복 감지는 코드 변경이 없을 때의 `no_progress`와 시도 한도(`attempt_limit`, `review_rejected`)뿐입니다. 코드를 조금씩 바꾸며 같은 지적을 받으면 한도까지 돕니다.
- 검토자는 이미 `previous_review`를 받으므로, 스키마에 `id`를 추가하고 "미해결 지적은 같은 ID를 다시 쓴다"는 규칙을 넣는 것으로 시작할 수 있습니다.
- 참고: `auto`는 같은 QA 검사 ID가 두 번 QA 오류로 판정되면 `qa_rejected`로 멈춥니다.

### 4. 사람 답변 주입

- 현재: 사람이 BRIEF.md나 SPEC.md를 고치고 다시 실행합니다. 입력이 바뀌어 기존 결과는 stale이 되고 재검증합니다.
- AgentWorkflow: `resume --answer`로 답하면 "Master decisions"로 작업 AI와 검수 AI 양쪽에 최우선 지시로 들어갑니다.
- Harness에서는 판정이 brief를 인용하므로, 답이 BRIEF.md에 들어가는 방식을 유지하는 쪽이 맞습니다.

### 6. 위키·문서화 단계

- AgentWorkflow: Codex(`wikiAuthor`)가 `docs/wiki`에 무엇을 왜 바꿨는지 쓰고 Claude(`wikiReviewer`)가 승인합니다. G8이 위키 폴더 밖 변경을 막고, `run --mode wiki`로 따로 실행할 수 있습니다.
- 현재 Harness: SPEC.md는 목표(무엇이 되어야 하는가), `harness.json`은 기계용 계약, `.harness/`는 흩어진 증거입니다. 이를 사람이 읽는 결과 요약으로 엮는 단계가 없습니다.
- 설계 방향:
  - 증거에서 씁니다. 작성자에게 코드만이 아니라 `.harness/` 기록(요구사항별 상태, 검토 지적과 처리, QA 판정, 폐기된 QA)을 줍니다.
  - 주장을 기계로 확인합니다. 위키에 적은 REQ·SCN·CHK ID가 실제로 있고 지금 `passed`인지 Harness가 대조합니다(brief 인용 확인과 같은 방식).
  - 위키 경로는 `inputs` 밖에 둡니다. `inputs`에 넣으면 문서만 고쳐도 모든 결과가 `stale`이 됩니다.
  - `qa_verified` 이후, 최종 지문 F가 확정된 뒤에 씁니다.
  - git이 없어도 되도록, 변경 내역은 `agent` 승인 때 저장한 파일 사본(`review_inputs`)과 최종 상태의 diff로 만듭니다. `auto`의 최종 검토가 이미 이 방식으로 diff를 만듭니다.
- 담을 내용 (우선순위): 위키는 새 정보를 만드는 단계가 아니라 `.harness/`에 쌓인 이력을 엮는 단계로 봅니다.
  1. 결정 기록(ADR): SPEC.md "설계 결정" 표(근거 인용 포함), 반려된 이전 명세와 검수 지적, `agent` 검토 지적, QA 판정의 brief 인용을 모아 "상황 · 선택 · 근거 · 검증 검사 ID"로 정리합니다.
  2. 결함 회고: 구현 결함 판정과 brief 인용, 롤백 후 `agent` 재실행과 diff, 재발 방지책으로 등록된 `CHK-QA-NNN`을 묶습니다. QA 오류로 폐기된 테스트는 "오해하기 쉬운 지점"으로 남깁니다.
  3. 실행 통계: 실행별 모델·effort·배치, 명세 검수 라운드 수, 구현 시도 횟수, 롤백 횟수, 멈춘 이유를 모아 모델·배치 선택의 근거로 씁니다.
  4. (작게) 사람용 README: 목적(BRIEF.md), 실행 방법, 폴더 구조를 AI 없이 결정적으로 생성합니다.
- 담지 않을 내용: 용어집, 공개 API·오류 규약, 테스트 전략은 SPEC.md에 이미 있고 `inputs`로 추적됩니다. 위키에 사본을 두면 stale 보호를 받지 못하므로 복사하지 않고 링크만 겁니다. 배포 런북과 브랜치·PR 절차는 Harness 범위 밖입니다.
- 개발 규칙(도메인 간 공개 API만 사용, 파일 경로는 인자로, skip 금지 등)은 지금 AI 프롬프트 안에만 있습니다. 사람이 읽을 요약이 필요하면 위키가 아니라 저장소 문서로 둡니다.

### 8. 개발 AI에게 BRIEF.md 숨기기

- AgentWorkflow는 개발 AI에게 할 일 목록만 주어 기획의 빈틈을 드러냅니다.
- Harness는 명세 검수의 원문 인용 대조로 같은 빈틈을 개발 전에 찾습니다. 대신 개발 AI가 brief를 근거로 명세에 없는 동작을 추가하는 것은 지금 Claude 검토만 막습니다.
