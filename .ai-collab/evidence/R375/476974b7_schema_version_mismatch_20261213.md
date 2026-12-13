# R375 476974b7 — orca.db `schema_version 1` vs 원래 PC `3` · «schema ok» 판정 불일치 원인 (읽기 전용)

검토 INDEPENDENT-20261213-remaining-evidence 요구: «schema 1 vs 3 및 schema ok 판정 불일치 원인 읽기 전용 확인; 운영 마이그레이션 금지».
조사 방법: 코드 읽기 + 이 PC orca.db 를 `mode=ro` 로 열어 조회. 운영 DB 쓰기·마이그레이션 실행 없음.

## 결론
[확인] 두 값은 서로 다른 것을 잰다 — 모순이 아니라 **판정 기준이 다르다**.

| 값 | 무엇을 보나 | 근거 |
|---|---|---|
| ensure-state 로그 «schema ok» | `state_db.init_schema()` 등 4개 함수가 **예외 없이 끝났는가** — 핵심 표(workers·tasks·metrics·quota·budget·session)가 있으면 바로 return | `.claude/hooks/ensure-state.sh:33` · `.claude/scripts/lib/state_db.py:1339-1342` |
| `schema_version` 최대값 | 수동 마이그레이션 스크립트가 남긴 **적용 이력 행** | 아래 표 |

`schema_version` 행을 쓰는 곳 (테스트 제외 전수 grep):

| 판 | 기록하는 코드 | 자동 실행 경로 |
|---|---|---|
| 1 | `state_db.py:1444` `init_schema()` (새 DB 생성 시) | SessionStart `ensure-state.sh` |
| 2 | `migrate-approval-gate.py:66` (tasks 승인 열 추가) | **없음** — 훅·설정·setup 어디서도 호출 안 함 (grep 0건) |
| 3 이상 | `adaptive-schema-migrate.py:98-104` (`experience_type`·`root_cause`·`recurrence_improvements` · 바뀐 것이 있을 때 MAX+1) | **없음** — `adaptive-audit.py`·`integrated-audit.py` 의 «권장 명령» 목록에만 있음 |

→ 원래 PC 는 누군가 두 마이그레이션을 손으로 실행해 판 3, 대체 PC 는 한 번도 안 돌아 판 1. «schema ok» 는 판 번호를 보지 않으므로 둘 다 ok.

## 이 PC 실측 (읽기 전용)
- `schema_version` 행: `[(1, 1783861314)]` · 표 31개
- `problem_solutions` 열: id·ts·session_id·problem·category·keywords·approach·solution·files_modified·commands_run·verified·reusable_score·problem_hash·hit_count·last_hit_ts — **`experience_type`·`apply_count`·`last_apply_ts` 없음**
- `apply_count` 를 추가하는 ALTER 는 코드 어디에도 없음 (grep · `final-verification.py:170` 은 «ALTER 완료» 라는 기록 문자열뿐) → 새 설치 DB 에는 이 열이 영영 생기지 않는다.

## 영향 (판 불일치가 실제 기능을 깨뜨린 곳)
[확인] `inject_experience._find_experiences` 와 `lookup_history` 의 problem_solutions 조회가 `experience_type`·`apply_count` 를 무조건 SELECT → 이 PC 에서 `OperationalError: no such column` → except 가 삼켜 **경험 주입·재사용 카탈로그가 늘 0건** (dfa14fe6 검색 평가 A0 에서 발견: 24 질의 전부 0건).
- 조치(운영 마이그레이션 아님): 조회 쪽에서 열 유무를 보고 없으면 대체값 — `save_solution.py:309-310·364-365` 가 이미 쓰는 방식과 같게. 운영 DB 스키마는 그대로.

## 남은 것 (이 문서 범위 밖)
- «schema ok» 가 판 번호·필수 열을 보지 않는 것 자체를 바꿀지는 별도 판단 (지금은 기록만).
- 운영예산유실중복순서집계·쓰기경로전수_운영예산집계: 접수/commit/ACK 분모가 없어 유실 0 확정 불가 — 그대로 잔여.
