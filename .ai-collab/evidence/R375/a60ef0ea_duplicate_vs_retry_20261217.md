# a60ef0ea `중복과정상재시도구분` — 시험 중복과 정상 재실행을 가르는 기록 (2026-12-17)

판정 30798f94 3항이 요구한 것: 실제 시험 중복과, 실패 뒤 정상 재실행을 가르는 정확한 nodeid·시도·단계 기록과 그 소비. 새 코드 없음 — 생산 `6f8a3447` 의 기존 기능을 연결한다.

| 구분 | 기록 (`lib/independent_verifier.py`) | 소비 (판정에 쓰이는 곳) | 시험 (게이트 `9690b24a5147` 에서 모두 passed) |
|---|---|---|---|
| 한 실행 안의 중복 | 3641~3668행: 같은 nodeid 의 `call` 이 두 번 오면 `duplicate_ids` · 준비/정리 단계 보고는 중복으로 세지 않음 | 3299~3312행: 하나라도 있으면 `coverage_complete=False` → 완전한 실행으로 인정 안 함 | `test_setup_and_teardown_reports_are_not_misclassified_as_duplicate_runs` |
| 수집 목록의 중복 | 1128~1155행·3669행: `duplicate_planned_ids`·`collection_mismatch` | 같은 곳에서 불완전 처리 | `test_duplicate_planned_nodeids_cannot_collapse_to_one_result` · `test_xdist_duplicate_worker_nodeids_block_plan` · `test_first_collection_record_already_reports_duplicates` |
| 실패 뒤 정상 재실행 | 3571행 `attempt_role`: `primary`(첫 실행) · `baseline`(HEAD 에서 실패한 시험만, 4620행) · `comparison_rerun`(작업본에서 실패한 시험만, 4633행) · 실행마다 `run_id`·시각 | 4650~4665행: 재실행에서도 실패하고 기준선은 통과 = 새 회귀 · 전체에서만 실패하고 양쪽 표적에서 통과 = 확인 필요(차단) | `test_r824_p0_baseline_or_rerun_error_cannot_become_preexisting` · `test_gate_uses_one_deadline_for_primary_baseline_rerun_and_perf` |
| 같은 실행을 여러 단계가 인용 | 같은 `run_id` 는 한 번만 저장하고 단계는 참조 | 4226행 `attempt_roles` 로 어떤 시도를 근거로 삼았는지 표시 | `test_stage_evidence_scopes_shared_failed_run_and_keeps_impact_nodeids` |
| 같은 원인의 반복 실패 | `failure_circuit` 지문 (판정에서 이미 인정) | 일시 오류도 반복되면 중단 | `test_repeated_transient_failure_stops_retrying` |

- 실제 게이트 기록: `9690b24a5147` 은 실행 4회 모두 `primary`, 계획 3,199 = 실행 3,199, 중복 0, 기록 오류 0.
- 한계: 이 게이트는 실패가 없어 재실행 역할이 실제로 쓰이지 않았다. 재실행 경로의 근거는 시험뿐이다. 속도 효과는 `M03_06동일조건비교` 로 남아 있다(미측정).
