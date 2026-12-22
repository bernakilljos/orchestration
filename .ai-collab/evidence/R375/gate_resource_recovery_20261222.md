# R375 수용 반례 — 게이트 자원 장애(메모리 회수) 후 재질문 (2026-12-22)

## 1. 지시 원문 (인용 · `.ai-collab/reviews/R375.md` 끝 절 · 원격 3edc9604)

> 사용자 직접 요구: 기존 승인 범위의 안전한 시험 재실행·일시 장애 복구는 추가 사용자 지시 없이 진행할 수 있어야 한다.
> 실행 도중 OOM을 생성 실패와 동일시하지 말 것. 기존 gate runner/자원 admission/실행 이력/소유권/재개 큐 실제 호출과 시험을 먼저 대조하고 미충족 연결만 기존 지시 범위에서 보완.
> 수용 시험: 실행 중 OOM→자원 회복→사용자 무개입 동일 작업 1회 재개, 지속 부족→중복 없는 대기 및 독립 저비용 작업, 실제 권한 차단→정상 승인 대기, 살아 있는 소유자/만료/재시작·동시 실행·부분 산출물·Stop 반복 반례.
> gate116 번호/00:40/PC 경로 하드코딩 금지. 기존 95% 토큰·7200초·7계층·보안·승인 유지.

## 2. 실측 원인 [확인]

| # | 사실 | 근거 |
|---|---|---|
| 1 | 하네스 회수 알림 형식 = `<status>killed</status>` + `<summary>Background command "…" was stopped because the system is running low on memory</summary>` | 이 세션 대화 기록(jsonl) queue-operation 줄 · gate116 · 같은 형식 다른 셸 3건 + 다른 세션 4건 |
| 2 | 같은 알림 `<note>`: «This is not a failure of the command… while the session was idle… Do not start it again on your own… start it again only when asked. …CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP=1» | 같은 줄 원문 |
| 3 | Stop 경로 `independent_next` → `_gate_resume_notice` 는 게시 이벤트가 없으면 원인과 무관하게 «게이트 로그 확인 후 재실행 여부 판단 (1회 안내)» 만 냄 → 판단을 Claude·사용자에게 넘김 = «다시 돌릴까요?» 반복의 kit 쪽 원인 | 수정 전 `request-ledger.py` `_gate_resume_notice` 끝 분기 (HEAD 판 L3489 근처) · 새 시험 수정 전 판 5건 FAIL 출력 |
| 4 | 실행 도중 회수는 `failure_circuit`(생성 실패 NOT_STARTED 재시도)을 거치지 않는다 — tool-dispatch L398 `note_failure(..., retry_classes=NOT_STARTED)` 는 훅이 띄우는 하위 프로세스 생성 실패 전용 · 게이트는 하네스가 셸을 회수 | `tool-dispatch.py:398` · `failure_circuit.py:38,61` |
| 5 | gate-isolated 자체는 회수 뒤 재실행해도 안전: 커널 잠금(주인 죽으면 OS 해제) · 시작 전 지난 결과 삭제 · 결과 tree/at 대조로 부분·이전 산출물 거부 · 같은 트리 진행 중이면 결과 공유(중복 실행 X) | `gate-isolated.py:338-352, 374-392, 240-287` |
| 6 | 죽은 PID 예약 행은 읽기 경로가 무시 | 지시자 확인 · 기존 스테이징 시험 `test_resv_prune_dead_rows_20261222.py` |

## 3. 충족 표 (수정 전 → 후)

| 수용 시험 | 수정 전 | 수정 후 | 시험 |
|---|---|---|---|
| (a) 실행 중 OOM → 메모리 normal 재측정 → 같은 트리 1회 재개 (질문 X) | FAIL («재실행 여부 판단») | PASS | `test_a_memory_reap_resumes_same_gate_once_without_question` |
| (a) 같은 트리 2번째 회수 = 상한 · 재개 안내 X | FAIL | PASS | `test_a_second_reap_same_tree_hits_cap_no_more_resume` |
| (b) 메모리 blocked 지속 → 안내 없음·재개 대상 기록 유지(Stop 3회) → 회복 뒤 1회 | FAIL | PASS | `test_b_persistent_shortage_waits_without_duplicate_then_resumes_once` |
| (b) 메모리 판정 불가 → 재개 횟수 소모 X · 1회 알림 | FAIL | PASS | `test_b_unknown_memory_does_not_claim_resume_ready` |
| (c) 사용자·Claude 중단 → 자동 재시도 X | FAIL (구분 없음) | PASS | `test_c_user_or_claude_stop_is_not_auto_retry` |
| (c) 권한 거부 → BLOCKED_PERMISSION · 생성 재시도 대상 아님 | PASS (기존) | PASS | `test_c_permission_denied_is_blocked_not_spawn_retry` |
| (d) 대기 전 오래된 회수 알림·게이트 아닌 명령 회수 = 섞이지 않음 (종전 안내) | PASS (기존 동작) | PASS | `test_d_old_notification_before_wait_and_non_gate_reap_are_ignored` |
| (d) 대화 기록 없음 = 기존 계약 문구 그대로 | PASS | PASS | `test_d_no_transcript_keeps_existing_contract` |
| (d) 살아 있는 소유자·강제 종료 잠금 해제·동시 실행·결과 공유·부분/이전 산출물 거부 | 기존 충족 | 변경 없음 | `test_gate_isolated.py` (`test_kernel_lock_busy_forced_kill_release_concurrent_and_unknown`, `test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree`, `test_stale_or_mismatched_result_never_published`) |
| (d) 죽은 예약 행 | 기존 충족 | 변경 없음 | `test_resv_prune_dead_rows_20261222.py` (스테이징 묶음) |

## 4. 바꾼 곳 (작업본만 · 인덱스·커밋 X)

`.claude/scripts/request-ledger.py` (+92 −2)
- L3467~ `_RX_TASK_NOTE`·`_RX_MEM_REAP`(패턴은 `ORCH_GATE_MEM_REAP_RX` 로 조정) · L3474 `_gate_end_reason(transcript_path, since)` 신규 함수: 이 세션 대화 기록에서 **게이트 명령(`_GATE_CMD_RX`)으로 시작한 백그라운드 id** 의 since 이후 종료 알림만 읽어 memory_reap·stopped·exited·"" 로 분류 (게이트 아닌 명령·대기 전 알림 제외).
- L3524 `_gate_mem_resume_max()` — 같은 트리 자동 재개 상한 (기본 1 · `ORCH_GATE_MEM_RESUME_MAX`).
- L3531 `_gate_resume_notice(..., transcript_path="")` — 게시 없음 분기만 세분: memory_reap+normal → «1회 재개 대상» + 세션 상태 `gate_mem_resume[트리]` 증가 · 상한 도달 → «보류·다른 독립 작업» · 메모리 판정 불가 → 대기 유지·1회 알림 · stopped → «자동 재시도 대상 아님» · 그 밖 = 종전 문구 그대로.
- L3687 호출부: Stop 입력 `transcript_path` 전달.
- 새 엔진·새 DB·새 상태 파일 없음 (기존 세션별 auto 파일 `seen` 키 2개 추가: `gate_mem_resume`, `gate_mem_unknown_noted`).
- 하드코딩 없음: 게이트 번호·시각·PC 경로 없음 · 트리 키는 대기 시작 때 잰 스테이징 트리.

새 시험: `.claude/scripts/tests/test_gate_resource_recovery_20261222.py` (8건 · 전부 tmp 경로 · 운영 원장·로그·대화 기록 미접촉).

## 5. 시험 결과 [확인]

| 실행 | 결과 |
|---|---|
| 새 시험 · 수정 전 판 | 5 failed, 3 passed |
| 새 시험 · 수정 후 | 8 passed (2.31초) |
| 기존 계약 시험 13파일 + 새 시험 · 수정 후 (`independent_next`·`_gate_resume_notice`·`_gate_published_events` 를 부르는 전부) | 346 passed (256초) |
| 같은 13파일 + 새 시험 · 수정 전 판 (scratchpad 복사본 · 작업 폴더 미접촉) | 6 failed, 340 passed = 새 시험 5건 + `test_r338_background_wait::test_yield_is_held_only_while_work_exists` 1건 (복사본에 `.claude/settings.json` 이 없어 난 FileNotFoundError · 복사 후 r338 단독 17 passed) → 기존 계약 시험은 수정 전·후 모두 통과 · 차이는 새 시험 5건뿐 |

명령: `python -X utf8 -m pytest <13 계약 파일> .claude/scripts/tests/test_gate_resource_recovery_20261222.py -q -p no:cacheprovider` (수정 전 판은 scratchpad 사본에서 같은 파일 묶음).
계약 파일: test_7d710b12_contract_scope_20261220 · test_a14ab928_failure_recovery_20261222 · test_bde0fe4e_gate_resume_ack_20261219 · test_hold_reason_measured_20261222 · test_own_open_model_agent_20261222 · test_r338_background_wait · test_r375_6ca3_offline_redelivery_20261213 · test_r375_a79d_dispatch_starvation_20261214 · test_r375_false_completion_20261222 · test_r375_idle_selector_20261214 · test_r375_runnable_full_list_20261215 · test_r375_stop_reentry_20261215 · test_stop_block_only_turn_20261222.
`test_gate_isolated.py`·`test_resv_prune_dead_rows_20261222.py` 는 코드 변경이 없는 파일의 기존 시험이라 이번에 다시 돌리지 않음 ([미확인] 이번 실행 · 근거는 기존 시험 존재).

## 6. 하지 않은 것과 이유

- **Claude 가 회수된 셸을 스스로 재시작하는 코드는 넣지 않음.** 하네스 안내(§2-2 «start it again only when asked»)와 사용자 요구(«재지시 없이 재개»)가 충돌한다. kit 쪽은 «중단된 게이트 = 미완료·재개 대상» 을 사실로 기록하고 자원 재측정·1회 상한 조건을 붙여 Stop 안내(다음 후보)로 내놓는 데까지만 했다. 이 안내를 따라 재실행할지(사용자 상시 지시를 하네스가 말하는 «요청» 으로 볼지)는 조정자·사용자 결정 몫. 대안: 사용자가 Claude Code 를 `CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP=1` 로 시작하면 회수 자체가 꺼진다 (셸 명령으로 설정하면 효과 없다고 원문에 있음 · settings.json env 로 되는지는 [미확인]) — `~/.claude` 수정 금지라 손대지 않음.
- 메모리 blocked 동안 «독립 저비용 작업 선택» 은 바꾸지 않음: 기존 계약(execution-contract § 2 «메모리 blocked = 멈춤 허용» · `independent_next` 의 blocked 조기 반환 + `_note_dev_pause` 기록)이 정본. 재개 대상 사실은 그동안 보존되고 회복 뒤 첫 평가에서 1회 안내된다.
- 자동 재개 상한을 Kubernetes `DisruptionTarget → Ignore`(외란은 재시도 수에 넣지 않음)처럼 무제한으로 두지 않음: 지시가 «1회 재개» 를 명시 · 메모리 회수는 반복될 수 있어 무한 재시작 방지.
- 워커 수 축소·admission 변경 없음 (성능 비교 조건 분리 요구 · 이번 범위 밖) · 95% 토큰·7200초·승인·쓰기 보호 무변경.
- `ai-collab-report.py`·`tool-dispatch.py`·`independent_verifier.py`·4b7ec129 영역 미접촉.

## 7. 외부 근거

| 출처 | 확인일 | 상태 | 본문 인용 | 적용 |
|---|---|---|---|---|
| https://kubernetes.io/docs/concepts/workloads/controllers/job/ | 2026-12-23 | read | "`Ignore`: use to indicate that the counter towards the `.spec.backoffLimit` should not be incremented and a replacement Pod should be created." · "…ignore Pod failures caused by disruptions (such as preemption, API-initiated eviction or taint-based eviction) so that they don't count towards the `.spec.backoffLimit`…" · "`FailJob`: …marked as Failed…" | 채택: 외란(메모리 회수)을 시험 실패와 분리 · 사용자/Claude 중단은 재시도 X. 차이: 우리는 지시대로 1회 상한 |
| https://docs.temporal.io/encyclopedia/retry-policies | 2026-12-23 | read | "Non-Retryable Errors are errors that will not be retried, regardless of a Retry Policy." · Maximum Attempts "…maximum number of execution attempts…" · "The default is unlimited." | 채택: 중단·권한 차단 = 비재시도 분류 · 상한 명시(기본 무제한 대신 1) |
| woowahan 23625 · toss severdeveloper_dynamic_scraping · YouTube TrSuFDDbJRE | — | [미확인] (이번에 본문 미열람) | — | — |
