# 운영 orca.db 시험 오염 — 읽기 전용 inventory (2026-12-21 · 9bd3cc21 판정 1번 1단계 · 삭제 없음)

조회: `sqlite3 file:…/orca.db?mode=ro` (읽기 전용 URI) · 원문 경로·내용은 싣지 않음(사용자명 포함) · ID 목록은 sha256 앞 12자로만.

## 스키마 (pragma table_info / foreign_key_list / index_list · 트리거 0개)
| 표 | 열 | FK | 색인 |
|---|---|---|---|
| file_audit | id PK·ts·session_id·action·path·size·hash·actor·reason | 없음 | idx_file_audit_ts·ix_audit_action·ix_audit_ts·ix_audit_path |
| ping_pong_tracker | id PK·ts·path·hunk_hash·goal_id·session_id·diff_preview | 없음 | idx_pp_path_hash |
| verify_after_edit_patterns | id PK·ts·file_path·edit_count·last_user_requery_ts·requery_pattern·reason | 없음 | 없음 |
| tech_discovery_runs / tech_candidates | run_id PK·project_path… / candidate_id PK·run_id·goal_id… | 선언 FK 없음(run_id·goal_id 논리 참조) | — |

## 출처 분류 (경로 규칙 · 분류 규칙은 아래 · test 만 삭제 후보)
| 표 | 전체 | test | real | unknown | test id 범위 | test ts 범위 | test ids sha256 앞12 |
|---|---|---|---|---|---|---|---|
| file_audit | 8367 | 2368 | 4440 | 1559 | 1439–8367 | 2026-11-09 00:51:13 ~ 2026-12-20 16:29:08 | e60f8478fe15 |
| ping_pong_tracker | 6590 | 1186 | 3868 | 1536 | 1816–6599 | 2026-11-23 05:27:31 ~ 2026-12-20 15:57:45 | f8c86f8c0109 |
| verify_after_edit_patterns | 6698 | 892 | 2247 | 3559 | 2514–6698 | 2026-11-28 07:33:54 ~ 2026-12-20 15:57:45 | 2832453d3b82 |

- 분류 규칙: test = 경로에 `pytest-of-` 또는 `/pytest-<N>/` (pytest tmp_path 정본 위치) · real = `<드라이브>:/pjt/…` 이고 임시 폴더 아님 · 나머지 = unknown.
- unknown 주요 형태(사용자명 가림): file_audit `C:/Users/<u>/AppData/Local…` 1,425 · `~/.claude/projects` 90 · verify_after_edit_patterns 빈 경로 2,497 · `appdata/local` 991 — Claude 작업용 임시 파일·메모리 쓰기 등 실제 활동이 섞여 있어 **삭제 후보 아님 (UNKNOWN 보존)**.
- 제보치(2,357·1,186·884) 대비 test 2,368·1,186·892: 분류 규칙 차이(앞 제보는 `pytest-of` 만) · 마지막 test 행 12-20 16:29 = 격리 수정(d10896f8·079c109a · 12-21) 이전 → 수정 뒤 재유입 0 은 다음 단계에서 운영 seq 전후 실측으로 증명 예정.
- tech_*: 시험 잔여 = tech_discovery_runs run_id 389 · tech_candidates candidate_id 387 (R802 보고 실측) — 와일드카드 삭제 없이 이 PK 2개만 후보.

## 다음 단계 (판정 1번 순서 · 사용자 승인 전 삭제 없음)
1. 재유입 0 증명: 게이트 1회 전후 세 표 sqlite_sequence·test 분류 행 수 비교.
2. 백업: sqlite3 backup API(WAL 포함 일관 사본) → 사본 sha256 · `integrity_check`·`foreign_key_check`.
3. 사본에서 dry run: test 분류 PK 만 DELETE → 예상 행 수 일치·real/unknown 0 변화·integrity_check ok.
4. 삭제 대상 행 export 는 로컬만(경로에 사용자명 포함 → Git push 금지).
5. 사용자 명시 승인 + 기존 승인 경로 통과 뒤에만 운영 적용.

## 2·3단계 실행 결과 (12-21 · 운영 DB 무변경 · 사본만)
- 백업: `sqlite3.Connection.backup` (읽기 전용 원본 → 사본 · WAL 포함 일관 스냅샷) · 사본 sha256 앞12 `1ddebec66e6a` · 35,618,816 바이트 · `integrity_check` ok · `foreign_key_check` 0건.
- 사본 dry run (test 분류 행만 DELETE):

| 표 | 전 | 예상 | 실제 삭제 | 후 | 남은 행(real+unknown) ID 지문 전후 동일 |
|---|---|---|---|---|---|
| file_audit | 8,367 | 2,368 | 2,368 | 5,999 | 예 |
| ping_pong_tracker | 6,590 | 1,186 | 1,186 | 5,404 | 예 |
| verify_after_edit_patterns | 6,698 | 892 | 892 | 5,806 | 예 |
| tech_discovery_runs run_id=389 · tech_candidates candidate_id=387 | — | 1·1 | 1·1 | — | — |

- dry run 후 사본 `integrity_check` ok → 사본 즉시 삭제 (운영 DB 쓰기 0).
- 남은 일: 1단계 재유입 0 실측 · 사용자 명시 승인 · 승인 경로 통과 뒤 운영 적용 (그 전 삭제 없음).
