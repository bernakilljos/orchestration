# R375 잔여 7건 — 기준별 기존 증거 연결표 (2026-12-17 · 독립 판정 요청용)

- 방법: 새 구현·재시험 없이 이미 있는 코드·시험·실행 기록만 읽었다. 시험은 이름이 아니라 본문을 열어 그 기준을 검증하는지 확인했다. DB 는 읽기 전용(`mode=ro`)으로만 열었다.
- 게이트: `.claude/state/regression-gate.779fa5c3c5f5.json` — status `pass` · 계획 3,090 / 실행 3,090 · passed 3,074 · skipped 16 · 실패 0. 아래 «게이트» 열은 이 파일의 실행 nodeid 목록(`node_sets.executed_z`)을 풀어 하나씩 찾은 결과다.
- «게이트 판 = 현재 판» 은 게이트 트리의 파일 blob 과 현재 인덱스 blob 이 같다는 뜻이다(`git rev-parse <tree>:<path>` 대조). 다르면 그 시험의 현재 판은 아직 게이트를 거치지 않았다.
- 표기: [확인] 직접 읽거나 센 것 · [추정] 가정 포함 · UNKNOWN 기록 없음. 이 문서는 연결표이며 합격 선언이 아니다. 판정은 독립 검토 몫이다.

## 요약

| key | 기준 수 | 요청 가능 | 부족 | UNKNOWN·범위 결정 대기 |
|---|---|---|---|---|
| 1521b7a7 | 7 | 7 | 0 (원문의 화면 대조·전후 자원 실측은 기준 이름 밖 잔여) | 0 |
| a60ef0ea | 4 | 3 | 1 (M03_06동일조건비교) | 0 |
| df8554c9 | 4 | 1 (격리fixture실패롤백) | 3 (현재 판 게이트 미실행) | 0 |
| 3fec6744 | 4 | 2 | 1 (PC별AUTO_DEV자원추세) | 1 (상태줄근거링크 — 범위 결정) |
| 87855695 | 4 | 0 | 4 (운영에서 독립 승인 경험 재사용 0건 · holdout 관측 1/10) | 0 |
| 8ec5eb10 | 3 | 2 (한계 명시 조건) | 1 (동일부하전후 CPU/RSS·spawn 수) | 0 |
| 996f622c | 4 | 0 (훅 디스패처 경로만 부분) | 실제호출그래프·간접호출_자식상속 | 버전별원문범위매핑 UNKNOWN |

## 1. 1521b7a7 — 격리 시험 7기준

원문: «격리 시험: 동시 세션 A/B 종료 및 초기화, 6시간 이상 활성 작업, 동일 잔여 반복 해제, 백그라운드 알림 누락/실패, 필수 Hook 예외/시간 초과/예산 소진, 손상 원장, 정상 완료, 사용자 중단 및 승인 대기. 실제 Windows에서 보고→잔여 실행→검증→완료 흐름과 상태줄 대조 … 시간/CPU/RAM/토큰 전후 실측 …»

직전 판정(2331)의 지적 2건 확인: ① «최신 실행 결과 연결» → 아래 게이트 열 ② «`test_session_clear_does_not_affect_other_session` 이 B 를 clear 뒤에 만든다» → 현재 판(66~79줄)은 A 2건·B 1건을 **먼저** 만든 뒤 A 를 clear 하고 B 가 원장에 남는지, 보관 파일에 A 2건만 있는지 본다 [확인].

| 기준 | 시험(본문에서 확인한 검증 내용) | 게이트 |
|---|---|---|
| 동시세션AB종료초기화 | `test_r375_1521_session_lifecycle_20261214.py::test_session_clear_does_not_affect_other_session` (A·B 동시 존재 → A clear → B 유지) · `::test_gate_filters_by_session_id` (B 미완료만 차단 rc 2) · `::test_gate_other_session_only_open_passes` (양성 대조 rc 0) · `test_r338_background_wait.py::test_candidate_started_by_another_session_is_not_offered` | 4건 passed |
| 6시간활성작업 | `…1521…::test_stale_ledger_6h_old_unmodified_passes` (원장 mtime 7시간 전 → 남의 세션 0 · 소유 세션 2) · `test_r338…::test_old_ledger_still_blocks_owner_session_but_not_others` (원장 바이트 불변까지 확인) | 2건 passed |
| 반복해제 | `…1521…::test_gate_loop_exceeds_allows_stop_after_max` (rc 2,2,2,0 · 항목은 pending 그대로) · `test_r375_stop_reentry_20261215.py::test_repeat_without_progress_stops` · `test_r338…::test_no_progress_is_bounded_and_progress_or_new_turn_resets` (실제 진척·새 턴이면 다시 이어감) | 3건 passed |
| 알림누락 | `test_r338…::test_failed_cancelled_lost_notice_and_resumed_session` (failed·killed·stopped · 알림 유실 · 90분 뒤 해제 · 세션 재개) · `::test_official_background_tasks_field_preferred` | 2건 passed |
| 필수Hook예외 | `test_hook_resource_r375.py::test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning` (rc 1 과 시간 초과 → 1회 차단 · 연쇄 재실패는 통과+경고 · 보조 훅 실패는 통과) | 1건 passed |
| 손상원장 | `…1521…::test_corrupt_ledger_recovered_and_preserved` (차단 rc 2 · 손상 파일 바이트 보존) · `test_r375_ledger_corrupt_recovery_20261213.py::test_minor_damage_does_not_drop_items_or_reuse_id` (bom·nul·bad8·cp949 4종) · `::test_lone_surrogate_add_saved_not_silent_success` | 6건 passed |
| 사용자중단승인대기 | `test_r375_stop_reentry…::test_user_stop_request_is_respected` · `::test_p0_blocked_with_evidence_or_approval_is_not_nagged` (approval_required 는 후보 아님) · `test_r338…::test_unrelated_session_and_user_stop_are_respected` · `test_r335_report_mode.py::test_latest_user_instruction_changes_contract` | 4건 passed |

- 위 6개 시험 파일 모두 게이트 판 = 현재 판 [확인].
- 판정: **7기준 모두 요청 가능.**
- 기준 이름 밖 잔여(원문에는 있음): 필수 Hook «예산 소진» 전용 반례는 위 시험에 없다(예외·시간 초과만) · 실제 Windows 화면 흐름과 상태줄 대조(화면 캡처 차단) · 시간/CPU/RAM/토큰 전후 실측. 요청할 때 이 셋을 미충족으로 함께 적는다.

## 2. a60ef0ea — 표적 시험 선택·보수적 검증

원문: «속도: 기존 AST/의존성/동적 호출/변경 diff로 중간 표적 시험 선택, 영향 불명확·핵심 변경은 보수적 검증. 필수 회귀 게이트 및 보안 Hook 유지. 실제 중복과 정상 재시도 구분, 질문 우선 처리 및 안전한 비동기화, M03/06 p50/p95 및 CPU/RSS/토큰/완료율 동일 조건 비교. 30~50% 단축은 목표만.»

| 기준 | 근거 | 게이트 | 판정 |
|---|---|---|---|
| AST의존성표적시험선택 | `lib/independent_verifier.py:502` `impact_selection` — 바뀐 파일 → 호출자 2단계(`_refs` · 주석·문장 언급 제외) → 시험 참조 · git 공동 변경 이력 · 훅 등록표(`_hook_registrations:427`). 시험 `test_impact_ast_r375.py::test_real_references`(5경우) · `::test_mentions_are_not_references`(4경우) · `::test_syntax_error_falls_back_to_text` · `::test_registered_hook_with_direct_test_is_selected` · `test_phase20_v10_safety.py::test_impact_selection_follows_callers_and_name_variants` · `::test_impact_selection_uses_cochange_history`. **운영 실행 기록**: 게이트 결과 파일 자체에 `why` 56개 시험 파일·선택 사유, `targeted_first` 영향 시험 1,164 passed(550초) 뒤 나머지 1,899 passed 가 남아 있다 | `test_impact_ast_r375.py` 17/17 · `test_phase20_v10_safety.py` 133/133 passed · 게이트 판 = 현재 판 | 요청 가능 |
| 보수적검증유지 | 같은 함수: `_FULL_ALWAYS`(공통 설정) · 계약 파일 · `_DEFECT_FULL=3`(326줄) · `_FANOUT_FULL=8`(323줄 · 2단계 호출자 포함) · `_TESTS_FULL=80`(354줄) · 이름이 짧아 추적 불가 → 전체 회귀 · 사용자 `--full`/`REGRESSION_GATE_FULL`(5171줄). 시험 `::test_impact_selection_full_for_common_module_and_unknown` · `::test_impact_selection_full_when_second_hop_caller_is_common` · `::test_impact_selection_full_when_too_many_tests` · `::test_impact_selection_contracts_and_past_defects` · `::test_regression_gate_risk_tier_and_user_forced_full` · `test_impact_ast_r375.py::test_registered_hook_without_direct_test_is_full`. 운영 기록: 이 게이트의 `full` = «공통 설정·실행 기반 변경 (conftest.py)» → 전체 실행 | 위와 같음 | 요청 가능 |
| 중복과정상재시도구분 | `test_r375_791c_failure_circuit_20261214.py`(분류 6종 · 제한 재시도 · 회로 열림 · 반열림 · 성공 시 초기화) 19건 · `…_wired_20261214.py`(상태줄 git·tool-dispatch 연결: 일시 실패 1회 재시도 · 비일시 실패 재시도 안 함 · 정책 차단과 정상 종료는 그대로) 11건 | 30/30 passed · 게이트 판 = 현재 판 | 요청 가능 — 단, 범위는 **프로세스 생성 실패**의 반복/재시도 구분이다. 회귀 게이트 재실행의 중복/정상 구분은 `R375_wait_causes_20261217.md` §1 관측(같은 트리 재실행 7건 · 앞 실행 통과 0건)뿐이고 전용 시험은 못 찾았다 |
| M03_06동일조건비교 | 동일 조건 비교 원본 없음. `test_question_latency_r375.py` 5/5 passed 는 코드 계약 시험이지 p50/p95 비교가 아니다. `4f1cfd1e_24h_time_result.md` 는 «작업 내용은 통제되지 않음» 을 스스로 밝힌다 | — | **부족** |

- 가장 작은 작업(M03_06): 게이트가 돌지 않는 구간에 같은 질문 프롬프트 묶음을 기존 `0349_next_actions_ab_measure.py` 방식(ABBA)으로 1회. 조건 = 게이트·다른 시험 없음 · 같은 트리. 예상 20~30분 [추정]. 8df4da0f·80c952b2 의 M03 측정과 한 번에 묶을 수 있다.

## 3. df8554c9 — 전파 발견·정책·롤백

원문: «전파: 기존 kit 전파/adapter/config 분석, 실제 manifest·언어·테스트·환경·위험도 동적 발견, 공통 정책과 프로젝트별 override 분리, dry-run diff/호환성/버전/격리 검증/복구 계획. 프로젝트명 하드코딩 금지 … 격리 fixture로 서로 다른 스택과 실패 롤백 검증.»

| 기준 | 근거(현재 판) | 게이트 | 판정 |
|---|---|---|---|
| manifest동적발견 | `merge-to-target.py:3348` `discover_target_manifest` · `:3343` `_target_vcs`. 시험 `test_r375_df85_propagate_discovery_20261214.py` node·maven·dotnet·svn 4건은 현재 판에서 **생산 함수**를 부른다(286~288줄 `_m2t().discover_target_manifest`). 다중 스택·worktree `.git` 파일 = `test_r375_parallel_propagation_20261214.py::test_multi_stack_and_worktree_git_file_are_discovered` | 게이트에 있던 것은 **이전 판**(시험 파일 안 복사본 검사) 10건 passed. 현재 판과 `…multi_stack…` 은 게이트 미실행(blob 다름) | 부족 — 현재 판 게이트 |
| 공통정책override분리 | `merge-to-target.py:3360~3384` (정책 읽기 · 오류 = 판정 불가 → 보류 · `DRY_RUN_ONLY`) · 2088줄(쓰이지 않는 항목 표시). 시험 `…parallel_propagation…::test_target_policy_is_really_consumed_on_apply` 6경우: 미리보기는 대상 변경 0 · `--apply --force` 도 보류 rc 2 · 대상 트리 불변 | 게이트 미실행(12-17 추가) | 부족 — 현재 판 게이트 |
| dryrun_diff호환성 | `…parallel_propagation…::test_dry_run_summary_is_wired_and_windows_safe` (게이트 passed) · `…propagate_discovery…::test_dryrun_compatibility_check`(실제 모듈을 불러 kit 상태 rc 0/128 두 경우). **연결에서 뺄 것**: `::test_dryrun_no_changes` 는 시험 파일 안 `_simulate_merge_dryrun`(빈 목록 반환)만 불러 생산 코드를 검증하지 않는다 | 1건 passed · 나머지는 현재 판 게이트 미실행 | 부족 — 현재 판 게이트 |
| 격리fixture실패롤백 | `test_r375_df85_txn_journal_20261214.py` 6건(쓰기 중 종료 → 저널로 바이트 복구 · 종료 뒤 외부 수정 보존 · 부모 폴더 교체 시 손대지 않음 · 저널 쓰기 실패 = 대상 쓰기 없음) · `test_r375_df85_real_kill_20261215.py` 1건(실제 종료) · `…parallel_propagation…::test_injected_network_failure_mid_target_exact_rollback` · `::test_restart_after_kill_resumes_idempotently` · `::test_one_target_failure_others_succeed`. 2287·2335 가 요구한 «강제 종료 중간 쓰기 · 외부 변경 경합» 에 해당. **연결에서 뺄 것**: `…propagate_discovery…::test_mid_merge_failure_rollback` · `::test_target_changed_during_merge_rollback` 은 시험 안 시뮬레이션 함수(296·308줄)만 검사한다 | txn_journal 6/6 · real_kill 1/1 · parallel_propagation 10/10 passed · 세 파일 중 앞 둘은 게이트 판 = 현재 판 | **요청 가능** |

- 가장 작은 작업: 이미 인덱스에 올라 있는 현재 판을 다음 묶음 게이트에서 통과시키는 것 하나다(추가 개발 없음). 통과 뒤 앞 3기준을 요청한다.
- 남는 한계(증거 문서 `df8554c9_discovery_policy_20261217.md` 그대로): 탐지는 대상 루트만 본다 · 탐지한 시험 명령은 표시만 한다 · 다른 대상 실제 적용 증거 없음.

## 4. 3fec6744 — 웹 관제 상세

원문: «웹 상세: 90차 기존 관제 재사용, 지시 ID/버전/ACK/해석 요약/실행/검증/보고/독립 판정/전파/실제 완료 연결, PC별 AUTO_DEV 버전·실제 적용·자원 추세 … 화면에서 상태줄 항목의 근거를 확인 가능하게 연결 … 원격 미관측 PC UNKNOWN …»

| 기준 | 근거 | 게이트 | 판정 |
|---|---|---|---|
| 지시ID버전ACK실행검증연결 | `web-control.py:190~215` `_collab` — 요청 ID · 상태 · 지시 파일 blob 과 보고한 blob 대조(«최신 지시에 보고함 / 새 지시 있음 · 아직 보고 전 / UNKNOWN») · 보고 커밋. 단계 = 요청·수신 확인·해석·개발·검증·독립 검토·전파·완료. 시험 `test_r375_90_web_control_20261214.py::test_collab_ack_version` · `::test_collab_batch_lookup_reviews_and_requests` · `::test_in_progress_never_closable_and_no_fake_percent`(단계 8개 이름 고정) · `::test_all_done_and_propagated_enables_close` · `::test_any_gap_blocks_close` | 게이트 판 21/21 passed. 현재 판은 12-17 에 시험 1건·`_gate_runs` 가 추가돼 blob 이 다르다(위 시험 본문은 변경 없음 [확인: diff]) | 요청 가능 (이 PC 범위) |
| PC별AUTO_DEV자원추세 | `web-control.py` 에 AUTO_DEV 버전·PC 구분·추세(시간 축) 코드가 없다 [확인: 검색 0건]. 자원은 현재값 한 점만 표시(`_resources:250~289`) | — | **부족** — 구현 자체가 없음 |
| 상태줄근거링크 | `web-control.py` 에 근거 링크 코드 없음 [확인]. 12-15 사용자 결정(상태줄 동결)과 충돌해 범위 결정을 이미 요청한 상태 | — | 범위 결정 대기 |
| 미관측UNKNOWN | 계약 15줄 «분모 확정 때만 % · 미측정은 UNKNOWN» · `_collab` 조회 실패 = UNKNOWN · `_resources` 측정 실패 = UNKNOWN(0·정상으로 채우지 않음) · `_gate_runs` 기록 없음 = 미관측. 시험 `::test_148979f9_resources_show_admission_reason_and_procs_unknown_on_failure` · `::test_no_request_is_not_complete` · `::test_in_progress_never_closable_and_no_fake_percent`(진행률 None) | 게이트 판 passed | 요청 가능 (이 PC 범위) — 화면에 «다른 PC» 개념이 없어 원문의 «원격 미관측 PC UNKNOWN» 은 표시할 자리가 없다는 점을 함께 적는다 |

- 가장 작은 작업(PC별AUTO_DEV자원추세): 새 수집 없이 기존 `7d59cb7b_auto_dev_path_20261217.md` 의 정책 정본·버전과 이미 쌓이는 `hook-resource.jsonl`(시각별 훅 시간·RSS)을 읽어 이 PC 한 줄 추세로 표시하는 것. 다른 PC 는 UNKNOWN 표시. 구현이므로 별도 승인·게이트 대상이다.

## 5. 87855695 — 판단 학습

원문: «판단: 기존 decisions/problem_solutions 및 M02 20사례 재사용. 실패 원인·적용 조건·반례·검증된 해결책·유효기간·출처 SHA를 연결하고 구현 전 관련 사례 검색, 독립 승인된 사실만 학습. 최초 성공률/재작업/오판/검색 활용 여부 독립 holdout 측정, 목표 95% (실측 아님). 미판정 14건 및 A 유지.»

2334 판정: 앞 3기준은 «구현/격리 시험 범위 인정», 남은 것은 «실제 운영 연결·근거 신뢰성 차이» 와 holdout.

| 기준 | 구현·시험(인정된 범위) | 운영 기록 | 판정 |
|---|---|---|---|
| decisions_problem_solutions연결 | `save_solution.py:412` `decision_links` · 시험 `test_r375_8785_judgment_learning_20261214.py::test_pre_implementation_search_returns_approved_case_first_with_links` · `::test_decision_links_old_schema_returns_empty` | 운영 DB(읽기 전용) problem_solutions 165건 · decisions 1,657건. 주입 경로는 `inject_experience.py:57` 조회 → `:82` 등급 → `:154~159` 표기 | 부족 — 아래 |
| 구현전사례검색 | `save_solution.py:347` `search` · `:470` `case_search` · 시험 `::test_search_without_ledger_has_no_verified_and_failed_case_is_counterexample` · `::test_m02_case_search_uses_latest_independent_table_and_orders` | 제출마다 검색을 썼는지 기록이 없다(`87855695_holdout_new_success_20261214.md` «검색 활용 여부 UNKNOWN») | 부족 — 아래 |
| 독립승인사실만학습 | `_common.experience_approval`·`experience_tier` · 시험 `::test_independent_approvals_validity_window`(재개·이전 세대·다른 요청·SHA 없음 제외) · `::test_approval_link_requires_every_commit_approved_and_ignores_mentions` · `::test_tier_self_report_stays_candidate_until_independent_approval` | 운영 DB 에서 적용 기록(`apply_count`≥1)은 165건 중 **1건** [확인]. 12-15 관측(`gate_dev_reserve_20261215.md` §7): 주입은 전부 «근거 있는 후보 · 독립 승인 없음» · «검증완료» 재사용 0 | 부족 — 아래 |
| holdout최초성공률 | `save_solution.py:487` `holdout_first_success` · 시험 `::test_holdout_first_success_labels_unknown_and_never_fabricates` · `::test_holdout_b_reports_unobserved_count_and_bounds` · `::test_review_first_pass_since_uses_only_independent_verdicts_after_improvement` | 실측(12-14): 개선 이후 독립 판정 관측 1/10 · 전체 범위 1/113~104/113 · 전체 성공률 UNKNOWN · 95% 미달 | 부족 — 측정 방식은 있고 값이 기준 미달·미관측 |

- 게이트: 13/13 passed 는 **이전 판**이다. 현재 판은 12-17 에 git 작성자 이름 환경 변수 2개만 더한 것(시험 내용 변경 없음 [확인: diff 2줄])이며 게이트 미실행.
- 판정: 4기준 모두 지금은 새로 요청할 근거가 없다(2334 이후 달라진 운영 사실이 없음).
- 가장 작은 작업: 측정이 아니라 **실제 1회** 다 — 독립 승인된 key 하나의 해결책이 주입 → 적용 → `mark-applied.py … --result … --evidence …` 로 기록되는 한 건을 남기고 그 행을 제출. 대기 시간 없이 다음 실제 작업에서 발생하면 된다. holdout 은 독립 판정 표본이 쌓여야 하므로 시간 UNKNOWN.

## 6. 8ec5eb10 — 동일 부하 실측

원문: «5 기존 Hook/CPU/RAM/토큰 최적화 재개발 금지. 동일 부하 전후 호출/spawn 수, p50/p95, CPU/RSS/commit, 토큰/캐시, 개발 유휴시간, DB 큐 깊이/최고 대기/처리량/ACK 지연 실측 후 부족한 경로만 보완.»

2337 판정: «주로 미실측이지 신규 기능 미개발이 아님». 원장 근거는 아직 «미실측» 이지만 그 뒤 다른 key 로 제출된 측정이 이 기준에 그대로 해당한다.

| 기준 | 이미 있는 측정 | 없는 것 | 판정 |
|---|---|---|---|
| DB큐깊이ACK지연 | 같은 부하(4프로세스 × 300 = 1,200회 · 같은 스크립트 `476974b7_fixture_load_measure.py`) 전후 원본 3개. normal: 스풀 최고 3~4파일 → 0 · 스풀로 밀린 건 95~140 → 7 · p50 23~31 → 5.4ms · p95 510~518 → 213ms · 최대 583~612 → 479ms · 처리량 33~39 → 113건/초. contended: p95 516 → 449ms · 처리량 27~28 → 48건/초. ordered: 스풀 최고 424~691 → 304 · 처리량 25~34 → 49건/초. 세 원본 모두 유실 0 · 중복 0 (`…fixture_load_20261214.json` 3회 반복 · `…after_reserve_20261215.json` · `…after_replay_20261216.json`). ACK 지연 = 기록 호출이 commit 확인(`ok`)을 돌려줄 때까지의 시간으로 읽었다 [추정: 용어 대응]. 보고 ACK 는 `R375_wait_causes_20261217.md` §2-3(지연 중앙값 67초 · 최대 920초 · 미ACK 38.7시간) | 운영 DB 의 큐 깊이 시계열(운영 `hook_spool_applied` 51행은 적용 건수뿐) | 요청 가능 — 격리 fixture 범위임을 명시 |
| 토큰캐시유휴시간 | `544b_token_cache_latency_result.md`: 사람 프롬프트 911턴 · 캐시 읽기 비율 97.25% · 캐시 생성 p50/p95 2,023/4,296 토큰. `4f1cfd1e_24h_time_result.md`: 24시간 토큰 합계. 유휴: `R375_wait_causes_20261217.md` §2-1 — 게이트 중 편집 0건이던 게이트 37건·13.9시간 · 30분 이상 무기록 19건·49.96시간(원인 증명 1건 7.5시간 · 나머지 4건 26.2시간 UNKNOWN) | **전후** 비교(통제된 같은 부하)는 없다. 관측값 1벌이다 | 요청 가능 — «관측값이며 전후 통제 비교 아님» 을 명시해야 함 |
| 동일부하전후spawn_p95_CPU_RAM (= …_CPU_RSS) | p95 는 위 DB 경로 전후가 있다. 운영 훅 관측(`hook-resource.jsonl` · 12-14~12-17 · 약 7.9천 이벤트): pre p50 140 / p95 1,038ms · post p50 119 / p95 775ms · 디스패처 최대 RSS p95 22~28MB · 자식 프로세스로 넘긴 처리기 실행 465회 | 같은 부하 전후의 **spawn 수·CPU·RSS·commit** 비교 원본이 없다. 운영 관측은 부하가 통제되지 않았다 | **부족** |

- 가장 작은 작업: 기존 `476974b7_hook_path_measure.py`(실제 `tool-dispatch post` 4흐름 × 50건)를 수정 전 커밋과 현재 커밋의 격리 복사본에서 각각 1회 돌리며 기존 `0faec58a_proc_timeseries_measure.py` 표본(프로세스 수·CPU·RSS·commit)을 함께 남긴다. 조건 = 게이트가 없는 구간 · 같은 PC · 순서 ABBA. 예상 15~20분 [추정]. 새 계측기는 필요 없다.
- 참고: 승인 블록에는 `동일부하전후spawn_p95_CPU_RAM` 과 `동일부하전후spawn_p95_CPU_RSS` 두 이름이 모두 있어야 소비된다(`closure_index_20261217.md` §1).

## 7. 996f622c — 실제 실행된 호출 그래프

원문: «기존 창 방지/프로세스 실행 wrapper/Hook/launcher/스케줄러/전파/캡처/MCP/statusline 및 Windows shell 호출 전수 분석. subprocess/Popen, os.system, shell=True, Start-Process, cmd/start, PowerShell, Git Bash, Node spawn, 예약 작업 등 실제 호출과 간접 경로를 동적 탐색. 기존 보호 모듈을 우회하거나 설정이 누락되는 경로, 버전 불일치, 재시도 폭주, 자식 프로세스 상속을 근거로 분류. 이미 정상인 경로 보존.»

직전 판정: «실제호출그래프 기준 반려 · 정적 후보 지도 및 UNKNOWN 명시 인정 · 기존 실제 실행 체인 및 상속 증거만 우선 연결».

### 7-1. 기존 실행 기록에서 찾은 것 (정적 후보 아님)

| 층 | 기록 | 부모 → 자식 → 실행 파일 → 호출 함수 | 건수 [확인] | 빠진 것 |
|---|---|---|---|---|
| A 하네스 → 훅 이벤트 | `.claude/state/sessions.db` `hook_events` | 이벤트 이름(예: `PreToolUse:Edit`)과 상태만 | 32,685행 | 프로세스·함수 정보 없음 |
| B 디스패처 → 처리기 | `.claude/logs/hook-resource.jsonl`(+`.1`) · 작성 `tool-dispatch.py:246` | `tool-dispatch.py` 주 루프(770~800줄 `_run_one` 스레드) → 처리기 이름 · 순번 · 결과 | 12-14 22:45 ~ 12-17 11:12 · 이벤트 7,899 · 처리기 실행 68,338회(이벤트·이름 조합 53개 · `[spawn]` 행 포함) · 결과 ok 67,739 · spawn 465 · block 132 · timeout 1 · error 1 | 처리기 **안에서** 다시 부른 함수는 없음 |
| C 처리기 → 자식 프로세스 | 같은 파일의 `이름[spawn]` 행 | `tool-dispatch.py:264~277` `_spawn_start` → `subprocess.Popen([bash_exe(), <.sh>])` · Windows 에서 `creationflags = child_creationflags()` (콘솔이 있으면 물려받고 없으면 창 없음 플래그) | secret-scan 188 · pre-commit-secrets 188(→ `plugins/sec_scan/hooks/pre-commit-secrets.sh`) · pre-commit-full-check 85(→ `.claude/hooks/pre-commit-full-check.sh`) · hook-09-ocr-verify 4(→ `.claude/hooks/hook-09-ocr-verify.sh`) = 465 | 그 `.sh` 가 다시 띄운 손자 프로세스는 기록 없음. 정적으로 `Spawn(...)` 을 돌려줄 수 있는 처리기 모듈은 17개(`.claude/hooks/tool/*.py` 검색)인데 이 기간에 실제로 넘긴 것은 4개뿐이다 |
| D 콘솔 없는 부모의 자식 생성 지점 | `.claude/logs/consoleless-spawn.jsonl` · 작성 `hooks/prompt/_common.py:150` `_log_consoleless`(호출 위치 = 파일:줄) | pid · ppid · 스크립트 · 호출 위치 · 부모 명령줄 | 12-04 ~ 12-17 · 33행 · 전부 스크립트 `-c` · 호출 위치 `<string>:1`. 부모 기록이 있는 21행 = pytest 12 + pytest 병렬 일꾼 9 → **전부 시험에서 나온 것** · 운영 훅·스크립트 발생 0 · 부모 미기록 12행(12-11 보강 전)은 UNKNOWN | 프로세스당 같은 위치 1회만 기록(빈도 아님) · 실제 창 표시 여부는 관측하지 않음 |
| E 프로세스 표본 시계열 | `0faec58a_proc_timeseries_*.json`(이미 제출 · `7638e300_response_20261217.md` §3) | 실행 파일 이름 단위 부모→자식(게이트 중 python→python 226 · git→git 76 · python→git 76 …) | 제출 그대로 | 호출 함수 없음 · 10초 표본 사이의 짧은 프로세스 누락 |
| F 추적 이벤트 | `.claude/logs/trace-events.jsonl`(`lib/trace.py`) | 도구 호출·요청·훅(UserPromptSubmit 합계 시간)·게이트·협업 전달 | 41,633행(tool 33,634 · hook 3,310 · test 1,655 · collab 1,576 · request 1,025 · policy 438) | 프로세스 부모·자식·호출 함수 필드가 없다 → 호출 그래프 근거로 못 씀 |

### 7-2. 기준별

| 기준 | 판정 | 이유 |
|---|---|---|
| 실제호출그래프 | **부족** | 부모→자식→실행 파일→호출 함수가 모두 남은 것은 B·C(도구 훅 디스패처 → 처리기 → bash 자식) 한 경로뿐이다. 원문이 든 launcher·스케줄러·전파·캡처·MCP·statusline·PowerShell·Node 경로는 실행 기록에 호출 함수가 없다 → UNKNOWN. B·C 를 «도구 훅 경로 한정» 부분 근거로 제출하는 것은 가능하다 |
| 간접호출_자식상속 | **부족** | 상속 설계는 `child_creationflags`(`_common.py:118`) 와 그 시험(`test_r375_996f_watchdog_fallback_flags_20261216.py` 3/3 · `test_r375_996f_run_hidden_20261215.py` 5 passed · 1 skipped — 실제 스케줄러 변경 시험은 단독 실측 때만)이 있다. 그러나 운영에서 «자식이 무엇을 물려받았는가» 를 기록한 것은 D 뿐이고 그것은 전부 시험 출처다 |
| 버전별원문범위매핑 | UNKNOWN | 실행 기록에 버전 분기 정보가 없다. 정적 분기 108개(`996f622c_spawn_ast_map_20261217.md`)는 후보일 뿐 실행 분기 확정이 아니다 |
| 미관측UNKNOWN | (묶음 기준 안에서 이미 «UNKNOWN 명시 인정») | 위 표의 «빠진 것» 열이 미관측 목록이다 |

- 가장 작은 작업: 격리 복사본에서 진입점 5개(`tool-dispatch pre/post/stop` · `prompt-dispatch` · `statusline`)를 각 1회 실행하면서 파이썬 감사 훅(`sys.addaudithook` 의 `subprocess.Popen` 이벤트)으로 «자식 명령 · 호출 파일:줄:함수 · 전달된 creationflags» 를 한 줄씩 남기는 증거용 스크립트 1개. 운영 소스는 바꾸지 않는다(`476974b7_hook_path_measure.py` 와 같은 방식). 조건 = 게이트와 무관(가벼움) · 예상 10~15분 [추정]. PowerShell·Node·예약 작업 경로는 이 방법으로도 잡히지 않아 UNKNOWN 으로 남는다.

## 부록 — 확인하지 못한 것

- 게이트 결과 파일의 nodeid 는 «실행·통과» 만 말한다. 각 시험이 운영 환경과 같은 조건이었는지는 이 문서로 확인하지 않았다.
- `secret-scan` 처리기가 넘기는 `.sh` 경로는 모듈을 열어 확인하지 못했다(UNKNOWN). 나머지 3개는 처리기 모듈의 `Spawn(...)` 인자로 확인했다.
- 3fec6744·87855695·df8554c9 의 현재 판 시험은 다음 묶음 게이트 결과가 나와야 «최신 실행 결과» 로 연결할 수 있다.
- 다른 PC 의 로그·DB 는 보지 못했다. 위 실행 기록은 전부 이 PC 한 대의 것이다.
