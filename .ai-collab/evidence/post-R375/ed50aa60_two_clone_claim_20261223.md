# ed50aa607f53fc60 단위 6 — 같은 PC 두 작업본 claim 격리 시험 (2026-12-23)

계획표: `.ai-collab/evidence/post-R375/Q01_Q13_reclass_20261223.md` 52행 («종결됨 · 실제 다른 PC = 제외 · 같은 PC 두 작업본 동시 claim 격리 시험 = B(소)») · 표 3 순서 6.

## 원 판정 (인용 · `origin/main:.ai-collab/reviews/R375.md`)
- 2424행: «ed50aa607f53fc60 — 독립착수증거 verified 유지, 다중PC충돌방지 external_blocked. e48a2308 및 기존 claim/lease/fencing 증거 재사용. **현재 PC 내 다중 세션 모의와 실제 다중 PC 보장을 구분.** … 중복 개발·시험 금지.»
- EXTERNAL8 3번: «다중 PC 실제 충돌방지는 후속 전파로 이관하고 기존 claim/lease/fencing과 중복 방지 기능·시험 보존. 실제 다른 PC 동시 실행 조건에서 충돌/중복/재개 증거 확보 전 다중 PC 보장 주장 금지.»

## 중복 확인 [확인]
- 기존 `tests/test_review_queue_r375.py::test_0ba3_claim_records_owner_and_real_start_and_refuses_second_session` = **한 작업본·두 세션 순차** claim (소유자·declared/changed·rc 3·기한 인수).
- `tests/test_claim_fencing_callers_20261218.py` = orca.db 워커 배치 claim 토큰 (ai-collab claim 아님).
- 한 작업본 **동시** claim · **두 작업본** claim · git 동기화 뒤 claim 은 시험 0건 (grep `cmd_claim|"claim"` 4파일 대조) → 새 시험은 이 세 경계만.

## 시험 `.claude/scripts/tests/test_ed50_two_clone_claim_20261223.py` (소스 변경 없음 · 격리 임시 git · push 없음)
| # | 경계 | 실측 결과 |
|---|---|---|
| ① | 한 작업본 · 4 세션 동시 claim | rc `[0,3,3,3]` · 소유자 1명 (OS 잠금 직렬화) |
| ② | 두 작업본 동시 claim (같은 후보) | **둘 다 rc 0** · 소유자 A=sess-a · B=sess-b · 잠금 파일도 작업본별 |
| ③ | A claim → commit → B 가 A 에서 pull → B 다른 세션 claim | rc 3 (거부) · 소유권 유지 · 다른 후보는 rc 0 |

결과: **3 passed in 24.77s** [확인].

## 발견 (결함 후보 · 수정 안 함)
- [확인] claim 배제는 **작업본 단위**다: state.json(`.ai-collab/state.json` · git 추적)과 잠금(`.claude/state/ai-collab-state.lock`)이 작업본마다 따로라, 같은 PC 라도 두 작업본은 같은 후보를 동시에 잡는다. 작업본 사이 보호는 state.json 이 git 으로 전달된 뒤에만 생긴다 (③).
- 이것이 다른 PC 사이 충돌의 같은 PC 모형이다 — **다중 PC 보장 증거가 아님** (리뷰 2424행 구분 유지). 고치려면 작업본 사이 공용 잠금/원격 lease 가 필요한데 `ai-collab-report.py` 는 이번 수정 금지 파일이고 새 엔진 금지 → 기록만. 해제 조건: 후속 전파(다중 PC) 단위에서 설계 결정.
- 시험 ② 는 현재 동작 고정이다: 작업본 사이 배제가 새로 생기면 이 시험이 깨지므로 그때 이 문서·판정을 갱신.

## 역검증 [확인]
claim 거부 분기(`if prev.get("sid") and prev["sid"] != sid and _claim_active(...)`)를 `if False:` 로 바꾼 사본(scratchpad `acr_broken/` · kit 미수정)으로 같은 시험 실행:
```text
FAIL test_same_clone_concurrent_sessions_exactly_one_wins [(0, ...), (0, ...), (0, ...
PASS test_two_clones_same_pc_claims_are_not_mutually_exclusive
FAIL test_claim_synced_through_git_blocks_other_clone_session
```

→ ①③ 은 배제 상실을 잡음. ② 는 반대 방향(배제가 생김) 감지용이라 이 주입으로는 통과가 맞음.

## 기존 계약 시험
`tests/test_review_queue_r375.py::test_0ba3_…` + `tests/test_r796_collab_state_real_kill_20261220.py` → **4 passed** (소스 무변경이라 전후 동일 판).

## 남은 것
- 실제 다른 PC 동시 실행 증거 = 후속 전파 (사용자 12-23 제외 범위) [미확인].
- 전체 회귀 게이트 미실행 (새 시험 파일 추가만) · 커밋·push 는 메인 몫.

## 12-31 갱신 — 같은 PC 두 작업본 배제 추가
- 시험 ② 는 «둘 다 성공» 고정에서 «정확히 1개만 성공» 으로 바뀜 (`ai-collab-report.py` `_peer_claims` · `_peer_owner`).
- 역검증 [확인]: 고치기 전 판에 새 시험 파일을 돌리면 7 실패·3 통과, 고친 판은 10 통과.
- 참고한 사례: https://github.com/dnd-it/action-lock (먼저 만든 쪽만 갖는 git ref 잠금 · 본문 읽음). 원격 ref 는 저장소에 자동으로 쓰게 되므로 채택하지 않고 이 PC 의 OS 잠금만 사용.
- 다른 PC 사이 배제 = 여전히 보장하지 않음 [미확인].
