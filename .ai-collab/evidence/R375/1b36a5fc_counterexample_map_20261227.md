# R375@1b36a5fc28f45d52 반례 범주별 시험 대조 (2026-12-27)

리뷰 a4abf400 의 1b36a5fc «반례별 대조 [미확인]» 보완. 요구 원문(R375 리뷰 5907행):
«일반 생성물 정리/사용자 직접 지시/(승인어)/부모·자식 bypass/명시적 deny/불명확 대상/외부 확인/경로 탈출/동시 실행/실패 후 재개 반례를 격리 시험. 기존 관측 이벤트와 승인 원장 구분 …»

시험 파일(모두 `.claude/scripts/tests/`):
- A = `test_0b0df31f_approval_edges_20261220.py` (부모 0b0df31f 승인 경계)
- B = `test_r258_own_cleanup.py` (자기 산출물 정리)

| # | 반례 범주 | 연결 시험 nodeid | 판정 |
|---|---|---|---|
| 1 | 일반 생성물 정리 | B::test_kit_temp_idle_removed_recent_kept_readonly_ok · B::test_r375c_ignored_user_file_kept_regenerable_cache_removed | 충족 |
| 2 | 사용자 직접 지시 | A::test_e_natural_language_needs_same_session | 충족 |
| 3 | (승인어) | A::test_b_word_not_approval_unless_exact_alone 외 test_b_* 8건 (단독 입력·30분·다른 세션·AI 예약 문구·세션 id 없음·부분 문자열 역검증) | 충족 |
| 4 | 부모·자식 bypass | A::test_e_child_request_not_approved_by_parent_word · A::test_e_no_parent_to_child_inheritance_feature_exists · A::test_e_list_waiting_carries_session_and_word_in_child_approves_nothing_of_parent | 충족 |
| 5 | 명시적 deny | A::test_d_expired_and_rejected_rows_not_consumable (rejected 행은 소비 불가) | 부분 — 승인 거부(rejected)만 · Claude Code 권한 규칙의 deny 와의 상호작용 시험은 없음 |
| 6 | 불명확 대상 | B::test_r375_psutil_missing_is_uncertain_kept · B::test_r375_git_failure_is_uncertain_kept · B::test_r375c_unreadable_folder_or_scan_timeout_kept | 충족 (불명 = 지우지 않음) |
| 7 | 외부 확인 | B::test_r375c_unreachable_remote_kept · B::test_r375d_remote_and_catfile_exit_codes_fail_closed | 충족 (원격 확인 실패 = 보존) |
| 8 | 경로 탈출 | A::test_a_dotdot_escape_is_outside_temp 외 test_a_* 7건 (.. · 접합점 · 등록 변조 · 섞인 경로 · 역검증) | 충족 |
| 9 | 동시 실행 | A::test_d_double_consume_race_only_one_wins · B::test_r375d_concurrent_run_locked_out_dead_lock_taken_over | 충족 |
| 10 | 실패 후 재개 | A::test_d_consumed_then_error_or_interrupt_cannot_be_reused · B::test_r375c_partial_delete_resumes_even_with_broken_git | 충족 |

실행: 위 시험만 골라 `pytest -k` → **61 passed, 95 deselected (16.88s)** [확인 · 12-27 12:4x · 작업본 HEAD 4bfe84eb 기준 · 이 두 파일은 미수정].

남은 것 (숨기지 않음):
- 5번 «명시적 deny» 는 승인 원장의 rejected 상태만 시험 · 권한 설정 deny 규칙과의 관계는 시험 없음 → 부분.
- 요구 뒷부분 «기존 관측 이벤트와 승인 원장 구분» 은 이 표 범위 밖 · 별도 확인 필요 [미확인].
