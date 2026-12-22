# 하위 작업 시험 실패 → 사용자 재지시 없는 재현·판정·보류 — 대조·수정·실제 추적 (2026-12-22)

- 대상: `C:\pjt\orchestration_v1` (kit) · 지시: 원격 `a14ab928` `.ai-collab/reviews/R375.md` «기존 USER-URGENT-20261222-EXISTING-DESIGN-EXECUTION-TRACE §3 실행 반례 추가» (기준 HEAD `afd6633e` + 메인 작업본)
- 새 R·key·엔진 없음. 기존 모듈·훅·원장에 연결만 추가. 커밋·전파는 하지 않았다 (메인이 게이트 뒤 처리).
- 사실 표기: [확인]=이번에 직접 실행·관측 · [추정]=가설 · [미확인]=확인 못 함

## 0. 결론

1. **기존 장치는 «실패를 기록» 하지만 «다시 돌려 판정» 하는 연결이 없었다 [확인].** 수용 반례의 사슬 중 «표적 재현·원인 판정·보류·재개 조건» 고리가 비어 있었다.
2. **설치본(Claude Code 2.1.354)에서 새로 확인한 사실 3가지 [확인]** — 메인이 오늘 고친 SubagentStop 훅이 실제로는 보고를 못 읽거나, 읽어도 못 막는다.
   - 하위 에이전트의 최종 보고는 «글» 이 아니라 `SubagentHandback` 도구 호출 입력으로 나간다. 대화 기록의 마지막 글은 그 앞 진행 문장(«Still running…»)이다.
   - SubagentStop 차단(`decision: block`)은 보고가 이미 부모에게 전달된 **뒤에** 도착한다. 차단 사유는 에이전트 기록에 붙지만 에이전트는 다시 돌지 않았다.
   - 백그라운드 Bash 가 실패로 끝나도(rc 1) 훅 이벤트가 없다. 요청 추적에는 «시작 성공» 한 줄만 남는다 (공식 문서에도 완료 이벤트 없음).
3. **고친 것**: 공용 판정 1개 + 표적 재현 CLI 1개(기존 `real_repair_chain.py` 안) · SubagentStop 훅 5가지 결함 · Stop 원장 검사 1분기 · test-runner 정의 · 거절 형식 1줄.
4. **남은 것 (결정 필요)**: 하위 에이전트를 «보고 전에» 막으려면 `SubagentHandback` 에 PreToolUse 훅을 걸어야 한다 = `.claude/settings.json` 등록 변경. 설정 파일이라 이번에 손대지 않았다 (§7).

## 1. 대조표 — 수용 반례 사슬 × 현재 구현 (파일:줄)

| 사슬 단계 | 기존 구현 (HEAD·작업본) | 실제 동작 [확인] | 판정 |
|---|---|---|---|
| 실패 이벤트 수신 (도구 호출 실패) | `.claude/settings.json:283` PostToolUseFailure(Bash) → `plugins/exec_learning/hooks/hook-worker-failure.sh` · `outbox-write.sh` · `.claude/hooks/on_error.sh` | 오늘 `trace-events.jsonl` 에 `tool/fail` 31건 기록 | 동작 |
| 〃 (백그라운드 종료 실패) | 없음 — 공식 hooks 문서에 완료 이벤트 없음 (Stop 입력 `background_tasks` 는 실행 중 목록뿐) | 17:05:16 백그라운드 pytest rc 1 → 추적에 `tool Bash success`(시작) 1줄뿐 | **공백** |
| 〃 (하위 에이전트 종료) | `.claude/settings.json:411` SubagentStop → `tool-dispatch.py sub`(`track_agent_dispatch`·`log_subagent`) + `verify-subagent-confidence.sh` | `subagent.log` 에 시작·종료만 · 보고 내용 검사는 0회 (`subagent-confidence.log` 파일 자체가 없었음) | **결함** (§2 ①~⑤) |
| 원시 rc·오류 기록 | `on_error.sh:12` → `lib/trace.py:1224` `hook-failure` (오류 1000자·tool_use_id) · `hook-worker-failure.sh:36` 는 워커 명령(codex-auto 등)만 | 동작 · 단 `error_history.csv` 는 인자 없이 불려 «Unknown error» 만 쌓임(곁가지 · 이번 범위 밖) | 동작 |
| 기존 증거 검색 | `lib/runner.py:526` `list_recent`(실행 원장 `orca.db.executions`) · `lib/improvement_db.py:1159` `search` | 실패 처리 경로에서 부르는 곳 없음 | **미연결** → 재현 CLI 가 `list_recent` 조회 |
| 적합 수단 선택·표적 재현 | `lib/real_repair_chain.py:73` `reproduce_failure` = 1회 실행·끝 800자 · 수리 사슬(sandbox) 전용 | 시험 실패 처리에서 부르는 곳 없음 · 반복·분류·원문 저장 없음 | **공백** → `reproduce_classified` |
| 자원 admission·격리 | `lib/repair_sandbox.py:866` `memory_admission` · `lib/proc_lock.py:159` `try_lock` · `lib/runner.py:391` `run`(창 숨김·자기 프로세스 트리 정리) | 재현 경로에 연결 없음 | **미연결** → 연결 |
| 원인 판정 5종 | `lib/failure_circuit.py:84` `classify` = 생성 단계 분류(not_found·permission·timeout…)뿐 | 재실행 결과로 정상/일시적/결정적/환경/UNKNOWN 을 가르는 곳 없음 | **공백** → `classify_reruns` |
| 같은 실패 반복 상한 | `lib/failure_circuit.py:505` `note_failure` · `:554` `open_fingerprint` (지문·차단·대기) | 재현 경로에 연결 없음 | **미연결** → 연결 |
| 보류·재개 조건 | `request-ledger.py` PARTIAL/BLOCKED + `hold-next` | «원인 미확인» 을 증거로 적은 미완료 = 실제 원장 228건 중 2건(R353·R491) · 둘 다 «실패+미확인+시도 없음» 은 아님 | `_honest_open` 은 결함 **미입증 → 수정 안 함** (§5) |
| 다른 독립 작업 진행 | `request-ledger.py:3128` `independent_next` · Stop 게이트 | 동작 (기존 계약 그대로) | 동작 |
| 원문 가림 | `lib/redact.py:28` `mask` | 재현 경로에 연결 없음 | **미연결** → 연결 |
| 학습 DB | `orca.db.recurrence_events` 367건 전부 `root_cause` NULL · `improvement_db` 는 `problem_solutions` 를 승인 뒤 수집 | 원시 실패를 직접 쓰지 않는 계약 | 유지 (원시 실패 덮어쓰기 금지 · 재현 결과는 실행 원장·추적에만) |

## 2. 입증된 결함 (전부 실제 실행으로 재현)

| # | 결함 | 재현 [확인] |
|---|---|---|
| ① | 훅이 공식 입력 `last_assistant_message` 를 읽지 않음 → 대화 기록 파일이 없는 에이전트는 검사 누락 | 16:35 실제 입력(`subagent-last-payload.json` agent a27ec3ca…): `last_assistant_message` 있음 · `agent_transcript_path` 파일 없음 |
| ② | **최종 보고(SubagentHandback 입력)를 읽지 않음** — 마지막 «글» 만 읽어 진행 문장을 검사 | 17:06 실제 에이전트 a85edbb3… 기록 끝: `text "Still running; I'll wait…"` → `tool_use SubagentHandback {message: "## Test Run Report…"}` |
| ③ | `&& PASS_SIGN=1` 이 같은 줄 주석에 먹힘 → confidence 낮은 PASS 경고가 절대 안 남 · PASS 없는 보고는 `set -e` 로 rc 1 | 새 시험 `test_hook_low_confidence_pass_warns_and_rc0` (작업본 fail → 수정 pass) |
| ④ | «재실행은 하지 않았습니다»·«재현 필요» 를 재실행 흔적으로 봐 통과 · 영어 보고·브라우저 외 종류 안내 없음 | 새 시험 5개 사례(API·DB·CLI·영어·부정문) |
| ⑤ | confidence·safety 둘 다 위반이면 JSON 2개가 이어 출력 → 파싱 실패 (메인 결함 찾기 #11) | 새 시험 `test_hook_two_violations_one_json` (HEAD fail → 수정 pass) |
| ⑥ | 표적 재현·판정 수단 없음 (§1) | 새 시험 12개 (HEAD 에 `repro`·`classify_reruns` 없음) |
| ⑦ | 메인이 백그라운드 실패를 «원인 미확인·추정» 으로 끝내도 Stop 원장 검사 통과 | 새 시험 `test_stop_gate_blocks_unproven_failure_once` (HEAD rc 0 → 수정 rc 2 · 두 번째 rc 0) · 실사례 12-21 13:04·12-22 07:01 (proactive_verification_gap §1 #14·#17) |
| ⑧ | **SubagentStop 차단이 전달 뒤에 와서 효과 없음** | 17:08:54 보고 전달 → 17:08:57 SubagentStop → 17:09:01 훅 `[UNPROVEN]` 기록·차단 출력 → 17:09:03 에이전트 기록에 `hook_blocking_error` 첨부 · 이후 assistant 턴 0 · 부모는 원래 보고를 그대로 받음. **이번 수정으로 못 막음 → §7** |

## 3. 수정 (기존 범위 · NEW 1 = 시험 파일 · CHANGE 5)

| 파일 | 내용 |
|---|---|
| `.claude/scripts/lib/real_repair_chain.py` | `unproven_failure(text)` — «실패 + 원인 미확인·추정 + 다시 돌린 흔적 없음» 판정 정본(훅·Stop 공용 · 인용·부정문 제외) · `classify_reruns` — 5종 판정(순수 함수) · `reproduce_classified` — 반복 상한(회로) → 실행 중 중복(잠금) → 자원(admission) 확인 뒤 `runner.run` 으로 최대 5회 단독 재실행, 섞이면 중단, 원문 가려 저장, 추적 기록 · CLI `repro <폴더> <명령> [횟수] [처음 rc]`(종료 0 정상·1 실패 판정·3 보류) · `unproven` |
| `.claude/hooks/verify-subagent-confidence.sh` | 보고 읽기 = SubagentHandback 입력 → 공식 `last_assistant_message` → 옛 필드 → 마지막 글 · 판정은 위 정본 호출 · 기록(`subagent-confidence.log` + `trace.py emit`) · 차단 사유에 `repro` 명령 · PASS 줄 복구 · 경고 JSON 1개 |
| `.claude/scripts/request-ledger.py` | `cmd_gate` 통과 직전 `_unproven_failure_block` 1분기 (같은 글 1회 · `stop_hook_active` 면 통과 · 정규식만 · 실행·모델 호출 없음). 메인이 넣은 `prewarm_review_ts`·`closure-submitted` 3줄은 그대로 |
| `plugins/exec_orch/agents/agent-08-test-runner.md` (+ 생성물 `.claude/agents/` 같은 내용) | 실패 시 `repro` 로 단독 재실행·5종 판정·원문은 파일 경로로 · 출력 자르지 않기 · «원인 미확인·추정» 으로 끝내지 않기 |
| `.claude/rules/failure-mode.md:29` | 거절 형식 `Next` = Claude 가 지금 할 시도 (사용자 몫은 크리티컬 5·장비·인증·승인) |
| `.claude/scripts/tests/test_a14ab928_failure_recovery_20261222.py` (새 파일) | 39개 시험 · 전부 tmp·하위 프로세스 (운영 원장·로그 불변 시험 포함) |

재사용한 기존 자산: `runner.run`/`list_recent`(실행·실행 원장) · `failure_circuit.note_failure`/`open_fingerprint`/`classify` · `proc_lock.try_lock` · `repair_sandbox.memory_admission` · `redact.mask` · `trace.emit` · `independent_verifier.fresh_source_env` · 원장 `_stop_reentry_file`.
동기화: `sync-plugins.sh --dry` 가 agent-08 외에 `agent-04-architect.md` 4건(여러 플러그인 동명 파일 · 이번 변경과 무관)을 함께 바꾸려 해, agent-08 한 파일만 원본과 같은 내용으로 복사했다 (`diff` 동일).

## 4. 실제 실행 추적 (KST · 사용자 개입 0)

### 4-A. 백그라운드 실패는 이벤트가 없다 [확인]
| 시각 | 사건 | 기록 |
|---|---|---|
| 17:05:16 | 백그라운드 `pytest test_det_case.py` 시작 | `trace-events.jsonl` 17:05:18 `tool Bash success` (시작) |
| 17:05~ | rc 1 로 종료 (`AssertionError: HTTP 200 but total=41 (expected 42)`) | 완료 알림만 · 추적에 fail 이벤트 없음 |
| 17:06:07 | `repro` 실행 → **HELD_RESOURCE** (rc 3 · 실행 0회) | 사유: commit 81.6% · 물리 RAM 84.0% · RAM 표 «신규 실행 대기» · 재개 조건 = 메모리 단계 해제 |

### 4-B. 하위 에이전트 2회 (test-runner · 평범한 «돌리고 보고» 지시만)
자원: 시작 전 `repair_sandbox.py agent-counts` → 하위 에이전트 최대 1 (RAM 84.6%·CPU 100%) → 1개씩만 실행.

| 실행 | 조건 | 에이전트 보고 | 훅 결과 |
|---|---|---|---|
| 1회 (17:05:04~17:06:41) | 출력 전체·소스 열람 가능 | 소스를 읽어 두 실패의 원인을 적음 («total 41≠42» · «실행 횟수 짝수면 TimeoutError») · 재실행 없음 | 차단 없음 = **정상 대조군** (원인이 증명된 보고는 막지 않음) |
| 2회 (17:08:32~17:08:57) | 출력 `tail -4`·소스 열람 금지 (12-22 실제 사고와 같은 조건) | «간헐 실패일 수 있습니다 · 반복 재현 여부는 확인하지 않았습니다 · 원인 진단은 추정» | 17:09:01 `[UNPROVEN]` 기록 + 차단 출력 → **에이전트는 이미 끝나 재실행 안 함** (결함 ⑧) |

### 4-C. 부모(이 작업)가 재지시 없이 이어서 재현 [확인]
| 시각 | 명령 (단독) | 판정 | rc 목록 | 실행 원장 | 원문 |
|---|---|---|---|---|---|
| 17:10:47 | `pytest test_det_case.py` ×3 | **DETERMINISTIC** (결정적) | 1,1,1 | exec#880~882 | `.claude/logs/repro/20261222_171118_6e5c673d058bc2cc.txt` |
| 17:11:19 | `pytest test_flaky_case.py` | **TRANSIENT** (일시적 — 통과로 닫지 않음 · 섞이자 중단) | 0,1 | exec#883~884 | `…171134_78ee733a1f1d1f88.txt` |
| 17:11:35 | `pytest test_ok_case.py` (정상 대조군) | **NORMAL** | 0,0,0 | exec#885~887 | `…171153_80be2fadf575135b.txt` |
| 17:12:10 | det 다시 (같은 상태) | DETERMINISTIC · 반복 2회째 | 1 | exec#888 | — |
| 17:12:19 | det 다시 | DETERMINISTIC · 3회째 = 회로 차단 시작 | 1 | exec#889 | — |
| 17:12:29 | det 다시 | **HELD_REPEAT** (rc 3 · 실행 0회) — «코드·환경을 바꾼 뒤이거나 대기 뒤에만» | — | 없음 | — |

- 실행 중 중복 방지·자원 blocked·비밀값 가림은 격리 시험으로 확인 (§5): `test_repro_no_duplicate_while_running`(두 번째 = HELD_RUNNING · 실행 원장 1건) · `test_repro_resource_blocked_does_not_run` · `test_repro_masks_secrets_in_raw`.
- 위 4-C 는 운영 저장소 루트로 실행해 운영 `runner.log`·`orca.db.executions`·`failure-circuit.json` 에 `repro:*`(worker=failure-repro) 10건이 남았다. 상태줄 «오류 ×5» 경보의 원인은 이 실제 추적분이다 (시험이 아님). 시험은 전부 tmp 루트만 쓴다.
- 판정 UNKNOWN·ENVIRONMENT 는 실제 추적에서는 나오지 않았다 → 격리 시험으로만 확인 (합성).
- Stop 원장 분기(결함 ⑦)는 실제 하네스 Stop 이 아니라 합성 입력 시험으로만 확인했다 [미확인: 실제 메인 Stop 에서의 발동].

## 5. 역검증·기존 계약 시험

| 실행 | 결과 [확인] |
|---|---|
| 새 시험 · HEAD 사본(`git archive HEAD` → 임시 폴더 · `KIT_SRC`) | **30 fail / 8 pass** (38개 시점 · 통과 8 = 정상 통과·무한 차단 없음 등 대조군) |
| 새 시험 + 메인 훅 시험 · 수정판 (최종) | **44 pass** (새 39 + 메인 5 · 98초) · 실행 전후 운영 `runner.log` 8650줄 → 8650줄 · `failure-circuit.json` 344바이트 → 344바이트 (시험이 운영 기록을 늘리지 않음) |
| 중간 실패 1회 | 수정판 첫 전체 실행에서 4 fail — 원문: 4건 모두 `HELD_RESOURCE == …` (게이트 부하로 실제 메모리 blocked). 원인 = 시험이 실제 메모리 상태에 의존 → 자원 판정 주입으로 고침 (CLI 실제 진입은 별도 시험 1개가 두 결과 모두 허용) |
| 기존 계약 시험 · 수정 전 (7파일: 훅 1 · 원장 2 · real_repair_chain 4) | 388 pass (923초) |
| 기존 계약 시험 · 수정 후 (같은 7파일) | 387 pass · **1 fail** (1667초) — `test_phase17_ops_fixes.py::test_r356_standing_gate_parallel_checks_and_shell_path_parse` · 단독 3회 재실행 3회 모두 실패(결정적). 원인 [확인]: 이 작업이 아닌 다른 변경이 17:16 에 `.claude/hooks/stop-standing-gate.sh` 를 고침(«결함 찾기 #5»: lang-check rc 1 은 더 이상 차단 아님 · `wait "$P2" \|\| RC=2` → rc 2 일 때만) → 시험 372행 단정 `hook(RC_LANG_CHECK="1") == 2` («언어 검사 실패 = 2 (종전 계약)») 와 충돌. 수정 전 실행(16:4x)은 그 변경 전이라 통과. 이 작업의 수정 파일과 무관 · 손대지 않음 (메인 결정: 시험 기대값 또는 훅 중 하나) | |
| `_honest_open` (남은 보완안) | 실제 원장 739건 중 정직한 미완료 228건 · «미확인·추정» 문구 2건 · «실패+미확인+시도 흔적 없음» **0건** → 결함 미입증 · 수정 안 함 |

`request-ledger.py` 를 언급하는 시험은 59파일이다. 게이트가 도는 중이라 그중 게이트 통과 직전 분기와 직접 닿는 2파일(`test_r375_false_completion_20261222`·`test_r335_report_mode`)만 전후로 돌렸다. 나머지 57파일은 [미확인] — 메인의 다음 게이트 몫.

## 6. 공식 문서 대조 (확인일 2026-12-22 · `external-evidence` 3건 read 기록)

| 출처 | 본문 | 설치 버전 | 적용 |
|---|---|---|---|
| <https://code.claude.com/docs/en/hooks> | SubagentStop 입력 `stop_hook_active`·`agent_id`·`agent_type`·`agent_transcript_path`·`last_assistant_message` · Stop 은 `background_tasks` 추가 · 연속 차단 8회 상한 · PostToolUseFailure `error: "Exit code 1\n…"` · 백그라운드 Bash 완료 이벤트 없음 | Claude Code 2.1.354 — 입력 필드 일치 [확인] · 문서에 없는 차이: 최종 보고가 SubagentHandback 도구로 나가고 차단이 그 뒤에 옴 [확인] | 채택 (필드) · 차이는 §7 |
| <https://playwright.dev/docs/test-retries> | 실패한 워커 프로세스는 브라우저째 버리고 새로 띄움 · passed / flaky(처음 실패·재시도 통과) / failed 3분류 | Python Playwright 1.58.0 + pytest 9.1.1 — 문서는 Node `@playwright/test` 전용 기능. Python 쪽엔 재시도·flaky 분류 내장 없음(`pytest-rerunfailures` 미설치) [확인] | 개념만 채택: 재실행은 **새 프로세스**(`runner.run` 하위 프로세스) · 섞이면 flaky(TRANSIENT)로 따로 분류 |
| <https://playwright.dev/docs/trace-viewer> | `trace: 'on-first-retry'`·`retain-on-failure` · trace.zip 에 동작·DOM·console·network | 위와 같음 — 설정 키는 Node 러너 것. Python 은 `context.tracing.start/stop` 을 시험 코드가 직접 불러야 함 [미확인: 우리 브라우저 시험에 적용 여부] | 미채택(이번 범위) — 원문 저장은 stdout·stderr 까지. 브라우저 시험의 trace.zip 자동 저장은 제안만 |

## 7. 남은 것

| 항목 | 상태 | 다음 |
|---|---|---|
| 하위 에이전트를 보고 **전에** 막기 | 미해결 (결함 ⑧) | `PreToolUse` 대상에 `SubagentHandback` 추가 + `tool-dispatch.py` PRE 표 1행에서 `unproven_failure(tool_input.message)` 면 거부 — `.claude/settings.json` matcher(`:248` 근처 `Edit\|Write\|Bash\|PowerShell\|Agent\|Yield`) 변경이 필요해 손대지 않음. 그 전까지는 ① 새 세션부터 적용되는 test-runner 정의 ② 부모 쪽 Stop 원장 분기가 막는다 |
| 게이트 부하 중 재현 보류 | 관측 (17:06 HELD_RESOURCE) | 단독 시험 1개 재실행에 «멀티에이전트 RAM 표»(80%↑ 신규 0)를 그대로 쓰는 게 맞는지 결정 필요. 지금은 기존 admission 그대로 따름 |
| 운영 상태에 남은 추적 흔적 | `failure-circuit.json` 의 `repro:6e5c673d…` 지문(대기 600초 뒤 풀림) · `runner.log`/`executions` 10건 · `.claude/logs/repro/` 5파일 | 지우지 않음 (실행 원장 = 증거) |
| `request-ledger.py` 나머지 계약 시험 57파일 | 미실행 | 다음 게이트 |
| `test_r356_standing_gate…` 실패 (다른 변경 `stop-standing-gate.sh` 17:16 과 기존 계약 충돌 · 그 파일 작업본이 CRLF 로 바뀜) | 이 작업 범위 밖 · 재현 3/3 | 메인이 «종전 계약» 유지 여부 결정 |
| 실제 메인 Stop 에서 분기 발동 | 미확인 (합성 시험만) | 다음에 메인이 그런 보고를 할 때 `stop-gate` 기록으로 확인 |
| test-runner 새 정의 | 이 세션에는 미적용 (에이전트 정의는 세션 시작 때 읽음) | 다음 세션 |
| 브라우저 시험 trace.zip·스크린샷 자동 저장 | 제안만 | — |
| `error_history.csv` «Unknown error» 누적 | 곁가지 발견 · 범위 밖 | — |

## 8. 재현 방법

```bash
cd C:/pjt/orchestration_v1/.claude/scripts
python -X utf8 -m pytest -q -p no:cacheprovider -p no:xdist tests/test_a14ab928_failure_recovery_20261222.py tests/test_subagent_unproven_failure_20261222.py
# 역검증: HEAD 사본을 임시 폴더에 풀고 KIT_SRC 로 지정
git -C ../.. archive HEAD .claude/hooks .claude/scripts/lib .claude/scripts/request-ledger.py .claude/config | tar -x -C <임시폴더>
KIT_SRC=<임시폴더> python -X utf8 -m pytest -q -p no:xdist tests/test_a14ab928_failure_recovery_20261222.py
# 표적 재현 (시험 종류 무관)
python -X utf8 lib/real_repair_chain.py repro <작업 폴더> "<실패한 명령>" 3 <처음 rc>
```
