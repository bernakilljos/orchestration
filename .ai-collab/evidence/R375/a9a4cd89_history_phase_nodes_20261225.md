# R375@a9a4cd89c1eaf22c — 게이트 시험 시간 이력이 12-24 16:31 이후 비어 있음 (2026-12-25 06:2x · 착수 전 5줄)

## 원문
- R375.md:5437 remaining «P3/P4/P6 실제 예측 오차·동적 갱신·기아 방지. 기존 R824 측정 공유, 개발 필요.» · criteria «df46ce2d 보고에 예측-실적 오차 기록 없음.»

## 실측 [확인 · 06:2x]
- `lib/independent_verifier.py:3936-3959 _file_sec_history` (배정 순서 `_gate_file_order`·자원 추정 `_estimate_test_sec` 공용)와 `:3962 gate_prediction_error` 가 `rest_phase`·`targeted_first`·`symbol_first` 의 `phase_evidence.run_events[].file_sec` 만 읽음.
- 최근 게이트 10개(12-24 16:31 ~ 12-25 05:37): run_events 파일 수 = d721e380588f(12-24 16:31) 101 외 전부 0 · 전체 실행 게이트 7개는 `parallel.phase_nodes[].file_sec` 에만 441~476 파일.
- 지금 `_file_sec_history()` = 파일 0 · 합 0 · 수 0 → 배정 순서가 이력 없이 `file_order='count'`(87fd984e06b1 parallel.file_order) · `predict-error` 실적이 12-24 16:31 게이트로 밀림(최신 7개 무시).
- 예측 오차(현재 판 · 실적 d721e380588f · 이력 5): 파일 90 · MAPE 0.549 · 합 예측 3,319.8초 / 실제 3,364.0초 · 2배↑ 과소 7 · 2배↑ 과대 11.

## 착수 전 5줄
1. 완료 조건: 게이트 1개마다 run_events 가 있으면 그것만, 없으면 `parallel.phase_nodes[]`(같은 모양 · `last_nodes` 는 마지막 단계 중복이라 제외)에서 file_sec·test_execution_sec·실행 수(`executed` 개수)를 읽음 · `_file_sec_history`·`gate_prediction_error` 가 같은 도우미 1개 사용 · 지금 기록으로 이력 파일 수 > 0 · 반례 시험 수정 전 fail → 후 pass · 기존 계약 시험(`_file_sec_history`·`gate_prediction_error`·`_gate_file_order`·`_estimate_test_sec` 사용 시험) 전후 통과.
2. 실패 경로: 정상 / 예외(깨진 json·형식 다른 칸 = 그 게이트·그 칸 건너뜀 · 종전과 같음) / 강제 종료(읽기 전용 · 남는 상태 없음) / 반쯤 쓴 결과 파일(json 파싱 실패 = 건너뜀) / 동시 실행(게이트가 결과를 쓰는 중 = 원자적 교체 파일이라 옛 판 또는 새 판).
3. 반례 시험: ① phase_nodes 만 있는 게이트 → 이력에 들어감(수정 전 0) ② run_events·phase_nodes 둘 다 → run_events 만(이중 계산 0) ③ last_nodes 만 → 읽지 않음 ④ 예측 오차의 실적 = phase_nodes 만 있는 최신 게이트(수정 전엔 옛 게이트) ⑤ phase_nodes 칸 손상(문자·NaN·음수) → 그 값만 건너뜀.
4. 영향받는 곳: `_gate_file_order`(배정 순서가 count → 이력 기반으로 바뀜 = 게이트 동작 변화 · 결과 판정 불변) · `_estimate_test_sec`(메모리·시간 예약 추정값 변화) · `predict-error` CLI · 다른 PC·전파 대상 kit 사본 동일 · 이 파일은 지금 게이트 스냅샷에 스테이징된 판이 있음 → 작업본만 수정 · 다음 게이트(B6)에 포함.
5. 이번에 안 하는 것: 동적 갱신·기아 방지(P4/P6) 새 기능 · 예측식 변경(중앙값 유지) · 게이트 결과 쓰는 쪽 형식 변경.

## 구현·역검증 (06:3x · 작업본 · 스테이징 전 · 다음 게이트 B6 대상)
- `lib/independent_verifier.py` 새 도우미 `_gate_file_events`(단계 run_events 우선 · 없으면 parallel.phase_nodes · last_nodes 제외 · dict 아닌 항목 버림)·`_fin_nonneg` · `_file_sec_history` 와 `gate_prediction_error` 가 같은 도우미 사용 · 실행 수 = executed_ids → executed_ids_packed.count → executed(dict) 순.
- 수정 전 판(scratchpad `awg_old/a9a4/independent_verifier.py` = 스테이징 판과 동일) 새 시험 4 failed 1 passed → 수정 후 5 passed (`test_a9a4cd89_history_phase_nodes_20261225.py`).
- 실제 기록 재계산: 이력 파일 0 → 454 (합 30,073초 · 시험 18,968) · 예측 오차 실적 d721e380588f(12-24 16:31 · 파일 90) → 87fd984e06b1(최신 · 파일 454) · MAPE 0.549 → 0.191 · 합 예측 9,288.4초 / 실제 9,540.7초 · 2배↑ 과소 5 · 과대 1.
- 기존 계약 시험 9파일(scratchpad `a9a4_contract.txt`): 수정 전 = 지금 도는 게이트 87fd984e06b1 결과(같은 판) · 수정 후 = 실행 예정.

## 실패 경로 표
- 상태를 남기는 변경 없음 (읽기 전용 도우미 · 파일·표식·잠금·원장·캐시 쓰기 0) → 표 대상 없음 · 반쯤 쓴 결과 파일 읽기는 반례 ⑤·2번 칸으로 대신.
