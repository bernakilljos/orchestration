# R799 e6cefb03 — 야간 백업 중단: 원인·현재 상태·사본 복원 검증 (읽기 전용 · 2026-12-24 01:5x)

> **정정 (12-24 01:57 커밋 시각)**: 이 문서는 12-23 기존 증거와 겹친다 — 사본 복원 검증 = `evidence/post-R375/Q09_backup_restore_check_20261223.md` · 생명주기·미연결 호출부 = `evidence/post-R375/Q09_lifecycle_map_20261223.md`(백업 7일째 멈춤 2절 포함). 판정 근거는 기존 두 문서가 정본. 이 문서에서 새것은 12-24 재확인 3가지뿐: ① 01:5x 기준 여전히 12-16 이후 백업 0 · 로그 건너뜀 7줄 ② 예약 작업 마지막 결과 0(건너뜀도 0 = 표시 결함) ③ 12-24 행 수 차(대화 +9,658 · 결정 +1,353). 중복 보고 아님으로 세지 말 것.

운영 DB 쓰기 0 · 예약 작업·NO-SCHTASKS 변경 0 · 백업 실행 0 (사용자 결정 대기 — 65272410 킬스위치 사안과 같음).

## 원인 (실측)
- 백업 주체 = `.claude/scripts/nightly-optimize.py:59·96` (`<db>.bak.YYYYMMDD` · 03:00 예약 작업 Orca_NightlyOptimize).
- `~/.claude/NO-SCHTASKS` 생성 2026-12-17 00:59:24 → `.claude/logs/nightly-optimize.log` 마지막 실제 백업 12-16 03:00:17 «done (실패 0)» 뒤 7줄 «NO-SCHTASKS present, skipping.»
- 예약 작업은 계속 돈다: 마지막 실행 12-23 03:00:01 · 마지막 결과 0 · 상태 준비/사용 → **결과 0 이 «백업 성공» 처럼 보이는 표시 결함** (건너뜀도 0).
- 백업 파일: improvement.db.bak.20261210~20261216 · orca.db.bak.20261216 · sessions.db.bak.20261216 — 12-17 이후 0개.

## 사본 복원 검증 (임시 폴더 사본 · 운영 DB 는 `mode=ro` URI 로만 행 수 조회)
| DB | integrity_check | 표 수 | 백업 대비 운영 증가(예) |
|---|---|---|---|
| improvement.db.bak.20261216 | ok | 12 | retrieval_log 671 → 2338 |
| orca.db.bak.20261216 | ok | 36 | conversations 16702 → 26360 · decisions 1627 → 2980 · tasks 375 → 467 · problem_solutions 163 → 173 |

- 결론: 백업 파일은 열리고 무결 — **복원 가능** [확인]. 다만 12-16 뒤 7일치(대화 약 9.7천 행 등)는 어떤 백업에도 없음 [확인] → 지금 운영 DB 가 손상되면 그만큼 잃는다.
- 복원 절차(사본 검증만 · 실제 교체 안 함): 사본을 임시 폴더로 복사 → `PRAGMA integrity_check` = ok → 표·행 수 대조 → (실제 복원은 사용자 승인 뒤 Claude 종료 상태에서 파일 교체).
- 공식 근거: SQLite 온라인 백업 https://www.sqlite.org/backup.html (backup API 는 원본 사용 중에도 일관 스냅샷) — `lib/improvement_db.backup` 이 `sqlite3.Connection.backup` 사용.

## 남은 것 (사용자 결정)
- NO-SCHTASKS 유지 시 백업만 따로 돌릴지 (기존 승인 규칙 그대로) · 킬스위치 해제 여부는 65272410 과 같은 결정.
- 개선 후보(제안만): 건너뜀을 결과 0 이 아닌 별도 표시(로그 «skipped» 는 있음 · 예약 작업 결과 코드는 0)로 드러내기 — 코드 변경은 판정 뒤.

재현: `python -X utf8 <scratchpad>/r799_restore/check.py <임시 폴더>`
