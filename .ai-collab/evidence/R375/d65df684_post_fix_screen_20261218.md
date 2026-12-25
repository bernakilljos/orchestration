# d65df684 — 수정 후 시험 결과·실제 화면 근거 (a329ce2b 1번 · 2026-12-18)

- 대상 판: `.claude/scripts/web-control.py` blob a6b66fbc (= 현재 HEAD · 12-17 수정 반영본) · 시험 `test_r375_90_web_control_20261214.py` blob 7d1585eb
- 연결: 수정 내용·고치기 전 재현 = `5ec74d3b_web_state_20261217.md`(blob 0b427c6e) 1절 · 종결 문서 `d65df684_closure_20261217.md`(blob 5167ddd0)
- 자체 측정(구현자) = 독립 판정 아님 · 상태줄은 동결 그대로 (이번 변경 없음)

## 1. 수정 후 시험 [확인]
`python -m pytest -q test_r375_90_web_control_20261214.py` → **50 passed in 53.73s** (12-17 제출 때 39건 → 이후 추가분 포함 50건).

## 2. 수정 후 분류 함수를 이 PC 실제 기록 전체에 적용 [확인 · 읽기 전용]
`_gate_kind` 를 `.claude/state/regression-gate.*.json` **210건**에 그대로 적용:

| 표시 | 건수 | 예 (파일 · status · 사유 앞부분) |
|---|---|---|
| 정상 | 144 | 0159b5d0a82e · pass |
| 보류(전체 실행에서만 실패) | 20 | 055b074fbf86 · blocked · «전체 실행에서만 실패하고 같은 조건 표적 재시험…» |
| 실패(신규 회귀) | 17 | 070fdd55f76d · regression |
| 보류(동반 파일 누락) | 16 | 11f2ff1551e4 · incomplete_staging |
| 미검증 | 5 | 015ec8d3a9ac · unverified |
| timeout | 3 | 402b22b28539 · blocked · «시험 실행 오류 (rc=-1) — 시간 초과 2400s» |
| 기존 실패만 | 2 | 013599554fb5 · preexisting |
| 실패(문법) | 2 | 9e411a9523d2 · syntax_error |
| 건너뜀 | 1 | e416dc85b77f · skip |

- **«자원부족» 오분류 0건 · «보류(사유 확인 필요)» 0건** — 신규 실패를 이름 속 낱말로 자원부족으로 보던 결함은 실제 기록에서도 재발 없음.
- 중단·재시작 구분(`_gate_runs` · 실제 시작 기록 logs/gate-reuse.log): 최근 3개 트리 3e3954a6b89d·fa477fdaa2ec·f9865ffd2320 = 시작 1회·정상·재시작 아님. 실행 표시만 남은 중단(stopped) 0건.
- 이번 관측에는 «이전 PASS 뒤 중단» 실제 사례가 없다 → 그 분기는 시험(1절)으로만 확인 [실제 사례 미관측].

## 3. 실제 화면 [확인]
- 캡처 `d65df684_screen_20261218.png` · 재현 `d65df684_screen_capture_20261218.py <kit 루트> <png>` (web-control.py serve 를 창 없이 · loopback · 헤드리스 Chromium · 끝나면 서버 종료·서버 정보 복원 · 원장 읽기만).
- «Agent · 회귀시험» 칸: 지금 «실행 없음» · 최근 결과 «정상 3e3954a6b89d 08:59 시작» · 최근 실행 3건 «정상» — 2절 함수 결과와 일치.
- 같은 화면의 «전파 대상» 칸: AiTokenDash·ICMAI_PJT·IFRS_PJT·INotification 모두 «구버전 적용 fed0bea7 (12-15)» — (승인어) P0 조사의 «ICMAI 전파본 뒤처짐» 과 일치.

## 4. 남은 것
- 웹 표시가 상태줄 표시를 대체하는 최종 범위 = 사용자 결정 (별도 · 이번에 정하지 않음).
- 다른 PC 화면·«이전 PASS 뒤 중단» 실제 사례 = 미관측.
