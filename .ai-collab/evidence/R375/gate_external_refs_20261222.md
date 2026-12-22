# 회귀 게이트 속도·신뢰성 — 외부 사례 대조 (2026-12-22 · 읽기 전용 조사)

범위: `.claude/scripts/lib/independent_verifier.py` (regression_gate 5084 · _targeted_then_full 3748 · _pytest_run 4104 ·
_gate_workers 3312 · _gate_file_order 3092 · _timing_candidates 3630 · timing_sensitive_tests 3529 · 전체 전용 판정 5300~5340) ·
`.claude/state/regression-gate.*.json` 최근 40개. 코드 수정·시험 실행 없음. 외부 페이지는 신뢰할 수 없는 입력으로만 읽음.

## 1. 우리 게이트 실측 (최근 40회 · [확인])

| 항목 | 값 |
|---|---|
| 판정 | pass 27 · regression 6 · blocked 5 · preexisting 2 |
| 전체 회귀(영향+나머지) 소요 | 30~45분대가 보통 · 최장 4549초(76분, 일꾼 2) · 중앙값 1800초(작은 게이트 포함) |
| 직렬 합(파일별 중앙값 합, 307파일) | 약 5100초 = 85분 → 일꾼 2 = 약 42분 · 일꾼 4 = 약 21분이 하한 |
| 꼬리(세션 − 합/일꾼) | 병렬 단계 20~185초. 일꾼 2~4 에서는 대개 20~80초, 일꾼 6(e3988fd)에서만 185초 (최대 파일 616초 > 이상값 443초) |
| 큰 파일 (중앙값) | test_r325_ai_collab 590초(104시험·subprocess 문자열 286곳) · test_phase20_v10_safety 426초 · test_gate_r375_b2 331초 · test_52603ca4 204초 = 상위 4개가 전체의 약 30% |
| 같은 파일 시간이 일꾼·부하에 따라 늘어남 | r325: 545초(일꾼2) → 909초(일꾼3) — CPU 경합 [확인 · 원인 추정] |
| «영향 시험 먼저» 단계 크기 | 공통 모듈 변경 때 74~170파일·1800~1940시험·18~42분 — «좁은» 단계가 아님 |
| 시간 민감 직렬 단계 | 단계마다 1회씩 → 전체 회귀에서 2회 (각 35~210초) |
| regression 6건 중 2건 = 저장소 전역 불변식 시험 | test_claude_env_r375 (영향 168초 뒤 나머지 2658초 단계에서 발견 = 약 47분) · test_8ff3930c_stage_classification_complete (348+1509초 = 약 31분). 두 파일 실행 시간 중앙값 4.3초·2.8초 |
| blocked 5건(전체 전용 실패 6시험) | phase17 loop 2건(subprocess·monkeypatch) · r258 scratchpad(환경 상태) · prompt_stall(sleep) · self_heal concurrent(Popen·timeout) · process_parent watcher(sleep·monotonic·Popen). 6시험 모두 12-17~12-22 에 수정된 파일 |
| 재시험 방식 | 실패 nodeid 만 단독 재실행 (예: «2 passed in 1.28s») — 파일 전체·같은 병렬 조건 재현 아님 |
| 설치 | pytest 9.1.1 · xdist 3.8.0 · pytest-randomly 없음 · pytest-rerunfailures 없음 · 논리 CPU 16 |

## 2. 외부 근거 (2026-12-22 본문 확인)

| # | 출처 | 인용·요지 | 상태 |
|---|---|---|---|
| E1 | https://pytest-xdist.readthedocs.io/en/stable/distribution.html | loadfile: "Tests are grouped by their containing file. Groups are distributed to available workers as whole units." · worksteal: "When a worker completes most of its assigned tests ... an attempt is made to reassign (“steal”) a portion of tests" · loadgroup: "Tests without the `xdist_group` mark are distributed normally as in the `--dist=load` mode." | read |
| E2 | https://docs.pytest.org/en/stable/explanation/flaky.html | "This can indicate a test is reliant on test ordering." · "Tests that modify global state typically cannot be run in parallel." · "Plugins to deliberately randomize tests can help expose tests with state problems." · "Rerunning any failed tests can mitigate the negative effects of flaky tests" · xfail(strict=False) "rather dangerous to use permanently" | read |
| E3 | https://pypi.org/project/pytest-randomly/ (5.1.0, 2026-11-08) | 모듈→클래스→함수 순으로 섞음 · `-p no:randomly` 로 끔 · `--randomly-seed=last` 는 cacheprovider 필요 · "Works with pytest-xdist." | read |
| E4 | https://pypi.org/project/pytest-rerunfailures/ (16.7, 2026-09-17) | `--reruns`·`--only-rerun` · "Fixtures cached at class scope or higher are still not re-executed." | read |
| E5 | https://docs.pytest.org/en/stable/how-to/cache.html | `--lf` "only re-run the failures" · `--ff` "run the failures first and then the rest" · `--nf` "run new tests first" | read |
| E6 | https://engineering.fb.com/2018/11/21/developer-tools/predictive-test-selection/ | "catch more than 99.9 percent of all regressions ... while running just a third of all tests that transitively depend on modified code" · 학습 데이터 수집 때 실패를 재시도해 비재현 실패를 분리 | read |
| E7 | https://www.uber.com/en-US/blog/flaky-tests-overhaul/ | "If a test fails once in the last X window of runs, it is classified as unstable." · 안정 복귀 = "pass N times consecutively" · "Our general guidance is to avoid running flaky tests in CI." · critical 시험은 그래도 실행 | read |
| E8 | https://docs.gitlab.com/development/testing_guide/unhealthy_tests/ | 순서 의존: `rspec --bisect` 로 "minimal test combination to reproduce" · "Failing tests are automatically retried once in a separate RSpec process." · 파일이 평균 4분 넘으면 분할 ("Aim for each new file to take less than 4 minutes") | read |
| E9 | https://shopify.engineering/faster-shopify-ci | p95 45→18분 · 측정 먼저 · 관련 시험만 실행 · 소수의 느린 시험이 최악 빌드 대부분 → 일시 비활성 시 p95 44→34분 | read |
| E10 | https://shopify.engineering/test-budget-time-constrained-ci-feedback | 실패율·소요시간·churn 등으로 우선순위 → "find failures after we had run only 70% of the test-selection suite" | read |
| E11 | https://shopify.engineering/mobile-e2e-testing | "Before a new test is allowed into the blocking suite, a dedicated pipeline runs it multiple times" · 안정도 50%→98% | read |
| E12 | https://blog.trailofbits.com/2025/05/01/making-pypis-test-suite-81-faster/ | xdist 191→63초 · testpaths 로 수집 7.84→2.60초 · `python -X importtime` 로 불필요 import 제거 | read |
| E13 | https://github.com/zupo/awesome-pytest-speedup | 체크리스트: 수집·PYTHONDONTWRITEBYTECODE·내장 플러그인 끄기·부분 실행·네트워크/디스크 차단·병렬 · `--durations` | read |
| E14 | https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html | 본문 미수신(댓글만). 검색 요약상 «전체 실행의 약 1.5% 가 flaky» · 재실행은 flaky 표시 시험에만 (댓글) | found(본문 미확인) |
| E15 | Microsoft (learn.microsoft.com flaky-test-management · TIA) | 같은 파이프라인 내 재실행으로 flaky 탐지·표시 유지 · TIA 는 영향 시험만 실행 | found(검색 요약만) |
| E16 | 국내(우아한형제들·토스·카카오·LINE·NAVER D2) | 검색으로 해당 회사 원문 못 찾음 · wikidocs 국내 가이드는 403 | failed [미확인] |
| E17 | 유튜브·인스타그램 | PyCon Sweden 2026 «pytest 병렬화» 초록 등 일정 페이지만, 영상 본문 확인 못 함 | failed [미확인] |

## 3. 기법별 적용성

| 기법(근거) | 적용 위치 | 우리 수치 기대 효과 | 위험 | 제약 충돌 |
|---|---|---|---|---|
| A. 전역 불변식 시험을 항상 맨 앞 단계에 (E7 «critical 은 항상» · E10 우선순위) | `_targeted_then_full` symbol_first 앞(약 3800줄) 또는 `_impact_selection` why 에 «저장소 불변식» | regression 6건 중 2건의 발견 시간 31·47분 → 수 분 [확인: 이력] · 비용 약 10초 | 낮음 | 없음 (시험 추가만·전체 범위 그대로) · 이름 하드코딩 대신 마커/정책 목록 필요(헌장 A4) |
| B. 시간 민감 직렬 단계를 전체 회귀 끝 1회로 합침 | `_pytest_failures` 호출 2회 → 영향 단계 비시간 통과 시 직렬 단계는 나머지 뒤 합집합 1회 | 전체 회귀당 35~210초 절약 [추정] · pytest 세션 1개 감소 | 낮음 (영향 비시간 실패 시 지금처럼 즉시 판정) | 없음 (합집합 동일) |
| C. 새·바뀐 시험 파일 반복 실행(burn-in) (E11 · E7 · E14 댓글) | 게이트 전 사전 단계: 스테이징된 test_*.py 만 `-n W` 로 3회 | blocked 6시험 모두 최근 수정 파일 → 일부를 게이트 전에 잡을 가능성 [추정] · 비용 = 바뀐 파일 시간×3 | 중간 (부하 재현은 확률적) | 판정 기준을 완화하지 않음 · 사전 경고/차단만 |
| D. 전체 전용 실패 재시험을 «파일 전체 + 같은 병렬 조건» 으로 (E8 bisect·별도 프로세스 재시도) | 5300~5340 picks 재실행 부분 | blocked 를 «파일 내부 순서» vs «부하/시간» 으로 분류 → 수정 대상 확정 [추정] | 낮음 | 재시험 통과를 통과로 보지 않는 기존 계약 유지 |
| E. `--dist worksteal` | `_pytest_run` 4169 | 꼬리 20~80초(일꾼 2~4) · 일꾼 6 이상에서 최대 약 3분 [확인: 꼬리 실측] | 중~높음: 파일 내 시험이 여러 일꾼에 흩어져 동시 실행 → 공유 상태 시험에 새 불안정 (E2 «global state ... cannot be run in parallel») · LPT 순서(`--no-loadscope-reorder`) 의미 상실 | 12-10 결정 «파일 단위로만 나눔» 과 충돌 |
| F. 큰 파일 분할 / loadgroup 으로 큰 파일만 쪼개기 (E8 4분 기준) | 시험 파일 분할 또는 conftest 가 모든 시험에 `xdist_group(파일)` 부여하고 큰 파일만 2~4조각 | 일꾼 ≥5 일 때 꼬리 해소 · 일꾼 2~4 에서는 1분 안팎 | 중간 (큰 4파일 모두 module fixture 0건 [확인] · 모듈 전역 상태는 미확인) | loadfile 의미는 유지(나머지 파일) |
| G. 일꾼 수 (E12·E13 병렬이 최대 효과) | `_gate_workers` · R996 명시 2 고정 | 일꾼 2 → 4: 나머지 단계 1796~1903초 → 1472초 [확인] | 부하 시 시간 민감 실패 증가 (blocked 원인과 같은 축) | 16GB RAM admission · 개발 몫 예약 — 정책 결정 |
| H. pytest-randomly 를 필수 게이트에 | 4169 | 판정 비결정화 · LPT 순서 파괴 | 높음 | 필수 게이트에 넣으면 안 됨. 별도 유휴 시간 «순서 의존 사냥» 만 |
| I. pytest-rerunfailures / 재시도 통과 = 통과 (E2·E4·E8) | — | blocked 5건 → pass 처리 (약 30분×5 절약) | 진짜 결함 은폐 | 사용자·기존 계약 «재시험 통과로 통과 X» 와 정면 충돌 → 채택 안 함 |
| J. 이전 통과 결과 재사용 / 예측 선택 (E6·E15) | reuse_shadow 이미 기록 | 크다 | 누락 위험 | NO_REUSE·force_full 정책과 충돌 → 그림자 기록만 유지 |
| K. 느린 파일 원인 프로파일 (E9·E12 importtime) | test_r325_ai_collab(subprocess 286곳) 등 | 상위 4파일 = 30% · 절반 줄이면 일꾼 4 기준 약 3분 | 낮음 | 없음 (1일 초과 가능) |
| L. `--ff`/`--lf` (E5) | `-p no:cacheprovider` 사용 중이라 그대로는 불가 | 실패 먼저 = 신호만 빨라지고 판정 시각은 같음 | — | 격리 사본 캐시 정책 — 순서는 우리 file_order 플러그인으로 대체 가능 |

## 4. 질문별 답

- worksteal 이 꼬리에 도움이 되나: **거의 안 된다 (일꾼 2~4).** 실측 꼬리 20~80초 · 일꾼 6 일 때만 185초(최대 파일이 이상 몫보다 큼). 이득보다 파일 내 시험 동시 실행이라는 새 불안정 위험이 크다. 꼬리가 문제가 되는 구성(일꾼 ≥5)이면 worksteal 보다 큰 파일만 쪼개는 F 가 낫다.
- pytest-randomly 사전 단계로 «전체에서만 실패» 5건을 먼저 잡나: **대부분 못 잡는다 [추정].** 6시험 중 3개(sleep·monotonic·Popen·timeout)는 부하·시간 의존 → 순서를 섞어도 부하가 생기지 않음. 순서·상태 의존일 수 있는 것은 phase17 2건·r258 1건뿐. 섞기는 필수 게이트가 아니라 별도 «순서 의존 사냥»(시드 기록)으로만, 부하 의존은 C(반복 실행 burn-in)가 더 맞다.
- 전역 불변식 시험을 영향 단계에 항상 넣나: **넣어야 한다.** 비용 약 10초, 최근 regression 6건 중 2건을 31·47분 → 수 분으로 앞당김. 이름 하드코딩 대신 마커(예: 저장소 불변식 마커) 또는 정책 파일 목록으로.

## 5. 상위 3 빠른 개선 · 최소 변경 스케치 · A/B 측정

1) A 불변식 시험 선두 실행
   - 변경: 시험 파일에 `@pytest.mark.repo_invariant`(이름 예시) → `_targeted_then_full` 시작 때 선정 범위 안 마커 파일을 symbol_first 묶음 앞에 합쳐 실행, 이후 단계 `--ignore` 에 포함(두 번 X · 합집합 동일). conftest/pytest.ini 에 마커 등록.
   - A/B: 과거 regression 두 트리(test_claude_env_r375 실패 트리 · 8ff3930c 실패 트리)를 같은 worktree 에서 종전/변경판 각 3회 → «첫 실패까지 시간»·최종 실패 집합 동일 여부. 통과 트리 3회로 총 소요 증가 ≤ 30초 확인.

2) B 시간 민감 직렬 단계 1회로 합치기
   - 변경: `_targeted_then_full` 에서 영향 단계는 `-m "not timing"` 만, 통과 시 나머지도 `-m "not timing"`, 마지막에 (영향∪나머지) 시간 민감 후보만 직렬 1회. 영향 비시간 실패 시엔 지금처럼 영향 시간 민감 직렬 후 즉시 판정.
   - A/B: 같은 트리(전체 회귀 필요한 트리) 종전/변경 각 3회 → duration_sec·pytest_processes·node_sets planned/executed 집합 sha 동일, 시간 민감 단계 합계 감소량.

3) C 바뀐 시험 파일 burn-in (경고 단계)
   - 변경: preflight 뒤 스테이징된 test_*.py(또는 symbol_first 대상)만 `-n <게이트 일꾼 수>` 로 3회 연속 실행 → 한 번이라도 실패하면 «부하 불안정 후보» 로 기록하고 timing_sensitive 학습 입력에 추가(판정 완화 X).
   - A/B: blocked 5건 당시 트리를 재현해 burn-in 이 그 시험을 몇 회 잡는지(재현율) · 통과 트리 3회로 추가 비용 측정. 재현율 0이면 폐기.

장기: K(큰 파일 subprocess 비용 프로파일·분할) · G(일꾼 수 2 고정 해제는 사용자 결정) · D(재시험 분류 세분화) · 예측 선택(E6)은 NO_REUSE 정책 아래 그림자 기록만.
