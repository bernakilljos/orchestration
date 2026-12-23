# 05d5f0dafa6b8764 재집계 — 하위 에이전트 자연 발생 권한 사건 (12-23 오후)

요구 잔여(리뷰 5085행 partial): «실제 하위 에이전트 사건 재집계 및 호출부 독립 실행 미확인».
오전 집계(`05d5f0da_3a432280_natural_events_20261223.md`): 새 형식 4건 전부 메인 → 하위 사건 0 [미측정] · 재집계 조건 = 하위 에이전트가 권한 차단을 1건 이상 겪은 뒤.

스크립트 `05d5f0da_subagent_events_recount_20261223.py` (읽기 전용 · `.claude/logs/permission-blocks.jsonl` 원문) · 원자료 `.json`.

| 항목 | 값 [확인] |
|---|---|
| 전체 기록 / 새 형식(agent_id 키) | 228 / 25 |
| 메인 / 하위 에이전트 | 15 / **10** (서로 다른 하위 에이전트 8개) |
| 기간 | 12-23 11:08 ~ 13:43 (오늘 실제 하위 에이전트 작업 중 자연 발생 · 주입·시험 아님) |
| 하위 사건 구성 | general-purpose · Bash · permission_mode **auto** 10/10 |
| 차단 사유 | approval-gate-detect 7 · approval-gate-detect+pre-commit-full-check 3 (예: 하위 에이전트의 `rm -rf`·pycache 삭제 시도 → 승인 게이트 차단) |
| 필드 완전성 | agent_id·agent_type·permission_mode·session·tool_use_id 10/10 모두 있음 |

결론: 권한 기록 관측 경로가 하위 에이전트 사건을 실제로 구분해 남긴다 [확인] — 오전 [미측정] → 자연 사건 10건 실측. 하위 에이전트도 메인과 같은 승인 게이트에 막힌다(우회 0).
남은 것: 호출부 독립 실행(검토자 몫).
