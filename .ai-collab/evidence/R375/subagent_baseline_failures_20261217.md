# 서브에이전트 인수인계 — baseline failure 확인

- 에이전트: `baseline_failures` (read-only)
- 조사 당시 gate tree: `33f1ef217075260dba2d9338df85f99a1872bb39`; 현재 staged tree는 `90f495af6e3e217f123ddd9dde4bac10d660389e`로 다르다.
- 조사 대상 시험 파일의 현재 HEAD blob SHA: `test_phase17_ops_fixes.py` `8ecd04470234dbc44eb8eac7a7abe76640539be2`; `test_r258_own_cleanup.py` `6cc6f9b390f84f6159508bb40cea66874d8db058`; `test_trace_events.py` `41837ff992504f2ef1f3144fe86a56963ace173a`.

조사자는 33f1 게이트의 실패 4건이 `failures`와 `baseline_failures` 양쪽에 동일하게 있어 신규 회귀가 아니라고 보고했다. 대상은:

- `.claude/scripts/tests/test_phase17_ops_fixes.py:262` `test_r356_six_guards_golden_runs_in_background_unless_block_flag`
- `.claude/scripts/tests/test_phase17_ops_fixes.py:313` `test_r356_standing_gate_parallel_checks_and_shell_path_parse`
- `.claude/scripts/tests/test_r258_own_cleanup.py:338` `test_compact_resets_prompt_inject_dedupe_for_that_session_only`
- `.claude/scripts/tests/test_trace_events.py:385` `test_stop_standing_hook_runs_lang_check_with_same_stdin`

일부 시험은 tmp_path 기반 격리로 보였지만 agent는 assertion failure traceback을 확보하지 못했다. 그러므로 근본 원인과 수정 가능성은 UNKNOWN이며 실패를 무시하거나 완화할 근거가 아니다. 이 결과는 새 source 수정이나 시험 실행을 포함하지 않는다. 과거 tree 결과이며 현재 90f495 gate 결과로 대체되지 않는다.

정확한 agent 실행시간/토큰 수는 런타임에서 제공되지 않음(UNKNOWN). gate와 병행 수행된 사실은 확인되나 시간 절감량은 미측정이다.
