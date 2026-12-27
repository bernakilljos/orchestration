# dec173d3 — RESET_NULL 호출 경로와 같은 이름 늦은 완료 반례 (12-27)

리뷰 192be327 의 요구를 확인한 기록이다. 요구 원문은 «기존 호환 계약을 임의 변경하지 말고 실제 expire_stale_locks 호출 경로와 동일 이름 늦은 완료 반례를 기존 잔여 범위에서 확인» 이다. 기존 key 만 쓴다. 코드는 바꾸지 않았다(리뷰 지시대로 호환 계약 유지).

## 1. 소유자를 비우는(worker_id NULL) 경로 — 전수 (`git grep -n -i "worker_id *= *NULL" -- .claude plugins setup` · tests 제외)

| 위치 | 함수 | 운영 호출부 |
|---|---|---|
| `.claude/scripts/lib/state_db.py:1775` | `expire_stale_locks()` (locked·TTL 지난 행 → worker_id NULL · pending) | **없음** — 호출은 `.claude/scripts/test-state-db.py:125`(수동 점검 스크립트)와 README 예시뿐 |
| `.claude/scripts/lib/state_db.py:1764` | `release_task_lock(task_id, final_status)` (최종 상태로 닫으며 worker_id·locked_at NULL) | **없음** — `test-state-db.py:113` 과 README 예시뿐 · 닫는 상태라 다시 claim 되는 pending 이 아님 |

[확인] 운영 코드(훅·워커·감독기)에서 RESET_NULL 꼴로 행을 pending 에 되돌리는 경로는 없다. 운영 재시도 복구는 `supervisor._reset_tasks_for_retry`(RESET_KEEP · worker_id 남김)이며, 이 경로는 리뷰 192be327 이 verified 로 판정한 fencing 이 막는다.

## 2. 반례 — RESET_NULL 뒤 같은 이름 재claim + 옛 실행의 토큰 없는 늦은 완료

재현 스크립트: scratchpad `dec173/repro.py` (작업본 `lib/task_state.py` 를 importlib 로 싣고 임시 DB 에서 실행 · 운영 DB 손대지 않음)

```text
codex-1 claim → expire_stale_locks 꼴 UPDATE(worker_id NULL · pending) → codex-1 재claim → 옛 codex-1 실행이 토큰 없이 completed
결과: old 1798337072 new 1798337073 · 옛 실행 토큰 없는 완료 = True · fence_state = legacy · row ('completed', 0)
```

[확인] 옛 실행의 늦은 완료가 통과한다. 앞 소유자를 지운 뒤라 같은 이름 재claim 을 retry_count 에 세지 않는 «legacy 허용»(task_state.py:76~79 주석 · 기존 호환 계약) 그대로이다. 토큰을 보내는 완료(`claim_token`)는 locked_at 비교로 거부된다(기존 시험 test_dec173d3_token_omitted_reclaim_20261223).

## 판단(Claude)

- 반례는 성립한다. 그러나 1절대로 운영에서 그 경로를 부르는 곳이 없어 지금 운영 영향은 없다 [확인 · 호출부 전수 grep].
- 리뷰 지시(«호환 계약 임의 변경 금지»)에 따라 고치지 않았다. 막으려면 expire_stale_locks 가 worker_id 를 지우기 전에 retry_count 를 올리는 방식이 후보이다. 다만 그러면 옛 행의 토큰 생략 완료 호환을 깬다. 그래서 사용자·리뷰어 결정 사항으로 남긴다.
- «RESET_NULL 경로» 기준: 호출 경로 확인과 반례 결과를 제출하니 판정해 주세요 → 부분 종결해 주세요(호환 계약 변경 여부는 결정 대기).
