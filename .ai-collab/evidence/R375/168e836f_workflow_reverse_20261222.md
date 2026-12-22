# 168e836f — workflow 01~08 재현 결함 수정 역검증 (2026-12-22)

요구(원장 168e836f): 재현된 01 `--prompt` 오등록 · 02 scan/trigger 이름·classify 인자 · 03 필수 WEB·compare · 04 STUB decompose/route CLI · 05 switch skip · 06 .sh/when · 07 하위 재검증·재진입/CLI · 08 stats→승격/출력 계약 + SKIP/ERROR/SUBCHAIN/미해석 변수를 완료로 집계하지 않기.

구현 커밋: f185f58e (gate111 통과 · 원격 반영) — workflow-run.py +362 · workflows/01~08 YAML · 새 시험 test_workflow_exec_contract_20261222.py (34건).

## 역검증 (격리 사본 · 직렬 · 운영 폴더 쓰기 없음)

`git archive f185f58e^` 와 `git archive f185f58e` 를 각각 풀고 같은 시험 파일을 양쪽에 둔 실행:

| 판 | 결과 |
|---|---|
| 수정 전 f185f58e^ | 32 failed · 2 passed |
| 수정 후 f185f58e | 34 passed |

## 요구 항목 ↔ 시험

| 요구 | 시험 |
|---|---|
| 미실행·SKIP/ERROR 를 완료로 집계 금지 · 정상 skip 구분 | test_not_executed_step_is_not_chain_ok · test_error_status_is_fail_and_legit_skip_is_ok · test_exit_code_distinguishes_incomplete · test_08_promote_step_is_legit_skip_without_rule |
| 01 `--prompt` 오등록 | test_01_goal_description_is_the_prompt_not_an_option_name |
| 단계·체인 입출력 | test_step_outputs_flow_to_next_step_and_next_chain |
| 02 scan/trigger·classify | test_02_03_tech_discovery_subcommand_exists · test_02_classify_runs_on_project_path |
| 03 필수 WEB | test_03_required_web_steps_block_completion |
| 04 STUB decompose·route CLI | test_04_decompose_uses_real_implementation · test_04_route_and_classify_and_scope_args · test_every_option_flag_is_defined_by_the_called_script |
| 05 switch·인터프리터·CLI | test_05_switch_selects_branch · test_05_06_scripts_run_with_their_own_interpreter · test_05_cli_args_match |
| 06 .sh·when | test_06_smoke_when_is_evaluated |
| 07 재진입·하위 체인·상한 | test_07_repair_reenters_verify_and_subchain_really_runs · test_07_unfixable_goes_to_learn_with_fail_outcome_and_is_bounded · test_07_08_recurrence_record_positional_contract |

수정 전 통과 2건 = 기존 동작 대조군.

## Claude 판단

재현 8항목 + 집계 계약 모두 시험으로 연결되고 수정 전 fail → 후 pass.

운영 연결 대조 [확인]: workflow-run.py 를 부르는 훅·예약·설치 모듈·settings 0건 (grep `.claude/hooks .claude/scripts plugins setup .claude/settings.json` · 언급은 diagnose-failure.py 주석 1줄 · supervisor.py 의 과거 호환 함수 주석·종료 코드 2 반환뿐 · merge-to-target 은 전파 대상 파일로만). README 46줄이 «훅·스케줄·설치 모듈에 등록돼 있지 않은 수동 실행 도구» 로 명시 → 요구의 «명확히 비운영으로 분리» 쪽에 해당. 운영 Supervisor(supervisor.py)와 이중 엔진 아님.

→ 종결 가능 (재현 결함 수정 + 비운영 분리 명시) · 판정 요청.
