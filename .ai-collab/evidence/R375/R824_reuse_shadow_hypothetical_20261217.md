# R824 재사용 그림자 «가정 집계(hypothetical)» — 설계·소급·시험 (2026-12-17)

상태: 작업 트리에만 있음 (미스테이징·미커밋) · 재사용 OFF 그대로 · 판정·실행 범위·통과 조건 변경 없음.
근거 지시: `R375_wait_causes_20261217.md` §3·§4-3 (통과 게이트가 전부 전체 회귀 조건이라 재사용 가능 수가 항상 0 · 반례도 못 셈).

## 1. 설계

| 항목 | 내용 |
|---|---|
| 바꾼 곳 | `.claude/scripts/lib/independent_verifier.py` — `_HYPO_ID_CAP`(3096) · `_reuse_hypothetical`(3099 신설) · `reuse_shadow`(3135 · 하위 항목 연결) |
| 기존 필드 | `mode·status·reusable·invalidated·counterexamples·counterexample_ids·new_nodes·gone_nodes·note` 의미·값 그대로 (기존 시험 12건 그대로 통과) |
| 새 하위 항목 | `reuse_shadow.hypothetical` 하나만 추가 |
| 가정 | 전체 회귀 조건을 무시하고, 직전 트리→이번 트리 diff 의 `impact_selection` `tests`(변경 시험·직접 참조·호출 추적 why) **밖** 파일의 직전 통과 nodeid 를 재사용했다 |
| 반례 | ① 영향 밖에서 직전 통과였는데 이번 실제 결과가 다름 ② 영향 밖 파일에 직전에 없던 nodeid (`by_kind` 로 구분 · id 는 상한 50) |
| UNKNOWN | 직전·이번 어느 한쪽 집합이 불완전·없음, 트리 해시·환경 지문 없음, diff 실패 → `{"status":"UNKNOWN","reason":…}` (숫자 없음) |
| 환경 지문 다름 | 재사용 불가로 셈 (`reusable 0 · counterexamples 0 · reason`) |
| 예상 절감 | 기록된 단계 시간(`symbol_first·targeted_first·rest_phase` 의 `sec`) 합 × 재사용 nodeid 비율 · 나머지 단계가 실제로 돈 경우만 · 없으면 `null` |
| 부분 범위 | 직전 기록 scope 가 full 이 아니면 `caveat` (직전에 돌지 않은 시험이 «직전에 없던 nodeid» 로 잡힘) |
| 크기 | 소급 실측 635바이트(반례 0) ~ 6,259바이트(반례 id 50개 상한) · 결과 파일 현재 약 50만 바이트 대비 1.3% 이하 |

`hypothetical` 필드: `status · impact_files · reusable · reusable_now · must_run · gone_nodes · counterexamples · by_kind · counterexample_ids · est_saved_sec · est_basis · assumption` (+ `reason`·`caveat` 해당 시).

## 2. 소급 표 (읽기 전용 · 같은 함수 `reuse_shadow` 적용)

대상: `.claude/state/regression-gate.*.json` 194개 중 `node_sets.executed_z` 가 있는 것 **3개** → 시간순 인접 쌍 **2개**.
변형 A = 영향 선택을 현재 작업 트리에서 재계산(함수 그대로) · 변형 B = 이번 게이트가 당시 기록한 `why` 를 영향 선택으로 사용.

| 쌍 (직전→이번) | 변형 | 직전 상태·범위 | 바뀐 파일 | 직전 E / 이번 E | 기존 reusable / 반례 | 가정 reusable(이번에 있음) | 반드시 실행 | 반례 (결과 다름 / 직전에 없던) | 예상 절감 |
|---|---|---|---|---|---|---|---|---|---|
| 36b451a4→2f515fbe | A | regression · targeted_only | 13 | 1511 / 3057 | 0 / 0 | 36 (36) | 3021 | 1543 (0 / 1543) · caveat | 19.9초 / 1691.4초 |
| 36b451a4→2f515fbe | B | 〃 | 13 | 1511 / 3057 | 0 / 0 | 0 (0) | 3057 | 1543 (0 / 1543) · caveat | 0.0초 / 1691.4초 |
| 2f515fbe→779fa5c3 | A | pass · full | 66 | 3057 / 3090 | 0 / 0 | 1906 (1906) | 1184 | **0** (0 / 0) | **1259.1초 / 2041.2초** |
| 2f515fbe→779fa5c3 | B | 〃 | 66 | 3057 / 3090 | 0 / 0 | 1906 (1906) | 1184 | **0** (0 / 0) | **1259.1초 / 2041.2초** |

전체 회귀 사유: 첫 쌍 = 과거 결함 많은 파일 변경(A)·공통 모듈 18개 참조(B) · 둘째 쌍 = `conftest.py` 변경(공통 설정·실행 기반).

읽는 법
- 첫 쌍의 반례 1543건은 «재사용이 놓친 실패» 가 아니다. 직전 기록이 영향 단계만 돈 부분 범위(1511건)라 나머지 단계 시험이 전부 «직전에 없던 nodeid» 로 잡힌 것 (`caveat`). 결과가 달라진 nodeid 는 0.
- 직전이 통과·전체 범위인 유효 표본은 **1쌍**. 그 쌍에서 영향 밖 1906건(이번 3090건의 61.7%)이 재사용 가능이었고 결과가 달라진 것·새 nodeid 는 0.
- 예상 절감은 nodeid 개수 비례 추정이다 (nodeid 별 시간 미기록 · 직렬 격리·수집 시간 포함).

## 3. 표본 수

| 항목 | 수 |
|---|---|
| 저장된 게이트 결과 파일 | 194 |
| nodeid 집합 보유 | 3 |
| 인접 쌍 | 2 |
| 직전이 통과·전체 범위인 유효 쌍 | **1** |
| 이력(`regression-gate-history.jsonl`) 통과 행 / 그중 전체 회귀 | 44 / 43 (nodeid 집합 없음 → 소급 불가) |

재사용 켜기 판단 근거로는 표본 부족. 이후 게이트부터 `hypothetical` 이 매 회 기록된다 (단, 격리 게이트는 새 사본에서 돌아 직전 기록이 없으면 UNKNOWN — 기존 3건 모두 당시 `reuse_shadow.status = UNKNOWN`).

## 4. 시험 (수정 전 실패 → 수정 후 통과)

추가 위치: 기존 파일 `.claude/scripts/tests/test_r350_staging_preflight.py` (새 파일 없음) · 7건.

| 시험 | 경우 |
|---|---|
| `test_r824_hypothetical_full_condition_no_counterexample` | 전체 회귀 조건 · 반례 없음 · 기존 필드 0 유지 · 시간 기록 없음 = null |
| `test_r824_hypothetical_counterexample_and_new_nodeid` | 반례 있음(결과 다름) + 영향 밖 새 nodeid · 영향 파일 안 새 nodeid 는 제외 |
| `test_r824_hypothetical_counterexample_ids_capped` | 반례 70 → id 50 상한 |
| `test_r824_hypothetical_unknown_when_either_set_incomplete` | 직전 없음 · 이번 불완전 → UNKNOWN (숫자 없음) |
| `test_r824_hypothetical_env_change_is_not_reusable` | 환경 지문 다름 → 재사용 0 |
| `test_r824_hypothetical_est_saved_only_from_recorded_phase_time` | 단계 시간 있을 때만 절감 추정 · res 의 status·tests·full 불변 |
| `test_r824_hypothetical_partial_prev_scope_is_flagged` | 직전 부분 범위 → caveat |

수정 전 (`-k "b263 or r824_hypothetical"`):
```text
E   KeyError: 'hypothetical'
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_full_condition_no_counterexample
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_counterexample_and_new_nodeid
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_counterexample_ids_capped
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_unknown_when_either_set_incomplete
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_env_change_is_not_reusable
FAILED tests/test_r350_staging_preflight.py::test_r824_hypothetical_est_saved_only_from_recorded_phase_time
================ 6 failed, 12 passed, 28 deselected in 19.34s =================
```
caveat 시험 수정 전: `KeyError: 'caveat'` · `1 failed, 46 deselected in 1.64s`.

수정 후 (가정 집계 6건 반영 시점 · 파일 전체 · 직렬):
```text
collected 46 items
======================== 46 passed in 70.09s (0:01:10) ========================
```
최종 실행 (caveat 포함 · 관련 3개 파일 · 워커 없이 직렬):
```text
tests\test_r350_staging_preflight.py ................................... [ 41%]
............                                                             [ 55%]
tests\test_R824_nodeid_sets_20261217.py ....................             [ 78%]
tests\test_gate_r375_b2.py ..................                            [100%]
======================= 85 passed in 469.42s (0:07:49) ========================
```

## 5. UNKNOWN · 한계

- 유효 표본 1쌍 — 반례 0 은 «안전» 의 증명이 아니다.
- nodeid 별 실행 시간 미기록 → 절감은 개수 비례 추정 (느린 시험이 영향 안/밖 어디에 몰렸는지 모름).
- 소급 변형 A 는 영향 선택을 **현재 작업 트리**에서 재계산한다 (당시 트리의 시험 파일 내용과 다를 수 있음). 변형 B(당시 기록 why)와 둘째 쌍은 수치 일치, 첫 쌍은 36 대 0 차이.
- 둘째 쌍의 전체 회귀 사유는 `conftest.py` 변경 — 이 조건에서 영향 밖 재사용이 일반적으로 안전한지는 미확인 (이 1회에서 결과 차이 0 이었을 뿐).
- 격리 게이트에서 직전 기록이 전달되지 않으면 그림자 전체가 UNKNOWN — 운영에서 실제로 measured 가 쌓이는지는 다음 게이트 결과로 확인 필요.
- 직전 통과가 flaky 로 이번에만 통과/실패한 경우와 실제 회귀는 구분하지 않는다.
- 직전 기록이 부분 범위면 «직전에 없던 nodeid» 수는 반례로 해석할 수 없다 (`caveat`).

## 추가 (12-17 10시): 운영에서 쌓이지 않던 원인과 수정
- 원인 [확인]: 격리 게이트는 작업 사본의 지난 결과를 지우고 시작하므로 `_prev` 가 항상 비었다. 그래서 2f515fbe·779fa5c3 의 `reuse_shadow` 가 모두 «직전 집합 없음» 이었고, 이후로도 영원히 측정되지 않는 구조였다.
- 수정: `independent_verifier._shadow_prev` — 메인 state 의 트리별 결과 중 가장 최근의 «통과 · 전체 범위 · 집합 완전 · 다른 트리» 기록을 비교용으로만 읽는다(최근 12개까지). 결과 재사용·판정·실행 범위에는 쓰지 않는다.
- 실제 기록 확인: 779fa5c3 에 적용 → 직전 2f515fbe 선택(0.03초) · 가정 재사용 1,906/3,090 · 반례 0 · 예상 절감 1,259초[추정].
- 시험: `test_r824_shadow_prev_reads_latest_full_pass_for_isolated_gate` (실패·부분 범위·손상 파일·같은 트리 제외, 직전 기록이 있으면 종전 그대로). 관련 20건 통과.
- 판단에 더 필요한 것: 표본(현재 유효 1쌍). 다음 게이트부터 1쌍씩 자동으로 쌓인다. 재사용은 독립 승인 전까지 OFF.
