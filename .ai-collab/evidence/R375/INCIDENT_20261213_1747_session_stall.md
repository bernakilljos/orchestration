# R375 장애 분석 — 2026-12-13 17:47 개발 세션 중단

연결: R375 기존 장애 복구·개발 연속성 항목 (128b0e41 정체 원인 · cfe06603 종료·취소·재시작 경로 · 0faec58a 프로세스 소유권). 새 지시서 만들지 않음.
표기: [확인] 직접 관측 · [추정] 근거 있는 가설 · [미확인] 확인 못 함.

## 1. 시각

| 항목 | 값 | 근거 |
|---|---|---|
| 마지막 정상 동작 | 17:47:44 KST (도구 결과 수신) | 세션 5393c612 jsonl 마지막 tool_result |
| 장애 시점 | 17:47:50 KST — pytest 표적 실행 Bash 호출 직후 | 같은 jsonl 마지막 줄 = tool_use (결과 없음) · `bash_commands.log:10800` |
| 다음 활동 | 20:33 (다른 세션) · 20:36 사용자 재시작 (08971b07 → /quit → 3f1e41d8) | `history.jsonl` |

## 2. 원인 — 확인과 추정 구분

| 질문 | 판정 | 근거 |
|---|---|---|
| Claude CLI 비정상 종료 | [확인] 종료됨, 정상 종료 아님 | 5393c612 의 claude.exe 없음 · `~/.claude-company/sessions/` 에 그 PID 파일 없음 · SessionEnd·Stop 훅 기록 0건 (post-session·session-stop-snapshot·conversation-save 로그 17:47~20:36 공백) · sessions.db end_reason=`도구응답없음` |
| 종료 코드 | [미확인] | 콘솔 cmd.exe(PID 6796)는 종료 코드를 남기지 않음 · Application/System 이벤트 로그에 claude.exe·node 오류·WER 0건 |
| OOM | [확인] 아님 | System 2004(Resource-Exhaustion) 0건 · 직전 게이트 memory_during peak 41.7% · 여유 32.6GB |
| OS 강제 종료·재부팅 | [확인] 아님 | 41·6008·1074 이벤트 0건 · 10:23 시작 VS Code 터미널(powershell 18052·5756·cmd 6796) 그대로 살아 있음 |
| 토큰 한도 | [미확인] 직접 근거 없음 | max_ctx_pct 53% (sessions.db) — 컨텍스트 한도 아님 · 플랜 주간 사용량 93% 경고는 있었음(차단 아님) |
| 교착 | [추정] 아님 | 마지막 Bash 의 결과 파일 `bgguh2b1a.output` 0바이트 생성 후 자식 python/pytest 잔류 0 · 같은 시험을 지금 단독 실행하면 16초 안 종료 |
| 마우스 제어 시퀀스(ESC[<35;x;yM) 대량 출력 | [확인] 원인 = TUI 가 터미널 모드를 복구하지 못한 채 사라짐 | `ESC[<35;…M` = SGR(1006) 마우스 이동 보고(버튼 35 = 버튼 없는 이동, 1003 모드). Claude Code TUI 가 켠 마우스 추적을 끄는 시퀀스(`ESC[?1003l`·`ESC[?1006l`)를 보내지 못하고 종료 → VS Code 터미널이 마우스 이동을 계속 입력으로 보내고 cmd.exe 가 그대로 출력 |
| 입력 모드 복구 | [확인] 복구됨 | 같은 cmd(6796)에서 20:39 `claude --permission-mode bypassPermissions` 재시작 → 새 TUI 가 모드를 다시 설정 · 현 세션 입력 정상 |
| C/D/F 용량 | [확인] 직접 원인 아님 | 현재 여유 C 88.3GB · D 28.6GB · F 9.5GB · 저장소·임시폴더 = C · 17:47 당시 값은 [미확인] (상시 기록 없음) |
| 종료 직접 원인 | [추정] CLI 프로세스 자체 비정상 종료 (Bash 도구 시작 직후) | 위 항목 배제 결과 · 같은 PC 다른 claude.exe(10:24·10:59 시작)는 계속 응답 중 → 시스템 전역 원인 아님 |

## 3. 회귀 시험 신규 실패 2건

게이트 `regression-gate.json` (16:47~17:16, 2279 pass / 6 fail · 기준선 4 fail) 의 new_failures 2건.

| 시험 | 판정 | 근거 |
|---|---|---|
| `test_propagate_rule_change_inproc::test_unlistable_or_interrupted_scope_reported_as_unknown_count` | **코드 결함** (HEAD 에도 있음 · 기준선 4건 중 2건과 같은 원인) | `propagate_rule_change.py` 의 `over()` 가 `monotonic() > deadline` → 예산 0 이면 같은 시계 틱(Windows ~15.6ms)에서 거짓 → 예산 소진을 못 알아챔. 기준선은 틱 경계에 따라 통과/실패가 갈려 «신규» 로 잘못 분류 |
| `test_r375_fifo_ack::test_large_intake_backlog_writer_stays_in_budget_and_order` | **환경(부하) 타이밍** | 관련 코드 HEAD 와 차이 0 · 단독 5/5 통과(9.9~11.3초) · 지연 상한 0.9초 시험이라 전체 회귀 병렬 부하에서만 초과 |

수정: `>=` 로 변경 (2줄) → `test_propagate_rule_change_inproc.py` 21/21 통과 × 3회 (수정 전 3 fail · 기준선 실패 2건도 해소).

부가 결함 [확인]: 새 시험 `test_r375_544b_counterexample_20261213.py` 가 하위 프로세스에 실제 `CLAUDE_PROJECT_DIR` 를 물려줘 **실제** `trace-events.jsonl` 에 `user-approval: RuntimeError: 강제 실패` 를 12건 기록, 진행 중 요청 R782 의 추적에 붙어 재개 화면에 가짜 훅 실패로 표시됨. 시험 env 를 격리 프로젝트로 지정 → 실행 전후 실제 로그 12→12 (추가 0) · 8 passed.

잔류 프로세스 [확인]: 회귀·pytest 잔류 0. 살아 있는 claude.exe 2개(10:24·10:59 시작)는 다른 VS Code 터미널의 정상 세션(Responding=True).

## 4. 재발 방지 점검

| 기능 | 결과 | 근거 |
|---|---|---|
| 비정상 종료 감지 | [확인] 동작 | sessions.db end_reason=`도구응답없음` · 새 세션 시작 시 resume 주입 «종료 기록 없음 = 완료 여부 불명» |
| 체크포인트·재개 | [확인] 동작 | periodic-snapshot 17:47:34 저장 · 20:39 새 세션에 스냅샷·원장·next-actions 자동 주입 |
| Heartbeat·Watchdog | [확인] 꺼짐 (사용자 결정) | `~/.claude/NO-SCHTASKS` 킬스위치 · external-watchdog.log 마지막 7월 · orca 워커 기본 사용 안 함(12-11 결정) — 변경하지 않음 |
| 터미널 모드 복구 | kit 범위 밖 | 마우스 모드는 Claude Code TUI 소유 · kit 훅으로 대신 끌 수 없음 · 복구 = 같은 터미널에서 claude 재시작 또는 터미널 닫기 |
| 디스크 부족 사전 감지 | [확인] 기존 기능 있음 | statusline 전 드라이브 사용률 표시 · repair_sandbox 최소 여유 10GB 진입 차단 (F 9.5GB 는 저장소 드라이브 아님) |
| 같은 유형(예산 0 + `>`) | 후보 기록만 | `own-cleanup.py:178·327·466·713` · `auto-save-next-actions.py:196` · `merge-to-target.py:377` — 예산 0 호출 경로 없음 확인 전이라 이번 범위에서 수정 X |

## 5. 복구

- 미커밋 소스·시험 결과 보존 (강제 초기화·삭제 없음) · origin 새 리뷰 커밋 3건 fast-forward (9362de24)
- 수정 2건 + 기존 스테이징 묶음 → 격리 회귀 게이트 재실행 (트리 변경으로 필요 · 통과 시 코드 커밋)
- 12-13 독립 판정 19건(d65d 1 · evidence-recheck-B 6 · remaining-12 12) 원장 반영 · 강제 종결 없음

## 6. 코드 묶음 push 지연 원인 (20:5x 추가)

| 단계 | 결과 | 근거 |
|---|---|---|
| 1차 게이트 (16:47~17:16) | 차단 — 새 실패 2건 | 위 § 3 (1건 코드 결함 수정 · 1건 부하 타이밍) |
| 17:47 세션 비정상 종료 | 판정 확인 도중 CLI 종료 → 커밋·push 못 함 | § 2 |
| 2차 격리 게이트 (20:44~21:14 · 트리 051aa108) | **새 회귀 0건** · 그러나 `blocked` | `regression-gate.json` reason: «전체 실행에서만 실패하고 같은 조건 표적 재시험에서는 통과 — 순서·부하 의존 (통과로 보지 않음)» |
| 그 1건 | `test_r375_fifo_ack.py::test_multiprocess_fifo_exactly_once_operational_budget` | 시험·스풀 코드 모두 HEAD 와 같음(이번 변경 무관) · 단독 4개 동시 실행 4/4 통과 · 실패 원문은 게이트가 보존하지 않음 [미확인] |

결론: push 지연의 직접 원인은 ① 세션 비정상 종료 ② 2차 게이트의 «전체 실행에서만 실패» 차단 정책. 같은 fifo 시험 파일에서 1차(`test_large_intake…`)·2차(`test_multiprocess…`) 모두 시간 예산 시험이 전체 실행 부하에서만 실패 → 시험 시간 상한이 전체 회귀 병렬 부하에 민감한 것이 공통 원인 [추정 · 실패 원문 미보존]. 게이트 정책(통과로 보지 않음)은 완화하지 않음.

## 7. P0-CLI-RECOVERY 대응 (a752d43b · 21:2x)

기존 구현 대조 [확인]: `external-watchdog.py` = PC 전체 `claude.exe`/`Code.exe` 유무 + heartbeat 파일만 · schtasks 등록 의존(`~/.claude/NO-SCHTASKS` 로 꺼짐) · 자동 재시작 = `taskkill /F /IM Code.exe` (다른 프로세스 강제 종료 = 금지) → 세션 구분·PID 소유권·종료 방식·터미널 복구 없음. `proc_lock`(pid_state·proc_start·커널 잠금) · `session-history-db` 종료 사유 · `resume-last-24h`·next-actions 재개는 재사용.

| 요구 | 구현 | 실측·시험 |
|---|---|---|
| 독립 경량 감시·PID 소유권 | `lib/cli_sentinel.py` + `external-watchdog.py --sessions` · 세션 파일 pid+시작 시각 · 이 프로젝트 cwd 만 | 실가동 중 추적 3세션(busy·shell·waiting) · 다른 프로젝트 무시 시험 |
| 정상 종료·사용자 중지·대기·장시간과 비정상 구분 | 살아 있으면 아무것도 안 함 · 기록 끝 cost-state=정상 · 도구 중/대기 중/rate limit · pid 확인 불가·기록 판독 불가 = 보류 | 실제 기록: 17:47 세션 `abnormal_in_tool` · /quit 세션 `normal_exit` · 시험 6형태 |
| 보존 | 미커밋·스테이징 수·게이트 상태 → `state/cli-crashes.jsonl` (읽기만) | E2E 기록 1건 |
| 터미널 복구 | 기록해 둔 부모 셸 콘솔에 붙어 마우스(1000·1002·1003·1006·1015)·대체 화면 해제 · 셸 종료·pid 재사용·같은 셸 새 CLI 실행 중이면 쓰지 않음 | 숨김 콘솔 실측 쓰기 ok · 조건 시험 6 · **VS Code 터미널 실화면 캡처는 [미확인]** (재현에 실제 CLI 강제 종료 필요 → 하지 않음) |
| 안전한 재개 | 자동 재실행 없음 (유료 CLI·실행 권한 = 승인 게이트) · next-actions 체크포인트 · 승인 대기 시 금지 · 1시간 3회 회로 차단 · 백오프 60/120/240초 | 시험 |
| 동적 주기·자원 | 10초 · CPU≥85%/RAM≥90% 이면 30초 · 단일 인스턴스 · 세션 없으면 10분 뒤 종료 | **감지 10.06초 (목표 30) · CPU 평균 0.009% (목표 1%) · RSS 최대 21.1MB (목표 50) · 중복 0** (`cli_recovery_e2e_20261213.json`) |
| 기동 | SessionStart `ensure-state.sh` → `--ensure` (schtasks 아님 · 창 없음) | 2회 호출 started→running |

미해결·미확인: 17:47 장애의 정확한 종료 원인(종료 코드)은 여전히 [미확인] — 이 감시는 다음 발생부터 감지 시각·마지막 상태를 남김. 다중 PC 동시 쓰기 방지는 기존 원장 잠금 범위 그대로(신규 없음).

### 7-1. 게이트가 잡은 회귀와 수정 (22:2x)
- 격리 게이트(트리 5d2d85cd): `test_r376_no_detached_process_spawn_in_hooks_and_scripts` 실패 [확인] — 감시 기동에 DETACHED_PROCESS|NO_WINDOW 를 써서, DETACHED 와 함께면 NO_WINDOW 가 무시돼 감시가 띄우는 git 마다 창이 뜰 수 있는 조합 (R376 재발 방지 규칙).
- 수정: 기동 = NEW_PROCESS_GROUP|NO_WINDOW (숨은 콘솔 1개 · conhost 1 확인) · 자식 플래그 = 공통 헬퍼 `hooks/prompt/_common.child_creationflags` 재사용 → 같은 시험 포함 153 passed.
- 재측정 (수정판): 추적 0.2초 · 감지 1.1초 · 기록 1건(중복 0) · RSS 21.2MB · 원본 `cli_recovery_e2e_20261213.json` 갱신.
