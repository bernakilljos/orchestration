# Q06 내구성 8계층 재판정 (HEAD 기준 · 2026-12-20)

기준선 문서: `.ai-collab/evidence/post-R375/Q06_durable_baseline_20261214.md` § 2 (176~186줄). 12-14 이후 커밋 530건.
시험 위치 = `.claude/scripts/tests/` (아래 nodeid 는 이 폴더 기준). 표적 실행 합계: 36 passed (42.35s) + 14 passed (9.72s) · 실패 0.

## 계층별 표

| # | 계층 | 멱등 | lease/claim | checkpoint | real-kill 시험 nodeid | 표적 실행 결과 | 판정 | 근거 파일:줄 |
|---|---|---|---|---|---|---|---|---|
| 1 | request-ledger | [확인] `idempotency_key`(설명 정규화+세션, 24h 창) | [확인] OS 잠금 `_Lock` (죽으면 OS 가 해제) | [확인] 임시파일+`os.replace` + `request-ledger.prev.json` | `test_r303_ledger_safety.py::test_killed_writer_mid_save_recovers_fast_without_loss` (자식 `p.kill()`) | real-kill 1 passed · 멱등 `test_q06_ledger_idempotency_20261214.py` 14 passed | **충족** (기준선 «멱등 미수» 는 낡음) | request-ledger.py:481(`_idempotency_key`), :541~567(`cmd_add`), :359~371(`_atomic_write`), :53(BACKUP) |
| 2 | auto-save-next-actions | [확인] pending id 기반 멱등 복구 | [확인] 잠금(O_EXCL) + 죽은 보유자 회수 + 타인 잠금 불탈취 | [확인] `.pending.*` 보류 파일 + `os.replace` | `test_next_actions_persistence.py::test_r375_8fed_real_process_killed_before_replace_resumes_exactly_once` (자식 `os._exit(9)`) | real-kill 1 + `test_r375_pending_unique_ids_idempotent_recovery_and_conflict` 2 passed | **충족** (기준선 «answer 중복·멱등 없음» 낡음) | auto-save-next-actions.py:200(`_acquire`), :282~331(pending·replace); 시험 :776~808, :529 |
| 3 | state_db spool (FIFO) | [확인] stream+seq 순번 | [확인] 스트림 머리 차단·poison 격리 | [확인] spool 파일 + ack | `test_r375_fifo_ack.py::test_writer_killed_midway_prefix_no_dup_lock_released`, `::test_consumer_killed_midway_replay_exactly_once_in_order` (`p.kill()`) | 3 passed (위 2 + `test_crash_after_commit_before_ack_no_duplicate`) | **충족** | lib/state_db.py:243~267(`_spool_write`); 시험 :351, :380, :94 |
| 4 | proc_lock | [확인] pid+proc_start 쌍 | [확인] 커널 잠금(`os_lock`)·`try_lock`·`lock_state` | 해당 없음 (잠금) | `test_r375i_proc_lock.py::test_r375i_real_processes` (실제 자식 프로세스) | 1 passed | **충족** (kill 은 보유자 종료 후 해제 확인형 — 전용 `.kill()` 줄은 이 파일에 없음 [추정: 자식 정상 종료 위주]) | lib/proc_lock.py:115(`os_lock`), :159(`try_lock`), :133(`lock_state`); 시험 :101 |
| 5 | ai-collab-report | [확인] claim 키 `rid@key`·완료 시 claim 해제 | [확인] 잠금(파일 OS 잠금 + `_lease_sec` 백오프) · claim_owner | [확인] `state.json` `.tmp`+`os.replace` | 잠금 보유자 kill: `test_r325_ai_collab.py::test_r375_38_lock_released_when_owner_killed_and_file_kept` (`p.kill()`). **state.json 교체 직전 kill 시험은 없음** | 1 passed | **부분** (잠금 회수는 real-kill, 교체 중단 real-kill 은 공백) | ai-collab-report.py:355~361(`_save_state`), :1157(`_lease_sec`), :1928·:2338·:2812(claim); 시험 :893 |
| 6 | supervisor(goals) | [확인] 상태 전이를 같은 UPDATE 안 소유 토큰으로 fencing | [확인] `executor_claim_by/at` + `_LeaseKeeper` 갱신 + 토큰 전달(task_state `claim_token`) | [확인] goals·goal_transitions 테이블(SQLite) | **없음** — lease 만료는 `UPDATE … executor_claim_at-1000` 로 모사, 실제 프로세스 kill 아님 | `test_supervisor_queue_r375.py::test_55_late_completion_after_takeover…`, `::test_61_advance_with_stale_token_is_fenced` 2 passed; `test_claim_fencing_callers_20261218.py` 18 passed | **부분** (멱등·lease·fencing 충족 / real-kill 공백) | lib/supervisor.py:151~190(`advance` owner_token), :459(`_try_claim_goal`); lib/task_state.py:27~52; 시험 :172, :188, :213, :228 |
| 7 | cli_sentinel | [확인] (pid, procStart) | [확인] resume_decision | [확인] session.jsonl 판정 | [미실행·기준선 §1 에서 PASS 로 이미 분류 — 이번 재판정 범위 밖 8계층 표 7번이라 소스·시험 존재만 확인] `test_cli_sentinel_r375_20261213.py` (kill 호출 grep 매치) | (이번에 실행하지 않음) | **충족 [추정]** — 기준선 유지, 재실행은 필요 시 | lib/cli_sentinel.py; 시험 test_cli_sentinel_r375_20261213.py |
| 8 | session snapshots | [확인 부분] 백업 이름 `YYYYmmdd_HHMMSS`(초 단위 · 같은 초면 같은 내용 덮어쓰기 — 해로운 중복 아님) · 별도 멱등 키 없음 | 해당 없음 (단일 작성자 · 잠금 없음) | [확인] `_atomic_write`(tmp+fsync+replace) | **없음** — `test_durable_residual_20261218.py::test_3_crash_mid_write_keeps_previous_snapshot`·`test_30af_publish_crash_mid_write_leaves_no_consumer_file` 은 예외 주입(디스크 가득)이지 프로세스 강제 종료 아님 | 2 passed | **부분** (원자 쓰기·반쪽 파일 비노출은 시험 충족 / real-kill·멱등 키 없음) | session-snapshot-save.py:26~37(`_atomic_write`), :155·:158~159(저장·백업명) |

보조(계층 외 · 같은 Durable 묶음): `test_r375_df85_real_kill_20261215.py`(1 passed) 는 **merge-to-target 전파** 의 강제 종료 시험이지 ai-collab-report 가 아님 — 기준선이 5번에 연결했다면 오인 [추정]. `test_r375_df85_txn_journal_20261214.py::test_kill_mid_write_leaves_journal_and_recovery_restores_exact_bytes` 1 passed (os._exit). 병렬 게이트 `test_r375_snapshot_verified_parent_20261215.py` 4 passed 는 게이트 스냅샷(세션 스냅샷과 다름).

## 기준선 대비 낡은 항목
- 1번 «add() 반복 중복 위험» → 낡음: 멱등 키 + 14개 시험(전부 통과) 존재.
- 2번 «answer 블록 중복·버전 없음» → 낡음: pending id 멱등 복구 + 8fed real-kill 시험.
- 5·6번 «real-kill 미수 [추정]» → 5번은 잠금 회수 real-kill 존재, 6번은 여전히 없음(공백 유지). 둘 다 fencing/claim 시험이 대폭 늘어남.
- 8번 «TIMESTAMP 중복·멱등 키 없음 ❌» → 반쯤 낡음: 원자 쓰기·반쪽 파일 보호 시험은 생겼고 멱등 키는 아직 없음.

## 진짜 공백 목록 (개발 후보, 작은 순)
1. **session snapshots real-kill 시험** (소): 자식 프로세스가 `_atomic_write` 의 `os.replace` 직전에 `os._exit` → 원본 스냅샷 보존·반쪽 `.tmp` 비노출 확인. 8fed 시험 패턴 그대로 복제 가능. 소스 변경 없음 예상.
2. **ai-collab-report `_save_state` 교체 직전 real-kill 시험** (소): `os.replace(tmp, STATE)`(ai-collab-report.py:361) 직전 `os._exit` → 다음 `_locked` 명령이 `state.json` 정상·`.tmp` 덮어쓰기 정리·claim 멱등 확인.
3. **supervisor 실제 프로세스 kill + lease 만료 재개 시험** (중): goal 을 claim 한 자식 프로세스를 `kill` → `SUPERVISOR_LEASE` 만료(시간 조작 없이 짧은 lease) 후 다른 프로세스가 `_try_claim_goal` 로 인수·이전 토큰 `advance` 거부 확인. 현재는 `UPDATE … -1000` 모사뿐.
4. **proc_lock 보유자 `.kill()` 직접 시험** (소): `test_r375i_real_processes` 는 실제 프로세스이나 강제 종료 후 즉시 재획득을 명시 검증하는지 확인 후 부족하면 1건 추가 [추정].
5. **session snapshot 멱등 키/같은 초 충돌 규칙** (중·선택): 백업명이 초 단위라 같은 초 두 번 = 덮어쓰기. 해롭지 않다면 «문서화 + 시험» 만, 해로우면 pid·seq 접미. 개발 전 실측 필요.
6. (참고·공백 아님) cli_sentinel 은 이번에 표적 실행하지 않았다 — 기준선 PASS 유지 [추정].
