# R375#6 Linux 참고 pytest 단계 결과 분류 · 필수화 판단 (2026-12-19 · 코드 변경 없음)

- 출처 [확인]: Test Matrix 산출물 `nodeids-linux-3.1x`·`nodeids-windows-3.14` (`ci-nodeids.tsv` · 시험 이름·결과만) — 저장소 인증으로 내려받아 집계 · 참고 단계는 `.github/workflows/test-matrix.yml:57-61` `continue-on-error: true` 라 단계 표시는 항상 success → 산출물로만 실제 결과 확인 가능

| 실행 | SHA | Linux 3.11 | 3.12 | 3.13 | 3.14 | 실패 |
|---|---|---|---|---|---|---|
| [50333258986](https://github.com/bernakilljos/orchestration/actions/runs/50333258986) | d7831d2c | 3641 통과·229 건너뜀 | 같음 | 같음 | 같음 | 0 |
| [50340073723](https://github.com/bernakilljos/orchestration/actions/runs/50340073723) | 3fb27f29 | 3647·229 | 같음 | 같음 | 같음 | 0 |
| [50348268608](https://github.com/bernakilljos/orchestration/actions/runs/50348268608) | f3836083 | 3665·229 | 같음 | 같음 | 같음 | 0 |

- 예전 숨은 실패 20건 [확인]: 위 3회 × 4판 = 12회 모두 failed·error 0 → 20건은 현재 판에 남아 있지 않음 (건별 원인 분류 대상 0 · 과거 원인 분류는 당시 로그가 필요해 [미확인] — 산출물 보관 30일 이전 실행)
- Windows(3.14 필수) 대비 Linux 에서만 건너뛴 196건 [확인] — 전부 `sys.platform != "win32"`·`os.name != "nt"`·cmd/bat/Git for Windows 조건 (파일별 표 아래 · 대표 조건: test_claim_fencing_callers:25 «cmd 배치 실행은 Windows 전용» · test_high_risk_points:23 «Windows 설치 모듈 전용» · test_agent_counts_by_memory:354 «Windows cmd 전용» · test_bash_lookup_without_path:17 «Windows + 기본 폴더의 Git»)
- 판단: **필수화 가능** — 3회 연속 실패 0 · 건너뜀은 플랫폼 조건뿐 (실제 결함·wcwidth 같은 의존성 누락 0) · 적용 = `continue-on-error: true` 1줄 제거 · CI 를 막는 정책 변경이라 검토 판정 뒤 적용 (판정 전 미적용)

| Linux 에서만 건너뛴 파일 | 건수 |
|---|---|
| test_setup_module_rc_20261218 | 29 |
| test_bash_lookup_without_path_20261218 | 19 |
| test_r370_sysdir_write_guard | 18 |
| test_high_risk_points_20261217 | 18 |
| test_claim_fencing_callers_20261218 | 18 |
| test_setup_scheduler_rollback_20261217 | 13 |
| test_r365_elevated_task | 12 |
| test_agent_counts_by_memory | 10 |
| test_r363_e2e_sim | 6 |
| test_stage1_isolation_check | 5 |
| test_r375_996f_run_hidden_20261215 | 5 |
| test_phase20_v10_safety | 5 |
| test_merge_pin_20261130 | 5 |
| test_r824_defender_scan_paths_20261214 | 4 |
| test_r346_ci_gate | 3 |
| test_process_parent_cost_20261217 | 3 |
| test_phase17_ops_fixes | 3 |
| test_r375g_merge_force_backup | 2 |
| test_r375_7d3f_volume_unknown_20261214 | 2 |
| test_hook_resource_r375 | 2 |
| test_cli_sentinel_r375_20261213 | 2 |
| test_claude_terminal_launcher | 2 |
| test_broker | 2 |
| test_update_notice | 1 |
| test_shared_admission_20261217 | 1 |
| test_r375i_proc_lock | 1 |
| test_r375_parallel_propagation_20261214 | 1 |
| test_r375_ledger_corrupt_recovery_20261213 | 1 |
| test_quality_baseline_r375 | 1 |
| test_next_actions_persistence | 1 |
| test_block_grep_big_repeat_20261128 | 1 |
