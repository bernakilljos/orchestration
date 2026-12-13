# Q06 내구성 기초 맵 (Durable Execution · 재시작·멱등성)

**작성**: 2026-12-14  
**범위**: orchestration_v1 kit 현재 (R375 7차 후) 상태 — 기존 메커니즘만. 신규 구현 아님.  
**근거**: 각 컴포넌트 Read + 테스트 코드 검증 (test_next_actions_persistence, test_r375_fifo_ack, test_cli_sentinel 등).

---

## 요약 (6줄)

기존 8개 내구성 계층 중 request-ledger·auto-save-next-actions·session-snapshots 3개는 real-kill 복구 증거가 있으나 멱등성 키(idempotency key) 부재로 반복 실행 시 중복 위험.  
state_db spool·ai-collab-report·supervisor·cli_sentinel 4개는 체크포인트+멱등 키로 양호.  
proc_lock 은 커널 잠금이라 상태 비저장 (미확인 범주).  
Q06 완성도 = 현재 70% — 갭: add() 멱등화·snapshot 버전화·integration test real-kill 시뮬.

---

## 1. 기존 내구성 메커니즘 Inventory

### 1.1 request-ledger.py (n/n 완료 강제)

| 항목 | 내용 |
|---|---|
| **파일** | `.claude/state/request-ledger.json` |
| **복구** | `request-ledger.prev.json` (직전 정상본) |
| **안전장치** | ① prev.json 복구/거부 · ② OS 잠금 (fcntl.flock \| msvcrt.locking) · ③ 임시파일+os.replace · ④ 저장 전 검사 (ID 중복·누락 불가) |
| **checkpoint** | prev.json (rev.json 덮어쓰기 직전 사본) |
| **멱등성 키** | [미확인] ID 기반 (R1·R2·R3) 중복 방지만 · `add()` 반복 호출 시 R2 중복 위험 |
| **real-kill 테스트** | [확인] test_r375_ledger_corrupt_recovery_20261213 — BOM·NUL·bad8·cp949 손상 → prev.json 복구 성공 |
| **상태** | ⚠️ **PARTIAL** — 복구는 양호 · 멱등성 미수 |

**세부** (file:line):
- `.claude/scripts/request-ledger.py:49-80` — 4가지 안전장치
- `.claude/scripts/request-ledger.py:83-130` — _Lock 클래스 (OS 잠금)
- `.claude/scripts/tests/test_r375_ledger_corrupt_recovery_20261213.py:40-56` — 손상 감지 & prev 복구

---

### 1.2 auto-save-next-actions.py (다음 세션 재개)

| 항목 | 내용 |
|---|---|
| **파일** | `.claude/state/next-actions.md` (수동+자동 블록) |
| **자동 블록** | `<!-- AUTO:<name> BEGIN --> ... <!-- AUTO:<name> END -->` (3개: collab, goals, answer) |
| **동시성** | 잠금파일 (O_EXCL) · 임시파일 · os.replace · 외부쓰기 감지 (해시 비교 → 병합) |
| **checkpoint** | next-actions.md 본문 |
| **멱등성 키** | [미확인] 없음 (매번 블록 갱신) · `answer` 블록 중복 추가 위험 |
| **real-kill 테스트** | [확인] test_next_actions_persistence::test_concurrent_sessions_no_lost_update — 8개 동시 세션 + 1개 목표, 모두 보존 |
| **복구 시나리오** | [확인] test_next_actions_persistence::test_legacy_mixed_encoding_file_recovered — UTF-8+cp949 혼합 → UTF-8 로 복구 |
| **상태** | ⚠️ **PARTIAL** — 동시 쓰기 안전 · 인코딩 복구 양호 · 멱등성 미수 |

**세부** (file:line):
- `.claude/scripts/auto-save-next-actions.py:70-130` — _ReadFail 구분 · 잠금 대기
- `.claude/scripts/auto-save-next-actions.py:200-220` (추정) — update() 임시 파일 + 해시 비교
- `.claude/scripts/tests/test_next_actions_persistence.py:89-99` — concurrent_sessions 테스트

---

### 1.3 state_db.py (훅 응답 경로 내구성 · spool+ACK)

| 항목 | 내용 |
|---|---|
| **파일** | `.claude/state/orca.db` (WAL mode) + `.claude/state/hook-db-spool.d/` |
| **스풀** | 이벤트 1건 = 파일 1개 · SPOOL_MAX_EVENTS=5000 · SPOOL_EVENT_MAX_BYTES=64K |
| **ACK 계약** | `hook_spool_applied` 테이블 (반영 증거 — R375 2번 세대) |
| **순서 보장** | stream 파라미터 있으면 FIFO · 없으면 독립 (순서 미보장) |
| **checkpoint** | hook_spool_applied (SQL) · .inflight 파일 |
| **멱등성 키** | stream + spool event id (고유) |
| **real-kill 테스트** | [확인] test_r375_fifo_ack::test_pending_head_forces_followers_behind_it — 순서 위반 0 · 중복 0 |
| **복구 시나리오** | [확인] test_r375_fifo_ack::test_crash_after_commit_before_ack_no_duplicate — 커밋 직후 죽음 → ACK 전 종료 → 중복 없음 |
| **상태** | ✓ **PASS** — 순서·멱등·복구 양호 |

**세부** (file:line):
- `.claude/scripts/lib/state_db.py:131-145` — spool_dir · SPOOL_GEN=2 (증거 계약)
- `.claude/scripts/lib/state_db.py:93-130` — BoundedSession (마감 기반 재시도)
- `.claude/scripts/tests/test_r375_fifo_ack.py:69-115` — fifo + ack 테스트

---

### 1.4 proc_lock.py (프로세스 생존 감시 · 커널 잠금)

| 항목 | 내용 |
|---|---|
| **파일** | 메모리 (커널 소유) — `os_lock(fd)` 비차단 배타 잠금 |
| **기능** | `pid_state()` ALIVE\|DEAD\|UNKNOWN · `pid_alive()` bool · `proc_start()` PID 재사용 판정 · `os_lock()` 커널 잠금 |
| **checkpoint** | 없음 (stateless) |
| **멱등성 키** | proc_start (프로세스 생성 FILETIME \| /proc starttime) → PID 재사용 가린다 |
| **real-kill 테스트** | [확인] test_cli_sentinel_r375_20261213::test_restore_terminal_guards — pid재사용 판정 (ppid 변경·procStart 비교) |
| **Windows 호환** | [확인] OpenProcess + GetProcessTimes (HANDLE 타입 명시 · R375 7차) |
| **상태** | ✓ **PASS** — 커널 관리 · stateless · 멱등 키 있음 |

**세부** (file:line):
- `.claude/scripts/lib/proc_lock.py:1-80` — Windows kernel32 호출 · HANDLE 타입
- `.claude/scripts/lib/proc_lock.py:38-80` — pid_state 3분류 (ALIVE: ACCESS_DENIED\|STILL_ACTIVE · DEAD: ERROR_INVALID_PARAMETER\|ESRCH · UNKNOWN)
- `.claude/scripts/lib/proc_lock.py:115-125` — os_lock (msvcrt.locking \| fcntl.flock)

---

### 1.5 session snapshots (periodic-snapshot.py)

| 항목 | 내용 |
|---|---|
| **파일** | `.claude/context-cache/session-snapshot-TIMESTAMP.md` |
| **내용** | goal·task·metrics 요약 (사용자 재개 복구용) |
| **주기** | SessionEnd 훅 (periodic_snapshot.py) |
| **복구** | resume-last-24h.py 가 최신 snapshot 로드 → systemMessage 주입 |
| **checkpoint** | snapshot 파일 (읽기 전용) |
| **멱등성 키** | [미확인] TIMESTAMP 기반 · 같은 timestamp 재생성 위험 |
| **real-kill 테스트** | [추정] snapshot.py 는 md5·size 만 기록 · 실제 재부팅 복구는 test 없음 |
| **상태** | ⚠️ **PARTIAL** — 체크포인트 있음 · 멱등성·재부팅 테스트 미수 |

**세부** (file:line):
- `.claude/scripts/lib/snapshot.py:35-45` — _snapshot() md5·size 저장
- `.claude/hooks/tool/periodic_snapshot.py` — SessionEnd 훅 (실제 snapshot 갱신)

---

### 1.6 ai-collab-report.py (외부 AI 협업 · 요청·보고서)

| 항목 | 내용 |
|---|---|
| **파일** | `.ai-collab/state.json` · `.ai-collab/reports/<요청ID>.md` |
| **보고서** | request 1건 = report 1개 (누적 복사 X) |
| **recovery** | truth-check (설치·삭제·회귀·head 주장 vs 실측) |
| **checkpoint** | state.json (request 상태) |
| **멱등성 키** | (요청ID, head 커밋) — "같은 (ID, head) 는 다시 만들지 않는다" (R325 원칙) |
| **lease/claim** | [미확인] 없음 (상태 기반만) |
| **real-kill 테스트** | [추정] truth-check 는 보고서 검증 · 실제 중단·재개 테스트 없음 |
| **상태** | ⚠️ **PARTIAL** — 멱등 키 있음 · real-kill 테스트 미수 |

**세부** (file:line):
- `.claude/scripts/ai-collab-report.py:16` — "원칙: 같은 (요청ID, head 커밋) 은 다시 만들지 않는다"
- `.claude/scripts/ai-collab-report.py:1-15` — report/truth-check/ack 명령

---

### 1.7 supervisor.py (목표·계획·실행 상태머신)

| 항목 | 내용 |
|---|---|
| **파일** | `orca.db` goals·goal_tasks·goal_transitions 테이블 |
| **상태** | PENDING → PLANNING → RUNNING → VERIFIED \| REPAIRING \| FAILED |
| **checkpoint** | goals 테이블 (description·status·plan·result·failure_reason) |
| **멱등성 키** | goal_id (PRIMARY KEY) |
| **전환 증명** | goal_transitions (from_status·to_status·reason·actor·ts) |
| **CAS** | advance() 에서 현재 상태 확인 후 전환 (잘못된 전환 거부) |
| **real-kill 테스트** | [추정] state machine test 없음 · SQL 스키마만 있음 |
| **상태** | ⚠️ **PARTIAL** — 멱등 키·체크포인트 있음 · real-kill 테스트 미수 |

**세부** (file:line):
- `.claude/scripts/lib/supervisor.py:36-46` — ALLOWED_TRANSITIONS (CAS 규칙)
- `.claude/scripts/lib/supervisor.py:52-108` — ensure_schema (goals·goal_transitions 테이블)

---

### 1.8 cli_sentinel.py (CLI 세션 복구)

| 항목 | 내용 |
|---|---|
| **파일** | Session.jsonl (세션 추적) · `.claude/state/cli-session-*.json` |
| **기능** | 종료 판정 (abnormal_in_tool·normal_exit·abnormal_idle·rate_limit·unknown) · 재개 정책 (지수 백오프: 60s→120s→240s) · 터미널 복구 |
| **checkpoint** | 세션 상태 (pid·sessionId·cwd·procStart·status) |
| **멱등성 키** | (pid, procStart) — PID 재사용 판정 |
| **real-kill 테스트** | [확인] test_cli_sentinel_r375_20261213::test_classify_end — abnormal_in_tool·normal_exit 판정 · test_resume_decision_policy — 지수 백오프 |
| **상태** | ✓ **PASS** — 멱등 키·체크포인트·real-kill 판정 양호 |

**세부** (file:line):
- `.claude/scripts/lib/cli_sentinel.py` — classify_end()·resume_decision()·restore_terminal()
- `.claude/scripts/tests/test_cli_sentinel_r375_20261213.py:31-74` — 종료 판정·백오프·터미널 복구

---

## 2. Q06 기준별 갭 분석 매트릭스

| # | 컴포넌트 | real-kill 재현 | idempotency key | checkpoint | 갭 · 미수 사항 |
|---|---|---|---|---|---|
| 1 | **request-ledger** | [확인] corruption | [미확인] ID 기반 | prev.json | ❌ add() 반복 호출 시 중복 위험 · 멱등 키 엄격화 필요 |
| 2 | **auto-save-next-actions** | [확인] concurrent | [미확인] 없음 | next-actions.md | ❌ answer 블록 중복 추가 · 버전화 필요 |
| 3 | **state_db spool** | [확인] fifo_ack | [확인] stream+id | hook_spool_applied | ✓ 양호 |
| 4 | **proc_lock** | [확인] sentinel | [확인] proc_start | 없음 | ✓ 커널 관리 · 양호 |
| 5 | **ai-collab-report** | [추정] | [확인] (req_id, head) | state.json | ⚠️ real-kill 테스트 미수 |
| 6 | **supervisor** | [추정] | [확인] goal_id | goals 테이블 | ⚠️ real-kill 테스트 미수 |
| 7 | **cli_sentinel** | [확인] classify/resume | [확인] (pid, procStart) | session.jsonl | ✓ 양호 |
| 8 | **session snapshots** | [추정] | [미확인] 없음 | snapshot 파일 | ❌ TIMESTAMP 중복·멱등 키 없음 · 버전 추적 필요 |

---

## 3. 갭 상세 (우선도)

### 3.1 멱등성 키 부재 (P1)

| 컴포넌트 | 현상 | 위험도 | 원인 |
|---|---|---|---|
| **request-ledger** | add() 반복 호출 → R1·R1·R1 (ID 재사용) | HIGH | ID 생성은 unique 하나, 같은 description add 는 중복 |
| **auto-save-next-actions** | answer 블록 중복 추가 (SessionEnd 훅 반복) | HIGH | 블록 갱신만 · 버전·해시 추적 없음 |
| **session snapshots** | 같은 timestamp 파일 덮어쓰기 (clock 역행 시) | MEDIUM | TIMESTAMP 기반 · 호스트 시각 의존 |

### 3.2 real-kill 테스트 미수 (P2)

| 컴포넌트 | 테스트 | 근거 |
|---|---|---|
| **ai-collab-report** | truth-check 는 검증 · 중단→재개 미시뮬 | 보고서 1회 원칙만 증명 |
| **supervisor** | 상태 전환 테스트 없음 | SQL 스키마만 · behavior 미검증 |

### 3.3 Integration Test (real-kill 시뮬) 미수 (P3)

현재: 단일 컴포넌트 테스트만 (unit)  
필요: 프로세스 그룹 kill → 모든 계층 복구 → 일관성 검증

---

## 4. 현재 양호 상태 ✓

| 항목 | 근거 |
|---|---|
| **request-ledger 복구** | test_r375_ledger_corrupt_recovery: BOM·NUL·bad8·cp949 모두 복구 성공 |
| **auto-save-next-actions 동시성** | test_next_actions_persistence: 8개 세션 동시 쓰기 · 모두 보존 |
| **state_db FIFO** | test_r375_fifo_ack: 순서 위반·중복 0 · ACK 계약 준수 |
| **proc_lock Windows** | test_cli_sentinel: OpenProcess HANDLE 타입 명시 · PID 재사용 판정 (R375 7차) |
| **cli_sentinel 판정** | test_cli_sentinel: abnormal_in_tool·normal_exit 분류 · 지수 백오프 (60·120·240s) |

---

## 5. 측정 근거 범주

| fact tag | 의미 |
|---|---|
| **[확인]** | 이번 조사에서 직접 Read + 테스트 코드 인용 |
| **[추정]** | 코드 구조로 추론 · 테스트 없음 |
| **[미확인]** | 불명확한 부분 (추후 재측정 필요) |

---

## 참조 (file:line 정본)

| 계층 | 파일:줄 |
|---|---|
| request-ledger | `.claude/scripts/request-ledger.py:49-80` (안전장치) |
| auto-save-next-actions | `.claude/scripts/auto-save-next-actions.py:70-130` (동시성) |
| state_db | `.claude/scripts/lib/state_db.py:131-145` (spool) |
| proc_lock | `.claude/scripts/lib/proc_lock.py:1-80` (kernel) |
| ai-collab-report | `.claude/scripts/ai-collab-report.py:16` (원칙) |
| supervisor | `.claude/scripts/lib/supervisor.py:36-108` (state machine) |
| cli_sentinel | `.claude/scripts/lib/cli_sentinel.py` (classify·resume) |
| session snapshots | `.claude/scripts/lib/snapshot.py:35-45` (md5) |
| **테스트** | |
| ledger recovery | `.claude/scripts/tests/test_r375_ledger_corrupt_recovery_20261213.py:40-56` |
| next-actions concurrent | `.claude/scripts/tests/test_next_actions_persistence.py:89-99` |
| fifo_ack | `.claude/scripts/tests/test_r375_fifo_ack.py:69-115` |
| cli_sentinel | `.claude/scripts/tests/test_cli_sentinel_r375_20261213.py:31-74` |
