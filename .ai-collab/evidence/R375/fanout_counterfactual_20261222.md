# 설계 점검 1순위 반증 — «참조 파일 8개 이상 = 전체 회귀» 를 없애도 전체 회귀는 줄지 않음 (2026-12-22)

- 스크립트 `fanout_counterfactual_20261222.py` (읽기 전용) · 원출력 `fanout_counterfactual_20261222.out.txt`
- 대상 [확인]: 최근 게이트 40회 중 전체 회귀 사유가 «공통 모듈 … 참조» 인 17회 · 같은 changed_code 로 impact_selection 을 `_FANOUT_FULL` 무한대로 다시 계산.

| 반사실 결과 | 횟수 |
|---|---|
| 다른 전체 사유 «과거 결함 기록 3건 이상 파일 변경»(request-ledger.py 6건 · repair_sandbox.py 9건 · independent_verifier 등) | 12 |
| 다른 전체 사유 «영향 시험 149~193개 — 파일 단위보다 전체가 빠름» | 5 |
| 전체 회귀를 피함 | **0** |

## 결론
- 설계 점검(chatgpt_design_audit_20261222.md) 의 1순위 «_FANOUT_FULL 기준 변경» 은 **효과 0** → 채택 안 함 (코드 변경 없음).
- 허브 파일(request-ledger.py·tool-dispatch.py·independent_verifier.py)은 실제로 영향 시험이 150~190개 = 시험 선택으로 줄일 수 있는 범위가 작음 [확인].
- 게이트 시간을 줄일 지렛대는 «무엇을 돌리나»가 아니라 «전체 실행을 얼마나 빨리 돌리나»(일꾼 분배·꼬리·부하 의존 시험 격리) 쪽 [추정 · 외부 사례 조사 결과와 함께 판단].
