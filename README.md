# SDD · BDD · TDD Harness

**명세에서 비즈니스 시나리오, 테스트, 구현, 검토까지 연결하는 개발 하네스입니다.**

기본 설정에서는 Claude가 설계·검토하고 Codex가 코드를 구현합니다. 두 역할을 교환하고 각 CLI의 모델과 추론 강도를 지정할 수 있습니다. 공통 검증 CLI가 테스트를 직접 실행하고, 어떤 요구사항을 어떤 검사로 확인했는지 실행 증거를 남깁니다. AI 없이 검증 CLI만 사용할 수도 있습니다.

> An SDD/BDD/TDD development harness with traceable specifications, automated verification, Claude design and review, and Codex implementation.

## 어떤 문제를 해결하나요?

AI가 코드를 작성한 뒤에도 확인해야 할 것이 있습니다. 원래 요구사항을 구현했는지, 테스트가 실제 비즈니스 동작을 검증하는지, 기존 기능을 깨뜨리지 않았는지입니다.

Harness는 세 가지 개발 방식을 연결해 이 확인 과정을 명시적으로 만듭니다.

| 계층 | 책임 | 주요 산출물 |
| --- | --- | --- |
| DDD — 도메인 주도 설계 (선택) | 도메인 경계와 도메인별 코드 범위를 정의 | 도메인 ID, 도메인별 `code_paths` |
| SDD — 명세 중심 개발 | 구현할 요구사항과 설계·범위를 정의 | `BRIEF.md`, `SPEC.md`, 요구사항 ID |
| BDD — 행위 중심 개발 | 관찰 가능한 비즈니스 동작을 구체화 | Given / When / Then 시나리오 |
| TDD — 테스트 주도 개발 | 실패 확인 → 최소 구현 → 통과·회귀 확인 | 테스트 코드와 실제 실행 기록 |

`harness.json`은 **(도메인 →) 요구사항 → 시나리오 → 검사 명령**을 연결하는 실행 가능한 계약입니다. 개발자와 AI 실행기가 같은 CLI와 JSON 결과를 사용합니다.

## 주요 기능

- 도메인·요구사항·시나리오·acceptance 검사 사이의 참조와 누락 검증
- 요구사항이 속한 도메인의 코드 경로로 AI 구현·검토 범위 제한
- 검사별 종료 코드, 출력, 실행 시간과 실패 원인 저장
- 입력 파일의 해시를 비교해 이전 결과가 오래되었는지 확인
- 자연어 요구사항으로 빈 Python 프로젝트의 명세·BDD·API 뼈대·테스트 생성
- Claude 설계 → Codex 테스트·구현 → CLI 검증 → Claude 검토 실행
- Codex가 brief 기준으로 명세를 읽기 전용 검수하고, 승인될 때까지 Claude가 보완
- `auto`: brief 하나로 모든 요구사항 개발 → 구현을 보지 않는 독립 QA → Claude 읽기 전용 판정까지 실행
- 수정 범위와 증거 변경 감지, 제한된 구현 재시도, 중단 사유 기록
- CLI·로그인·프로젝트 환경을 확인하는 `doctor`와 Claude Code용 워크플로 스킬

## 준비 사항

| 사용 방식 | 필요한 환경 |
| --- | --- |
| `check`, `run`, `status` | Python 3.11 이상, 프로젝트 검사 명령에 필요한 도구 |
| `agent`의 `codex` 흐름 | 위 환경 + 설치·로그인된 Codex CLI |
| `init`, `auto`, `agent`의 두 모델 협업 흐름 | 위 환경 + 설치·로그인된 Claude CLI |

Harness의 Python 런타임 의존성은 표준 라이브러리뿐입니다. AI 실행기는 설치된 CLI의 로그인과 모델 설정을 사용합니다. 실제 모델 호출은 해당 계정의 사용량을 소모합니다.

저장소를 내려받은 뒤 **저장소 루트에서** 아래 명령을 실행합니다. 가상환경은 선택 사항입니다.

```powershell
python --version
python -m harness --help
```

다른 디렉터리에서도 사용하려면 선택적으로 로컬 패키지를 설치할 수 있습니다.

```powershell
python -m pip install -e .
harness --help
```

## 빠른 시작: AI 없이 예제 검증하기

기본 검증 기능은 AI CLI나 로그인 없이 실행할 수 있습니다.

```powershell
python -B -m harness --root examples/inventory check
python -B -m harness --root examples/inventory run
python -B -m harness --root examples/inventory status
```

재고 예제는 재고 부족 예약 거절, 정상 예약, 재고가 정확히 소진되는 경계 조건을 검사합니다. 순서대로 계약의 `valid`, 실행의 `passed`, 현재 상태의 `passed`를 확인할 수 있습니다.

`inventory.py`를 변경하고 `status`를 다시 실행하면 이전 결과가 `stale`로 바뀝니다. `run`을 다시 실행하면 현재 파일에 대한 검증 기록을 만듭니다.

> `--root`는 항상 하위 명령 **앞에** 둡니다. 예: `harness --root PROJECT run`.

## 새 프로젝트: 자연어 요구사항에서 시작하기

### 1. 환경 확인

CLI를 설치하고 각 도구의 로그인 절차를 완료합니다.

```powershell
codex login
claude auth login
python -B -m harness doctor
```

`doctor`는 Python, CLI 경로·버전·로그인 상태, 프로젝트 접근 가능 여부, 존재하는 계약과 증거 무결성 표시를 확인합니다. 기존 `harness.json`이 없어도 사용할 수 있습니다. 모델 호출이나 잔여 사용량 확인은 수행하지 않습니다.

Codex만 사용할 때는 `doctor --provider codex`, Claude만 확인할 때는 `doctor --provider claude`를 사용합니다.

### 2. 요구사항 작성 및 초기화

UTF-8 텍스트 파일에 원하는 기능, 구체적인 입력·출력 예, 오류 처리 또는 호출자 사전조건, 제외 범위를 작성합니다. [예제 요구사항](examples/new_project_brief.md)을 참고할 수 있습니다.

```powershell
python -B -m harness --root ../NewProject init --brief examples/new_project_brief.md
```

`--brief`의 상대 경로는 명령을 실행한 디렉터리 기준입니다. 대상 프로젝트는 아직 없거나, 원본 요구 파일 하나와 `.harness` 이력을 제외하고 비어 있어야 합니다. 가상환경이나 Git 저장소를 만들기 전의 빈 대상 폴더를 사용합니다.

### 역할 교환과 모델 선택

새 프로젝트에서는 사람이 작성한 설정 파일을 `init` 또는 `auto --brief`의 `--environment`에 전달합니다. 기존 프로젝트에서는 `harness.json`의 `agent` 안에 같은 `workflow`와 `models`를 지정합니다. 이후 `agent`와 `auto`는 저장된 설정을 읽습니다.

| 담당 작업 | 기본 `claude-codex` | 반대 `codex-claude` |
|---|---|---|
| 명세·분기 제안, 2번 단언 검토, 3번 인수 테스트 작성, 개발 설계·구현 검토, 독립 QA 작성·판정 | Claude | Codex |
| 명세 검수·분기 확정, 3번 인수 테스트 검토, 스텁·2번 테스트 작성 및 수정, 개발 테스트·구현 | Codex | Claude |

각 CLI의 모델과 effort는 화면에서 (상위권장)으로 표시된 `upper` 항목과 나머지 `other` 항목에 따로 지정합니다. `upper`는 명세·인수 테스트·단언 검토·리뷰·QA 작성과 판정·명세 검수·인수 테스트 검토이고, `other`는 설계·스텁·테스트·구현입니다. [반대 배치 설정 예시](examples/swapped-models.json)는 Codex의 `upper`에 `gpt-6.2-astra`와 `high`, `other`에 `gpt-6.2-sol`과 `medium`을, Claude의 `upper`에 `opus`, `other`에 `sonnet`을 모두 `high`로 지정합니다. 2번 배치에서 생략한 값은 해당 CLI의 기본 설정을 따릅니다. Claude의 `opus`, `sonnet` 별칭은 최신 버전을 가리키지만 Codex는 모델 ID만 받으므로 새 버전이 나오면 ID를 직접 바꿔야 합니다. 계정에서 사용 가능한 모델 ID나 별칭과 그 모델이 지원하는 effort를 사용하세요. 예시를 실행하려면:

~~~powershell
python -B -m harness --root PROJECT auto --brief BRIEF_PATH --environment examples/swapped-models.json
~~~

터미널에서는 `--interactive`로 배치와 각 CLI의 모델·effort를 화면에서 고를 수 있습니다. 채팅이나 자동화에서는 같은 값을 `--workflow`와 `--{codex|claude}-{upper|other}-{model|effort}` 형태의 플래그(예: `--claude-upper-model opus`)로 넘깁니다. 배치를 생략하면 1번 `claude-codex`를 사용합니다. 1번 배치의 `upper`와 `other` 모두 생략한 모델과 effort에 Harness 기본값을 적용합니다. Claude는 `claude-opus-5-5`와 `high`, Codex는 `gpt-6.2-astra`와 `medium`입니다. 모델과 effort는 각각 지정한 값이 우선합니다.

~~~powershell
python -B -m harness --root PROJECT init --brief BRIEF_PATH --interactive
~~~

화면의 (상위권장)은 실수를 뒤 단계가 잡아내지 못하는 작업입니다. 명세·인수 테스트·리뷰·QA 판정은 합격 기준을 만들고, 명세 검수는 그 기준의 결함을 찾는 마지막 단계이므로 상위 모델이나 높은 effort를 권장합니다. 테스트·구현은 검사가 결과를 확인하고 재시도하므로 낮은 설정도 쓸 수 있습니다.

직접 지정한 값은 `harness.json`의 `agent`에 저장되어 지문에 포함됩니다. 나중에 모델이나 effort를 바꾸면 기존 검사 결과는 stale이 되고 리뷰 승인도 다시 받아야 합니다.

이하 단계 설명과 다이어그램은 기본 배치를 기준으로 합니다. 두 배치 모두 공통 CLI가 Red·Green을 검증합니다.

초기화는 다음 순서로 진행합니다.

1. Claude가 도메인 경계·용어집, 요구사항·설계·Given/When/Then을 구조화합니다. 도메인마다 `src/<패키지>` 코드 경로를 정하고, 요구사항마다 인수 테스트 방식(2번·3번)과 선택 이유를 적습니다. brief에 그대로 적히지 않은 결정은 "brief에서 도출"(원문 인용 필요)과 "API 표현 선택"으로 나눠 기록하고, brief가 열어 둔 업무 결정은 질문으로 반환합니다.
2. Harness가 `BRIEF.md`, `SPEC.md`, `harness.json`과 시나리오별 검사 명령을 만듭니다.
3. Codex가 brief와 대조해 명세를 읽기 전용으로 검수하고, 승인 시 각 요구사항의 방식을 확정합니다. 수정 요청이면 Claude가 지적을 반영해 다시 작성하고, 3라운드 안에 승인되지 않으면 `spec_rejected`로 멈춥니다. brief 자체가 모호하면 질문을 반환합니다. 검수자는 brief에서 뽑은 기대 결과와 전제·범위 제외 문장을 원문 그대로 인용해 대응 시나리오와 함께 반환합니다. 하네스가 인용이 실제로 brief에 있는지 확인하고(공백 무시, 8자 이상), 승인된 표를 SPEC.md의 "원본 요구 추적"에 넣습니다.
4. 2번이면 Codex가 테스트를 작성하고 Claude가 Then의 각 결과와 단언 줄을 대조합니다. 지적이 남으면 Codex가 해당 파일을 수정합니다. 3번이면 Claude가 승인된 명세로 인수 테스트를 작성합니다. 두 방식 모두 Codex가 공개 API 스텁을 만듭니다. [Claude 작업 지침서](.claude/skills/harness-workflow/acceptance.md)
5. 공통 CLI가 초안을 검사하고, 모든 시나리오의 테스트가 자기 도메인 코드의 `NotImplementedError` 때문에 실패하는지 확인합니다. Red가 아닌 검사는 그 테스트를 쓴 쪽(2번은 Codex, 3번은 Claude)에 검사 출력을 돌려주어 최대 두 번 고치게 하고, 그래도 Red가 아니면 `scaffold_not_red`로 멈춥니다.
6. 조건을 충족한 파일을 대상에 배치하고 `ready`를 반환합니다.

**`ready`는 구현 준비 완료입니다. 이 시점의 테스트는 의도적으로 실패합니다.** 빈 테스트, import 오류, 테스트 본문의 인위적인 실패, 이미 통과하는 구현은 유효한 초기 Red로 인정하지 않습니다.

생성되는 프로젝트 구조는 다음과 같습니다.

```text
NewProject/
├── BRIEF.md        # 원본 요구사항 사본
├── SPEC.md         # 설계·요구사항·비즈니스 시나리오
├── harness.json    # 추적 관계·검사 명령·AI 수정 범위
├── src/<도메인>/   # 도메인별 미구현 API 뼈대
├── tests/          # 시나리오별 테스트
└── .harness/       # 초안·실행 기록·AI 응답과 로그
```

### 3. 명세 확인 후 구현 실행

생성된 명세와 시나리오가 원래 요구를 반영했는지 확인한 뒤 실행합니다.

```powershell
python -B -m harness --root ../NewProject agent
python -B -m harness --root ../NewProject status
```

`init`은 구현을 자동 시작하지 않습니다. 응답의 `next_command`는 개발 순서상 첫 요구사항을 명시적으로 선택하는 실행 명령입니다. `depends_on`이 있으면 선행 요구사항이 먼저입니다. 요구사항이 여러 개라면 `agent --requirement ID`로 하나씩 처리합니다.

질문이 반환되면 `question`, `message`, `draft`를 확인하고 요구사항을 보완합니다. 이미 초기화된 프로젝트에는 `init`을 다시 적용하지 않고 기존 계약을 검토한 뒤 `agent`를 사용합니다.

## 끝까지 자동 실행 (`auto`)

brief 하나로 명세부터 독립 QA까지 진행합니다. AI가 사람에게 물어야 하거나 한도를 넘었을 때만 멈춥니다.

```powershell
python -B -m harness --root ../NewProject auto --brief examples/new_project_brief.md
```

```mermaid
flowchart TD
    A[brief] --> B[init: Claude 명세 ↔ Codex 읽기 전용 검수]
    B --> C[요구사항마다 agent: 설계·테스트·구현·검증·검토]
    C --> D[Claude 독립 QA 작성: BRIEF·SPEC·미구현 stub만 봄]
    D --> E[하네스가 QA 실행]
    E -->|통과| F[QA 검사를 계약에 등록]
    E -->|실패| G[Claude 읽기 전용 판정: brief 기준]
    G -->|구현 결함| H[QA 검사 등록 후 해당 요구사항 agent 재실행]
    G -->|QA 오류| I[QA 테스트 폐기·기록]
    G -->|brief 모호| J[needs_input으로 질문]
    H --> E
    I --> D
    F --> K[최종 전체 검증]
```

1. **명세와 검수:** 위 `init`과 같습니다.
2. **개발:** 요구사항마다 `agent`를 실행합니다. `depends_on`의 선행 요구사항을 먼저, 나머지는 계약 순서대로 진행합니다. 이미 통과한 요구사항도 Claude 설계·검토를 거칩니다.
3. **독립 QA:** Claude가 요구사항마다 `qa/test_qa_NNN.py` 하나를 작성합니다. 작업 폴더에는 `BRIEF.md`, `SPEC.md`와 `init`이 만든 미구현 stub만 있어 구현과 기존 테스트를 보지 못합니다. Claude는 파일을 쓰지 않고 코드를 JSON으로 돌려주며, 저장은 하네스가 합니다.
4. **판정:** 실패한 QA 테스트는 바로 수정 루프로 보내지 않고 Claude의 읽기 전용 판정을 거칩니다. 판정 작업 폴더에도 구현은 없습니다. 판정자는 원본 로그 대신 검사 ID, 실패 종류, 예외 타입·메시지, QA 모듈의 실패 줄을 받고, 기대값·관측값은 실행 결과로 확정될 때만 받습니다. 트레이스백이 구현 소스를 인용하는 원본 출력은 라운드 기록에만 남습니다.

판정 규칙은 다음과 같습니다.

- Codex는 판정에 관여하지 않습니다. 고치는 쪽이 "테스트가 틀렸다"고 주장할 수 있으면 독립 QA의 의미가 없어지기 때문입니다.
- 판정 근거는 SPEC이 아니라 brief입니다. 구현 결함과 QA 오류 판정은 `BRIEF.md`의 문장을 그대로 인용해야 하고, 하네스가 그 문장이 실제로 brief에 있는지 확인합니다(공백은 무시). 없으면 `invalid_response`로 멈춥니다.
- QA 테스트 폐기와 계약(`harness.json`) 변경은 판정을 받은 하네스만 수행합니다. QA 테스트는 통과했거나 구현 결함으로 판정된 뒤에만 `qa` 종류 검사로 계약에 등록되므로, 판정 없이 수정 루프로 가는 QA 실패는 없습니다.
- 같은 QA 테스트가 QA 오류로 2번 판정되면 `qa_rejected`, 구현 롤백이 `--max-attempts`(기본 3)를 넘으면 `qa_rollback_limit`으로 멈춥니다.
- QA 테스트 실행 중 프로젝트 파일이 바뀌면 `inputs_changed`, 증거가 바뀌면 `evidence_changed`로 멈춥니다. `outputs`로 선언한 생성 파일은 예외입니다.

모든 판정은 `.harness/auto-runs/<session-id>/`에 남습니다. 라운드별로 QA와 판정이 본 작업 폴더, AI 응답, QA 실행 결과를 저장하고, 폐기한 테스트는 `discarded/`에 보존합니다. `run.json`의 `qa_rounds`에는 판정·인용 문장·폐기 기록이 들어갑니다.

멈춘 뒤 `--brief` 없이 `auto`를 다시 실행하면 현재 파일을 새로 검증하고 이어갑니다. `agent`로 완료됐고 지금도 통과하는 요구사항은 건너뛰고, 판정을 기다리던 QA 테스트부터 다시 판정합니다. `qa_question`이면 판정 근거인 `BRIEF.md`의 모호한 부분을 보완한 뒤 다시 실행합니다. QA 오류 횟수는 실행마다 새로 셉니다.

사람 확인을 한 번 넣으려면 `init`으로 명세까지 만들고 SPEC.md를 확인한 뒤 `--brief` 없이 `auto`를 실행합니다. `auto`는 `init`으로 만든 프로젝트에서만 동작합니다. 독립 QA가 `init`의 stub을 API 기준으로 쓰기 때문입니다.

### Master 인터뷰와 중간 질문

Claude Code의 `/harness-workflow`는 `init`과 `auto --brief` 전에 조건별 결과, 경계값, 오류, 전제와 제외 범위를 확인합니다. Claude가 사용자의 표현을 해당 문단에 넣고 완성된 brief를 보여주면 사람이 승인합니다. CLI에 바로 전달하는 `--brief`는 이미 확인한 문서를 사용합니다.

실행이 질문에서 멈추면 Master와 답변 문구와 위치를 확인한 뒤 재개합니다. 다음 예제의 `--after`에는 현재 brief에 한 번만 나오는 줄 전체를 넣습니다. 생략하면 마지막에 새 문단을 추가합니다.

```powershell
python -B -m harness --root ../OrderStock resume --answer "재고가 부족하면 주문은 미확정 상태로 둔다." --after "주문 확정 시 재고를 예약한다."
```

`resume`은 프로젝트 안의 brief를 갱신한 뒤 중단된 명령과 설정으로 새 검증을 시작합니다. 초기화 전 프로젝트 밖에서 가져온 요청 파일은 실행 초안에서 복사합니다. 사용량 한도라면 `usage_limit`과 공급자가 알려 준 `retry_at`을 확인합니다. 해제 시각을 알면 `resume --wait`가 그 시각까지 기다립니다. 시각을 알 수 없으면 한도가 풀린 뒤 `resume`을 실행합니다.

### 병렬 개발, 브라우저 QA와 위키

```powershell
python -B -m harness --root ../OrderStock auto --jobs 2 --wiki
python -B -m harness --root ../OrderStock wiki
```

`--jobs`의 기본값은 1입니다. 값이 2 이상이고 선행 요구사항이 끝난 서로 다른 도메인이 있으면, 현재 추적 파일로 만든 임시 Git 저장소의 worktree에서 동시에 개발합니다. 합친 결과에서 해당 요구사항과 기존 통과 검사가 통과한 뒤에만 원래 프로젝트에 반영합니다. 같은 테스트 경로를 두 작업이 수정하면 `parallel_conflict`로 멈춥니다. Git은 병렬 배치에서 필요합니다.

웹 UI가 있는 프로젝트는 아래와 같이 `harness.json` 또는 초기화 설정 파일에 `browser_qa`를 지정합니다. `requirements`를 생략하면 모든 요구사항의 독립 QA에 적용합니다. 해당 프로젝트의 검사 Python에 Playwright를 설치하고 Chromium을 준비합니다. 기존 Chrome이나 Edge를 쓰려면 `channel`에 `chrome` 또는 `msedge`를 지정합니다. [Playwright 설치 문서](https://playwright.dev/python/docs/library)

```json
{
  "browser_qa": {
    "start": ["{python}", "-m", "http.server", "{port}", "--bind", "127.0.0.1"],
    "path": "/",
    "requirements": ["REQ-UI"]
  }
}
```

Harness가 로컬 앱을 임시 포트에서 실행합니다. QA 작성자는 각 테스트에서 `from harness_browser import browser_page`와 `with browser_page() as page:`를 사용해 실제 화면을 조작하고 결과를 단언합니다. 브라우저를 사용하지 않은 통과 테스트는 `test_integrity`, 앱이나 브라우저를 시작할 수 없는 경우는 `browser_setup`으로 기록합니다.

`wiki`는 최신 `qa_verified` 기록과 현재 지문이 일치할 때 `docs/wiki/README.md`를 발행합니다. 작성자는 명세 반려, 검토 지적과 처리, QA 인용·폐기 기록, 승인 사본에서 계산한 diff를 받습니다. Harness가 문서의 REQ·SCN·CHK ID를 확인하고 다른 AI가 내용을 승인합니다. 목적, 실행법, 폴더와 실행 통계는 Harness가 생성합니다. `docs/wiki`는 추적 입력 밖에 두며, 기존 문서를 사람이 편집했다면 발행 전에 알려줍니다.

### 예제: 주문 확정과 재고 예약

[주문·재고 예제](examples/order_stock/README.md)는 두 도메인이 공개 API로 협력하는 brief입니다. 의도한 계약은 주문 요구사항을 계약 배열에서 먼저 두고 `depends_on`으로 재고 요구사항을 선행으로 지정하므로, `auto`는 재고 → 주문 순서로 개발합니다.

```powershell
python -B -m harness --root ../OrderStock init --brief examples/order_stock/brief.md
python -B -m harness --root ../OrderStock auto
```

실제 모델 사용량을 소모합니다. 같은 흐름을 모델 호출 없이 확인하려면 [릴리스 검증](#데모와-개발-검증)을 실행합니다.

## 기존 프로젝트에서 사용하기

기존 테스트 명령과 요구사항을 `harness.json`에 연결합니다. 다음은 [재고 예제 계약](examples/inventory/harness.json)을 단순화한 예입니다.

```json
{
  "version": 1,
  "inputs": ["inventory.py", "test_inventory.py"],
  "agent": {
    "workflow": "claude-codex",
    "code_paths": ["inventory.py"],
    "test_paths": ["test_inventory.py"]
  },
  "requirements": [
    {"id": "REQ-STOCK", "description": "재고가 부족하면 예약을 거절하고 기존 재고를 유지한다."}
  ],
  "scenarios": [
    {
      "id": "SCN-REJECT",
      "requirement": "REQ-STOCK",
      "given": "재고가 2개다",
      "when": "3개를 예약한다",
      "then": "예약을 거절하고 재고 2개를 유지한다"
    }
  ],
  "checks": [
    {
      "id": "CHK-REJECT",
      "kind": "acceptance",
      "scenarios": ["SCN-REJECT"],
      "command": ["{python}", "-B", "-m", "unittest", "test_inventory.InventoryTests.test_rejects_insufficient_stock"],
      "timeout_seconds": 30
    }
  ]
}
```

계약의 주요 규칙은 다음과 같습니다.

- ID는 계약 전체에서 고유해야 합니다. 모든 요구사항에 시나리오, 모든 시나리오에 acceptance 검사가 필요합니다.
- 하나의 검사에 여러 시나리오를 연결할 수 있습니다. `unit` 검사는 필요한 경우 추가합니다.
- 입력 경로는 프로젝트 내부의 기존 파일·디렉터리여야 합니다. `harness.json` 자체는 항상 추적합니다.
- 명령은 프로젝트 루트에서 실행하는 인자 배열입니다. `{python}`은 Harness를 실행한 Python으로 치환합니다. 셸 문법은 해석하지 않습니다.
- 검사 명령의 종료 코드 0을 통과로 처리합니다. 명령이 실제 assertion을 실행하도록 구성해야 합니다.
- 검증 CLI만 사용할 때는 `agent` 설정을 생략할 수 있습니다.

AI를 사용하려면 `code_paths`와 `test_paths`를 지정합니다. 두 범위는 서로 겹치지 않는 기존 경로이며 `inputs`가 추적하는 범위 안에 있어야 합니다.

```powershell
python -B -m harness --root examples/inventory agent --requirement REQ-STOCK --max-attempts 3 --timeout-seconds 300
```

`workflow`는 `claude-codex` 또는 `codex`입니다. 생략하면 Codex 단독 흐름을 사용합니다.

### 도메인 나누기 (DDD, 선택)

`domains`를 추가하면 요구사항을 도메인(bounded context)에 묶고, AI 구현 범위를 그 도메인의 코드로 좁힐 수 있습니다.

```json
"domains": [
  {"id": "DOM-INVENTORY", "description": "재고 수량과 예약", "code_paths": ["src/inventory"]},
  {"id": "DOM-ORDER", "description": "주문 접수와 상태", "code_paths": ["src/order"]}
],
"requirements": [
  {"id": "REQ-STOCK", "domain": "DOM-INVENTORY", "description": "재고가 부족하면 예약을 거절한다."}
]
```

- `domains`가 있으면 모든 요구사항에 `domain`이 필요하고, 모든 도메인에 요구사항이 하나 이상 있어야 합니다.
- 도메인의 `code_paths`는 서로 겹칠 수 없습니다. `agent`가 있으면 `agent.code_paths` 안에 있어야 합니다.
- `agent --requirement REQ-STOCK`의 구현 단계는 `DOM-INVENTORY`의 `code_paths`만 수정할 수 있습니다. 다른 도메인을 수정하면 `scope_changed`, Claude가 다른 도메인 수정을 요청하면 `review_scope`로 중단합니다.
- 테스트 단계의 수정 범위는 계속 `agent.test_paths`입니다. 도메인 간 의존 방향은 아직 검사하지 않습니다.
- `domains`를 생략한 기존 계약은 그대로 동작합니다.

## 외부 패키지와 실행 환경

기본은 Harness를 실행한 Python으로 검사합니다. 외부 패키지가 필요하면 **사람이** 설치 명령을 정합니다. AI는 패키지를 설치하지 않습니다.

```json
"environment": {
  "setup": [["{python}", "-m", "pip", "install", "requests==2.32.3"]],
  "timeout_seconds": 600
},
"agent": {"workflow": "claude-codex", "code_paths": ["src"], "test_paths": ["tests"], "network": false}
```

- `agent`와 `auto`는 세션을 시작할 때 `.venv`를 지우고 새로 만든 뒤 `setup` 명령을 차례로 실행합니다. `{python}`은 `.venv`의 Python이고, 검사도 그 Python으로 실행합니다. 같은 세션 안의 검증은 이 환경을 다시 씁니다.
- `run`과 `status`만 쓸 때는 `python -m harness --root PROJECT setup`으로 환경을 만듭니다. 환경이 없으면 `run`은 오류를 반환합니다.
- 실행 기록마다 설치된 패키지 목록의 해시를 저장하고, 현재 환경과 다르면 기존 결과를 `stale`로 처리합니다. `setup` 명령은 `harness.json` 안에 있으므로 명령을 바꿔도 모든 결과가 `stale`이 됩니다.
- 설치 기록은 `.harness/setup-runs/`에 남고, 설치가 실패하면 `environment_setup`으로 멈춥니다.
- 버전을 고정해 적어야 세션마다 같은 환경이 만들어집니다. 설치 명령은 내려받은 코드를 실행하므로 신뢰하는 패키지만 적습니다.
- Codex는 `agent.network`가 `true`일 때만 네트워크를 허용해 실행합니다(`sandbox_workspace_write.network_access`). 두 설정 모두 `harness.json`에 있어 AI가 바꿀 수 없습니다. 네트워크를 허용해도 AI가 `.venv`를 바꾸면 범위 위반으로 멈춥니다. Claude는 원래 읽기 도구만 씁니다.

새 프로젝트에서는 설정 파일을 `--environment`로 넘깁니다. `setup`, `timeout_seconds`, `network`, `outputs`를 필요한 것만 적습니다. `init`과 `auto`는 초안 단계에서 패키지를 설치하고, 설치된 패키지 목록을 Claude와 Codex에게 알려 그 패키지만 쓰게 합니다. 설정 파일의 내용은 AI를 거치지 않고 그대로 계약에 들어갑니다.

```json
{"setup": [["{python}", "-m", "pip", "install", "requests==2.32.3"]], "network": false, "outputs": ["data"]}
```

```powershell
python -B -m harness --root ../NewProject auto --brief brief.md --environment environment.json
```

## 파일 사용과 생성 파일 (`outputs`)

테스트와 코드는 파일을 쓸 수 있습니다. 다만 위치에 따라 다르게 다룹니다.

| 위치 | 처리 |
| --- | --- |
| 테스트가 만든 `tempfile.TemporaryDirectory()` | 언제나 허용. 프로젝트 밖이라 검사와 무관 |
| `outputs`에 선언한 경로 | 허용. AI 수정 범위 검사와 QA 실행 전후 비교에서 제외 |
| 그 밖의 프로젝트 경로 | AI 호출 중이면 `scope_changed`, QA 실행 중이면 `inputs_changed` |

```json
"outputs": ["data", "*.log"]
```

- 앱이 설계상 프로젝트 안에 데이터를 쓸 때 사람이 선언합니다(AgentWorkflow의 `.gitignore`와 같은 역할). AI는 `harness.json`을 바꿀 수 없으므로 이 목록도 사람만 정합니다.
- 패턴은 프로젝트 기준 경로에 `fnmatch`로 맞추며, 디렉터리 패턴은 그 아래 전체를 덮습니다.
- 추적 입력(`inputs`) 안의 경로, `harness.json`, `.git`, `.harness`, `.venv`는 패턴이 맞아도 결코 `outputs`가 되지 않습니다. 그래서 `outputs`로 소스·테스트·증거 보호를 우회할 수 없습니다.
- 명세 지침은 파일을 다루는 API가 경로를 인자로 받게 설계하도록 요구합니다. 그래야 테스트가 임시 폴더를 넘길 수 있습니다.

## AI 역할과 완료 조건

```mermaid
flowchart TD
    A[기존 계약과 기준 검사] --> B[Claude 구현 설계]
    B --> C[Codex 테스트 준비]
    C --> D[CLI로 Red 확인]
    D --> E[Codex 구현]
    E --> F[CLI 전체 검사]
    F -->|대상 통과·새 회귀 없음| G[Claude 검토]
    F -->|검사 실패| E
    G -->|수정 요청| E
    G -->|승인| H[완료]
```

위 그림은 실패한 요구사항을 처리하는 `claude-codex` 흐름입니다. 구현·검토 재작업은 `--max-attempts` 한도 안에서 수행합니다. `--timeout-seconds`는 AI 호출별 제한이며 기본값은 300초입니다.

| 역할 | 수행 작업 | 수정 범위 |
| --- | --- | --- |
| Claude 설계 | 기존 명세와 코드에서 구현 계획·테스트 전략 작성 | 읽기 전용 |
| Codex 테스트 | 기존 실패 테스트를 검토하거나 새 테스트 파일 추가 | `test_paths`에 새 파일만 추가 |
| Codex 구현 | 선택한 요구사항 구현 및 발생한 회귀 수정 | `code_paths` (도메인이 있으면 해당 도메인의 경로) |
| 검증 CLI | 실제 검사 실행 및 상태 계산 | 실행 증거 저장 |
| Claude 검토 | 명세·코드·테스트·diff·검사 증거 검토 | 읽기 전용 |
| Codex 명세 검수 (`init`) | brief와 대조해 명세 검수 | 읽기 전용 |
| Claude QA 작성 (`auto`) | 구현을 보지 않고 brief 기준 블랙박스 테스트 작성 | 읽기 전용, 하네스가 `qa/`에 저장 |
| Claude QA 판정 (`auto`) | 실패한 QA를 구현 결함·QA 오류·질문으로 판정 | 읽기 전용 |

이미 충분한 실패 테스트가 있으면 새 테스트 추가를 강제하지 않습니다. 설계와 검토는 별도 세션에서 실행합니다. 명세나 기존 테스트를 수정해야 하면 `needs_input`으로 중단합니다.

자동 선택은 계약 순서의 첫 미통과 요구사항입니다. 이미 모든 검사가 통과한 프로젝트를 Claude로 검토하려면 `--requirement ID`를 지정합니다. 이 경우 설계·검토를 거쳐 승인되면 코드 수정 없이 완료할 수 있습니다.

Codex 단독 흐름은 Claude 단계를 생략하며, 이미 통과한 대상은 AI 호출 없이 종료합니다. 구현 후 완료 판정은 이번 실행에서 새로 얻은 검사 결과를 사용합니다. 선택한 요구사항의 통과와 기존 통과 검사의 회귀 해소가 필요하며, Claude 흐름에는 검토 승인도 필요합니다.

## 명령 모음

아래 명령의 `PROJECT`, `ID`, `FILE`은 실제 경로·ID로 바꿉니다. `--root`를 생략하면 현재 디렉터리를 대상으로 합니다.

| 명령 | 역할 |
| --- | --- |
| `python -m harness --root PROJECT doctor` | 로컬 CLI·로그인·프로젝트 사전 점검 |
| `python -m harness --root PROJECT check` | 계약 형식·참조·입력 경로 검증 |
| `python -m harness --root PROJECT run` | 전체 검사 실행·증거 저장 |
| `python -m harness --root PROJECT run --requirement ID` | 요구사항 하나에 연결된 검사 실행 |
| `python -m harness --root PROJECT status` | 현재 입력과 저장된 검사 결과 비교 |
| `python -m harness --root PROJECT setup` | `.venv`를 새로 만들고 `environment.setup` 실행 |
| `python -m harness --root PROJECT init --brief FILE` | 빈 프로젝트의 명세·테스트 뼈대 생성 (`--environment FILE`로 패키지·네트워크·`outputs` 지정) |
| `python -m harness --root PROJECT agent --requirement ID` | 요구사항 하나의 구현·검증·검토 |
| `python -m harness --root PROJECT resume [--answer TEXT] [--after LINE] [--wait]` | 최신 질문 또는 사용량 한도에서 재개 |
| `python -m harness --root PROJECT wiki` | 최종 QA 증거로 검토받은 결과 문서 발행 |
| `python -m harness --root PROJECT auto --brief FILE` | 새 프로젝트를 명세·개발·독립 QA·판정까지 실행 |
| `python -m harness --root PROJECT auto` | `init`으로 만든 프로젝트를 이어서 끝까지 실행 |

## 결과 읽기

CLI는 JSON 객체를 출력합니다. 검사 프로그램의 출력은 결과의 `stdout`, `stderr`에 들어갑니다.

| 상태 | 의미 | 종료 코드 |
| --- | --- | --- |
| `valid` | 계약 구조와 입력 경로가 유효함 | 0 |
| `ready` | `init`의 구현 준비 완료 또는 `doctor`의 사전 점검 통과 | 0 |
| `passed` | 대상 검사 또는 개발 작업의 완료 조건 충족 | 0 |
| `failed` | 검사 실패 또는 구현·검토 시도 종료 | 1 |
| `stale` | 입력이 바뀌어 기존 검증 결과를 재사용할 수 없음 | 1 |
| `unverified` | 실행 기록이 없는 검사가 있음 | 1 |
| `needs_input` | 질문·환경 문제·범위 위반 등으로 확인이 필요함 | 1 |
| `error` | 계약·기록·파일 접근·AI 호출 등의 오류 | 2 |

`agent` 결과에서는 다음 세 필드를 함께 확인합니다.

- `status`: 선택한 개발 작업의 결과
- `project_status`: 전체 프로젝트의 최근 검사 상태
- `review_status`: Claude의 `approved`, `changes_requested`, `needs_input`, 아직 검토하지 않은 `unverified`, Codex 단독 흐름의 `not_requested`

이전에 실패했던 다른 요구사항이 남아 있어도 선택한 작업은 완료할 수 있습니다. `status` 명령은 저장된 테스트 결과를 조회하며 Claude의 검토 승인까지 합산하지 않습니다. 승인은 해당 `agent` 기록의 `review_fingerprint`와 일치하는 파일 상태에 적용됩니다.

## 실행 증거와 변경 감지

프로젝트별 `.harness/`에 증거를 보존합니다.

```text
.harness/
├── runs/                         # 검증 실행별 JSON 기록
├── init-runs/<session-id>/        # 초기화 기록·초안·AI 호출 자료
├── agent-runs/<session-id>/       # 개발 실행 기록
│   ├── run.json
│   ├── design/
│   ├── tests/
│   ├── implement-1/
│   └── review-1/                  # 검토 응답·changes.diff
├── auto-runs/<session-id>/        # auto 기록·QA 라운드·판정·discarded/
├── setup-runs/                   # 실행 환경 설치 기록과 설치된 패키지 목록
├── incidents/                    # 증거 변경 감지 시 보존한 호출 자료
└── integrity-violation.json       # 증거 변경 감지 시 생성되는 표시
```

AI 호출 자료에는 프롬프트, 응답 스키마, 응답 JSON, 표준 출력·오류 로그가 포함됩니다. 응답 형식을 보정했다면 단계 폴더의 `repair/`에 보정 자료도 저장합니다.

두 종류의 변경 확인을 구분합니다.

- **검증 결과의 유효성:** 계약과 `inputs`의 경로·내용을 해시합니다. 입력이 바뀌면 기존 결과 전체를 보수적으로 `stale`로 처리합니다. 입력에는 테스트 설정·의존성 잠금 파일 등 결과에 영향을 주는 파일도 포함해야 합니다.
- **AI 수정 범위:** 호출 전후에 추적 입력 밖의 파일도 비교합니다. 증거 폴더는 별도로 검사하며, 기존 증거 변경이 감지되면 이력을 신뢰하지 않도록 표시하고 중단합니다.

검증 입력을 순회할 때는 `.git`, `.harness`, `.venv`, `__pycache__`, `.pytest_cache`를 제외합니다. AI 수정 범위를 검사하는 전체 프로젝트 비교는 이 검증 입력 해시와 별개입니다.

변경 감지는 호출 전후 비교이며 OS 보안 격리나 암호학적 증거 인증을 제공하지 않습니다. 실행 도중 변경 후 복원된 내용을 모두 탐지하지는 못합니다. 검사 명령은 프로젝트 코드를 실행하므로 신뢰할 수 있는 프로젝트에서 사용합니다.

## 중단 원인과 대응

`reason`, `message`, `question`과 연결된 기록을 먼저 확인합니다.

| `reason` | 확인할 내용 |
| --- | --- |
| `agent_question` | 질문에 답하고 명세의 모호한 부분 정리 |
| `repeated_finding` | `repeated_ids`와 지적별 `resolutions`를 확인합니다. 구현 검토, 명세 검수, 검사별 단언 검토에서 같은 지적이 두 번 나오면 중단합니다. |
| `usage_limit` | 리셋 후 `resume`하거나, `retry_at`이 있으면 `resume --wait`로 대기합니다. |
| `assertions_rejected` | 마지막 검토의 `path`와 `findings`에서 누락된 Then 결과와 단언 줄 확인 |
| `red_not_observed`, `scaffold_not_red` | 기대·관측 Red ID, `check_diagnostics`, `verification_record` 확인 |
| `scope_changed`, `contract_changed` | `changed_files`와 실제 diff 검토 |
| `evidence_changed` | 무결성 표시·변경된 증거·incident 로그 확인 및 손상 기록 복구·격리 |
| `verification_setup` | 검사 도구·의존성·실행 오류·시간 초과 해결 |
| `invalid_response` | 원본 응답과 `repair/` 확인 |
| `agent_exit`, `agent_timeout`, `verification_error` | 호출 로그·검증 기록과 필요 시 `doctor` 확인 |
| `interrupted` | 저장된 단계와 현재 변경을 검토한 뒤 새 실행 시작 |
| `no_progress`, `attempt_limit`, `review_rejected` | 남은 실패 검사 또는 검토 지적 해결 |
| `inputs_changed` | 실행 중 바뀐 파일(`changed_files`)을 확인한 뒤 다시 실행 |
| `spec_rejected` | 명세 검수 지적(`findings`)을 보고 brief 보완 |
| `qa_question` | 판정의 질문에 맞게 `BRIEF.md`를 보완하고 `auto` 재실행 |
| `qa_rejected` | 폐기된 QA 테스트(`discarded/`)와 판정의 인용 문장 검토 |
| `qa_rollback_limit`, `final_verification` | 남은 QA 실패, 판정과 검증 기록 확인 |
| `environment_setup` | `environment.steps`와 `.harness/setup-runs/`의 설치 출력 확인 |

잘못된 구조화 응답은 원래 작업을 반복하지 않는 읽기 전용 형식 보정을 한 번 시도합니다. 인증 오류·실행 실패·시간 초과는 같은 방식으로 자동 재호출하지 않습니다.

SIGINT·처리 가능한 SIGTERM 또는 시간 초과 시 자식 프로세스 트리 정리를 시도합니다. `agent`, `init`, 검사 실행은 처리 가능한 중단을 기록합니다. SIGKILL이나 Windows의 강제 프로세스 종료처럼 처리할 수 없는 종료에서는 기록을 보장할 수 없습니다.

중단 시 소스를 자동으로 되돌리지 않습니다. `resume`은 중단 기록을 읽고 현재 파일을 새로 검증합니다. `auto`는 이 성질을 이용해, 다시 실행하면 완료된 요구사항을 건너뛰고 이어갑니다. 증거 변경이 감지됐다면 영향받은 기록을 검토·복구 또는 격리한 뒤 무결성 표시를 제거하고 재검증해야 합니다.

## Claude Code 스킬

[harness-workflow 스킬](.claude/skills/harness-workflow/SKILL.md)은 brief 작성, CLI 실행, 결과와 중단 원인 해석을 안내합니다. 이 저장소를 연 Claude Code 세션에서 다음과 같이 사용할 수 있습니다.

```text
/harness-workflow
```

새 프로젝트의 `init` 대상은 비어 있어야 하므로 스킬 파일은 Harness 저장소에 둡니다.

## 데모와 개발 검증

실제 모델을 사용하는 데모는 별도 복사본을 만들며 원본 예제를 보존합니다.

```powershell
# 자연어 요구사항 → 새 프로젝트 → 구현 → 검토
python -B examples/run_init_demo.py

# 재고 예제에 버그 주입 → 설계 → 수정 → 검증 → 검토
python -B examples/run_agent_demo.py
```

결과 프로젝트는 `.harness/demos/` 아래에 생성됩니다. 두 데모 모두 실제 AI 사용량을 소모합니다.

기본 테스트는 AI 응답을 대체하며 외부 모델을 호출하지 않습니다.

```powershell
python -B -m unittest discover -s tests -v
python -B -m harness check
python -B -m harness run
python -B -m harness status
```

릴리스 검증은 [주문·재고 예제](examples/order_stock/README.md)를 임시 프로젝트에서 `init`부터 `qa_verified`까지 실행하고, 기존 [재고 예제](examples/inventory/harness.json)의 `check`·`run`·`status` 흐름을 확인합니다. Claude·Codex 응답만 테스트 대역이고 테스트 실행과 계약·실행 기록은 실제 코드가 만듭니다. 테스트를 직접 실행하거나, 저장소 계약의 `REQ-RELEASE` 검사로 실행합니다.

```powershell
python -B -m unittest tests.test_release -v
python -B -m harness run --requirement REQ-RELEASE
```

테스트 모음은 CLI, AI 실행기, 역할 분리, 초기화·명세 검수, 도메인, 자동 실행·독립 QA·판정, 주문·재고 릴리스 검증, 변경 감지·증거 보호를 다룹니다. 하네스 자체의 요구사항과 검사 연결은 [harness.json](harness.json), 상세 설계는 [SPEC.md](SPEC.md)를 참고하세요.

## 현재 범위

자연어 초기화는 Python 3.11 이상·표준 라이브러리·unittest 프로젝트를 대상으로 하며, `--environment`로 사람이 지정한 패키지만 추가로 쓸 수 있습니다. 기존 프로젝트의 검증은 등록된 명령을 실행하며 필요한 도구와 의존성은 사용자가 준비합니다.

`agent` 한 번은 요구사항 하나를 처리합니다. `auto`는 기본적으로 순차 개발하며 `--jobs`로 독립 도메인을 병렬 처리할 수 있습니다. 독립 QA에는 brief, 명세와 공개 API 스텁을 제공합니다.

테스트 통과와 Claude 승인은 검증 근거입니다. 생성된 명세의 업무적 가정과 테스트가 실제 사용자 의도를 충분히 반영하는지는 사람이 함께 확인해야 합니다.

## 라이선스

이 프로젝트는 [MIT License](LICENSE)를 따릅니다.
