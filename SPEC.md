# SDD · BDD · TDD Harness 명세 v0.5

## 목적과 범위

요구사항(SDD), 비즈니스 시나리오(BDD), 테스트 실행 결과를 연결한다.
개발자와 AI 실행기는 같은 CLI와 JSON 결과를 사용한다.
이번 버전은 로컬 단일 실행과 Claude 설계·검토, Codex 구현을 통한 요구사항 하나의 개발 루프를 대상으로 한다.
auto는 이 루프를 모든 요구사항, 독립 QA와 읽기 전용 판정으로 이어 brief부터 완료까지 실행한다.

Python 3.11 이상과 표준 라이브러리로 구현한다. 프로젝트별 계약은
`harness.json`에 저장한다. 기존 명세를 기준으로 Claude가 구현 계획과 결과를 검토한다.
요구사항 결정은 사용자에게 있으며, CLI는 구조와 명시적으로 등록한 검사 결과를 검증한다.
빈 Python 프로젝트는 자연어 요구사항에서 명세·BDD와 API·테스트 뼈대를 생성해 같은 개발 루프에 연결한다.

## 계층별 계약

- DDD(선택): `domains`에 고유 ID, 설명, 겹치지 않는 `code_paths`를 기록한다. `domains`가 있으면
  모든 요구사항은 `domain`으로 도메인 하나에 속하고, 모든 도메인은 요구사항을 하나 이상 가진다.
  도메인 경로는 프로젝트 내부의 추적 입력이며 `agent`가 있으면 `agent.code_paths` 안에 있다.
- SDD: `requirements`에 고유 ID와 요구사항 설명을 기록한다. 선택 필드 `depends_on`은 먼저
  개발해야 하는 다른 요구사항 ID의 비어 있지 않은 배열이다(예: `REQ-ORDER-CONFIRM`이
  `REQ-STOCK-RESERVE`에 의존). 없는 ID, 자기 참조, 중복, 순환 참조는 계약 오류이므로 init과
  모든 명령이 개발 시작 전에 알린다. 이 필드는 auto의 개발 순서에만 쓰이며 도메인 범위나 계약
  배열 순서를 바꾸지 않는다. 필드가 없는 계약은 기존 순서를 그대로 쓴다.
- BDD: `scenarios`에 고유 ID, 연결된 요구사항 ID 하나, Given/When/Then을 기록한다.
- 테스트: `checks`에 고유 ID, `acceptance`·`unit` 또는 auto가 등록하는 `qa` 종류, 시나리오 ID 목록,
  실행 명령을 기록한다. 여러 시나리오에서 하나의 검사를 공유할 수 있다.
- 모든 요구사항은 시나리오를 가져야 하며, 모든 시나리오는 적어도 하나의
  acceptance 검사를 가져야 한다. unit 검사만으로 BDD 검증을 대체하지 않는다.
- unit 검사는 필요할 때 추가한다. TDD는 개발 과정이며, unit 검사 통과만으로
  TDD를 수행했다고 판정하지 않는다.

Given/When/Then의 원본은 JSON이다. 별도 Gherkin 사본이나 파서를 두지 않는다.
요구사항이 모호하거나 기대 결과를 바꾸어야 하면 계약을 먼저 검토한다.

## 요구사항

| ID | 계약 |
| --- | --- |
| REQ-LINK | ID 중복, 존재하지 않는 참조, 시나리오 또는 acceptance 검사 누락, 잘못된 필드를 거부한다. |
| REQ-RUN | 등록된 명령을 프로젝트 루트에서 실행하고 종료 코드, 표준 출력·오류, 소요 시간을 기록한다. |
| REQ-STATE | 현재 입력에 대한 passed/failed/stale/unverified 상태를 검사·시나리오·요구사항별로 계산한다. |
| REQ-EVIDENCE | 실행별 증거를 저장하며, 선택 실행과 실행 중 입력 변경을 처리한다. |
| REQ-AGENT | 요구사항 하나를 선택해 테스트·구현·회귀 검증을 수행하고, 제한된 재시도와 중단 이유를 기록한다. |
| REQ-ROLES | Claude 설계 → Codex 구현 → CLI 검증 → Claude 검토를 연결하고, 검사와 검토가 모두 통과해야 완료한다. |
| REQ-INIT | 빈 프로젝트의 자연어 요구를 명세·BDD·미구현 API·실패 테스트로 변환하고 기존 개발 루프에 연결한다. |
| REQ-DOMAINS | 선택적인 도메인으로 요구사항을 묶고, 선택한 요구사항의 도메인 코드 경로로 AI 구현·검토 범위를 제한한다. |
| REQ-SPEC-REVIEW | Codex가 brief 기준으로 명세를 읽기 전용 검수하고, 승인 전에는 scaffold를 시작하지 않는다. |
| REQ-AUTO | brief에서 모든 요구사항 개발, 독립 QA, brief 근거의 읽기 전용 판정을 거쳐 완료하거나 근거와 함께 멈춘다. |
| REQ-OUTPUTS | 임시 폴더와 사람이 선언한 outputs의 파일 쓰기는 허용하고, 추적 입력·계약·증거·`.venv`는 계속 보호한다. |
| REQ-ENVIRONMENT | 사람이 정한 setup으로 세션마다 `.venv`를 새로 만들고, 환경이 바뀐 결과를 stale로 보며, 네트워크는 사람이 허용할 때만 연다. |
| REQ-RELEASE | 주문·재고 예제로 다중 도메인 개발을 brief부터 qa_verified까지 모델 호출 없이 재실행해 검증하고, 기존 계약의 검증 흐름이 그대로인지 확인한다. |

## CLI 계약

```text
python -m harness [--root PROJECT] check
python -m harness [--root PROJECT] run [--requirement ID]
python -m harness [--root PROJECT] status
python -m harness [--root PROJECT] setup
```

각 명령은 표준 출력으로 JSON 객체 하나를 출력한다. 스키마 버전은 1이다.

- `check`: 전체 계약의 구조와 입력 경로를 검증한다. 테스트를 실행하지 않는다.
- `run`: 모든 검사 또는 선택한 요구사항에 연결된 검사를 등록 순서로 실행한다.
  앞선 검사 실패 후에도 나머지 선택 검사를 실행한다. 결과는
  `.harness/runs/<run-id>.json`에 실행별로 보존한다.
- `status`: 테스트를 실행하지 않고 각 검사의 가장 최근 실행을 현재 입력과 비교한다.
- 종료 코드: 0 = 구조 검사 성공 또는 대상 검사 전체 통과,
  1 = 실패·미검증·오래된 결과 존재, 2 = 계약·기록·입출력 오류.

명령은 문자열 배열이며 셸 문법을 해석하지 않는다. `{python}` 토큰은 현재
Python 실행 파일로 치환한다. 검사별 `timeout_seconds`는 양의 정수이고 기본 30초다.
종료 코드 0은 passed, 그 외 종료 코드·실행 실패·시간 초과는 failed다.
명령과 그 하위 프로그램은 사용자 코드이므로 신뢰할 수 있는 프로젝트에서 실행한다.

선택 필드 `"runner": "unittest"`는 `{python} ... -m unittest ...` 명령에만 쓸 수 있다. init과
auto는 자신이 만든 검사에 이 필드를 붙인다. 하네스는 `-m unittest`를 같은 인자와 같은 출력·종료
코드의 내장 러너로 바꿔 실행하고, 테스트마다 결과(성공·실패·오류·로딩 오류·skip·expected
failure·unexpected success)와 예외 타입·메시지, 예외가 발생한 파일, 테스트 모듈에서 실패한 줄을
기록한다(로딩 오류는 메시지의 마지막 줄만 남기고 줄 번호는 없다). 실패한 assertEqual은 테스트의
호출 인자 중 정확히 하나가 리터럴일 때만 그 값을 expected, 다른 인자를 observed로 기록한다.
둘 다 리터럴이거나 둘 다 아니면(이름으로 된 기대값 등) 어느 쪽이 기대값인지 추정하지 않는다.
러너는 프레임과 테스트 소스를 읽기만 하므로 출력과 종료 코드는 일반 unittest와 같다. 결과에는
개수를 담은 `tests`와 성공 외 결과 목록인 `test_outcomes`가 붙는다. 종료 코드와 관계없이 수집한 테스트가
없거나(로딩 오류 없이 실행 0건), skip·expected failure·unexpected success가 하나라도 있으면
failed(test_integrity)다. 같은 검사에 단정 실패가 섞여 있어도 마찬가지다. 종료 코드 0인데 결과
보고가 없을 때도 test_integrity다. import·로딩 오류는 빈 테스트가 아니라 일반 실패(exit_code)로
남는다. 보장 범위는 unittest가 보고한 결과 유형의 구분까지이며, 예를 들어 setUp에서 발생한
AssertionError도 단정 실패로 본다. runner가 없는 사용자 정의 명령은 종료 코드 계약을 그대로
따른다. 전환은 검사 단위다. 이 필드가 생기기 전에 만든 검사는 표시가 없어 종료 코드로 판정하므로,
기존 프로젝트를 재개하면 예전 검사와 새로 등록한 QA 검사에 서로 다른 규칙이 함께 적용될 수 있다.
예전 검사도 엄격하게 판정하려면 사람이 그 검사에 `"runner": "unittest"`를 추가한다.

## 검증 이력과 변경

`inputs`는 프로젝트 루트 기준 파일 또는 디렉터리 목록이다. 경로는 존재해야 하며
프로젝트 밖을 가리키거나 심볼릭 링크를 포함할 수 없다. JSON 계약 자체는 항상
입력에 포함된다. 디렉터리는 재귀적으로 읽되 `.git`, `.harness`, `.venv`,
`__pycache__`, `.pytest_cache`를 제외한다.

전체 입력의 상대 경로와 파일 내용을 SHA-256으로 요약한다. 등록된 디렉터리 안의
추가·수정·삭제가 요약에 반영된다. 입력 하나라도 달라지면 모든 기존 결과를 보수적으로
stale로 취급한다. `inputs` 밖의 파일, OS·환경변수·외부 서비스 변화는 추적하지 않는다.
따라서 의존성 잠금 파일 등 결과에 영향을 주는 파일도 inputs에 포함해야 한다.

실행 시작과 종료의 요약이 다르거나 종료 시 입력을 읽을 수 없으면 실행을 stale로
기록한다. 시작·종료 비교 사이에서 변경 후 복원된 입력까지 감지하지는 않는다.
이력은 로컬 개발 증거이며 변조 방지를 제공하지 않는다.

검사 상태는 다음 규칙으로 계산한다.

1. 실행 기록이 없으면 unverified.
2. 기록의 입력이 현재와 다르거나 실행 중 입력이 바뀌었으면 stale.
3. 그렇지 않으면 가장 최근 실행의 passed 또는 failed.

시나리오와 요구사항은 연결된 모든 검사의 상태를 집계한다.
집계 우선순위는 failed → stale → unverified → passed이며 상세 결과도 함께 제공한다.
선택 실행은 선택하지 않은 검사의 기존 결과를 덮어쓰지 않는다.

## 신규 프로젝트 초기화 계약

```text
python -m harness --root PROJECT init --brief FILE [--timeout-seconds 300] [--environment FILE]
```

FILE은 현재 작업 디렉터리 기준 UTF-8 자연어 요구 파일이다. PROJECT는 아직 없거나
원본 요구 파일과 `.harness` 이력을 제외하고 비어 있어야 한다. 기존 프로젝트의 계약을
덮어쓰거나 마이그레이션하지 않는다. 대상 폴더 안의 요구 파일은 생성물의 예약 이름과
충돌할 수 없다. Python >=3.11, 표준 라이브러리, unittest를 사용한다.

Claude의 spec 단계는 outcome/summary/question/title/design/domains/requirements/scenarios/
decisions를 반환한다. 도메인은 DOM- ID와 `src/<패키지>` 형식의 code_paths를 가지며, 모든 요구사항은
domain을 지정한다. design에는 도메인 용어집과 도메인 간 공개 API 사용 방식을 포함한다.
하네스는 scaffold 전에 도메인 디렉터리를 만든다. 명세·설계의 이름과 API 구조는 제안할 수 있지만 업무 규칙이 빠져 있으면
needs_input이다. 도메인의 description이나 design에는 그 도메인이 내리는 업무 결정, 소유 상태,
다른 도메인이 협력할 때 호출하는 공개 API를 적고, 요구사항의 domain은 그 규칙의 주 책임
도메인이다. 한 작업에서 여러 상태가 보인다는 이유로 같은 규칙을 여러 도메인에 중복 배정하지
않는다. 각 Given/When 조건에서 brief가 명시하거나 필연적으로 요구하는 반환값·오류, 바뀌는
상태, 유지되는 상태(실패 경로에서 보존할 상태 포함)를 모두 그 시나리오의 Then 문자열 하나에
적고, 다른 시나리오의 Then으로 누락을 대신하지 않는다. brief의 사전조건과 제외 범위는 새
의무가 되지 않으며 로그·저장 방식·트랜잭션 기법은 brief가 요구할 때만 관찰 결과다.
명세가 brief에 그대로 적히지 않은 업무·동작을 정하면 decisions에 한 행씩(kind/decision/basis)
남긴다. derived_from_brief는 brief가 필연적으로 함의하는 결정이며 basis에 그 brief 절을 그대로
인용한다. 하네스가 인용을 커버리지와 같은 규칙(공백 무시, 8자 이상)으로 확인하고 어긋나면
invalid_response다. api_representation은 brief가 정한 결과를 API가 어떻게 표현할지만 정하는
선택(예: 거절을 예외 대신 반환값으로)이며 basis에 모든 결과가 그대로인 이유를 적는다.
needs_input은 brief가 열어 둔 업무 결정이고 outcome도 needs_input이어야 한다. 명세 검수는 각
행의 분류가 맞는지, 행 없이 내린 업무 결정이 없는지 확인한다. 결정은 SPEC.md의 "설계 결정"에
실린다.
소스 코드는 생성하지 않는다. 요구사항·시나리오 연결은 기존 CLI의
계약 검증을 재사용한다. 시나리오마다 CHK-NNN과 tests/test_scenario_NNN.py를 대응시키고
고정된 unittest discover 명령을 하네스가 생성한다. 모델이 검사 명령을 지정하지 않는다.

하네스가 초안 계약을 만들고 검사한 뒤 Codex가 read-only sandbox에서 brief 기준으로 명세를
검수한다. 응답은 verdict(approved/changes_requested/needs_input)/summary/question/
findings(id/target/issue/change)/coverage다. 검수자는 초안을 읽기 전에 brief에서 조건별 규칙과 기대
결과를 먼저 뽑는다. 그다음 각 규칙을 REQ → 결정·상태를 소유한 DOM → 협력 DOM과 공개 API에
대조하고(depends_on은 개발 순서일 뿐 소유권 근거가 아니다), 조건별 기대 결과 각각을 SCN의
Then에 대조한다. 설계에만 있고 해당 행동의 Then에 없는 결과는 누락이다. 같은 의미의 다른
표현이나 다른 언어는 허용하며 결과 개수·문장 형태로 판단하지 않는다. changes_requested의
finding은 대상 ID, brief의 근거와 누락·충돌 내용(issue), 필요한 보완(change)을 담는다.
지어낸 규칙을 빼도 brief를 충족하면 수정 요청이고, 요구된 기능을 만들 수 없을 만큼 업무
결정이 비어 있을 때만 그 결정 하나를 needs_input으로 묻는다. approved의 summary에는 확인한
핵심 규칙과 결과를 짧게 적는다. 모의 응답 테스트는 이 흐름·저장·분기만 입증하며, 실제 검수
품질은 실제 모델 평가로 따로 확인한다. changes_requested면 Claude가 previous_spec과 review를 받아
명세를 다시 쓰고 하네스가 초안을 다시 만든다. 3라운드 안에 승인되지 않으면
failed(spec_rejected), needs_input이면 질문과 함께 scaffold 전에 중단한다.
검수자가 초안을 수정하면 scope_changed다.

검수자는 brief에서 뽑은 항목과 Then 대조 결과를 coverage 행(kind/quote/result/scenario)으로
반환한다. 기대 결과(expected_result)에는 그 결과를 Then에 적은 SCN을 적고, 아무 Then에도 없으면
비워 두고 finding을 낸다. 전제·가정·범위 제외(precondition_or_exclusion)는 시나리오를 적지 않는다.
하네스는 quote가 공백을 무시하고 brief에 그대로 있는지, 공백을 뺀 길이가 8자 이상인지(brief가 더
짧으면 brief 길이), 적힌 SCN이 초안에 있는지 확인하고 어긋나면 invalid_response로 멈춘다.
approved는 기대 결과 행이 하나 이상이고 모두 SCN을 가져야 한다. 승인 직후 scaffold 전에 하네스가
SPEC.md 끝에 "원본 요구 추적" 표를 덧붙이므로 Red 지문과 배포된 SPEC.md에 표가 포함된다. 표는
검수가 무엇을 대조했는지 감사하게 할 뿐이며, 검수자가 뽑지 않은 결과까지 찾아 주지는 않는다.

초안은 `.harness/init-runs/<session-id>/draft/`에서 생성한다. BRIEF.md는 입력의 사본,
SPEC.md는 설계·요구사항·BDD의 문서, harness.json은 실행 가능한 계약이다. 추적 입력은
이 두 Markdown 파일과 src/, tests/이며 workflow는 claude-codex다.

사람이 설정한 `workflow`는 명세 작성자와 구현자 순서로 두 CLI를 배정한다. `claude-codex`가 기본이고 `codex-claude`는 아래의 Claude와 Codex 담당을 모두 교환한다. 기존 단독 `agent` 흐름인 `codex`도 지원한다. `models`에는 CLI마다 `upper`와 `other` 단계 묶음의 모델 ID와 effort를 적는다. `upper`는 명세, 인수 테스트, 단언 검토, 리뷰, QA 작성과 판정, 명세 검수, 인수 테스트 검토이고 `other`는 설계, 스텁과 2번 테스트, 개발 테스트, 구현이다. `claude-codex`에서 생략한 모델과 effort는 두 단계 묶음 모두 Claude에 `claude-opus-5-5`와 `high`, Codex에 `gpt-6.2-astra`와 `medium`을 적용한다. `codex-claude`에서 생략한 값은 각 CLI의 기본값을 따른다. 모델 ID와 effort는 호출하는 CLI를 따르며, 편집 권한·응답 스키마·검증 조건은 수행하는 단계를 따른다.

요구사항별 `route`와 `route_reason`은 Claude가 제안하고 Codex가 명세 승인으로 확정한다. 3번은 실패 비용이 크고 관찰 계약이 안정된 경우에 선택한다. Claude가 해당 시나리오의 인수 테스트 원문을 반환하고 하네스가 고정 경로에 저장한다.

Codex scaffold 단계는 src/의 스텁과 2번 시나리오의 지정 테스트 파일만 추가한다. 2번은 Red 전에 Claude가 Then 결과별 단언 줄과 지적 사항을 제출한다. Codex는 지적받은 파일만 수정하고, 세 번째 검토에서도 승인되지 않으면 assertions_rejected로 멈춘다. 3번은 반대로 Claude가 쓴 테스트를 Codex가 같은 방식(acceptance_review)으로 검토하고, Claude가 지적(review_findings)과 이전 원문(previous_content)을 받아 전체 모듈을 다시 쓴다. 쓴 쪽과 검토하는 쪽은 언제나 다른 CLI다. 공개 API는 import 가능하고
미구현 동작은 src/에서 NotImplementedError를 발생시킨다. 테스트는 Given/When/Then의
실제 기대 결과를 단정하며 TODO 실패, skip, expectedFailure, 구현 자체의 mock을 쓰지 않는다.
각 테스트는 When을 수행한 뒤 Then의 결과(반환값·오류, 바뀐 상태, 유지된 상태)를 모두 공개
API로 읽어 검증한다(여러 결과를 튜플 하나로 비교해도 된다). 초기 Red는 미구현 API에
도달했다는 실행 증거일 뿐이다. 첫 호출에서 스텁 예외가 나면 이후 단언은 실행되지 않으므로
단언 수나 통과 여부로 의미 충족을 인증하지 않는다. 구현 검토(claude-codex)는 Then의 각
결과를 실제 테스트의 단언에 역으로 대조하고, 테스트 누락만 있으면 제품 코드 변경을 요청하지
않고 기존 테스트 보호·범위 규칙(needs_input)을 따른다.
초기 스캐폴드에서는 일반 unittest 테스트 메서드를 사용하고 subTest를 쓰지 않는다.

공통 CLI로 실제 검사를 실행한다. 각 시나리오에서 하나 이상의 테스트가 실행되고,
실행한 모든 테스트가 실패나 오류로 끝나며, 각 테스트는 해당 시나리오 도메인의 code_paths에서
발생한 NotImplementedError에 도달해야 한다. 예외가 없어야 한다는 Then을 단언하려고 그 예외를
잡아 실패시킨 테스트도 traceback에 그 NotImplementedError가 남으므로 도달로 인정한다.
unittest의 결과와 traceback에서 이를 확인한다. 선언된 red_check_ids도 전체 검사와
일치해야 한다. 빈 테스트, 이미 통과한 구현, import·문법 오류, 테스트 본문에서 직접
발생시킨 NotImplementedError는 준비 완료가 아니다. 업무 의미의 충족까지 자동 인증하지 않는다.
Red가 아닌 검사는 그 테스트를 쓴 쪽에 Red 규칙과 검사 출력(red_failure)을 돌려준다. 2번은
스캐폴드 작성자가 그 테스트 파일만 고치고 단언 검토를 다시 받는다. 3번은 인수 테스트 작성자가
이전 원문(previous_content)을 고친 전체 모듈을 반환하고 하네스가 다시 저장한 뒤 구현자의 단언
검토를 다시 받는다. 스텁은 바꾸지 않는다. Red 확인은 최대 세 번이며, 세 번째에도 관측된 Red가 전체 검사와 다르면 scaffold_not_red로
멈춘다. 선언된 red_check_ids가 전체 검사와 다르면 돌려주지 않고 바로 멈춘다.

검사 중 입력이 바뀌거나 보호 파일이 바뀌면 중단한다. 원본 요구와 대상 폴더도 배치 직전에
다시 확인한다. 검증된 추적 파일만 기존 파일을 덮어쓰지 않고 복사하고, 입력 fingerprint가
동일한 Red 기록을 보존한다. 이후 agent가 실제 프로젝트 위치에서 기준 검사를 다시 실행한다.

ready(종료 코드 0)는 구현 준비 완료이며 테스트 상태는 failed다. needs_input은 1,
error는 2다. ready 응답에 생성 파일, 요구사항 ID, fingerprint, red_check_ids와, 개발 순서
(`depends_on`의 선행 요구사항 우선)상 첫 요구사항을 가리키는 next_command를 제공한다. init은 구현을 자동 시작하지 않으며 오류·질문·초안·로그는 보존한다.
새 호출은 새 초안을 만든다. agent는 기존과 같이 한 번에 요구사항 하나씩 처리한다.

## AI 실행기 계약

```text
python -m harness [--root PROJECT] agent [--requirement ID]
    [--max-attempts 3] [--timeout-seconds 300]
```

프로젝트는 `harness.json`에 선택적인 `agent` 설정을 추가한다.

```json
"agent": {"workflow": "claude-codex", "code_paths": ["src"], "test_paths": ["tests"]}
```

두 경로 목록은 비어 있을 수 없고, 서로 겹치지 않는 기존 파일·디렉터리여야 한다.
`inputs`에서 추적하는 범위 안에 있어야 하며 `harness.json`은 수정 범위에 포함할 수 없다.
기존 check/run/status는 agent 설정 없이 계속 사용할 수 있다.
선택 필드 workflow는 codex 또는 claude-codex다. 생략 시 codex로 기존 동작을 유지한다.

실행 순서는 다음과 같다.

1. 공통 CLI의 check, run, status를 호출해 전체 기준 결과를 새로 만든다.
2. 요구사항을 지정하지 않으면 명세 순서대로 첫 실패 요구사항을 선택한다.
   codex 흐름은 이미 통과한 대상을 AI 없이 종료한다. claude-codex 흐름에서 모두
   통과했으면 requirement_required로 대상 선택을 요청한다. 명시적으로 선택한 대상은
   Claude 설계·검토를 실행하며 승인 없이는 완료하지 않는다.
   Claude 설계는 기존 명세와 코드에서 구현 단계와 테스트 전략을 읽기 전용으로 생성한다.
3. 테스트 단계에서 Codex가 실패 이유를 검토하고 필요한 테스트를 추가한다.
   기존 테스트의 기대 결과 변경을 막기 위해 새 파일 추가만 허용한다.
   이미 충분한 실패 테스트가 있으면 그대로 사용한다.
4. 선택한 요구사항을 다시 실행한다. Codex가 지목한 검사에 일반적인 비영 종료 코드가
   관측되어야 구현 단계로 진행한다. 실행 실패·시간 초과는 Red 증거로 사용하지 않는다.
   runner가 unittest인 검사는 실패한 테스트가 하나 이상이고, 그 모두가 단정 실패이거나
   선택한 요구사항의 code_paths에서 발생한 NotImplementedError여야 Red다. 테스트 로딩·import
   오류와 그 밖의 예외(누락된 의존성, 테스트 코드의 오류 등)는 Red 증거가 아니다.
   예외: auto가 implementation_defect로 판정된 QA 검사로 롤백하거나, 재개할 때 그 판정을
   복원한 경우(auto 1단계), 그 QA 검사에서는
   code_paths에서 발생한 예외(마지막 traceback 위치 기준)를 타입과 관계없이 Red로 인정한다.
   판정자의 결함 판정이 동작 근거를 대신하기 때문이다. 로딩 오류와 code_paths 밖의 예외는
   여전히 Red가 아니며, 이 때문에 멈추면 red_not_observed 메시지에 QA는 구현 결함으로
   판정했지만 자동 수정의 Red 기준을 충족하지 못했다는 사실을 밝힌다.
5. 구현 단계는 code_paths의 파일만 수정한다. 선택한 요구사항에 도메인이 있으면 그 도메인의
   code_paths로 좁힌다. Claude 검토의 수정 요청도 같은 범위로 제한한다. 테스트와 나머지
   추적 입력은 고정한다.
6. 구현 후 전체 검사를 실행한다. 선택한 요구사항이 통과하고, 기준 실행에서
   통과했던 검사에 회귀가 없으면 codex 흐름은 완료한다. claude-codex 흐름은 Claude가
   명세·설계·테스트·기준 실행 이후 diff·검사 기록을 검토하고 approved여야 완료한다.
7. 남은 실패, 회귀, 검토 수정 요청을 다음 Codex 시도에 전달한다. 구현 시도 상한은
   기본 3회이며 검토 재작업도 같은 한도를 사용한다. 변경 없는 재시도는 no_progress다.
   테스트 통과 상태에서 마지막 검토가 수정을 요청하면 review_rejected로 실패한다.

이미 통과한 대상을 선택했는데 최초 검토가 수정을 요청하면 테스트 단계로 이동하여
먼저 관측된 Red를 요구한다. 새 요구사항을 만들거나 기존 테스트를 완화하지 않는다.
설계 단계는 continue/needs_input, summary, question, steps, test_strategy를 반환한다.
검토 단계는 verdict(approved/changes_requested/needs_input), summary, question,
findings(id/path/issue/change)를 반환한다. 승인은 빈 findings, 수정 요청은 하나 이상의
구체적 finding이 필수다. 명세·테스트·허용 코드 경로 밖의 변경 요청은 needs_input이다.

자동 실행 한 번은 요구사항 하나만 처리한다. 기존에 실패한 다른 요구사항이 남아 있어도
선택한 요구사항은 완료할 수 있으며, 응답의 `project_status`로 전체 상태를 구분한다.
`resume`은 최신 질문 또는 사용량 한도 기록에서 원래 명령과 설정으로 재진입하고 현재 파일을 재검증한다.

## AI 실행기의 중단과 증거

| 결과 | 원인 |
| --- | --- |
| passed | 대상 요구사항 통과, 기존 통과 검사에 회귀 없음, Claude 흐름이면 검토 승인 |
| needs_input | 질문, 명세·허용 범위 위반, Red 부재, 실행 중 입력 변경, 검사 실행 환경 문제 |
| failed | 시도 한도 도달, 검토 수정 요청 미해결, 코드 변경 없는 반복 |
| error | AI 실행 실패·시간 초과·잘못된 응답, 검증 CLI 오류 |

종료 코드는 passed=0, needs_input/failed=1, error=2다.
중단 시 수정 내용을 자동으로 되돌리지 않고 이유와 변경 파일 목록을 기록한다.
허용 경로 검사는 inputs에 등록된 파일의 전후 비교다. 실행 중 변경 후 복원이나
inputs 밖의 파일까지 보장하는 보안 격리 수단이 아니며 Codex의 sandbox와 별개다.

`.harness/agent-runs/<session-id>/run.json`에 단계, 검증 실행 ID, 시도 횟수,
선택 요구사항, 전체 프로젝트 상태와 중단 이유를 저장한다. AI 호출마다 prompt,
JSON 응답, 표준 출력·오류를 같은 세션 폴더에 저장한다.
workflow, 단계별 provider, review_status를 기록하고 승인 시 review_fingerprint와 그 시점 추적
입력의 사본 경로(review_inputs)를 저장한다. 사본은 이후 최종 검토 diff의 기준점이다.
Claude 호출 전후의 추적 입력은 검증 기록의 fingerprint_after와 같아야 한다.
검토 중 입력 변경은 승인을 무효화한다. 설계·검토에서 추적 파일을 수정하면 중단한다.
검토에는 전체 검사 결과와 기준 실행 이후 변경 diff를 제공한다. 설계와 검토는 새 세션이다.
status 명령의 passed는 테스트 상태이며 AI 검토 승인을 포함하지 않는다. 검토 승인은
agent 실행의 run.json과 연결된 파일 상태에만 유효하며 변조 방지를 제공하지 않는다.

Codex 호출은 저장된 로그인과 모델 설정을 사용한다. workspace-write sandbox와
approval=never로 실행하므로 추가 권한이 필요한 작업은 실행기가 임의로 허용하지 않는다.
init의 명세 검수는 read-only sandbox로 실행한다.
프로젝트가 Git 저장소가 아닌 예제도 지원하며, CLI가 요구하는 저장소 확인은 명시적으로
생략한다. AI 프로세스의 시간 초과 시 프로세스 트리 종료를 시도하고 자동 재시도하지 않는다.
Claude는 저장된 로그인을 사용하며 --safe-mode, 읽기 도구 Read/Glob/Grep만 제공,
dontAsk, --no-session-persistence로 호출한다. MCP 도구는 허용하지 않는다.
관리 정책은 유지되며 이 도구 제한과 추적 파일 비교가 OS 보안 격리를 대체하지 않는다.

Codex 응답은 `outcome`(continue/needs_input), `summary`, `question`, `red_check_ids`다.
질문은 needs_input일 때 필수이며, 테스트 단계의 continue는 실패 검사 ID를 포함해야 한다.
실제 실패를 assertion 오류로 해석하는 판단은 여전히 모델과 검토자의 책임이다.
실행기는 테스트 단계와 구현 단계를 분리하고 관측된 실패·통과를 기록한다.

## 실행 환경 계약

계약의 선택 필드 `environment`는 사람이 정한 설치 명령이다.

```json
"environment": {"setup": [["{python}", "-m", "pip", "install", "requests==2.32.3"]], "timeout_seconds": 600}
```

setup은 비어 있지 않은 명령 배열 목록이고 timeout_seconds는 명령별 제한(기본 600초)이다.
environment가 있으면 하네스가 `.venv`를 지우고 새로 만든 뒤 setup을 차례로 실행한다.
`{python}`은 `.venv`의 Python으로 치환하며 검사도 그 Python으로 실행한다. agent와 auto는
세션 시작 시 한 번 환경을 다시 만들고, auto가 호출하는 agent는 그 환경을 다시 쓴다.
`setup` 명령은 같은 작업을 단독으로 수행한다. 환경이 없으면 run은 오류다.
설치 결과와 패키지 목록은 `.harness/setup-runs/<run-id>.json`에 저장하고, 실패하면
agent와 auto는 AI 호출 전에 needs_input(environment_setup)으로 중단한다.

run 기록은 설치된 패키지 목록(`importlib.metadata`)의 해시를 environment로 저장한다.
실행 전후 해시가 다르면 stale, 기록의 해시가 현재 환경과 다르면 그 결과를 stale로 본다.
environment가 없는 계약의 기록은 environment가 null이며 기존과 같이 동작한다.

`agent.network`(기본 false)가 true일 때만 Codex workspace-write 호출에
`sandbox_workspace_write.network_access=true`를 전달한다. 읽기 전용 호출에는 전달하지 않는다.
environment와 network는 harness.json에 있으므로 AI가 바꾸면 contract_changed다.
AI가 `.venv`를 바꾸는 것도 호출 전후 프로젝트 비교에서 범위 위반이다.

init과 auto의 `--environment FILE`은 setup, timeout_seconds, network, outputs 중 필요한 것을
담은 사람용 설정 JSON이다. setup이 있으면 init은 초안에서 환경을 만들고 설치된 패키지 목록을
available_packages로 Claude와 Codex에 전달한다. 설정은 AI를 거치지 않고 계약의 environment,
agent.network, outputs로 옮긴다. 초안의 `.venv`는 init이 끝나면 지운다.
`--environment`는 `--brief`와 함께만 쓸 수 있다.

## 생성 파일 계약

테스트와 코드는 스스로 만든 `tempfile.TemporaryDirectory()` 안에서 파일을 자유롭게 쓴다.
프로젝트 안에 써야 하면 사람이 계약의 선택 필드 `outputs`에 패턴을 적는다.
패턴은 프로젝트 기준 posix 경로에 fnmatch로 맞추며, 맞는 디렉터리는 그 아래 전체를 덮는다.
절대 경로, `..`, 역슬래시, `.git`·`.harness`·`.venv`로 시작하는 패턴은 거부한다.
inputs 안의 경로와 harness.json은 패턴이 맞아도 outputs가 아니다.
outputs에 해당하는 변경은 AI 호출 전후 비교에서 변경으로도 위반으로도 세지 않고,
auto의 QA 실행 전후 비교에서도 제외한다. 명세 지침은 파일을 다루는 API가 경로를 인자로
받게 하고, scaffold·테스트·QA 지침은 임시 폴더와 outputs 밖에 쓰지 않도록 한다.

## 자동 실행 계약

```text
python -m harness --root PROJECT auto [--brief FILE] [--max-attempts 3] [--timeout-seconds 300] [--jobs 1] [--wiki]
```

`--brief`가 있으면 빈 프로젝트에 init을 실행하고, 없으면 init으로 만든 프로젝트(ready 기록,
BRIEF.md, SPEC.md)를 이어서 실행한다. 다른 조합은 오류다.

1. 개발: 전체 검사를 한 번 실행한 뒤 요구사항마다 agent를 명시적으로 실행한다. 순서는
   `depends_on`의 선행 요구사항을 먼저 두고, 서로 의존하지 않는 요구사항끼리는 계약 순서를
   유지한다. 각 agent의 수정 범위는 그대로 자기 요구사항의 도메인이다.
   요구사항의 최신 agent 실행(세션 ID 순 마지막 기록)이 승인 상태이고 현재 통과하면 개발을
   건너뛴다. 승인 상태는 status가 passed이고, claude-codex 흐름이면 review_status도 approved인
   것이다. 과거 승인은 최신 실행을 대신하지 않는다. 최신 실행이 거절·중단·실행 중이거나 기록이
   없으면 다시 개발한다. 수정 요청은 새 승인으로 완료될 때까지 이어받는다. 그 사이 설계 중단이나
   Red 미관측이 반복되어도 지적을 보존하며, 현재 검사가 Green이면 테스트 단계에서 Red를
   확인한 뒤 구현·검토한다. Red를 관측할 수 없으면 red_not_observed로 중단한다. 지문이
   달라진 승인은 여기서 검토하지 않고 6단계에서 검토한다. agent가 passed가 아니면 그 결과로
   중단한다.
2. 독립 QA: QA 검사가 없는 요구사항마다 Claude가 `qa/test_qa_NNN.py` 모듈 하나를 JSON으로
   반환하고 하네스가 저장한다. Claude의 작업 폴더에는 BRIEF.md, SPEC.md와 init 초안의 src
   stub만 둔다. 하네스는 각 모듈을 `CHK-QA-NNN` 명령으로 실행하고, 실행 중 프로젝트 파일이
   바뀌면 inputs_changed, 증거가 바뀌면 무결성 표시와 함께 evidence_changed로 중단한다.
   outputs에 해당하는 경로는 이 비교에서 제외한다.
   QA 번호(NNN)는 요구사항에 고정되며 계약 배열이나 개발 순서가 바뀌어도 달라지지 않는다.
   요구사항의 QA가 끝났는지는 ID가 아니라 `kind`가 `qa`이고 그 요구사항의 시나리오에 연결된
   검사가 있는지로 정한다. 등록된 `qa` 검사는 ID와 파일명을 유지한다. 작성했지만 아직 등록하지
   않은 모듈은 쓰기 전에 auto 기록의 qa_slots(요구사항 → 검사 ID)에 소유자를 남기고, 재개하면
   그 소유자로 실행·판정한다. qa_slots가 없는 이전 기록이면 그 실행의 QA 작성 요청(prompt.txt의
   slots)에서 소유자를 복원한다. Context 구분자 앞에서 잘렸거나 JSON이 깨진 요청은 근거로 쓰지
   않고 다른 기록으로 판단한다. 소유자가 없는 요구사항은 계약 배열의 위치 번호를 쓰되, 어떤
   검사 ID나 기존 QA 파일이 이미 쓰는 번호면 둘 다 비어 있는 가장 작은 번호를 쓴다. 위치 번호의
   파일이 있는데 어떤 기록도 그 소유자를 밝히지 못하면 그 파일을 그대로 두고
   needs_input(qa_owner_unknown)으로 멈춘다(qa_files에 경로).
3. 등록: 통과한 모듈은 해당 요구사항의 모든 시나리오에 연결한 `qa` 검사로 계약에 추가하고
   inputs에 `qa`를 추가한다. 계약 변경과 QA 모듈 폐기는 하네스만 수행한다. QA 검사는
   `"runner": "unittest"`로 실행·등록되므로 skip, expectedFailure, 빈 실행은 종료 코드나 다른
   실패와 섞였는지와 관계없이 통과가 아니며
   등록 후 전체 검사에서도 같은 규칙을 적용한다. test_integrity로 실패한 모듈은 brief와
   무관한 규칙 위반이므로 판정자에게 보내지 않는다. 하네스가 `by: harness`인 qa_error로
   처리하고(brief_quote는 비움) 아래 qa_error 절차를 따른다.
4. 판정: 실패한 모듈은 Claude가 읽기 전용으로 판정한다. 작업 폴더에는 QA와 같은 파일과
   실패한 모듈만 있고 구현은 없다. 컨텍스트에는 실패 검사마다 검사 ID, 요구사항, 모듈 경로,
   종료 코드와 실패 이유를 넣고, unittest 결과 보고가 있으면 테스트 개수와 깨진 테스트마다
   테스트 ID, 실패 종류, 예외 타입·메시지, 프로젝트 안에서 예외가 발생한 파일, QA 모듈의 실패
   줄, 러너가 확정한 경우의 expected/observed를 넣는다. 메시지에 트레이스백이 들어 있으면(예:
   `RuntimeError(traceback.format_exc())`) 그 메시지는 통째로 빼고 실행 증거에만 남긴다. 원본 stdout·stderr는 트레이스백이 구현
   소스 줄을 인용하므로 판정자에게 보내지 않고 라운드의 results.json에만 보존한다. 결과 보고가
   없으면(시간 초과 등) 종료 코드와 이유만 보낸다. 응답은 summary/question/verdicts(check/verdict/brief_quote/
   reason)이며 실패 검사마다 verdict가 정확히 하나다. 판정 근거는 SPEC이 아니라 brief이고,
   implementation_defect와 qa_error의 brief_quote는 공백을 무시하고 BRIEF.md에 있어야 한다.
   어긋나면 invalid_response다. Codex는 판정하지 않는다.
   각 판정이 다루는 모듈 버전은 하네스가 실행한 버전이고, 판정자는 그 버전을 작업 폴더에 복사해
   읽는다. 사본을 만든 직후 판정자를 부르기 전에 각 사본을 실행한 버전과 대조하고, 다르면(실행과
   복사 사이에 저장한 경우, 나중에 되돌려 원본이 실행 당시와 같아지는 경우 포함) 판정 없이
   changed_files와 함께 needs_input(inputs_changed)으로 멈춘다. 판정 응답을 받은 직후, 모듈을 폐기하거나 결함을 등록하기 전에 그 라운드에서 실패한
   모든 모듈(하네스가 test_integrity로 처리한 모듈 포함)을 이 버전과 대조한다. 하나라도
   다르면(판정을 기다리는 동안 저장한 경우 등) 그 라운드의 verdicts만 기록한다. 어떤 모듈도
   폐기·등록·롤백하지 않고 changed_files와 함께 needs_input(inputs_changed)으로 멈추며, 이
   대조는 질문(qa_question)보다 먼저 한다. 편집본은 원래 경로에 남고, 다시 실행하면 현재 모듈을
   새로 실행하고 판정한다.
   - needs_input: 질문과 함께 needs_input(qa_question)으로 중단한다.
   - qa_error: 모듈을 `discarded/`에 보존하고 삭제한 뒤, 이전 내용과 판정을 다음 QA 작성에
     전달한다. 같은 검사가 한 실행에서 두 번 qa_error면 needs_input(qa_rejected)이다.
   - implementation_defect: 판정을 run.json의 qa_defects(check/requirement/test/definition/
     module_sha256/recorded_at)에 먼저 저장한다. definition은 등록할 QA 검사 정의 전체(runner,
     command, 시나리오 등)이고, module_sha256은 판정이 다룬 모듈 버전의 해시다. 그다음 검사를 계약에
     등록하고 해당 요구사항의 agent를 다시 실행한다. 한 라운드에 결함이 여럿이면 1단계의 개발
     순서대로 다시 실행하므로 선행 요구사항을 먼저 고친다. 롤백 라운드는 --max-attempts까지이며 넘으면
     failed(qa_rollback_limit)다.
     재실행 시 1단계에서 개발하는 요구사항에는, 이전 auto 실행이 저장한 결함 판정 가운데 다음
     조건을 모두 만족하는 것을 재판정 없이 복원해 같은 Red 예외를 적용한다. 같은 ID의 QA 검사가
     기록된 definition과 똑같은 정의로 계약에 등록되어 있고, 모듈의 sha256이 판정 당시와 같으며,
     판정 이후 그 요구사항의 agent 실행이 passed로 끝난 적이 없어야 한다. 검사 정의나 모듈이
     바뀌었거나 definition이 없는 이전 기록이면 복원하지 않고 일반 Red 기준을 적용한다.
5. 모든 요구사항에 QA 검사가 등록되면 전체 검사를 실행한다. passed가 아니면
   failed(final_verification)다. passed면 그 검사 기록의 fingerprint_after를 최종 지문 F로 정한다.
6. 승인 확정: claude-codex 흐름에서 요구사항마다 최신 agent 실행을 확인한다. 승인 상태이고
   review_fingerprint가 F면 그대로 쓴다. 승인 상태이지만 지문만 다르면 F의 검사 기록을 근거로
   읽기 전용 최종 검토를 새 agent 기록으로 실행한다. 이 검토는 설계·구현 없이 직전 검토 응답,
   직전 승인 사본 이후의 diff, F의 검사 기록을 받는다. 검토 기록은 `.harness/`에만 쓰므로 F는
   바뀌지 않는다. 수정 요청은 failed(review_rejected), 질문은 needs_input, 검토 중 입력 변경은
   needs_input(inputs_changed)으로 최종화를 멈춘다. 다시 실행하면 그 요구사항을 1단계에서 다시
   개발한다. 모든 요구사항의 최신 실행이 F에 대해 승인되면, 완료 기록 직전에 추적 입력의 지문을
   다시 계산한다. 입력을 읽을 수 없거나 F와 다르면 needs_input(inputs_changed)과 stale 상태를
   기록하고, 일치하면 passed(qa_verified)로 완료한다.
   codex 흐름은 검토가 없으므로 최신 실행이 passed인지만 확인한다. 최신 실행이 승인 상태가
   아니면 그 실행의 status와 reason으로 중단한다.

`.harness/auto-runs/<session-id>/run.json`에 init 기록, 요구사항별 agent 기록, QA 라운드별
작성·실행 결과·등록·판정·폐기와 롤백 횟수를 저장한다. 라운드 폴더에는 QA와 판정의 작업 폴더,
AI 호출 자료, QA 실행 결과를 둔다. 다시 실행하면 현재 파일에서 재검증하고, 등록되지 않은
QA 모듈부터 다시 판정한다. 입력이 같고 모든 최신 승인이 유효하면 모델을 호출하지 않고
qa_verified로 끝난다. qa_error 횟수는 실행마다 새로 센다. 작업 폴더 제한은 입력 파일을
고르는 방식이며 OS 격리가 아니다.

## 인터뷰, 검토 지적과 재개

Master는 사용자가 정한 조건별 결과, 경계값, 오류, 전제와 제외 범위를 brief 본문에 원문으로 넣고 최종 확인을 받는다. `resume --answer TEXT [--after LINE]`은 보류된 질문에 승인한 문구를 삽입하고 같은 명령을 재실행한다. 답변과 전후 해시는 중단 기록 옆 `answer.json`에 남긴다. 초기화가 끝난 프로젝트에서는 추적되는 BRIEF.md에 답을 기록하므로 이전 지문은 stale이 된다.

검토 지적은 검토 범위 안에서 고유한 `id`를 갖는다. 검토자가 미해결 지적의 ID를 재사용하면 두 번째 지적에서 `needs_input(repeated_finding)`과 `repeated_ids`를 반환한다. 명세는 검수 라운드별로, 단언은 검사별로 비교한다. 구현 재작업은 열린 지적마다 `resolutions`에 `id`와 처리 내용 `action`을 한 번씩 반환하고, 검토자는 이를 실제 diff와 대조한다. ID가 없는 종전 기록은 다시 읽을 때 열린 지적에 임시 ID를 부여한다.

공급자 사용량 한도는 `needs_input(usage_limit)`이며 공급자가 제시한 해제 시각은 UTC `retry_at`으로 기록한다. `resume`은 알려진 해제 시각 전에는 모델을 호출하지 않는다. `resume --wait`은 그 시각까지 기다린다. 한도 중단 후 초기화는 컨텍스트와 초안이 일치하는 완료 단계의 응답과 출력 파일을 복원하고 Red를 다시 확인한다. 초기화 이후에는 현재 검사·미해결 검토·QA 증거로 이어간다.

## 병렬 개발, 브라우저 QA와 발행

`auto --jobs N`은 `depends_on`이 충족된 서로 다른 도메인을 최대 N개씩 묶는다. 각 Git worktree는 현재 추적 파일을 복사한 임시 저장소에서 시작한다. 병렬 배치의 변경을 합친 뒤 대상 검사와 직전까지 통과한 검사들을 실행한다. 경로 충돌, 회귀, 원본 변경은 통합을 중단한다. 각 worktree의 기록과 통합 결과는 auto 실행 폴더에 남긴다. 최종 승인은 프로젝트의 공통 지문 F에 대해 수행한다.

`browser_qa.start`는 로컬 앱 기동 인자 배열이다. `{python}`, `{port}`와 환경변수 `PORT`를 제공한다. `path`는 준비 확인 및 시작 URL 경로, `requirements`는 UI로 검증할 요구사항이다. 독립 QA가 작성한 브라우저 모듈은 `browser: true`인 unittest 검사로 등록된다. 각 테스트가 Playwright로 독립 브라우저 컨텍스트를 열었는지 확인하고, QA와 이후 전체 검사에서 같은 방식으로 실행한다.

`wiki` 또는 `auto --wiki`는 F의 전체 검사와 최신 요구사항별 승인을 확인하고 결정 기록과 결함 회고를 작성·검토한다. 본문에 쓰인 REQ·SCN·CHK는 F에서 통과한 ID여야 한다. 등록·폐기된 QA와 구현 변경은 실행 기록과 승인 시점의 사본으로 추적한다. 코드 작성 역할이 문서를 작성하고 설계 역할이 읽기 전용으로 검토한다. 통과 후 지문을 다시 확인하고 입력 밖의 `docs/wiki/README.md`에 발행한다. `.harness/wiki-runs/`가 그 근거를 보존한다.

## 검증 기준과 다음 단계

CLI를 외부 프로세스로 호출하는 인수 테스트로 정상·누락·실패·시간 초과·부분 실행·
변경 감지를 검증한다. 구현 전에 테스트 실패를 확인하고, 구현 후 통과를 확인한다.
하네스 자신의 `harness.json`도 같은 CLI로 검증한다.

실행기 테스트는 AI 응답을 대체하면서 실제 공통 CLI를 호출해 상태 전이를 확인한다.
Codex와 Claude 어댑터는 인자·표준 입력·구조화된 응답·오류 처리를 검증하고,
역할별 실행 순서, 거절 후 재검증, 질문·보호 파일·입력 변경 중단을 검증한다.
별도 재고 예제에서 실제 Claude 설계·검토와 Codex 구현 연결을 확인한다. 외부 모델을 사용하는 검사는 기본 테스트 실행에 포함하지 않는다.

릴리스 검증(CHK-RELEASE, `tests/test_release.py`)은 `examples/order_stock`의 brief로 임시 프로젝트를
만들고 실제 init·auto·검증 CLI 경로를 실행한다. 테스트 대역은 Claude·Codex 프로세스의 응답뿐이고,
테스트 실행·계약·실행 기록·프롬프트와 응답 파일은 하네스가 만든다. 선행 요구사항부터의 개발
순서와 도메인별 수정 범위, 도메인 stub에 도달한 초기 Red와 같은 검사의 Green, 결과·주문 상태·
가용 재고 중 하나를 어긴 구현의 검출, 독립 QA 실행과 판정 호출(구현 소스 줄 없는 판정 프롬프트),
최종 검토 거절과 중단 후 재개, `depends_on`과 runner가 없는 재고 예제 계약의 unverified → passed
→ stale 흐름을 확인한다. 모델을 호출하지 않으므로 일반 테스트 실행에 포함한다.

후속 후보로 기존 프로젝트의 명세 병합, 다른 언어의 초기 템플릿과 변경 파일별 영향 분석이 있다.
