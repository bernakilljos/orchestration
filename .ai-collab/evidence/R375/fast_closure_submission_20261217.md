# R375 빠른 종결 후보 제출 (2026-12-17)

- 기준 커밋 `aed6fa94` · 게이트 `79f214c86cfe` 상태 **pass** · 시험 3179건 · 원본 JSON sha256 `66d4819c3f0ec456` (로컬 보관)
- 이 표는 제출 자료이며 승인이 아니다. 시험 결과 열은 위 게이트의 실행 기록에서 자동으로 읽었다. 문서 해시는 기준 커밋의 blob 이다.
- **요청: 기준별로 인정 또는 부족분 한 줄.** 원장 기준 이름을 그대로 썼다.

## 1521b7a741c51805 (작업이 남았는데 멈추거나, 다른 세션 일 때문에 못 멈추는 문제를 막는 검사)

증거 문서: `closure_index_20261217.md` (b0e2a461293e)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `동시세션AB종료초기화` | pending | `test_r375_1521_session_lifecycle_20261214.py::test_session_clear_does_not_affect_other_session` → 1 passed<br>`test_r375_1521_session_lifecycle_20261214.py::test_gate_filters_by_session_id` → 1 passed<br>`test_r375_1521_session_lifecycle_20261214.py::test_gate_other_session_only_open_passes` → 1 passed<br>`test_r338_background_wait.py::test_candidate_started_by_another_session_is_not_offered` → 1 passed |
| `6시간활성작업` | pending | `test_r375_1521_session_lifecycle_20261214.py::test_stale_ledger_6h_old_unmodified_passes` → 1 passed<br>`test_r338_background_wait.py::test_old_ledger_still_blocks_owner_session_but_not_others` → 1 passed |
| `반복해제` | pending | `test_r375_1521_session_lifecycle_20261214.py::test_gate_loop_exceeds_allows_stop_after_max` → 1 passed<br>`test_r375_stop_reentry_20261215.py::test_repeat_without_progress_stops` → 1 passed<br>`test_r338_background_wait.py::test_no_progress_is_bounded_and_progress_or_new_turn_resets` → 1 passed |
| `알림누락` | pending | `test_r338_background_wait.py::test_failed_cancelled_lost_notice_and_resumed_session` → 1 passed<br>`test_r338_background_wait.py::test_official_background_tasks_field_preferred` → 1 passed |
| `필수Hook예외` | pending | `test_hook_resource_r375.py::test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning` → 1 passed |
| `손상원장` | pending | `test_r375_1521_session_lifecycle_20261214.py::test_corrupt_ledger_recovered_and_preserved` → 1 passed<br>`test_r375_ledger_corrupt_recovery_20261213.py::test_minor_damage_does_not_drop_items_or_reuse_id` → 4 passed<br>`test_r375_ledger_corrupt_recovery_20261213.py::test_lone_surrogate_add_saved_not_silent_success` → 1 passed |
| `사용자중단승인대기` | pending | `test_r375_stop_reentry_20261215.py::test_user_stop_request_is_respected` → 1 passed<br>`test_r338_background_wait.py::test_unrelated_session_and_user_stop_are_respected` → 1 passed<br>`test_r375_stop_reentry_20261215.py::test_p0_blocked_with_evidence_or_approval_is_not_nagged` → 1 passed<br>`test_r335_report_mode.py::test_latest_user_instruction_changes_contract` → 1 passed |

## 5b3bc151e503fb60 (오래 켜 둬도 기록이 무한히 쌓이지 않는지)

증거 문서: `5b3b_idle_queue_result.md` (876229b45675) · `5b3b_idle_queue_result.jsonl` (63c8640d294f)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `idle장시간_큐회수상한` | pending | 문서의 실측값으로 판정 요청 |
| `설치롤백_격리` | pending | 이번 제출에 없음 |

## a56dc4a293979aff (Git·SVN·둘 다·없음 환경에서 모두 동작하는지)

증거 문서: `a56dc4a2_vcs_consumer_matrix_20261217.md` (8a834c7a7dc8) · `a56dc4a2_vcs_consumer_matrix_20261217.json` (8b29aae9be55)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `전체E2E` | 기록 없음 | `test_r375_88_vcs_capability.py` → 25 passed |
| `중첩분리읽기전용동시세션행렬` | 기록 없음 | `test_r375_88_vcs_capability.py` → 25 passed |
| `네트워크차단격리` | 기록 없음 | 이번 제출에 없음 |
| `외부차단구분` | 기록 없음 | 이번 제출에 없음 |
| `전체E2E_중첩분리읽기전용동시세션행렬` | pending | `test_r375_88_vcs_capability.py` → 25 passed |
| `네트워크시험` | external_blocked | 이번 제출에 없음 |

## 7131114a780604fb (전파할 대상을 찾고, 커밋 안 된 파일을 잘못 덮지 않는지)

증거 문서: `df8554c9_discovery_policy_20261217.md` (3017e90a3270)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `대상발견호환성dirty검사` | pending | `test_r375_df85_propagate_discovery_20261214.py` → 10 passed<br>`test_r375_parallel_propagation_20261214.py` → 17 passed |
| `수신ACK` | external_blocked | 이번 제출에 없음 |
| `설정적용실행검증` | external_blocked | 이번 제출에 없음 |

## df8554c9d8a7131f (여러 프로젝트에 킷을 안전하게 전파하는지)

증거 문서: `df8554c9_discovery_policy_20261217.md` (3017e90a3270)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `manifest동적발견` | pending | 이번 제출에 없음 |
| `공통정책override분리` | pending | `test_r375_parallel_propagation_20261214.py::test_target_policy_is_really_consumed_on_apply` → 6 passed<br>`test_merge_pin_20261130.py` → 107 passed · 4 skipped |
| `dryrun_diff호환성` | pending | `test_r375_df85_propagate_discovery_20261214.py` → 10 passed |
| `격리fixture실패롤백` | pending | `test_r375_df85_txn_journal_20261214.py` → 6 passed<br>`test_r375_df85_real_kill_20261215.py` → 1 passed |

## 8f39808fe09f628e (과거 기억을 정확히 찾아오는지)

증거 문서: `8f39808f_recency_supersession_20261216.md` (2f13ceabfde0) · `8f39808f_holdout_after_rebuild_20261215.json` (3d4969e6d4ba) · `8f39808f_supersession_20261216.json` (bbffcadddfa8)

| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |
|---|---|---|
| `독립holdout` | 기록 없음 | 이번 제출에 없음 |
| `최신성` | 기록 없음 | 문서의 실측값으로 판정 요청 |
| `RSS토큰비용계측` | 기록 없음 | 문서의 실측값으로 판정 요청 |
| `동일조건비교_독립판정` | 기록 없음 | 이번 제출에 없음 |
| `독립holdout_최신성_RSS토큰` | pending | 이번 제출에 없음 |
