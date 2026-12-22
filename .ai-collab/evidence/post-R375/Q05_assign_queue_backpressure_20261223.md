# R795 Q05 배정 큐 backpressure 잔여 — SDK 의존 확인·실기록 대조 (2026-12-23)

## 1. SDK 의존 확인 (지시: «SDK 의존 확인 후 착수») [확인 · 소스]
| 배정 경로 | 정본 | 대기·과부하 처리 (현재 main) |
|---|---|---|
| SDK DAG (Agent 배정) | `lib/agent_registry.run_dag` (`agent_sdk.TaskInput` 소비) | wave 마다 `repair_sandbox.reserve_memory` 예약 → 0 이면 상한 있는 backoff 대기(`dag_mem_wait_sec`) → 그래도 0 이면 남은 작업 `deferred`(실패 아님) · `prior_results` 로 재개 시 끝난 작업 재실행 0 · 상위 멈춤선 wave·작업 단위 재확인 |
| Agent 1건 실행 | `real_repair_chain.dispatch_agent` | 메모리 gate·예산 판정 → `deferred` 반환 (run_dag 가 skipped·deferred 로 기록) |
| goal 큐 | `lib/supervisor.advance_all_pending` | 원자적 claim·lease·만료 회수 · 대기 시간 가산(기아 상한 `starvation_bound_h`) · 의존 보류 · timeout → FAILED · 실행은 허용 목록 명령만(`_is_allowed_cmd`, task 당 180초) |
| 파일 큐 | `auto-dispatch.enqueue` (codex·gemini 워커) | 본문 해시 중복 방지·원자 게시·고아 조정 · 워커는 기본 꺼짐(12-11 사용자 결정 · `orca-stopped`) |

→ «큐 가득 시 유실·무한 대기» 를 막는 장치(대기·재개·중복 claim 방지·기아 상한)는 SDK 경로에 이미 있다. 새 엔진 불필요.

## 2. 실기록 대조 (orca.db · 12-23) [확인 · 실행]
- goals: 활성(PENDING·PLANNING·RUNNING·REPAIRING) **0건** · BLOCKED 21 · FAILED 97 · VERIFIED 44 → 현재 적체 없음.
- tasks `pending` **46건** — 최장 57일. 분해:
  - **42건 = FAILED goal 35개의 하위 작업** (실패 사유: `timeout 24h 초과` 32 · `test cleanup` 2 · `격리 검증 cleanup` 1).
  - 4건 = goal 없는 승인 게이트 행(`<approval-gate>` · 이 결함과 무관 · 그대로).
- FAILED 는 종결(`ALLOWED_TRANSITIONS["FAILED"] = set()`) → 42건은 다시 실행될 길이 없는데 «대기» 로 남는다.
- 소비자: 상태줄 `statusline_context.py` 의 `task N`(locked·pending·in_progress·waiting_approval 집계) · `session-start-recap.sh` «Pending tasks» → 실행 안 될 작업이 대기 적체로 보인다 (원칙 9 미측정≠정상 · 거짓 적체 신호).

## 3. 결함·원인 [확인]
`supervisor.advance(goal, "FAILED")` 가 goal 행만 바꾸고 소속 미시작 작업을 닫지 않는다 (timeout·재시도 한도 강제 FAILED·수동 FAILED 공통).

## 4. 보완 (최소 · 기존 함수 안)
- `advance` 가 FAILED 전환에 성공한 같은 트랜잭션에서 그 goal 의 `tasks.status='pending'` 만 `cancelled` 로 닫는다 (completed_at 기록).
- 건드리지 않는 것: 시작·완료 작업(running·locked·done·failed…) · 다른 goal 작업 · goal 없는 작업 · 거부된 전환 · claim 소유 상실(fencing) · tasks 표 없는 DB(전환은 그대로 성공).
- 기존 42건 소급 정리는 하지 않음 (일괄 기록 변경 = 별도 확인 대상 · 본 수정은 앞으로의 전환만).

## 5. 시험
- 새 `tests/test_r795_failed_goal_tasks_20261223.py` 5건 — 수정 전 판 2 fail(`'pending' == 'cancelled'`) · 3 pass(보존 조건).
- 기존 계약·수정 후 결과·게이트는 보고서 R795 에 기록.

## 6. 남은 것 [미확인]
- Stop 마다 뒤에서 띄우는 `stop-six-guards.sh --supervisor` 는 단일 실행 잠금이 없다 (golden-refresh 는 있음). claim 으로 같은 goal 중복 실행은 막히지만, 활성 goal 이 여럿이면 서로 다른 goal 이 자원 admission 없이 동시에 돌 수 있다. 실기록 활성 goal 0 · `six-guards.log` 전환 기록 0 → 재현 안 됨 · 수정하지 않고 기록만 (증명 뒤 수정 원칙).
- 유료 Agent handoff 품질 실측은 승인 유지.
