# 서브에이전트 보고 — background pytest 계약시험 실패 분석

- agent: `diagnose_contract_test_flake` (gate JSON 및 source read-only)
- gate tree: `90f495af6e3e217f123ddd9dde4bac10d660389e`; 시험 blob SHA `864b6195ac974ddce66120ec2118ac9bbab11876`; 구현 `contract_tests.py` blob SHA `2c71e11256468d716d4782bfd596f82cceba7fb4`.
- 시험 위치 `.claude/scripts/tests/test_contract_tests_nodeid_20261216.py:169`; run collector `_nodeid_runs()` 및 판정 `contract_tests.py:211` `pending()`.

게이트는 해당 nodeid가 전체 실행 중 실패하고 같은 조건 표적 재시험에서 통과했다고 기록한다. isolated run 기록은 그 하위 pytest 자체의 exit code 0을 보이지만 부모 시험의 assert 실패 사유는 저장하지 않았다. 원인이 `pending()`의 반환 기대인지 프로세스/순서 간섭인지는 증거 부족으로 UNKNOWN이다. gate는 `--tb=no`였으므로 traceback과 assertion 실제값이 없다.

agent는 재실행·수정하지 않았다. 실패를 flake로 확정하거나 시험을 완화하지 말고, 다음 단계에서 exact node를 `--tb=short`로 재현해 assertion 원문을 확보한다. 실행 비용과 token usage는 agent 도구에서 제공되지 않았으며 병렬 가속량은 미측정이다.
