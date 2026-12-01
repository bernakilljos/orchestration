# 변이 시험 결과 분석 (60차 P1)

트리 7f8584e4 · 변이 13 · 유효 13 · killed 12 · survived 1 · 점수 0.9231 (`mutation-results.json`)

## survived #3 — «게이트: 빈 지문 재사용 금지 제거» (independent_verifier.regression_gate)
- 변이: `and res["wt_code"] and _prev.get("wt_code") == res["wt_code"]` → `and _prev.get("wt_code") == res["wt_code"]`
- 시험: test_gate_r375_b2.py::test_54_empty_fingerprint_never_reuses — 변이 뒤에도 통과.
- 원인 [추정 · 코드 판독]: 빈 지문이 나온 실행은 다른 조건(env 지문·code_tree·reusable 표시)으로도 재사용이 막혀 이 한 줄만 지우면 결과가 같다 → **중복 방어로 인한 등가에 가까운 변이**. 단, 다른 방어가 같이 빠지면 막을 것이 이 줄뿐이므로 삭제 근거는 아님.
- 판정: equivalent(중복 방어) 후보 · 시험 보강 후보 — 다른 방어(env 지문·code_tree)를 정상 값으로 고정한 채 wt_code 만 빈 값으로 만드는 단위 시험이 있으면 kill 가능. 다음 회차 보강 대상으로 기록.
- 이번 회차 미수행 이유: 61차 P0 3건 우선 (안전 경로).
