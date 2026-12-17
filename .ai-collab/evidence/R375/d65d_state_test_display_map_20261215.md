# R375 d65df684 «상태시험매핑_상태줄웹표시증거» — 원문 상태 ↔ 기존 시험 ↔ 표시 (2026-12-15)

원문 요구(리뷰 1988·2027·2398): 정상/실패/timeout/취소/재시작/다중PC/자원부족 상태와 미검증 전파 차단의 기존 시험 매핑 + 상태줄·웹 표시 증거 · 기존 3fec/1489/ed50 증거 재사용 · 새 개발·전체 회귀 재실행 없음.
실행: 아래 11개 nodeid 표적 재실행 `pytest -rA` → 11 passed in 53.12s (2026-12-15 · HEAD bd7640ad 계열 작업 트리 · 원문 출력 아래).

| 원문 상태 | 기존 시험 (nodeid) | 시험이 확인하는 것 [확인: 시험 docstring·본문] | 상태줄 표시 | 웹 표시 |
|---|---|---|---|---|
| 정상 | test_gate_isolated.py::test_publish_reuse_restage_lock_and_failure | 격리 게이트 결과 게시·재사용·재스테이징 | 표시함: `test N통과(시각) · 회귀 신규실패 0` (statusline_context.py:2953~2977 · regression-gate.json) | 미구현 (1489 웹관제표시 pending) |
| 실패 | test_gate_isolated.py::test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree · test_gate_parallel_r375.py::test_parallel_finds_the_same_failure_as_serial | 주인 실패 = 실패 공유(다른 SHA 귀속 X) · 병렬도 직렬과 같은 실패 검출 · (A 실패 시 B 진행·C 차단은 기존 인정 032c7b40) | 표시함: 빨강 `N실패` · `신규실패 n` | 미구현 |
| timeout | test_gate_parallel_r375.py::test_4de3_run_with_peak_records_and_matches_run | 시간 초과 = TimeoutExpired + 자기 자식 프로세스만 정리 | 구분 표시 없음 — 결과 status ≠ pass 면 «실패» 색으로만 (timeout 사유 미구분) | 미구현 |
| 취소·강제 종료 | test_gate_isolated.py::test_kernel_lock_busy_forced_kill_release_concurrent_and_unknown | 보유자 강제 종료 = OS 가 잠금 해제·바로 실행 · 잠금 상태 확인 불가 = 실행 안 함(종료 1) | 구분 표시 없음 (마지막 결과만 표시) | 미구현 |
| 재시작 | test_r375_parallel_propagation_20261214.py::test_restart_after_kill_resumes_idempotently · test_gate_isolated.py::…owner_gone… (결과 없이 강제 종료 = 대기자가 1회 직접 실행) | 중간에 죽은 실행 감지·같은 커밋으로 마저 적용·그다음 건너뜀 | 구분 표시 없음 | 미구현 |
| 자원부족 | test_r375j_memory_admission.py::test_regression_gate_wait_blocks_on_absolute_shortage · test_gate_parallel_r375.py::test_735d_12_real_caller_does_not_run_pytest_when_not_admitted · test_r375_parallel_propagation_20261214.py::test_resource_shortage_shrinks_then_recovers | 절대 부족 = 게이트 대기·차단 · admission 없음 = pytest 실행 0·rc 3(통과 아님) · 전파 병렬도 축소 후 회복 | 구분 표시 없음 (검증skip 횟수만: statusline_context.py:952~984 trace blocked·unknown) | 미구현 |
| 미검증 전파 차단 | test_gate_isolated.py::test_stale_or_mismatched_result_never_published · test_r375_parallel_propagation_20261214.py::test_old_commit_after_new_is_refused | 지난 PASS·다른 트리·종료 코드 불일치 결과 게시 0 · 옛 커밋 늦은 실행 거부(역배포 없음) | 해당 없음 (게시 차단) | 미구현 |
| 다중PC | (없음) | 단일 PC 범위 — e48a2308·ed50aa60 다중PC충돌방지 external_blocked 와 같은 조건 | UNKNOWN | UNKNOWN |

## 판정 (정직 표기)
- 시험 매핑: 원문 상태 7개 중 6개 + 미검증 전파 차단 = 기존 시험 11개 매핑·재실행 pass [확인] · 다중PC = external_blocked(단일 PC).
- 상태줄: 정상·실패만 구분 표시 [확인] · timeout·취소·재시작·자원부족은 구분 표시 없음 [확인] → 미충족.
- 웹: 표시 화면 없음 (148979f9 웹관제표시 pending · 90차 관제 3fec 연결 미구현) [확인] → 미충족.
- 따라서 이 기준은 매핑 제출만으로 verified 아님 → 잔여 = 상태줄 게이트 상태 구분(timeout·취소·재시작·자원부족) + 웹 표시(1489·3fec 와 공통 구현).

## 표적 재실행 원문
```text
PASSED .claude\scripts\tests\test_gate_isolated.py::test_publish_reuse_restage_lock_and_failure
PASSED .claude\scripts\tests\test_gate_isolated.py::test_stale_or_mismatched_result_never_published
PASSED .claude\scripts\tests\test_gate_isolated.py::test_kernel_lock_busy_forced_kill_release_concurrent_and_unknown
PASSED .claude\scripts\tests\test_gate_isolated.py::test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree
PASSED .claude\scripts\tests\test_gate_parallel_r375.py::test_parallel_finds_the_same_failure_as_serial
PASSED .claude\scripts\tests\test_gate_parallel_r375.py::test_4de3_run_with_peak_records_and_matches_run
PASSED .claude\scripts\tests\test_gate_parallel_r375.py::test_735d_12_real_caller_does_not_run_pytest_when_not_admitted
PASSED .claude\scripts\tests\test_r375j_memory_admission.py::test_regression_gate_wait_blocks_on_absolute_shortage
PASSED .claude\scripts\tests\test_r375_parallel_propagation_20261214.py::test_restart_after_kill_resumes_idempotently
PASSED .claude\scripts\tests\test_r375_parallel_propagation_20261214.py::test_old_commit_after_new_is_refused
PASSED .claude\scripts\tests\test_r375_parallel_propagation_20261214.py::test_resource_shortage_shrinks_then_recovers
============================= 11 passed in 53.12s =============================
```

## 추가 (2026-12-17): 웹 표시 잔여 구현
- 위 표의 «웹 표시: 미구현» 은 12-15 이후 구현됨: 정상·실패·timeout·자원부족·중단 = `web-control._gate`·`_gate_kind` (시험 `test_d65d_gate_kind_and_stopped_marker`).
- 이번에 채운 것: **재시작·중단 구분** — 격리 게이트의 실제 시작 기록(`logs/gate-reuse.log` `run`)과 트리별 결과 파일을 대조(`_gate_runs`). 최근 3회를 «트리 · 상태 · 재시작 n회» 로 표시하고, 기록이 없으면 «미관측».
- 실제 확인: `web-control.py snapshot` → 779fa5c3 정상 · 2f515fbe 정상 · 36b451a4 실패(신규 회귀). 시험 `test_d65d_restart_and_interrupted_runs_are_distinguished` · 파일 전체 22 passed · 화면 스크립트 `node --check` 통과.
- 상태줄 구분 표시: 사용자 결정(83b7fe5a «상태줄 동결 유지»)으로 변경하지 않음 — 웹 표시로 대신할 수 있는지 범위 판정 요청.
- 다중 PC: 단일 PC 범위(external_blocked).
