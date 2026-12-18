# R375 963c66a1ca9cd4cd 7계층 × nodeid 통합 매핑 — gate15 한 번의 실행 (2026-12-19 · 코드 변경 없음)

- 출처 [확인]: `.claude/state/regression-gate.45b222a6326a.json` stages[1..7].execution(계획·실행 nodeid 수·결과) + 영향/나머지 단계 run_events 의 `file_sec`(파일별 setup+call+teardown 일꾼 시간) + `independent_verifier.classify_test_stage`(계층 분류 정본 · 4391행) 로 파일을 계층에 다시 배정 · 같은 실행 1회

## 1. 계층별 nodeid (게이트 기록 그대로)
| # | 계층 | 파일 | 계획 nodeid | 실행 nodeid | 결과 | 누락 |
|---|---|---|---|---|---|---|
| 1 | Preflight | — | 0 (문법·동반 파일·xdist·commit 66.8%) | — | pass 5.98초 | 0 |
| 2 | Core | 133 | 1,813 | 1,813 | 통과 1,806 · 건너뜀 7 | 0 |
| 3 | Extension | 16 | 159 | 159 | 통과 159 | 0 |
| 4 | Impact(영향 선택) | 32 | 918 | 918 | 통과 916 · 건너뜀 2 | 0 |
| 5 | Integration | 72 | 1,910 | 1,910 | 통과 1,901 · 건너뜀 9 | 0 |
| 6 | Performance | — | 0 (not_triggered) | 0 | 미측정 | — |
| 7 | Full | 221 | 3,906 | 3,906 | 통과 3,890 · 건너뜀 16 | 0 |
- Impact 는 Core/Extension/Integration 과 겹치는 선택 집합(먼저 실행) · Full = Core+Extension+Integration+미분류 3파일 (1,813+159+1,910=3,882 + 미분류 24)

## 2. 계층별 일꾼 시간 (file_sec 재배정 · 중복 없이)
| 계층 | 파일 | 일꾼 시간 합(초) | 비중 | 상위 파일(초) |
|---|---|---|---|---|
| (미분류) | 3 | 16.0 | 0.3% | test_claim_fencing_callers_20261218.py(16), test_next_actions_dir_fail_fast_20261218.py(0), test_r375_996f_watchdog_fallback_flags_20261216.py(0) |
| core | 133 | 3097.0 | 51.6% | test_r325_ai_collab.py(700), test_52603ca4_decision_unit_20261214.py(340), test_review_queue_r375.py(274) |
| extension | 16 | 71.0 | 1.2% | test_fable_weekly_cap_20261218.py(24), test_stage1_isolation_check.py(20), test_bash_lookup_without_path_20261218.py(9) |
| integration | 69 | 2821.4 | 47.0% | test_phase20_v10_safety.py(452), test_gate_r375_b2.py(360), test_phase17_ops_fixes.py(151) |
| impact(영향 선택) | 32 | 1923.1 | 32.0% |

- 첫 줄 원자료: 합계 파일 221 일꾼 시간 합 6005.4
- 발견 [확인]: stages[].execution 의 subprocess_wall_sec·test_execution_sec·collection_sec 는 계층 파일 몫이 아니라 그 계층이 쓴 run 전체 합 — Core·Integration·Full 이 같은 값(1,948.67·6,326.89·8.37), Extension 은 나머지 run 전체(4,385.41) → 계층별로 더하면 중복 · 위 §2 가 file_sec 재배정으로 중복을 없앤 값 (표시 계약 수정은 판정 뒤 · 이번 변경 없음)

## 3. 자원·subprocess·계약 연결
- subprocess 집중 [확인 · 기존 증거 재사용]: Core 1위 test_r325_ai_collab(700초)은 자식 명령 948번=327초(95%) — `R824_cost_fixture_20261218.md` §6 · Integration 상위 test_phase20_v10_safety·test_gate_r375_b2 는 같은 문서 §7 준비/본문 구분
- CPU/RAM [확인·한계]: 게이트 전체 CPU 평균 54.3%·최대 97.2%·메모리 대기 0초(67.1%) — 계층별 분리 기록 없음 [미측정]
- fixture: 파일 단위 setup+call+teardown 합만 있음 · fixture 별 분해 [미측정]
- 계약: 각 계층 상태 = `regression_stages()` 가 planned==executed·실패 0·coverage_complete 일 때만 completed (independent_verifier.py:4490-4498)

## 4. 남은 조건
- 계층별 CPU/RAM·fixture 분해 [미측정] — 기록 필드 없음 · 계측 추가와 §2 발견의 표시 수정은 신규 개발이라 판정 뒤
- 선행 연결: 303169e9(12기법 shadow 적용성 표)는 이 매핑을 입력으로 사용 가능
