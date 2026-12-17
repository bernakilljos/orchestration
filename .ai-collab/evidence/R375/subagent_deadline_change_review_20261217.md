# 서브에이전트 인수인계 — deadline 변경 검토

- 에이전트: `deadline_change_review` (기존 read-only 결과 재사용)
- 검토 대상 staged tree: `90f495af6e3e217f123ddd9dde4bac10d660389e`; 코드 blob `independent_verifier.py` `b3707d3c21bfb9e456eca55f652fad6c6a64ef95`

## 결과

- 공통 monotonic deadline은 `regression_gate()`에서 만들어지고 `:4145, :4161, :4189-4193, :4234-4247, :4312`의 memory/Maven/pytest/baseline/retest/perf로 전파된다. `_pytest_failures()` `:2763`, `_targeted_then_full()` `:2854`, `_pytest_run()` `:3136`, `_perf_measure()` `:3360`, `perf_gate()` `:3466`가 관련 함수다.
- gate가 모든 일을 hard wall-clock 안에 끝낸다는 것은 아직 입증되지 않았다. preflight와 일부 git/selection/history/trace 동기 작업은 전체 deadline으로 중단되지 않을 수 있다. 최종 deadline 후 pass를 blocked로 낮추는 `:4354-4366`는 false pass를 막지만 이미 지난 시간 자체를 제한하지는 않는다.
- 남은 시험 후보: `_pytest_chunked()` `:1243`, `_maven_failures()` `:2017`, `_wait_memory_for_heavy()` `:900`, preflight 및 stage aggregation deadline 경계.
- 기존 gate의 시간 누락/단계 집계 I/O 문제와 최신 최적화는 `subagent_r824_audit_20261217.md`에 자세히 기록했다.

## 사실/추론/미확인

- **사실:** 일부 child process와 재시험은 remaining deadline로 제한된다. perf deadline 소진은 `perf_unmeasured`로 표시한다.
- **추론:** 반복 루프별 checkpoint와 비중단 동기 작업 전후의 남은 시간 검사가 추가되면 예산 초과 판정이 명료해진다.
- **미확인:** literal hard 7200초 ceiling, 모든 deadline 경계와 cleanup 종료 시간. 해당 사항은 최신 full gate 및 별도 표적 경계 시험이 필요하다.

정확한 agent별 시작/종료 시각과 토큰 수는 도구에서 제공되지 않았다. 병렬 효과의 시간 절감 수치도 UNKNOWN.
