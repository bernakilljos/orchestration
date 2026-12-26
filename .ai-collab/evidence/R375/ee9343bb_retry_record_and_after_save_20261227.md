# R375@ee9343bb (a60ef0ea) — 중복·정상 재시도 판정과 원장 차이 · after_save 실로그 재집계 (12-27)

요구(원장 ee9343bbe87adbbc · 검토 N9): «기존 중복/정상 재시도 판정과 원장 차이 확인 · M03~06 ABBA 자료 활용 · 게이트와 겹치지 않을 때 부족한 구간만 측정 · 실제 토큰·응답 미측정은 UNKNOWN · 유료 호출 임의 실행 금지».
이번 회차는 유료 호출 0건이고 측정용 pytest 도 돌리지 않았습니다. 아래 1·2 는 기존 기록을 읽어 집계한 것이고, 3 은 코드 수정과 시험입니다.

## 1. 차이 — 정상 재시도 기록이 게이트 기록에 남지 않음 [확인]

- 12-17 증거 `a60ef0ea_duplicate_vs_retry_20261217.md` 는 «실패 뒤 정상 재실행 = `attempt_role` primary·baseline·comparison_rerun · 실행마다 run_id·시각» 이라고 적었습니다.
- 실제 저장 기록을 집계한 결과입니다(읽기 전용 · `.claude/state/regression-gate*.json` 367개).
  | 항목 | 값 |
  |---|---|
  | 비교(기준선 + 표적 재실행)가 실제로 돈 게이트 (최상위 `comparison_timing` 있음 · 88차 재집계 정정: 키가 어디든 있는 파일 173) | 72 |
  | 저장된 `attempt_role` = primary (위 72개 기준 200 · 게이트 기록 367개 전체 533 · 메인 직접 재집계 · 앞 판 1,131 은 오기) | 200 |
  | 저장된 `attempt_role` = baseline · comparison_rerun | 0 · 0 |
  | orca.db 에서 comparison_rerun 이 든 행 | 대화 기록 1행뿐 (실행 기록 아님) |
- 원인: `lib/independent_verifier.py` 는 기준선·재실행 때 `_GATE_RUN_ROLE` 을 바꾸고 `_GATE_RUN_EVENTS` 에 실행 기록을 넣습니다. 그런데 게이트 기록(`res`)에는 단계별 `phase_evidence.run_events`(primary 단계)와 `comparison_timing`(시각·rc·실패 ID)만 옮깁니다. 기준선·재실행의 run_id·nodeid 결과는 `gate_timing.pytest_processes` 개수로만 남았습니다.
- 그래서 «같은 nodeid 가 두 번 = 정상 재시도» 를 저장 기록만으로는 가릴 수 없었습니다. 판정 로직 자체(새 회귀·순서 의존 분류)는 메모리 값으로 맞게 돌았습니다.

## 2. after_save 실로그 재집계 — 스트리밍 반영 전후 [확인 · 동일 조건 아님]

- 원본: `.claude/logs/prompt-dispatch.log` 의 `ledger-auto-register.ledger-write.lock-wait=` 줄 155건. 집계 스크립트는 기존 `a60ef0ea_ledger_write_stages_20261223.py` 를 그대로 씀.
- 경계: `trace.events()` 스트리밍 판이 들어간 커밋 `3ac3e174` (2026-12-24 12:44 KST).

| 구간 (ms) | 전 p50 | 전 p95 | 후 p50 | 후 p95 |
|---|---|---|---|---|
| 표본 | 112건 (12-22 10:45 ~ 12-24 09:43) | | 43건 (12-24 12:57 ~ 12-27 03:07) | |
| after_save | 254.0 | 1,499.9 | 165.0 | 384.6 |
| ledger_write | 575.0 | 2,217.1 | 434.0 | 1,124.6 |
| 훅 전체 (ledger-auto-register) | 747.5 | 3,088.0 | 556.0 | 1,715.8 |
| 프롬프트 처리 total | 1,882.0 | 7,219.8 | 1,941.0 | 5,268.7 |

- 한계: 자연 실사용 기록이라 부하·트리·시험 집합이 같지 않습니다. 그래서 개선 폭으로 주장하지 않습니다. 동일 조건 비교는 12-23 ABBA(`a60ef0ea_events_abba_20261223.md` · wall −84%)가 정본입니다. total p50 은 오히려 조금 늘었는데, 다른 훅 영향을 분리하지 않았습니다 [미분해].
- 토큰·응답 시간·완료율: [미측정 · UNKNOWN] (유료 호출 없이 잴 방법 없음).

## 3. 수정 (작업본 · 커밋은 b21 게이트 뒤 b22 묶음)

- `lib/independent_verifier.py` 비교 구간 끝: `res["comparison_run_events"]` = 이번 게이트의 baseline·comparison_rerun 실행 기록(run_id·역할·시각·rc·선택 시험·nodeid 결과). 판정·실행 순서는 바꾸지 않습니다(추가 필드만).
- 시험 `test_phase20_v10_safety.py::test_ee9343bb_comparison_reruns_are_recorded_with_roles`: 옛 판(`git` 스테이징 판 사본)에서 `assert [] == ['baseline', 'comparison_rerun']` 로 실패 → 새 판 통과. 기존 `test_r824_p0_baseline_or_rerun_error_cannot_become_preexisting` 도 새 판에서 통과(2 passed · 137초).
- 남은 것: independent_verifier 계약 시험 전체는 게이트 몫(b22) · M03~06 동일 조건 CPU/RSS 재측정은 게이트와 겹치지 않을 때 단독.
