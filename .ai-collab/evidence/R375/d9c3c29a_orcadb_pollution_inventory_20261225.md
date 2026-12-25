# R375@d9c3c29a · orca.db 시험 오염 읽기 전용 inventory (2026-12-25)

범위: 리뷰 R375.md 4703줄 1항 «먼저 … 로컬 읽기 전용 inventory·schema·FK/trigger·생산자와 test/real/unknown provenance … 재유입 0 을 먼저 증명».
**삭제·변경 0** (연결 = `file:.claude/state/orca.db?mode=ro` URI · 실제 삭제는 사용자 승인 전 금지 그대로).

## 1. 스키마 · 무결성 [확인]

| 테이블 | 행 | 열 |
|---|---|---|
| file_audit | 9301 | id, ts, session_id, action, path, size, hash, actor, reason |
| verify_after_edit_patterns | 7632 | id, ts, file_path, edit_count, last_user_requery_ts, requery_pattern, reason |
| ping_pong_tracker | 7524 | id, ts, path, hunk_hash, goal_id, session_id, diff_preview |
| tech_domains | 20 | (씨앗 자료 · 경로 열 없음) |
| tech_evidence | 3 | (경로 열 없음) |
| tech_gaps | 4 | project_path — 1행 시험 경로(pytest-5118 test_discovery_rejects_unsourc0) |
| tech_discovery_runs | 6 | project_path — 1행 시험 경로(같은 시험) |
| tech_candidates | 4 | (경로 열 없음) |

- `pragma foreign_keys` = 0 · 트리거 0 · `pragma quick_check` = ok.
- 제보치(4429행)와 비교: 아래 분류는 경로 기준 잠정치 · 지시대로 파일명·시간만으로 삭제 확정하지 않음.

## 2. 출처 분류 (경로 기준) [확인]

분류 규칙: `pytest-of-`·게이트 격리 폴더(orch-gate-*·regress-base-*) = test · 그 밖 TEMP = temp_other(Claude 작업 scratchpad 포함 → 시험 아님일 수 있음) · kit 아래 = real_kit · 다른 절대 경로 = real_other · 경로 없음 = unknown.

| 테이블 | test | temp_other | real_kit | real_other | unknown |
|---|---|---|---|---|---|
| file_audit | 2386 (11-09~12-22) | 1578 | 4395 | 942 | 0 |
| verify_after_edit_patterns | 910 (11-28~12-22) | 1155 | 2204 | 866 | 2497 (10-13~11-28 · 경로 열 비어 있는 옛 행) |
| ping_pong_tracker | 1204 (11-23~12-22) | 1577 | 3825 | 918 | 0 |
| tech_gaps / tech_discovery_runs | 1 / 1 | 0 | 3 / 5 | 0 | 0 |

승인 후보가 될 수 있는 것은 **test 열만** (합계 4502행) · temp_other·unknown·real 은 보존 대상(지시 «UNKNOWN/real 보존»).

## 3. 재유입 [확인 + 미확인 1]

- 차단 장치: `b271da89`(12-21 10:03) state_db `ORCH_RUN_CONTEXT=test` 운영 DB 쓰기 차단 (`lib/state_db.py:32-37`).
- 그 뒤에도 **12-22 03:55~15:16 시험 행 14건** (테이블마다 같은 7쌍) · 모두 `tests/test_edit_syntax_feedback.py` 의 `test_python_syntax_error_reach0/bad.py`·`test_python_valid_file_does_no0/ok.py` · session_id 는 실제 세션(116ad088·4bcf3257) · actor=claude.
- 12-22 15:16 이후 시험 행 0 (12-25 11시 조회).
- **현재 판 실측:** `pytest .claude/scripts/tests/test_edit_syntax_feedback.py` (10 passed) 전후 시험 행 수 `[2386, 910, 1204]` → `[2386, 910, 1204]` = 재유입 0.
- [확인] 닫힌 커밋 = `a6593ddf`(12-23 08:31 gate118) · `test_edit_syntax_feedback.py:31-37` 이 실제 디스패처(`tool-dispatch.py post`)를 부를 때 `ORCHESTRATION_ROOT=<시험 임시>/_orch_state` 로 상태 DB 를 격리 (주석 «R802 잔여 … 매 실행 2행씩»). 12-22 마지막 행(15:16) 뒤 이 커밋 전까지 같은 시험을 직접 돌린 기록이 없어 0 이 이어진 것.
- [확인] 현재 판 차단 반례 실측 (12-25 · 운영 DB 를 SQLite backup API 로 scratchpad 사본에 복사 · 그 사본을 `ORCHESTRATION_ROOT` 로 지정 · 실제 `tool-dispatch.py post` 호출):
  | 조건 | 세 표 행(file_audit·ping_pong·verify_after_edit) 전 → 후 |
  |---|---|
  | 시험 컨텍스트 없음 (운영 동작) | +1 · +1 · +1 (정상 기록) |
  | `ORCH_RUN_CONTEXT=test` + `ORCH_PROTECTED_STATE_DB=<그 사본>` | +0 · +0 · +0 (차단) |
  → 디스패처 post 경로 세 쓰기 모두 지금은 state_db 차단 안에 있음. 12-22 누출(차단 커밋 뒤 1일) 원인 [확인] = 차단은 «연결»만 막았고, 막힌 기록이 «잠금 = 스풀» 경로로 운영 스풀 파일에 남아 다음 운영 훅이 운영 DB 에 반영 → 같은 `a6593ddf` 가 `lib/state_db.py:387-389` `_spool_write` 에서 시험 컨텍스트면 스풀도 만들지 않게 막음(주석 «R802 잔여 (12-23)») · 세 겹(시험 격리 + 연결 차단 + 스풀 차단).
- 부수 결함(12-25 발견·수정 · 작업 중): 스풀 차단 표시 `spool-fail:test-context` 가 운영 로그 3곳(verify-after-edit·file-audit·anti-ping-pong)에 19줄 남아 로그 오류 점검(`hooks/prompt/surface_log_errors.py`)이 ERROR 로 주입 → 의도된 보호 표시는 세지 않게 수정 · 시험 `test_surface_log_errors_test_context_20261225.py`.

## 4. 다음 (승인 전 할 수 있는 것만)

1. 3절 [미확인] 특정 (격리 worktree · 운영 DB 사본 대상).
2. SQLite 백업 API 로 사본 → 사본에서 test 열 PK 목록·해시 export(Git 미게시) → 사본 dry run 행 수 대조.
3. 실제 삭제는 사용자 승인 뒤 (지시 원문 그대로 · VACUUM·통째 삭제 금지).
