# 서브에이전트 보고 — R824 최종 diff 감사

- 검토 tree `90f495af6e3e217f123ddd9dde4bac10d660389e`; source blob `b3707d3c21bfb9e456eca55f652fad6c6a64ef95`; HEAD `83d7de0dacbc5141e8545607bc4d6918d0fbeed6`.
- 직접 근거: `.claude/scripts/lib/independent_verifier.py:900-962,1243+,2017+,2717+,2763+,2854+,3136+,3360+,3429+,3466+,3739+,4022+,4036-4366`.

공통 deadline은 주요 pytest/Maven/chunked/baseline/retest/perf 경로로 전달된다. 최종 stage aggregation 이후 deadline이 넘으면 `pass`/`preexisting`를 낮춰 false pass를 막는다. 이는 hard runtime cap의 증거는 아니다. preflight, 사전 selection/git/file 작업, history append, reuse shadow, stage aggregation loop 및 trace가 fully bounded되지 않았고 `_wait_memory_for_heavy()`의 probe 자체도 interrupt 보장이 없다.

성능 사실: 과거 44125 wrapper 경과 약 4928초와 `gate_timing.duration_sec=2204.077` 사이 약 2724초가 누락돼 있었다. stage 계산이 Impact nodeid마다 git ls-files와 classifier file reads를 반복한 것이 확인된 병목이었다. 최신 cache는 rootdir bases 1회 계산 및 path→stage cache(`:3764-3815`)로 개선; 과거 결과의 사후 재계산 약 3.842초는 공식 게이트 증거가 아니다.

미실행 경계 시험은 chunked pytest, Maven loop, memory wait, staging preflight, final stage aggregation이다. 제안은 remaining deadline을 해당 subprocess/I/O 전후 검사에 전달하고, 긴 반복마다 cancellation checkpoint를 두며, cleanup의 복구 시간을 별도 bounded policy로 기록하는 것이다. 구현 완료나 hard 7200초 보장은 주장하지 않는다.

정확한 서브에이전트 wall duration/token은 도구 미제공. 병렬 실행은 관찰됐으나 시간 절감량은 UNKNOWN.
