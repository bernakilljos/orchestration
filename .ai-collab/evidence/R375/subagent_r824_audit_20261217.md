# 서브에이전트 인수인계 — R824 감사

- 에이전트: `r824_audit`, 보강 자료 `r824_evidence_requirements_audit`, `r824_final_diff_audit`
- 작성 기준: 현재 staged tree `90f495af6e3e217f123ddd9dde4bac10d660389e`; HEAD `83d7de0dacbc5141e8545607bc4d6918d0fbeed6`; `independent_verifier.py` staged blob `b3707d3c21bfb9e456eca55f652fad6c6a64ef95`
- 작업트리 파일 SHA는 blob SHA, 전체 staged tree SHA는 git tree SHA다. HEAD commit은 staged 수정물을 포함하지 않는다.

## 확인된 요구와 현재 증거

- R824는 일곱 단계, 계획/실행/재사용 P/E/R nodeid 집합, 누락·중복·실패·미완료 실행 구분, 같은 조건의 비용 비교를 요구한다. 재사용은 독립 승인 전 OFF이며 `force_full`/`NO_REUSE`와 7200초 기존 계약을 유지해야 한다. `.ai-collab/reviews/R375.md:2631-2635, 2868-2875, 2886`.
- 주요 코드 경로는 `regression_gate()`가 예산을 설정하고(`.claude/scripts/lib/independent_verifier.py:4036-4052`), 메모리 대기/Maven/pytest 변형/기준선 및 재시험/performance를 호출한다(`:4145, :4161, :4189-4193, :4234-4247, :4312`). 수집·요약은 `_pytest_run()`/`node_sets_summary()`/`_read_node_sets()` (`:3136, :2980대, :3235`), 7단계 생성은 `regression_stages()` (`:3739`), 최종 deadline 판정은 `:4354-4366`이다.
- 수정된 최적화는 `_in_selection()`이 사전 계산한 pytest rootdir bases를 받게 하고(`:2717`), `regression_stages()`에서 경로 분류를 캐시한다(`:3764-3815`). 이는 단계 집계에서 반복되는 `git ls-files` 및 파일 분류 I/O를 줄이려는 변경이다.
- `_pytest_run()`은 session exit status, 결과 파일 존재, 기록 오류, collection mismatch/duplicates/errors를 실행 이벤트에 추가한다(`:3207-3229`). 관련 신규/기존 계약은 `test_R824_nodeid_sets_20261217.py:28,136,162,234,250`, `test_r255_gate_hardening.py:161,189`에 있다.

## 게이트 및 성능 증거

- 이전 고비용 게이트 `44125ac88beb65cf858a6a58d5d4f41651c9b33b`는 종료 코드 0이지만 status `preexisting`, 새 실패 0 및 기존 기준선과 같은 실패 7건이었다. Core 5건, Integration 2건, Impact coverage 미완료, Performance 미측정이 있어 §8 strict pass가 아니다. JSON의 P/E 수는 3091/3091이나 `complete=false`, `coverage_complete=false`; 재사용 OFF.
- 해당 실행의 wrapper 경과는 시작 marker와 결과 복사 시각 기준 약 4928초였고 기록된 `gate_timing.duration_sec`는 2204.077초로 마지막 단계 집계 약 2724초를 누락했다. 현재 코드는 최종 단계 집계 뒤 시간을 다시 기록하고 deadline 초과 시 `pass`/`preexisting`를 `blocked`로 낮추도록 보완했다.
- 기존 stage 계산은 Impact에서 nodeid마다 `_test_bases()`/`git ls-files`, 단계 분류 파일 읽기를 반복했다. 최적화 뒤 과거 JSON을 읽기 전용 재집계한 계산은 약 3.842초였으나 공식 게이트 증거가 아니다.
- 관련 계약 시험은 현재 source에서 `97 passed in 128.12s`, skip 0으로 기록돼 있다. 실행 중인 최신 staged-tree gate(`90f495…`)는 별도 검증이며 아직 결과가 없다.

## 결함·추론·미확인

- **사실:** hard deadline이 모든 작업에 적용된다고 증명되지는 않았다. preflight, 사전 선택/git·파일 조회, history append, reuse shadow, `regression_stages()` 집계, trace 및 메모리 `probe()` 자체는 deadline의 중단 가능성이 충분히 보장되지 않는다.
- **추론:** 동기식 사전/사후 작업에 남은 예산 검사를 전달하고, 긴 반복에서 cancellation checkpoint를 두며, 불가피한 cleanup을 별도 제한 예산과 checkpoint로 분리하면 실제 상한을 더 잘 보장할 수 있다.
- **미확인:** chunked pytest, Maven 반복, memory probe, staging preflight 및 Full stage aggregation의 deadline 경계 시험은 부족하다. 90f495 게이트의 Impact 원인 및 전체 status는 아직 UNKNOWN.
- **미확인:** 같은 tree/scope/environment에서 cold/warm 재사용 HIT/MISS, 무효화 및 절감 시간의 비교 증거가 없다. 성능 항목이 `not_triggered`이면 Performance 완료로 추정할 수 없다. 독립 승인 전 재사용 활성화 금지.

## 공식 인터넷 레퍼런스

- pytest exit code 5는 수집된 시험이 없음을 뜻한다: https://docs.pytest.org/en/stable/reference/exit-codes.html
- pytest-xdist는 각 worker가 전체 시험을 수집하고 node ID 목록을 controller에 보낸다: https://pytest-xdist.readthedocs.io/en/stable/how-it-works.html
- xdist collection 완료 hook: https://pytest-xdist.readthedocs.io/en/stable/changelog.html
- 작업서가 인용한 pytest collection/report hook API: https://docs.pytest.org/en/stable/reference/reference.html

## 실행 정보

- 이 에이전트는 read-only 분석이다. 별도 시험·파일 수정·commit/push는 하지 않았다.
- 서브에이전트별 정확한 시작/종료 시각 및 토큰 사용량은 이 실행 인터페이스에서 제공되지 않음(UNKNOWN). 보고 메시지는 최신 gate pytest와 겹쳐 전달되어 병렬 실행 자체는 관찰됐지만, 단일 에이전트 대비 절감 시간은 측정되지 않았다.
