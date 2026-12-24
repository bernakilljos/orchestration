# R375@f6b683ab (검토 N12) P1 병렬 부하 균형 — 2단계 분배 방식 적용성 (2026-12-25 · 읽기 전용 · 시험 실행 0)

- 지시 원문: «장시간 파일 하한, loadfile/loadscope/loadgroup/worksteal 비교는 독립성 입증 후. 기존 순서 최적화 0.3~4% 반복 금지.»
- 이번 범위: 실행 없이 판정할 수 있는 것만. 실행 독립성 측정(`f6b683ab_runtime_independence_20261224.py`)은 게이트가 도는 동안 스크립트가 스스로 실행을 거부한다(`_gate_running` · 92·110줄 · 일꾼 경합 방지). 12-25 06:55 B6 게이트 b81ndrb2a 실행 중이라 측정하지 않았다.

## 현재 구현 [확인]
- 게이트는 xdist `-n <일꾼> --dist loadfile` + `--no-loadscope-reorder` 로 이력 순서대로 배정한다(`.claude/scripts/lib/independent_verifier.py:5379`·`5393`).
- 배정 순서는 시험 시간 이력(`_file_sec_history` → `_gate_file_order`)에서 나온다. 12-24 16:31 이후 이 이력이 0이었다(전체 실행 게이트는 `parallel.phase_nodes` 에만 기록). B6 ⑨(`_gate_file_events`)가 이를 고쳐 이력이 0 → 454 파일, 예측 오차 MAPE 0.549 → 0.191 이 됐다(`a9a4cd89_history_phase_nodes_20261225.md`). B6 게이트 통과 전이라 실제 게이트 효과는 [미확인].
- 설치 pytest-xdist 3.8.0 · `--dist` = each·load·loadscope·loadfile·loadgroup·worksteal 모두 지원(로컬 `pytest --help` 원문).

## 방식별 적용성
| 방식 | 단위 | 하한(1단계)과의 관계 | 독립성 요구 | 판정 |
|---|---|---|---|---|
| loadfile (현재) | 파일 | LPT 모의 − 하한 최대 3.3초 · 순서로 얻을 몫 없음 | 파일 안 순서 유지 | 유지 |
| loadscope | 모듈·클래스 | 우리 시험은 함수 위주라 사실상 파일 단위와 같음 [추정] | 같은 파일 안 클래스 간 독립 | 이득 근거 없음 · 측정 대상 아님 |
| loadgroup | `xdist_group` 표식 | 표식 0개(tests/*.py grep) → load 와 같음 | 시험 함수 단위 독립 | 표식을 새로 달아야만 의미 · 범위 밖 |
| worksteal | 시험 함수(남으면 재분배) | 긴 파일 1개가 하한을 정한 실행 54/178(30%)에서만 하한 아래로 내려갈 수 있음 | 긴 파일 안 시험 함수가 다른 일꾼·다른 순서에서도 같은 결과 | 유일한 후보 · 실행 독립성 입증 뒤 비교 |

## 결론
- 비교할 가치가 있는 방식은 worksteal 하나다. 단, 하한을 정하는 긴 파일 상위 4개(`f6b683ab_floor_independence_20261224.json`)가 함수 단위로 쪼개져도 결과가 같다는 실행 증거가 먼저 필요하다.
- 순서 최적화는 다시 하지 않는다(지시 · 1단계 3.3초).

## 다음 (게이트가 끝나고 CPU 50% 미만일 때)
1. `python -X utf8 .ai-collab/evidence/R375/f6b683ab_runtime_independence_20261224.py` (단독·쌍·정순/역순 결과 집합 비교 · 7200초)
2. 독립이면 상위 4개 파일만 worksteal 대 loadfile 을 같은 조건에서 3회씩 비교 · 독립 아니면 worksteal 기각 기록
