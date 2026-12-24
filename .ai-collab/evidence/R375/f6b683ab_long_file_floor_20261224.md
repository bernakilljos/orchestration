# R375@f6b683ab (검토 N12) P1 병렬 부하 균형 — 1단계 «장시간 파일 하한» (2026-12-24)

- 지시 원문: «장시간 파일 하한, loadfile/loadscope/loadgroup/worksteal 비교는 독립성 입증 후. 기존 순서 최적화 0.3~4% 반복 금지.»
- 이번 범위: 하한만 (읽기 전용 · 시험 재실행 0 · B3 게이트 중이라 무거운 시험 금지). 배정 방식 비교·순서 최적화는 하지 않음.
- 입력 재사용: 게이트 결과 `.claude/state/regression-gate.*.json` 의 `phase_evidence.run_events[]` (`duration_sec`·`workers`·`file_sec` — R824 계측) · 일꾼 2개 이상 실행 178건
- 스크립트 `f6b683ab_long_file_floor_20261224.py` · 결과 `f6b683ab_long_file_floor_20261224.json` (실행별 하한·LPT 모의·실측·하한을 넘는 파일)
- 하한 LB = max(가장 긴 파일 1개, 파일 시간 합 ÷ 일꾼 수) — 파일 단위 배정(loadfile)에서 어떤 순서·방식도 이보다 빨리 끝날 수 없음

## 결과 [확인] (스크립트 실행 출력)

| 항목 | 값 |
|---|---|
| 실행 수 (W ≥ 2) | 178 |
| LPT 모의 − 하한 (최대) | 3.3초 → 파일 순서를 더 바꿔 얻을 몫 없음 (지시의 «순서 최적화 반복 금지» 와 일치) |
| 하한 ÷ 실측 (중앙 · 최소) | 0.93 · 0.59 |
| 긴 파일 1개가 하한을 정한 실행 | 54/178 (30%) — rest_phase 5/72 · targeted_first 29/73 · symbol_first 20/33 |
| 단계별 오버헤드(실측 − 하한) 중앙 | rest_phase 107초 · targeted_first 31초 · symbol_first 10초 |
| 하한을 정한 파일 (횟수) | test_phase20_v10_safety.py 29 · test_r325_ai_collab.py 10 · test_gate_r375_b2.py 8 · test_52603ca4_decision_unit_20261214.py 4 · 기타 3 |
| 하한 ÷ 실측 < 0.75 (오버헤드 큼) | 8건 — 그중 5건이 일꾼 7~8 (be221a3a W7 0.59 · 272dfd3a W7 0.65 · 7b9edf8f W8 0.66 · 04ffdf87 W8 0.71 · c3e78eea W8 0.72) |

## 해석

1. 영향 시험 단계(targeted_first·symbol_first)는 절반 안팎이 **파일 1개 길이에 묶여** 있다 — 일꾼을 늘려도 하한이 줄지 않는다. 줄이는 길은 그 파일 안을 나눠 돌리는 배정(loadscope·loadgroup·worksteal) 뿐이고, 지시대로 이 비교는 «시험끼리 독립(같은 파일 안 시험이 공유 상태·순서에 기대지 않음)» 입증 뒤에 한다.
2. 전체 단계(rest_phase)는 하한이 «합 ÷ 일꾼 수» 로 정해지는 경우가 대부분(67/72)이고 남은 차이는 배정과 무관한 오버헤드(기동·수집·재실행) 중앙 107초.
3. 일꾼 7~8 실행에서 하한 대비 실측 효율이 0.59~0.72 로 떨어진다 — 일꾼을 늘리는 이득이 오버헤드에 먹힌다 [추정 원인: 워커 기동·메모리 경합 · 미측정].

## 다음 (2단계 · 게이트 끝난 뒤)

- 독립성 입증 대상 = 하한을 정한 파일 4개 (test_phase20_v10_safety · test_r325_ai_collab · test_gate_r375_b2 · test_52603ca4_decision_unit): 파일 안 시험을 무작위 순서·단독 실행으로 돌려 결과가 같은지 (`-p random-order` 류 또는 nodeid 단독 반복) — 같지 않으면 나눠 돌리기 비교를 하지 않는다
- 독립이 입증된 파일만 loadfile vs loadscope/loadgroup/worksteal 를 같은 조건(같은 트리·같은 일꾼 수·같은 메모리 상태)에서 비교
