# R824 — 게이트 범위 변수 시험 유출로 생긴 이력 오염 (2026-12-14)

## 결함
- `gate-isolated.py` 가 게이트 프로세스에 `ORCH_GATE_HISTORY_DIR=<메인>/.claude/state` 를 넘김 (일꾼 peak·예약 이력 공유 목적).
- 이번 묶음에서 `_gate_history_append` 기록 위치를 `_gate_state_dir(cwd).parent/logs` 로 바꿈 → 이 변수가 **시험 자식 프로세스까지 상속**돼,
  시험 속 임시 저장소 게이트(`iv.regression_gate(tmp)`)가 메인 저장소 `logs/regression-gate-history.jsonl` 에 행을 씀.
- 영향: 게이트 9b43597a 신규 실패 `test_gate_r375_b2::test_i15_conditions_and_history_recorded`(2회 · 단독 재시험도 실패) + 메인 이력 오염.

## 오염 행 (원본 보존 · 정상 이력과 분리)
| 항목 | 값 |
|---|---|
| 원본 | `gate_history_test_leak_rows_20261214.jsonl` (이 폴더 · 메인 `.claude/logs/regression-gate-history.polluted-20261214.jsonl` 과 동일 바이트) |
| 행 수 | 124 (정상 이력 165 중) · sha256 앞 16 = 4abe0cf2c23d8f7d |
| 시각 | 12-14 15:47:20 ~ 16:38:14 (게이트 2회 실행 구간과 일치) |
| 상태 분포 | pass 80 · blocked 14 · inputs_changed 10 · unverified 6 · syntax_error 6 · regression 2 · preexisting 2 · incomplete_staging 2 · skip 2 |
| 분리 기준 | 행의 `tree` 가 메인 저장소 객체에 없음 (`git cat-file -e` 실패 = 시험 임시 저장소 트리) · 판단 추측 X |
| 학습 영향 | **있음 [확인]** — 오염 행이 «최근 30회 창» 을 차지해 실제 게이트 근거를 밀어냄: 오염 포함 시 `timing_sensitive_tests` = 0건 · 분리 후 = 2건(test_render_motion_r375 2) · 즉 오염이 남으면 시간 민감 시험이 병렬 단계로 되돌아가 전체 전용 실패 재발 가능 |

## 수정
1. 3a719a91: `independent_verifier._strip_gate_scope` — 시험 자식 env 4곳(collect·batch·_pytest_run·반례 재실행)에서 게이트 범위 변수 제거 · 시험 `test_gate_scope_env_not_leaked_to_test_children` (수정 전 FAIL)
2. 후속(다음 묶음): `GATE_SCOPE_ENV` 에 `REGRESSION_GATE_TIMEOUT_SEC` 추가 · 운영자 조정 변수 `GATE_OPERATOR_ENV` 18종을 conftest 자동 fixture 가 시험마다 제거 → 바깥 셸·게이트 설정이 시험 결과를 바꾸지 않음 ·
   보존(시험에 필요): `ORCA_GATE_TIMING_TESTS` · `ORCA_BATCH_OUTCOMES` · `ORCHESTRATION_ROOT`·`TEMP`·`TMP`(병렬 스냅샷 격리) · 시험 `test_outer_gate_and_operator_env_do_not_reach_tests`

## 병렬 스냅샷 간 오염 점검
- 상태 DB·임시 폴더: `_isolation_env` 가 스냅샷마다 `ORCHESTRATION_ROOT`=worktree · `TEMP/TMP`=<worktree>.tmp [확인 · 기존]
- 결과 파일: `regression-gate.<tree12>.json` — 트리별 파일명 · 같은 트리 동시 실행은 `gate-isolated.running.json` 단일 실행 [기존]
- 공유 이력(의도): 게이트 프로세스만 메인 `logs/regression-gate-history.jsonl` 에 1행 append · 시험 자식은 이제 기록 불가
- 미확인: 두 스냅샷 게이트가 같은 순간 append 하는 경합(행 단위 append · 실측 없음) → UNKNOWN
