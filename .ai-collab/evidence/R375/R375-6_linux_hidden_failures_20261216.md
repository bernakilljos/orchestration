# R375#6 Linux 참고 pytest 숨은 실패 — 12-16 CI 원자료와 1차 분류

조회: GitHub 공개 API annotations (인증 없음) · 실행 49700447849(d22e5db8) · 49682937975(e35efa54) · Linux 3.11~3.14 작업 상태는 «success» 지만 pytest 요약은 rc=1.

## 요약 [확인]
| 실행 | 판별 실패 (수집 · 통과 · 실패 · 건너뜀) |
|---|---|
| d22e5db8 | 3.11 3052·2934·7·111 · 3.12/3.13/3.14 3052·2933·8·111 |
| e35efa54 | 3.11/3.12/3.13 3030·2912·7·111 · 3.14 3030·2911·8·111 |
- 종전(12-0x) 20건 → 7~8건 (서로 다른 시험 10개).

## 시험별 (두 실행 × 4판 = 8회 중 실패 횟수 · 메시지 요약) · 1차 분류 [추정 — 메시지만 · 본문 미대조]
| 시험 | 횟수 | 메시지 | 1차 분류 |
|---|---|---|---|
| test_r375_b21c_nongit_unmeasured::test_pre_install_lock_git_missing_with_repo_is_unknown_not_none | 7 | AssertionError | git 없음 모의가 Linux PATH·셸에서 다르게 동작 (환경 차이) 후보 |
| test_r375_b21c_nongit_unmeasured::test_git_missing_without_repo_stays_none | 6 | AssertionError | 같은 계열 |
| test_r375_8785_judgment_learning::test_review_first_pass_since_uses_only_independent_verdicts_after_improvement | 7 | CalledProcessError git -C … | 시험 fixture 의 git 설정(user·기본 브랜치) Linux 러너 차이 후보 |
| test_q06_ledger_idempotency::TestEdgeCases::test_surrogate_in_description_handled | 7 | UnicodeEncodeError '\ud800' surrogates not allowed | Linux 파일 시스템 인코딩(utf-8 strict) vs Windows — 실제 결함 가능(원장 쓰기 경로 surrogate 처리) |
| test_gate_parallel_r375::test_three_by_default_and_serial_when_not_safe | 7 | AssertionError: abc | 러너 CPU·자원 조건 의존 후보 |
| test_phase17_ops_fixes::test_8f39_post_edit_bg_python_path_msys_converted | 5 | IndexError | Windows 전용 경로(msys 변환) 시험의 Linux 미표시 후보 |
| test_r375_02e1_run_tree_owned_reap::test_parent_exits_first_grandchild_holding_pipe_is_reaped_on_timeout | 5 | 손자 프로세스 남음 | Linux 프로세스 그룹 회수 차이 — 실제 결함 가능 |
| test_r375_a79d_dispatch_starvation::test_concurrent_start_only_one_wins | 2 | [2,2,2,2,2,2] | 동시성 경합 (간헐) |
| test_block_grep_big_repeat::test_mechanism_superlinear_small_bounds | 2 | (0, 12) | 메모리 피크 샘플링 누락 — 작업본 수정(Windows peak_pagefile · Linux VmHWM · 기준 불변) |
| test_r375j_memory_admission::test_66_chunk_virtual_clock_no_spawn_after_deadline | 1 | assert (-1 == -1 and [] == [] … | 가상 시계 시험 간헐 |

## 판단 (참고 단계 필수화)
- 지금 필수화하면 Linux 판 전부 실패 → 먼저 건별 원인 확정·수정 (실제 결함 후보 2: surrogate 원장 쓰기 · 손자 프로세스 회수).
- 건별 확정(본문 대조·Linux 재현·수정 전 실패→후 통과)은 Codex 작업서 T11 로 위임 · 필수화는 0건 확인 뒤.
