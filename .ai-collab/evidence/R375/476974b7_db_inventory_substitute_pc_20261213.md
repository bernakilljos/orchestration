# R375@476974b7 «다른 PC 미검증» — 대체 PC DB 실측 (2026-12-13 · 읽기 전용)

기준: 12-10 6차 보고(R375 보고서 § 3 실제 DB 전체 목록)와 같은 방식 — `.claude/state` 아래 실제 파일 + `sqlite3` 읽기 전용(`mode=ro`) 열기 · 쓰기·마이그레이션·백업 실행 없음.

| DB | 원래 PC (12-10 보고) | 대체 PC (12-13 실측) |
|---|---|---|
| `orca.db` | SQLite WAL · 25.0MB · 표 34 · schema_version 3 · ok | [확인] SQLite WAL · 2.9MB · 표 31 · **schema_version 1** · quick_check ok |
| `sessions.db` | SQLite · 81.0MB · 표 6 · ok | [확인] SQLite · 225.2MB · 표 7 · quick_check ok |
| `improvement/improvement.db` | SQLite WAL · 2.4MB · 표 11 · 판 6 · ok | [확인] **파일 없음** (`.claude/state/improvement/` 폴더 없음) |
| `chromadb/chroma.sqlite3` | Chroma · 2.3MB · 표 21 · ok | [확인] Chroma(journal=delete) · 0.2MB · 표 21 · quick_check ok |
| `orcl.db` | 없음 | [확인] 없음 (저장소 전체 glob 0건) |

## PC 간 차이 (발견 · 수정 안 함)
- [확인] orca.db 구조 판 1 (원래 PC 3) · 표 3개 적음 — 이 PC 의 DB 는 오래전에 만들어져 판 올림 경로를 아직 안 탄 것으로 보임 [추정]. SessionStart `ensure-state` 로그는 «schema ok» (12-13 10:24 · 10:46) — 판 번호와 «ok» 판정 기준이 다른지 확인 필요 [미확인]
- [확인] improvement.db 없음 — 처음 쓰는 시점에 만들어지는 구조인지(lazy) 확인 필요 [미확인]
- [확인] 백업 폴더(`.claude/state/backups*`) 없음 · `~/.claude/NO-SCHTASKS` 있음 → 야간 백업 예약 자체가 이 PC 에서 등록 안 됨 (킬스위치 정상 동작) — 이 PC 는 DB 백업 0개
- 운영 DB 에 판 올림·마이그레이션을 이 PC 에서 실행하지 않았다 (C1 운영 변경 판정 · 승인 범위 밖)

## 미확인
- [미확인] 원래 PC 현재 상태 (장애) · AiTokenDash/LottoClaude/INotification 자체 DB (별도 승인 범위 그대로)
