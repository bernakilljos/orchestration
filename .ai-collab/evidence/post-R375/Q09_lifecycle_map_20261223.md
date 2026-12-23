# Q09 Memory OS — 기억 저장소 생명주기 대조표 (독립 분석 · 2026-12-23 · 소스 변경 없음)

> 선행(Q08) 미충족 → 요청서 «독립 분석만». 기준선 `Q09_memoryos_baseline_20261214.md` 에 없던 것만 적는다 (중복 X).
> 기준 HEAD `9bd87c58` · 읽은 코드: `lib/improvement_db.py`(1530줄 중 DDL·invalidate·set_result·backup·prune·search·main) · `nightly-optimize.py` · `nightly-optimize.bat`

## 1. 개선 DB (`.claude/state/improvement/improvement.db` · SQLite + 독립 FTS5)

| 단계 | 함수 (파일:줄) | 운영 호출부 | 실측 (12-23) | 판단 |
|---|---|---|---|---|
| 생성 | `add_improvement` 238 · `ingest_problem_solutions` 344 | CLI `add` · ingest | improvements 4행 (전부 proposed · verified 0) | [확인] 학습 결과가 거의 안 쌓임 → Q12 ③과 같은 원인 후보 |
| 검증 | `set_result` 268 (verified 는 `verified_contract` 근거 필수) | CLI `result` | verified 0 | [확인] 계약은 있음 · 쓰인 적 없음 |
| 무효화 | `invalidate` 290 (행 보존 · status=invalidated · superseded_by) | **0곳** (CLI 에 `invalidate` 없음 · `result <id> invalidated` 는 superseded_by 를 못 넘김) | — | [확인] 대체 근거 연결이 CLI 로 안 됨 |
| 검색 제외 | `search` 1159 — `status IN (...)` 필터 | 주입·조회 | FTS 누락 0 / 4 · quick_check ok | [확인] 무효 행은 추천에서 빠짐 |
| 정리 | `prune` 1298 (measurements 만 · 상한 200,000) | **0곳** (CLI 없음) | measurements 6,444 | [확인] 상한까지 31배 여유 · 지금 문제 아님 |
| 정리 (검색 기록) | 없음 | — | retrieval_log 2,098 | [확인] 보존 정책 없음 · 크기 작음 |
| 백업 | `backup` 1288 | CLI `backup` (손으로만) · 운영은 아래 야간 작업 | — | 아래 2절 |
| 격리 | `target_id` 639 · `import_artifacts` 768 (`_allowed_targets`) | sync import | — | [확인] 수신 지식은 허용 대상만 받음 (기준선 3.1 과 일치) |
| 삭제 | 개선 행 하드 삭제 함수 없음 (invalidate 로 대체) | — | — | [확인] 설계대로 (감사 기록 보존) |

## 2. 상태 DB 백업 — **7일째 멈춤** [확인]

| 항목 | 실측 |
|---|---|
| 백업 주체 | `nightly-optimize.py` `_state_dbs()` — `.claude/state` 의 `*.db`·`*/*.db` 전부 온라인 백업 + quick_check · 보존 30일 |
| 마지막 백업 | improvement.db · orca.db · sessions.db 모두 `*.bak.20261216` |
| 멈춘 원인 | `~/.claude/NO-SCHTASKS` 생성 2026-12-17 00:59 → `nightly-optimize.bat:12` 가 스위치를 보고 백업까지 통째로 건너뜀 · 로그 «NO-SCHTASKS present, skipping.» 7회 (마지막 12-23 03:00) |
| 영향 | orca.db 42.7MB·sessions.db 132MB·improvement.db 2.5MB 가 7일치 기록에 백업 없음 (데이터 손실 위험 = 크리티컬 5 의 «데이터 손실» 범주) |
| 기준선과 차이 | 기준선 5.2 «orca.db/sessions.db 손실 → 직접 복구만» 은 틀림 — 야간 백업이 있었고, 지금 멈춘 것 |

**결정 필요 (사용자)**: NO-SCHTASKS 는 «예약 등록·자동 설치 차단» 스위치인데 이미 등록된 야간 백업까지 막는다. 선택지 — ① 그대로 (백업 없음 유지) ② 백업만 스위치 예외 (bat 한 줄 · 코드 변경 = 게이트) ③ 세션 시작 훅에서 하루 1회 백업 (예약 작업 없이). 기존 결정 대기 65272410(NO-SCHTASKS)과 같은 건으로 묶는다 · Claude 가 임의로 바꾸지 않음.

## 3. 중복 저장소 점검 (Mem0/중복 DB 금지)

| 대상 | 실측 | 판단 |
|---|---|---|
| mem0 import | 0곳 | [확인] 없음 |
| chromadb | `rag-recall.py`·`rag-multimodal.py` + `.claude/state/chromadb` | [확인] 규칙·기억 원문에서 다시 만드는 색인 (야간 백업에서 일부러 제외 · nightly-optimize.py 52줄 주석) — 중복 원본 아님 |

## 4. Q09 착수 때 할 일 (선행 충족 뒤 · 지금은 기록만)

1. `invalidate` 를 CLI 로 노출 (`superseded_by` 포함) — 기존 함수 재사용, 새 함수 X
2. 백업 정책 결정(2절) 반영 + 복원 시험 (백업본 → 임시 경로 복원 → quick_check·행 수 대조)
3. `retrieval_log` 보존 기간 — 크기 실측 근거가 생길 때만 (지금 2,098행 · 근거 없이 상한 박지 않음)

미검증: 복원 시험은 하지 않았다 (읽기 전용 분석) · 백업본 무결성은 생성 때 quick_check 기록만 믿음.
