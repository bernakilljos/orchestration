# R375@ba92800a 전체 임계 경로 — 게이트 9657161fe8c4 결과 파일 계측 재사용 (2026-12-27)

원문: «P0 전체 임계 경로: 요청→개발→사전 검사→자원 예약→worktree→프로세스 기동/import/plugin→collection→setup/call/teardown→자식 명령·중첩 pytest→잠금/재시도→I/O→결과 저장→검토/종결/Push. 기존 계측 재사용, 부모·자식 중첩 이중 합산 금지. CPU 시간과 wall time 구분.»

## 1. 방법
- 새 측정 없음 · 입력 = `.claude/state/regression-gate.9657161fe8c4.json` (b25 게이트 · pass · 커밋 b7af1b5e) 의 `gate_timing`·`stages[].execution`·`isolated.prep_sec`·`parallel.slowest`·`performance_timing`·`memory_wait`·`summary` [확인]
- 분해 스크립트: `.ai-collab/evidence/R375/ba92800a_critical_path_20261227.py` (같은 내용 · 결과 파일 경로를 인자로)
- 이중 합산 금지: 단계 구간이 겹치는 부분(Core·Full·Integration·Extension 은 같은 pytest 실행을 공유)은 시작~끝 구간을 합집합으로 한 번만 셈
- 단위: 아래 수치는 모두 **wall time**. CPU 시간은 이 결과 파일에 단계별로 기록되지 않음 → [미측정] (기록 경로 없음 = 빈틈 · §4)

## 2. 게이트 wall 분해 (3150.4s)

| 구간 | 시작(+s) | 끝(+s) | wall s | 근거 필드 |
|---|---|---|---|---|
| worktree 준비 | — | — | 7.2 | isolated.prep_sec |
| Preflight (문법·동반 파일) | 5 | 23 | 17.6 | stages[Preflight].execution |
| 영향 시험 (바뀐 함수 먼저 12s · 영향 764.5s · 직렬 113.7s) | 52 | 959 | 907 | stages[Impact] · summary |
| 나머지 전체 (1865.5s) + 시간 민감 직렬 (282.7s) | 959 | 3119 | 2160 | stages[Extension] |
| 성능 측정 | 3119 | 3123 | 3.3 | performance_timing |
| 단계 밖 (단계 사이 공백 · 결과 저장) | — | — | 62 | gate wall − 단계 합집합 3089 |

- 사전 검사 끝(23s) ~ 시험 시작(52s) 사이 29s = 시험 선택·예약 구간 [추정 · 별도 기록 없음]
- 메모리 대기 0s (memory_wait.waited_sec) [확인]

## 3. 가장 큰 단일 병목 (시간 민감 직렬 단계)

| 시험 | 단계 | sec | 원인 |
|---|---|---|---|
| test_target_product_only_20261226::test_product_commit_is_not_blocked[server] | setup | 150.13 | module fixture `targets` 가 시험 1건에도 대상 5종 전부를 실제 merge-to-target 으로 만듦 [확인 · 코드] |
| 같은 시험 | call | 15.03 | 대상의 가벼운 제품 게이트 실행 |
| test_r375_02e1_run_tree_owned_reap::test_reverse_pre_fix_version_leaves_grandchild | call | 15.30 | (조사 안 함) |
| test_r375_90_web_control::test_loopback_token_host_origin | call | 14.57 | (조사 안 함) |

- 직렬 단계 두 번 합계 396.4s 중 150.13s(38%) 가 위 setup 하나 [확인]
- 수정(커밋 전 b27): fixture 를 «처음 쓰는 종류만 만들기» 로 바꿈 · 같은 시험 단독 setup 150.13→0.01s, 합계 165→41s (게이트 부하 중 측정 · 부하 없는 전후 비교 [미측정])
- 효과 범위 정정: 게이트 병렬 단계는 `--dist loadfile`(independent_verifier.py:5596) 이라 파일 전체가 한 일꾼에 가서 5종을 모두 씀 → 병렬 단계 생성 수는 전후 같음. 줄어드는 곳 = 일부 nodeid 만 고른 실행(시간 민감 직렬 단계 · -k 표적)
- 같은 결함(전파를 종류마다 반복하는 module fixture) 전수: 8개 중 2개(test_target_product_only · test_target_round2_five_kinds) · 나머지 6개는 1회

## 4. 계측 빈틈 (이번에 찾은 것)

| 빈틈 | 영향 | 처리 |
|---|---|---|
| `parallel.slowest` 가 pytest 실행마다 덮어써 마지막(시간 민감 직렬) 것만 남음 | 영향 단계 907s·나머지 2160s 의 느린 시험을 알 수 없음 → 단계별 임계 경로 분해 불가 | b27: 실행마다 쌓아 `slowest_by_run`(run·role·serial·mark·workers) 기록 · 종전 필드 유지 · 시험 test_ba92_slowest_by_run 2개(옛 판 실패 → 새 판 통과) |
| 단계별 CPU 시간 기록 없음 | «CPU 시간과 wall time 구분» 요구 미충족 | [미측정] · 후보 |
| 프로세스 기동/import/plugin·collection 시간 별도 기록 없음 | 원문 경로의 해당 칸 비어 있음 | [미측정] · 후보 |
| 시작 CPU 한 번으로 전체 직렬 고정 (재판정 기능 `ORCH_GATE_RECHUNK` 기본 꺼짐) | b26 게이트가 시작 때 CPU 92% 로 일꾼 0 고정 · 15분 허비 뒤 중단 | 정책 변경이라 후보 · 운영은 CPU 80%↑ 일 때 재판정 켜고 실행 |

## 5. 원문 경로 대조

| 원문 구간 | 기록 있음 | 수치 |
|---|---|---|
| 사전 검사 | 있음 | 17.6s |
| 자원 예약 | 일부 (reservation_wait_sec 마지막 실행만) | 0.0046s (직렬 단계) |
| worktree | 있음 | 7.2s |
| 프로세스 기동/import/plugin · collection | 없음 | [미측정] |
| setup/call/teardown | 일부 (마지막 실행 상위 15건만 → b27 에서 실행별) | §3 |
| 자식 명령·중첩 pytest | 없음 (gate_timing.pytest_processes = 5 개수만) | [미측정] |
| 잠금/재시도 · I/O | 없음 | [미측정] |
| 결과 저장 | 단계 밖 62s 에 섞임 | [추정] |
| 검토/종결/Push | 게이트 밖 | 이번 범위 밖 |
