# 12-22 전체 소스 결함 찾기 → 개발 순서 (특 찾기 · 상 개발)

찾기 결과 3건 (모두 재현·실기록 근거):
- 훅·Stop 층 12건 — `defect_hunt_hooks_20261222.md`
- 협업 원장·동기화 16건 + 후보 3 — `defect_hunt_collab_20261222.md`
- 게이트·시험·전파 15건 + 후보 4 — `defect_hunt_gate_20261222.md`

개발 규칙: 수정 전 판(스테이징·HEAD) fail → 수정 판 pass 역검증 + 그 함수를 쓰는 기존 시험 전후 실행 · 표적 시험만 (전체 회귀는 게이트) · 동시 에이전트 수 = RAM 표 (지금 상한 1).

| 순서 | 묶음 (파일이 겹치지 않게) | 결함 | 담당 | 상태 |
|---|---|---|---|---|
| 1 | contract_tests.py · tool-dispatch.py | 훅 #1 프로세스 반복 열거 · #2 시간 초과 통과 · (#12 비동기 경합은 #1 뒤 재측정) | 상 | #1 완료 (`_in_flight` 메모 · 역검증 3 fail→4 pass · 기존 71→75 통과 · 26.04초→1.01초) · #2 는 의도된 계약이라 유지 |
| 2 | stop-standing-gate.sh · stop-six-guards.sh | 훅 #5 종료 코드 대응 뒤바뀜 · #6 RPA 증거 판정 늘 참 | 메인 | #6 수정·역검증(수정 전 fail→통과) · #5 철회 — 기존 계약 test_phase17 test_r356 «언어 검사 실패 = 2» 와 충돌(특 a14ab928 이 발견) → 훅 HEAD 판으로 되돌림 · 새 시험은 계약 유지 확인으로 바꿈 · 7 통과 |
| 3 | verify-subagent-confidence.sh | 훅 #11 JSON 2개 이어 출력 | 특(a14ab928 담당과 같은 파일이라 그쪽에 넘김) | 전달 |
| 4 | request-ledger.py closure-submitted · ai-collab-report.py report | 협업 #4 보완 요청 key 다시 숨김 · #5 본문 갱신 경로 신호 누락 · #6 다른 요청·종결 key 기록 (오늘 넣은 코드 결함) | 상 | 대기 (1번 뒤) — 고치기 전까지 closure-submitted 재실행 안 함 |
| 5 | ai-collab-report.py _load·_state·ack·report | 협업 #1 깨진 state.json 을 빈 원장으로 덮음(치명) · #7 ack 잠금 없음 · #8 link 기록 유실 · #2 재개 뒤 옛 승인 재적용 | 상 | 대기 |
| 6 | independent_verifier.py · pre-commit-full-check.sh | 게이트 #1 비ASCII 이름 게이트 건너뜀 · #4 미스테이징 조회 실패=수정 없음 · #2 성능 상한 초과 통과 · #15 상태 표 | 상 | 대기 |
| 7 | track_agent_dispatch.py | 훅 #3 이름 뒤바뀜(공식 목록으로 교정) · #4 임시 파일 고정 · 사용자 «아래줄에 맞춰»(자기 백그라운드 대기 에이전트를 실행으로 셈·재기동 중복 방지) | 메인 | 수정·역검증(수정 전 5 fail→7 pass)·기존 9 통과 |
| 8 | claude/codex/gemini-auto*.bat | 게이트 #5 음수 종료 코드 통과 (9곳) | 상 | 대기 |
| 9 | 나머지 (훅 #7~#10 · 협업 #9~#16 · 게이트 #3·#6~#14) | 표시·정리·잔여 | 상/중 | 대기 |
| — | state.json 게시 경로 없음 (협업 #3) | gate112 뒤 문서 커밋에 state.json 포함 (이미 계획) · 게시 경로 설계는 9번 | 메인 | gate112 뒤 |
