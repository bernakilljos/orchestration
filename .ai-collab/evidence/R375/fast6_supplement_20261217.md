# R375 FAST6 보완 증거 (3c4eade2 판정 응답 · 2026-12-17)

- 새 시험·재실행 없음. 이미 통과한 게이트의 실행 기록에서 읽었다. 승인이 아니라 제출 자료다.

## 7131114a780604fb `대상발견호환성dirty검사` — 대상 쪽 수정·충돌·버전 (종결 요청)

| 조건 | 시험 → 게이트 79f214c86cfe 실제 결과 |
|---|---|
| 대상에서 고친 파일 = 덮지 않고 보류 (`target-custom` · 종료 코드 1 · 내용 그대로) | `test_phase20_v10_safety.py::test_merge_to_target_only_option_limits_changes` → 1 passed |
| 교체 직전에 사용자가 고침 = 감지·원본 보존 | `test_merge_pin_20261130.py::test_swap_modified_just_before_move_is_restored_and_held` → 1 passed |
| 새로 생긴 사용자 파일·읽기 불가·사용 중 파일 = 덮지 않음 | `test_merge_pin_20261130.py::test_no_clobber_unsupported_holds_and_preserves_user_file` → 1 passed<br>`test_merge_pin_20261130.py::test_unreadable_target_before_replace_is_unsafe_hold` → 1 passed<br>`test_merge_pin_20261130.py::test_swap_target_in_use_cannot_move_is_unsafe_held` → 1 passed |
| 킷 쪽 커밋 안 된 파일 = 전파 안 함 | `test_merge_pin_20261130.py::test_uncommitted_kit_file_is_not_propagated` → 1 passed<br>`test_merge_pin_20261130.py::test_uncommitted_kit_settings_change_is_not_propagated` → 1 passed |
| 버전 충돌: 옛 커밋이 새 판을 덮으려 함 = 거부 | `test_r375_parallel_propagation_20261214.py::test_old_commit_after_new_is_refused` → 1 passed |

## a56dc4a293979aff `외부차단구분` — 접근 실패를 «없음»·«정상» 으로 세지 않음 (격리 범위 인정 요청)

| 조건 | 시험 → 게이트 79f214c86cfe 실제 결과 |
|---|---|
| 저장소 없음과 확인 불가를 구분 | `test_r375_88_vcs_capability.py::test_none_and_unknown_are_distinct` → 1 passed |
| 도구 미설치 ≠ 저장소 없음 · 변경 목록 = 알 수 없음 | `test_r375_88_vcs_capability.py::test_tool_missing_is_not_none` → 1 passed<br>`test_r375_88_vcs_capability.py::test_changes_tool_missing_is_unknown_not_empty` → 1 passed |
| SVN 서버 오프라인 | `test_r375_88_vcs_capability.py::test_changes_svn_offline_both_and_kit_copies` → 1 passed |
| 권한 거부 | `test_r375_88_vcs_capability.py::test_6f0a_permission_denied_marker_is_unknown_not_none` → 1 passed |
| 원격 접근 불가 = 승인·소비 거부 | `test_broker.py::test_offline_or_unreachable_remote_fails_closed_once` → 1 passed<br>`test_r375_02e1_network_outage_20261214.py::test_review_approvals_reject_all_when_remote_unreachable` → 1 passed |
| 원격 불통 뒤 복구 = 정확히 1번 처리 | `test_r354_collab_queue.py::test_fault_github_unreachable_then_recover_exactly_once` → 1 passed |

- `네트워크차단격리`·`네트워크시험` 은 실제 네트워크를 끊는 시험이라 사용자 보류 그대로다. 위 시험은 모의·격리 저장소다.

## 1521b7a741c51805 `필수Hook예외` — 시간 소진 (종결 요청)

- Stop 경로에는 «전체 상한 초과로 건너뜀» 분기가 없다. 필수 검사 1개의 시간 제한(10초)이 곧 예산이며, 소진되면 `TIMEOUT` 으로 처리된다 (`tool-dispatch.py` `STOP_SYNC`·`main`).
- 격리 시험: `test_hook_resource_r375.py::test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning` → 1 passed (제한 1초 · 검사 30초 → 차단, 연쇄 재실패 → 경고 후 통과)
- **실제 운영 기록** (`.claude/logs/tool-dispatch.log` · 로컬): `2026-12-17T15:32:26 stop-request-ledger-gate: TIMEOUT` → 1회 차단 / `15:57:42 TIMEOUT` → `[경고] … 다시 판정을 못 냄 — 무한 차단 방지로 통과`. 두 분기 모두 운영에서 관측됐다.
- 함께 드러난 약점: 이 검사의 실측은 성공 123회 p50 3.8초 · p95 11.6초 · 최대 14.3초, 시간 초과 기록 16줄이다. 동작은 계약대로지만 제한 10초에 가깝다 → 원인 조사는 별도 후속(시간 제한은 바꾸지 않음).

## 남은 것 (이번에 채우지 않음)

- df8554c9 `manifest동적발견`: 하위 모노레포 구현은 게이트 `0ee35f816ddb` 검증 중. 통과 후 push·SHA 보고.
- 5b3bc151 `설치롤백_격리`: setup.bat 관리자 단계·Task Scheduler 실제 설치는 기록 없음 = 미확인. 관리자 실행은 사용자 승인 조건.
- 8f39808f: 독립 질의는 **검토자가 검색 결과를 보기 전에 질의와 정답 조건을 정해 리뷰에 적어 주면** 기존 측정기 `8f39808f_holdout_measure.py` 로 그대로 실행한다. 토큰은 UNKNOWN 유지.
- 1521b7a7 원문 잔여 3개(`실화면흐름_상태줄대조`·`시간CPU_RAM토큰전후실측`·`설치버전별검증`)를 원장 요구 기준에 추가해 자동 종결을 막았다.
