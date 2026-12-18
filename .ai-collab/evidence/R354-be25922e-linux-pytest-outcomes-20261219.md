# R354@230184567479e46b · be25922e Linux 참고 pytest 실제 결과 (2026-12-19 · 읽기 전용 · 코드 변경 없음)

- 종전 한계(reports/R354.md 27차 P1-2): «Linux pytest 단계는 continue-on-error · Steps API 는 outcome 없음 · 로그 403 → Linux success 가 시험 통과를 뜻하는지 [미확인]»
- 이번 [확인]: 저장소 인증으로 run 44987063883(Test Matrix · push · be25922e · 2026-11-22) 로그 압축을 받아 pytest 요약 줄·FAILED 줄 추출 (산출물은 그때 워크플로에 없음 · 로그만)

| job | 단계 표시 | 실제 pytest 결과 |
|---|---|---|
| Test (필수) Windows · Python 3.14 | success | **915 passed · 5 skipped · 실패 0** |
| Test Python 3.11 | success | 7 failed · 766 passed · 10 skipped + **INTERNALERROR**(WindowsPath 생성 → pytest 자체 중단 · 나머지 미실행) |
| Test Python 3.12 | success | 10 failed · 894 passed · 16 skipped |
| Test Python 3.13 | success | 11 failed · 893 passed · 16 skipped |
| Test Python 3.14 | success | 10 failed · 894 passed · 16 skipped |

## 실패 원인 분류 (3.12~3.14 공통 10건 + 3.13 1건)
| 분류 | 시험 | 원인 [확인 · 오류 원문] |
|---|---|---|
| CI 의존성 누락 | test_phase20_v10_safety::test_ledger_label_strips_control_and_fits_cells · ::test_statusline_rows_fit_terminal_and_keep_ansi · ::test_statusline_output_rows_align_and_fit_columns | ModuleNotFoundError: No module named 'wcwidth' |
| Windows 전용 | test_r346_ci_gate::test_bash_exe_skips_wsl_launcher_and_honors_override · ::test_bash_exe_prefers_git_launcher_when_not_on_path | cannot instantiate 'WindowsPath' (3.11 은 이것이 INTERNALERROR) |
| Windows 경로 표기 | test_approval_gate_mentions::test_cd_relative_record_script_inert_but_bypass_blocked[cmd0/cmd1] | AssertionError: cd //mp/ag… (Git Bash 경로 변환 전제) |
| 상태줄 폭 계약 | test_r275_measurements::test_r275_statusline_layout_contract_with_fixture · test_trace_events::test_every_rendered_row_fits_independent_limit[80-None-76] | 왼쪽 │ 칸 13→15 · 행 77 > 76 (wcwidth 없는 폭 계산 차이 [추정]) |
| 플랫폼 동작 | test_r258_own_cleanup::test_auto_withdraw_temp_only_delete_requests | assert set() == {appr-…} |
| 시간 민감 | test_phase20_v10_safety::test_regression_gate_memory_throttle_end_to_end (3.13 만) | 시각 비교 assert |

## 현재 판과 연결
- 같은 Linux 참고 단계가 d7831d2c·3fb27f29·f3836083 에서는 12회 모두 failed·error 0 (`.ai-collab/evidence/R375/R375_6_linux_ref_pytest_20261219.md`) → 위 원인들은 그 사이 해소 · R375#6 «과거 숨은 실패 원인 [미확인]» 도 이 표로 해소 (be25922e 기준 10~11건 = wcwidth 3 · Windows 전용 4 · 폭 2 · 플랫폼 1 · 시간 1)
- 판정: R354@23018456 P1-2 의 남은 한계(Linux success 의 실제 의미) 해소 — Windows 필수 0 실패 · Linux 는 당시 실패 있음(참고 단계라 CI 성공 표시)
