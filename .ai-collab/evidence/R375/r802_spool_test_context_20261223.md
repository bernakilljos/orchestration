# R802 잔여 — 시험이 운영 DB 에 늦게 기록되던 원인과 수정 (2026-12-23)

## 원인 [확인 · 실행 재현]
- 12-21 9243a099 가드는 시험 컨텍스트(`ORCH_RUN_CONTEXT=test`)에서 운영 `orca.db` 쓰기 연결을 PermissionError 로 막는다.
- 그러나 `lib/state_db.bounded_insert` 는 모든 예외를 «잠금 = 스풀» 로 처리해 운영 스풀 폴더 `.claude/state/hook-db-spool.d` 에 기록을 남겼다.
- 다음 운영 훅이 그 스풀을 운영 DB 에 반영 → 시험 행(pytest-of 경로)이 몇 분 뒤 `file_audit`·`ping_pong_tracker`·`verify_after_edit_patterns` 에 나타남.
- 재현: HEAD 판으로 `test_edit_syntax_feedback.py` 실행 → DB 행 수 그대로 · 스풀 파일 6개(pytest-of 경로) 생성 · 이후 14:59:52 UTC 행 등장.
- 기각한 가설: 스풀 진단 로그(실패만 기록) · 계약 기록기(시험 실행 안 함) · 환경 변수 누수 · 작업 폴더 차이.

## 수정 (`.claude/scripts/lib/state_db.py` +5줄)
- `_spool_write`: `_operational_write_attempt(db_path)` 면 `spool-fail:test-context` 반환 (스풀 미생성 · fail closed)
- `bounded_insert`: 같은 조건이면 순서 흐름 준비(잠금·순번 파일)도 만들지 않고 `spool-fail:test-context` 반환
- 운영(비시험) 컨텍스트의 잠금 실패 → 스풀 동작은 그대로.

## 역검증
| 판 | `test_r802_spool_test_context_20261223.py` (5건) |
|---|---|
| HEAD (수정 전) | 3 failed · 2 passed (반례 2건만 통과) |
| 수정 후 | 5 passed |

시험 5건: 독립 기록 스풀 없음 · 순서 흐름(file_audit) 스풀 없음 · spool_append 직접 호출 거부 · 반례: 시험 컨텍스트의 격리 DB 는 계속 기록 · 반례: 비시험 컨텍스트 잠금 실패는 계속 스풀.

## 실제 소비 경로 (e2e)
- 수정 후 `test_edit_syntax_feedback.py -k "python_syntax or python_valid"` → 2 passed · 운영 스풀 파일 전 0 → 후 0 · pytest-of 파일 0
- 훅 로그에 `record 미저장 (spool-fail:test-context)` 로 남음 (조용한 누락 아님).

## 기존 계약 시험 (전후 같은 묶음)
- 묶음: test_phase17_ops_fixes · test_r375_476974b7_audit_setup_20261216 · test_r375_476974b7_spool_deadline_20261214 · test_r375_fifo_ack
- 수정 전 171 passed (199.65s) → 수정 후 171 + 새 시험 5 = 176 passed (176.60s)

## 남은 것
- 전체 영향(`state_db.py` 공통 모듈)은 gate117 전체 회귀로 확인 후 코드 커밋.
- HEAD 판 재현 때 생긴 운영 스풀 6개는 운영 자료라 건드리지 않음 (다음 운영 훅이 반영했거나 남아 있음 · 기록만).
- `improvement.db` 는 이번 가드 범위 밖 [미확인 · 기록만].

## 추가 (00:40) — 같은 유형: 시험이 운영 로그·상태 파일에 쓰던 것 (D21)
수정 뒤 운영 로그에 `record 미저장 (spool-fail:test-context)` ERROR 가 남아 로그 점검이 오류로 띄움 → 원인 = 시험이 `CLAUDE_PROJECT_DIR=<실제 kit>` 로 실제 디스패처를 돌려 로그·상태 경로가 운영 폴더가 됨.

| 시험 | 오염 | 수정 (시험만) | HEAD 판 | 수정 판 |
|---|---|---|---|---|
| test_edit_syntax_feedback.py | `.claude/logs/anti-ping-pong.log`·`verify-after-edit.log` 각 +2줄/실행 | `ORCHESTRATION_ROOT` = 시험 임시 폴더 (phase20 `_dispatch` 와 같은 방식) → 기록이 임시 DB 에 성공해 오류 줄 없음 | +2 / +2 | +0 / +0 · 10 passed |
| test_r354_task_grade_tag.py | `.claude/state/agent-pending.json` 에 가짜 «대기 에이전트» +19건/실행 (상태줄 표시 오염) | `plugins/` 표식만 둔 임시 프로젝트를 `CLAUDE_PROJECT_DIR` 로 (project_guard 통과 · 생산 코드 변경 없음) | 19 → 38 | 38 → 38 · 4 passed |

- 전수 후보 (실제 kit 을 CLAUDE_PROJECT_DIR 로 훅·스크립트 실행 · ORCHESTRATION_ROOT 없음): 위 2건 + `test_r275_measurements.py`(실제 상태줄 구조 대조 · 운영 자료 있으면 skip · 의도된 운영 통합) · `env_matrix_driver.py`(kit 전파 · 의도) → 수정 대상 2건.
- 이번 실측으로 운영 파일에 남은 시험 줄(로그 4줄·대기 항목 19건)은 운영 자료라 지우지 않음 (대기 항목은 TTL 로 만료).
- 시험 2파일 변경은 gate117 묶음.
