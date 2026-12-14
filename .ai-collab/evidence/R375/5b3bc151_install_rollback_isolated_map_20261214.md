# 5b3bc151 «설치롤백_격리» — 기존 격리 시험 대응표 (2026-12-14 · 재개발 없음)

원문: «실제 Windows 설치/업데이트/롤백은 격리 환경 우선 · 운영 변경/권한 상승은 별도 승인 · 코드/격리/설치/운영 구분».
kit 의 설치·업데이트 정본 = `merge-to-target.py` (대상 병합 · 백업 · 트랜잭션 저널 · 실패 시 실행 전 바이트 복구).

| 상황 | 기존 시험 (격리 tmp 대상 · 운영 무변경) | 확인 내용 |
|---|---|---|
| 설치 중 강제 종료 | test_r375_df85_txn_journal_20261214::test_kill_mid_write_leaves_journal_and_recovery_restores_exact_bytes | 저널 잔존 → 다음 실행이 원래 바이트로 복구 |
| 종료 뒤 재실행(업데이트) | ::test_next_run_recovers_then_applies_new_commit · test_r375_parallel_propagation_20261214::test_restart_after_kill_resumes_idempotently | 복구 후 새 커밋 적용 · 멱등 |
| 롤백 중 외부 변경 | ::test_external_edit_after_kill_is_preserved_not_overwritten · ::test_in_process_rollback_preserves_external_change_and_reports | 사용자 변경 보존·보고 |
| 경로 교체 공격 | ::test_parent_swapped_after_write_is_not_touched | 바뀐 부모 폴더 미접촉 |
| 저널 기록 실패 | ::test_journal_write_failure_means_no_target_write | 대상 쓰기 0 |
| 중간 네트워크 장애 | test_r375_parallel_propagation_20261214::test_injected_network_failure_mid_target_exact_rollback | 정확한 바이트 롤백 |
| 대상 하나 실패 | ::test_one_target_failure_others_succeed | 다른 대상 무영향 |
| 옛 커밋 재적용 | ::test_old_commit_after_new_is_refused | 다운그레이드 거부 |

## 범위 구분
- 코드·격리: 위 표 [확인] (df85 시험은 이번 게이트 트리 9b43597a 포함 · parallel_propagation 은 db3a2099 게이트 통과분).
- 설치(setup.bat 관리자 단계·Task Scheduler 등록)·운영: 격리 실측 없음 — 권한 상승이 필요해 별도 승인 대상 → UNKNOWN 유지.
- 요청: «설치롤백_격리» 중 kit 병합 설치/업데이트/롤백 범위를 위 기존 증거로 판정 · setup.bat 관리자 단계는 범위 밖(별도 승인) 동의 여부.
