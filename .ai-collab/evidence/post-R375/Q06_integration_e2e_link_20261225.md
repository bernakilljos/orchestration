# R796#3 [Q06] 통합 E2E — 기존 구현·시험 연결 (2026-12-25 13:3x · 재개발 없음)

- 설계: `.ai-collab/evidence/post-R375/Q06_integration_e2e_design_20261224.md`
- 구현·시험: `.claude/scripts/tests/test_q06_integration_e2e_20261224.py` — 커밋 **3ac3e174** (12-24 12:44)
- 경계별 실제 프로세스 강제 종료(os._exit · finally 실행 X) 시험 13건:
  S1 입력 영속(add 교체 직전 죽음→재시도 1회) · S2 실행자 죽음(만료 전 차단→인계·옛 토큰 차단) · S3 원장 미완 ACK 거부 · S4 commit 뒤 complete 전 죽음→commit 근거 ACK · S5 complete 교체 직전 죽음 · S6 ACK 상태 교체 직전 죽음→재ACK 1회 · S7 동시 ACK 잠금 대기·두 번째 거부
  역검증 6건(멱등 키 무력화·열린 claim 무시·잠금 없는 ACK·원장 무시 ACK·비원자 저장·요청 완료 상수) — 끊은 판에서 시험이 잡음
- 실행: 2026-12-25 13:3x 로컬 Windows **13 passed (130초)**.
- 보고서 `reports/R796.md:61·67·76` 의 «통합 E2E 미착수» 는 3ac3e174 이전 기록 → 이 문서로 갱신 근거 연결.
- 남은 것(기존 잔여 그대로): cli_sentinel 잔여 · Linux CI 실행 결과는 다음 push 뒤.
