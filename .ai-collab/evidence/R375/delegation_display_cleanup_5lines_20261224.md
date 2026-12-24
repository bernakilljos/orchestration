# 위임 표시 파일 정리 규칙 (착수 전 5줄 · 2026-12-24 22:4x)

근거 [확인]: `.claude/state/delegation-display-<sid8>.json` = 세션마다 1개(user_approval._delegation_marker) · 지우는 규칙 없음(cleanup-pollution.sh 145줄은 band-lines·band-alive·stop-gate-loop 만).
실측 [확인 22:4x]: 이 PC 세션 기록 6개의 첫 기록~마지막 수정 기간 — 2일 넘는 세션 2(33%) · 7일 넘는 세션 0 · 최장 3.0일. 표본 6개(한계).
→ band-lines 와 같은 «2일+» 를 쓰면 세션 셋 중 하나에서 위임 켜짐 표시가 사라짐(표시만 · 보안 판정 근거 아님) = 무효 규칙.

1. 완료 조건: cleanup-pollution.sh 가 `.claude/state/delegation-display-*.json` 중 수정 14일+ 만 지운다 · 옛 단일 파일 `delegation-display.json` 도 같은 기준 · 14일 미만은 남는다
2. 실패 경로: 정상(14일+ 삭제 · 로그 1줄) / 예외(삭제 실패 = 그 파일만 남고 다음 세션 시작 때 다시) / 강제 종료(파일 단위 rm 이라 반쯤 지운 상태 없음) / 동시 실행(다른 세션이 같은 순간 새로 쓰면 mtime 이 지금 → 대상 아님) / 다음 실행이 보는 것 = 남은 파일만
3. 반례 시험: 13일 파일 남음 · 15일 파일 삭제 · 다른 이름(band-lines-x.json 1일) 영향 없음 · 임시 이름(<파일>.<pid>.tmp)은 기존 8절 규칙 몫
4. 영향받는 곳: 모든 PC·전파 대상(cleanup-pollution.sh 는 kit 정본 · SessionStart) · 상태줄 위임 표시(14일 넘게 위임을 켠 채 한 번도 다시 켜지 않은 세션은 표시가 사라짐 = 위임 자체는 그대로)
5. 이번에 안 하는 것: 세션 기록(jsonl) 활성 여부로 판정(기록 위치가 계정·CLAUDE_CONFIG_DIR 마다 다름) · 시험 찌꺼기 12개 삭제(사용자 답 대기)
