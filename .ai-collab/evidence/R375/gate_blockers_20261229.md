# R375 묶음 C+D+E 게이트를 막은 시험 이름 (12-29)

중간 보고 표에서 «외 2건»·«4건»처럼 줄여 적은 회차까지 전체 이름을 적는다. 출처는 회차별 결과 파일 `.claude/state/regression-gate.<트리>.json` (이 PC 에만 있음).

- `HEAD 에서도 실패`: 기준 커밋에서 같은 조건으로 돌려도 실패
- `전체에서만`: 다시 돌리면 통과
- `x…x` 는 시험 매개변수의 같은 글자 반복(x 40자 이상)을 줄인 것이다. 시험 이름 자체는 줄이지 않았다.
- 이 10회 말고 스테이징이 덜 된 채 시작해 시험 전에 거절된 것이 2회(00:06 · 02:16) 있다.

## 1회차 (00:11) · 트리 `6534e270` · 98건

- `test_on_error_hook_input_20261226.py::test_broken_python_first_working_python_later_on_path_records` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_fake_python_printing_ok_is_not_chosen` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_hook_stdin_records_tool_and_error` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_lone_surrogate_keeps_message` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_long_korean_cut_by_characters` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_missing_redact_module_hides_original` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_multiline_error_stays_one_csv_row` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_same_second_runs_keep_both_logs` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_secret_masked_in_csv_and_log` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_secret_on_cut_boundary_fully_masked` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_shallow_probe_python_first_still_records` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_silent_exit0_python_first_still_records` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_slow_mask_pattern_finishes_within_hook_budget` — 전체에서만
- `test_on_error_hook_input_20261226.py::test_unbalanced_quote_keeps_following_rows` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_79_lock_held_by_live_process_skips` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_79_non_overlapping_dirty_still_pulls` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_79_restore_conflict_keeps_stash` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_79_staged_changes_block_autopull` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_79_unstaged_changes_restored_after_pull` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_overlap_nul_paths_rename_and_special_names[arrow_in_name]` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_overlap_nul_paths_rename_and_special_names[local_delete_remote_modify]` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_overlap_nul_paths_rename_and_special_names[remote_rename_local_modify]` — 전체에서만
- `test_r375_79_git_autopull.py::test_r375_stash_restore_failure_keeps_stash_and_notifies` — 전체에서만
- `test_subagent_unproven_failure_20261222.py::test_59_d3_d4_forbid_detection[\uc77d\uae30 \uc804\uc6a9 \uc810\uac80-True]` — 전체에서만
- `test_subagent_unproven_failure_20261222.py::test_hostile_agent_id_single_json` — 전체에서만
- `test_subagent_unproven_failure_20261222.py::test_same_agent_blocked_only_once_across_resumed_turns` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_always_read_rules_under_limit[server]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_always_read_rules_under_limit[web]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_kit_loop_blocked_in_target[server]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_kit_loop_blocked_in_target[web]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_no_kit_only_rule_in_target[server]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_no_kit_only_rule_in_target[web]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_product_loop_and_human_prompt_not_blocked[server]` — 전체에서만
- `test_target_round2_five_kinds_20261226.py::test_round2_product_loop_and_human_prompt_not_blocked[web]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_61_d7_home_paths_and_url_kept` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_62_d7_single_letter_segment_not_drive[/srv/d/users/data.csv]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_62_d7_single_letter_segment_not_drive[https://api.example.com/v/users/12345/profile]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_62_d7_space_name_without_trailing_sep_masked[PermissionError: 'C:\\Users\\Synth User42']` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_62_d7_space_name_without_trailing_sep_masked[at /c/Users/Synth User42]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_62_d7_space_name_without_trailing_sep_masked[cwd=C:\\Users\\Synth User42 failed]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[PATH=/usr/bin:/c/Users/SynthBob42/bin]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[cd /mnt/c/Users/SynthBob42/x]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[file://localhost/C:/Users/SynthBob42/x]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[open file:///C:/Users/SynthBob42/x.txt failed]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[path \\\\?\\C:\\Users\\SynthBob42\\x]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_65_file_url_and_long_path_prefix_masked[path:C:\\Users\\SynthBob42\\x]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_67_account_name_outside_path_masked` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_70_common_word_account_does_not_break_tool_names[auto]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_70_common_word_account_does_not_break_tool_names[codex]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_70_common_word_account_does_not_break_tool_names[worker]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_71_d6_tool_name_account_keeps_error_signature[agent]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_71_d6_tool_name_account_keeps_error_signature[git]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_71_d6_tool_name_account_keeps_error_signature[python]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_broken_python_first_working_python_later_on_path_records[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_broken_python_first_working_python_later_on_path_records[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_claude_copy_uses_own_redact_not_parent_folder` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_claude_copy_without_own_redact_never_runs_module_above_repo` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_cwd_stdlib_shadow_module_not_used` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_fake_python_printing_ok_is_not_chosen[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_fake_python_printing_ok_is_not_chosen[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_hanging_python_probe_is_time_limited[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_hanging_python_probe_is_time_limited[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_kit_redact_missing_never_uses_cwd_or_project_module[cwd]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_kit_redact_missing_never_uses_cwd_or_project_module[project]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_no_python_large_input_finishes_within_hook_timeout[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_no_python_large_input_finishes_within_hook_timeout[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_no_python_many_escapes_and_big_error_within_budget[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_no_python_many_escapes_and_big_error_within_budget[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_redact_missing_omits_text` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round18_many_hanging_probes_total_budget[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round18_many_hanging_probes_total_budget[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round20_probe_and_lock_wait_share_hook_budget[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round20_probe_and_lock_wait_share_hook_budget[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round21_slow_python_calls_after_probe_stay_in_hook_budget[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round21_slow_python_calls_after_probe_stay_in_hook_budget[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_expired_lock_from_killed_writer_is_reclaimed[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_expired_lock_from_killed_writer_is_reclaimed[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_judge_or_extract_timeout_is_reported[extract-\uc2e4\ud328 \uc815\ubcf4 \ucd94\ucd9c-claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_judge_or_extract_timeout_is_reported[extract-\uc2e4\ud328 \uc815\ubcf4 \ucd94\ucd9c-plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_judge_or_extract_timeout_is_reported[judge-\uba85\ub839 \ud310\uc815-claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_stale_temp_file_from_killed_writer_is_removed[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round23_stale_temp_file_from_killed_writer_is_removed[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round25_lock_far_in_future_after_clock_jump_is_reclaimed[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round25_lock_far_in_future_after_clock_jump_is_reclaimed[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round26_dead_lock_with_deadline_45s_ahead_is_reclaimed[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round26_dead_lock_with_deadline_45s_ahead_is_reclaimed[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round27_duplicate_call_killed_after_replace_still_reports_recorded[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round27_duplicate_call_killed_after_replace_still_reports_recorded[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round30_judge_timeout_with_large_escaped_command_stays_in_budget[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round30_judge_timeout_with_large_escaped_command_stays_in_budget[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round30_live_os_lock_is_not_stolen_and_reports_save_failure[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round30_live_os_lock_is_not_stolen_and_reports_save_failure[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_secret_masked_in_command_and_error` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_shallow_probe_python_first_still_records[claude]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_shallow_probe_python_first_still_records[plugins]` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_silent_exit0_python_first_still_records` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_slow_mask_pattern_within_hook_budget` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_token_across_cut_boundary_not_partially_left` — 전체에서만

## 2회차 (03:28) · 트리 `4962a3a4` · 2건

- `test_high_risk_points_20261217.py::test_services_touch_only_own_autostart_names[False]`
- `test_high_risk_points_20261217.py::test_services_touch_only_own_autostart_names[True]`

## 3회차 (04:24) · 트리 `11d8fd2d` · 1건

- `test_b14ada78_server_db_resources_20261222.py::test_132_option_value_guard_repeat_stays_linear[mysql --execute 'mysql -h mysql' ]` — HEAD 에서도 실패

아래 3건은 게이트를 막은 시험이 아니라, 비교하려고 돌린 HEAD 판에서만 실패한 시험이다 (처음 게시한 문서는 막은 시험 4건으로 잘못 적었다).

- `test_b14ada78_server_db_resources_20261222.py::test_135_unknown_path_repeat_stays_linear[mysql -D $(cat f) ]` — HEAD 판에서만
- `test_b14ada78_server_db_resources_20261222.py::test_d3_substitution_repeat_stays_linear[mysql -p$(cat f) -D mysql -h ]` — HEAD 판에서만
- `test_b14ada78_server_db_resources_20261222.py::test_d3_substitution_repeat_stays_linear[mysql -p$(cat f) ]` — HEAD 판에서만

## 4회차 (05:38) · 트리 `afeadfdd` · 3건

- `test_b14ada78_server_db_resources_20261222.py::test_135_unknown_path_repeat_stays_linear[mysql x…x ]` — 전체에서만
- `test_r375_a79d_dispatch_starvation_20261214.py::test_hold_resource_claim_refused_when_measured_low` — HEAD 에서도 실패
- `test_review1052_fixes_20261223.py::test_s1_supervisor_child_deterministic_under_high_commit` — HEAD 에서도 실패

## 5회차 (06:39) · 트리 `5e6e0263` · 5건

- `test_05d5f0da_allow_and_git_global_opts_20261228.py::test_asset_notice_gives_guidance_without_allow` — 전체에서만
- `test_phase12_self_heal_ops.py::test_dead_process_reservation_is_released` — HEAD 에서도 실패
- `test_phase12_self_heal_ops.py::test_lifecycle_protects_active_and_retained` — HEAD 에서도 실패
- `test_phase12_self_heal_ops.py::test_reservation_and_total_cap_block_creation` — HEAD 에서도 실패
- `test_review1052_fixes_20261223.py::test_s1_supervisor_child_deterministic_under_high_commit` — HEAD 에서도 실패

## 6회차 (07:35) · 트리 `1472914b` · 4건

- `test_phase12_self_heal_ops.py::test_dead_process_reservation_is_released` — HEAD 에서도 실패
- `test_phase12_self_heal_ops.py::test_lifecycle_protects_active_and_retained` — HEAD 에서도 실패
- `test_phase12_self_heal_ops.py::test_reservation_and_total_cap_block_creation` — HEAD 에서도 실패
- `test_review1052_fixes_20261223.py::test_s1_supervisor_child_deterministic_under_high_commit` — HEAD 에서도 실패

## 7회차 (08:41) · 트리 `33b9067c`

결과 파일이 같은 트리의 다음 회차로 덮여 이름은 중간 보고 표의 것만 남음.

## 8회차 (09:32) · 트리 `33b9067c` · 2건

- `test_contract_tests_bg_read_once_20261226.py::test_huge_bg_output_verdict_is_fast_and_kept` — 전체에서만
- `test_supervisor_sandbox_apply_20261223.py::test_sandbox_reuse_and_commit_before_merge` — HEAD 에서도 실패

## 9회차 (10:41) · 트리 `432f3dab` · 1건

- `test_worker_failure_mask_20261226.py::test_round20_probe_and_lock_wait_share_hook_budget[plugins]` — 전체에서만

## 10회차 (11:53) · 트리 `d8a252f7` · 5건

- `test_b14ada78_server_db_resources_20261222.py::test_132_option_value_guard_repeat_stays_linear[mysql --execute 'mysql -h mysql' ]` — 전체에서만
- `test_b14ada78_server_db_resources_20261222.py::test_d3_substitution_repeat_stays_linear[mysql -p$(cat f) -D mysql -h ]` — 전체에서만
- `test_b14ada78_server_db_resources_20261222.py::test_d3_substitution_repeat_stays_linear[mysql -p$(cat f) ]` — 전체에서만
- `test_r255_gate_hardening.py::test_perf_gate_budget_over_also_compares_head` — 전체에서만
- `test_worker_failure_mask_20261226.py::test_round30_live_os_lock_is_not_stolen_and_reports_save_failure[claude]` — 전체에서만
