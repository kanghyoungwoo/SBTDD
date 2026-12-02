# 예제: 주문 확정과 재고 예약

두 도메인이 공개 API로 협력하는 작은 라이브러리를 brief 하나에서 개발하는 예제입니다. 요구사항은 [brief.md](brief.md)에 있습니다.

- 주문 도메인(`src/order`)은 주문의 확정 여부를 책임집니다. 주문 확정은 재고 도메인의 공개 예약 API를 호출하며, 재고를 직접 바꾸지 않습니다.
- 재고 도메인(`src/stock`)은 예약 가능 여부 판단과 가용 재고 변경을 책임집니다.

| 상황 | 결과 | 주문 | 가용 재고 |
| --- | --- | --- | --- |
| 수량 3, 가용 재고 5 | 확정 | 확정됨 | 2 |
| 수량 3, 가용 재고 2 | 거절 | 미확정 | 2 (변화 없음) |

## 실제 모델로 실행

설치·로그인된 Claude CLI와 Codex CLI가 필요하며 실제 사용량을 소모합니다. 대상 폴더가 없으면 새로 만들고, 이미 있으면 비어 있어야 합니다. 명령은 Harness 저장소 루트에서 실행합니다.

```powershell
python -B -m harness --root ../OrderStock init --brief examples/order_stock/brief.md
python -B -m harness --root ../OrderStock auto
python -B -m harness --root ../OrderStock status
```

`init` 뒤에 `SPEC.md`와 `harness.json`을 확인합니다. 의도한 계약은 다음과 같습니다. 모델이 만드는 ID와 문장은 실행마다 다를 수 있습니다.

- 계약 배열은 주문 요구사항(`REQ-ORDER-CONFIRM`, `DOM-ORDER`)을 먼저 두고, `depends_on`으로 재고 요구사항(`REQ-STOCK-RESERVE`, `DOM-STOCK`)을 선행 요구사항으로 지정합니다.
- `auto`는 선행 요구사항부터 개발하므로 재고 → 주문 순서로 진행합니다. `init` 응답의 `next_command`도 같은 순서에 따라 재고 요구사항을 가리킵니다. 각 구현 단계는 자기 도메인의 `code_paths`만 수정할 수 있습니다.
- 주문의 두 시나리오 테스트는 반환 결과, 주문 상태, 가용 재고를 함께 확인합니다. 거절하면서 주문을 확정하거나 재고를 차감하는 구현도 같은 테스트에서 실패합니다.

명세 확인 없이 끝까지 실행하려면 `auto --brief examples/order_stock/brief.md` 한 번으로 충분합니다.

## 모델 없이 반복 검증

릴리스 검증 테스트는 이 brief로 임시 프로젝트를 만들고 실제 `init`·`auto`·검증 CLI 경로를 실행합니다. 테스트 대역은 Claude와 Codex 프로세스의 응답(명세, 명세 검수, 뼈대, 설계, 구현, 리뷰, QA 작성, 판정)만 고정합니다. 테스트 실행과 계약·실행 기록, 프롬프트와 응답 파일은 하네스가 실제로 만듭니다.

```powershell
python -B -m unittest tests.test_release -v
```

| 테스트 | 확인 내용 |
| --- | --- |
| `test_example_runs_stock_before_order_through_judged_qa` | 재고 → 주문 개발 순서와 도메인별 수정 범위, 계약 순서와 QA 소유권 유지, 각 도메인 stub에 도달한 초기 Red와 같은 검사의 Green, 잘못된 구현 네 가지 검출, QA 테스트 실행과 실제 판정 호출 경로(판정 프롬프트에는 구현 소스 줄이 없음) |
| `test_final_review_rejection_blocks_completion_and_survives_an_interrupted_resume` | 최종 리뷰가 거절하면 전체 검사가 Green이어도 `qa_verified`가 되지 않음, 재개 중 다시 중단해도 지적이 다음 시도로 전달됨, 수정 근거 Red가 없으면 `red_not_observed` |
| `test_review_interrupted_while_green_completes_against_the_final_fingerprint` | Green 상태에서 최종 리뷰 전에 중단된 뒤 재개하면 현재 입력으로 승인받고, 최종 전체 검사와 승인 지문이 같을 때 `qa_verified` |
| `test_contract_without_depends_on_or_runner_keeps_its_status_flow` | `depends_on`과 `runner`가 없는 [재고 예제](../inventory/harness.json)에서 `check`·`run`·`status`가 `unverified` → `passed` → `stale`로 동작 |
