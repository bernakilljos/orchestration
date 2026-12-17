# 서브에이전트 보고 — R824 증거 요구 감사

- staged tree: `90f495af6e3e217f123ddd9dde4bac10d660389e`; HEAD: `83d7de0dacbc5141e8545607bc4d6918d0fbeed6`; source blob: `independent_verifier.py` `b3707d3c21bfb9e456eca55f652fad6c6a64ef95`.
- 요구 원문: `.ai-collab/reviews/R375.md:2601,2631-2635,2660,2772-2775,2868-2875,2886`.

요구는 7단계 구분, 실측된 planned/executed/reused P/E/R nodeid 집합, 동일 개수 상쇄·중복·누락·실패·미완료·환경 무효화 반례, 같은 조건 비용 비교다. 기존 1512초 자료 보존, `force_full`/`NO_REUSE`/7200초 유지, 독립 승인 전 reuse OFF도 필수다.

구현 위치는 `_pytest_failures()` `:2763`, `_targeted_then_full()` `:2854`, `node_sets_summary()` `:2980대`, `reuse_shadow()` `:3049`, `_pytest_run()` `:3136`, `_read_node_sets()` `:3235`, `perf_gate()` `:3466`, `regression_stages()` `:3739`, `regression_gate()` `:4036`. 관련 시험은 `test_R824_nodeid_sets_20261217.py:28,136,162,234,250`, `test_r255_gate_hardening.py:161,189`.

사실: 44125 tree gate는 `preexisting`; 7단계 중 Impact는 coverage 불완전, Performance 미측정, 전체 nodeid summary `complete=false`, reuse OFF였다. 최신 related suite는 97 passed/0 skipped. 최신 90f495 gate는 진행 중이며 증거 미완료. 추론: stage path cache가 반복 `git ls-files`/파일 분류 I/O를 줄인다. 미확인: 최신 gate의 Impact 원인, Performance 실제 실행 증거, same-condition reuse savings, strict pass.

공식 자료: https://docs.pytest.org/en/stable/reference/exit-codes.html ; https://pytest-xdist.readthedocs.io/en/stable/how-it-works.html ; https://pytest-xdist.readthedocs.io/en/stable/changelog.html .

에이전트별 정확한 duration/token 사용량은 도구 미제공(UNKNOWN). gate와 검토 메시지의 시간 중첩은 확인되지만 가속량 비교는 없다.
