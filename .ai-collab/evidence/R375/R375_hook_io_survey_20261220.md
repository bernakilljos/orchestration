# R375@7e65e974 남은 조건 — 훅 경로 파일 I/O · JSON · Git · 임시 파일 전수 조사 (2026-12-20)

대상: `C:\pjt\orchestration_v1\.claude\hooks` (kit) · 읽기 전용 정적 조사 + 가벼운 1회성 실측 (생산 코드·운영 상태 무변경)
표기: [확인] = 이번에 직접 읽은 코드 줄 또는 실행 출력 · [추정] = 근거 있는 가설 · [미측정] = 하지 못함

## 0. 조사 범위 (settings.json 등록 → 실제 읽은 파일)

| 이벤트 | 등록 명령 | 읽은 것 |
|---|---|---|
| UserPromptSubmit | `prompt-dispatch.py` (21개 모듈 in-process) | `prompt-dispatch.py` 전체 · `prompt/*.py` 24개 전부(보조 `_common.py` 720줄 포함) · 모듈이 부르는 `scripts/` 의 request-ledger·recall-memory·lookup-rule·suggest-command·user_approval 경로 |
| PreToolUse | `pre-dispatch-guard.py` → `tool-dispatch.py pre` | `pre-dispatch-guard.py` 전체 · `tool-dispatch.py` 1~330·376~415·685~808·933~1067 · `tool/*.py` 48개 중 I/O 지점 전수 grep + 매 호출 모듈 전부 본문 Read |
| PostToolUse | `tool-dispatch.py post` | 위와 동일 (POST 표 22개) |
| Stop / SubagentStart·Stop | `tool-dispatch.py stop` / `sub` | `_stop_main` 전체 · 동기 3개 .sh 의 git·임시 파일 지점 [확인] · **`request-ledger.py gate` 본문(2759~2885행)은 호출만 확인, 끝까지 못 읽음 [미측정]** |

못 끝까지 읽은 것(정직 표기): `tool-dispatch.py` 330~376·415~685 (spawn 수거·병합 · I/O 지점은 grep 으로 확인), `approval_gate_detect.py` 중 정규식·승인 문장 판정부(I/O 없는 구간), `request-ledger.py` 의 gate 이후 로직, `auto_goal_from_prompt`·`adaptive_shadow`·`classify-task` 내부(import 시간만 측정).

## 1. 정적 전수 — 범주별 지점 표

호출 조건: 매번 = 해당 이벤트마다 · 조건부 = 괄호 조건일 때만. 비용은 [확인] 실측이 있는 것만 수치, 나머지는 [추정].

### (a) 보통 없는 파일 확인 · 매번 같은 존재 확인 (총 16 지점군)

| # | 파일:줄 | 확인 대상 (현재 상태) | 조건 | 비용 |
|---|---|---|---|---|
| a1 | tool/block_screen_capture.py:25 | `state/screen-capture.block` (없음) | 매 Bash·PS pre | stat 1회 ≈0.05ms [추정] |
| a2 | tool/hook_01_pre_task.py:36,37,43 | makedirs tasks · `current-tasks.json`(있음) · `task-instruction.md`(없음) | 매 Edit/Write pre | stat 3회 · 25ms(p50, 모듈 전체) [확인 log] |
| a3 | tool/scope_lock.py:37 → :24-26 | `scope-lock.json`(**있음, active=false**) → 있으니 `scope-lock.py` 를 exec_module 하고 JSON 읽어 «비활성» 판정 | 매 Edit/Write pre | 5.2ms p50 [확인 log] — 비활성인데 매번 import+read |
| a4 | tool/detect_demo_pattern.py:58,61 | 대상 파일 · `demo-mode-approved`(없음) | 매 Edit/Write post (문서 제외) | stat 2회 · 12ms p50 [확인 log] |
| a5 | prompt/user_approval.py:106-108 | `scheduled_tasks.json`(없음) | 승인 문구 프롬프트일 때만. **원장 경로(`ledger_auto_register._scheduled_prompt`)는 project_dir 를 안 넘겨 이 확인이 항상 건너뜀** [확인:ledger_auto_register.py:77 · user_approval.py:106-108] | 영향은 §2 R1 |
| a6 | prompt/periodic_rules_reminder.py:40-46 | `~/.claude/projects/*orchestration_v1*/*.jsonl` glob — 실제 폴더명은 `C--pjt-orchestration-v1` 이라 **항상 0건 → 세션 id 고정 "unknown"** | 매 프롬프트 | glob 1회 1.0ms [확인 probe] · 부수효과: 카운터 파일이 세션 구분 없이 하나(`unknown.prompts`) → «10번째마다» 가 전 세션 합산 [확인:probe 출력 unknown] |
| a7 | tool-dispatch.py:384 | `state/failure-circuit.json`(**있음**) | spawn(커밋·push) 때마다 | 있으니 «성공 경로 stat 1회» 최적화가 항상 꺼져 `failure_circuit` import + note_success 를 매 spawn 수행 [확인:파일 존재 · 코드 :384-410] |
| a8 | prompt/_common.py:57 `has_plugins()` · tool `project_guard(ctx)` | `plugins/` 디렉터리 | 프롬프트 모듈 9곳(aggregate·deflection·periodic·recurrence·suggest_cmd·suggest_skills·user_approval·websearch·inject_compact) + tool 모듈 다수가 각자 호출 | 같은 stat 를 프롬프트당 ≈10회, 도구당 ≈5~10회 [확인 grep 카운트] |
| a9 | prompt-dispatch.py:108 · _common.py:449 · tool-dispatch.py:306 | 로그 3종 exists+getsize (크기 상한 회전) | 매 호출 (stat 쌍 ×3) | ≈0.1ms [추정] |
| a10 | tool-dispatch.py:268-271 `_provenance` | tool/·scripts/lib 폴더 scandir ×2 + `.py` 108개 stat + 디스패처·_common stat + `hook-code-id.json` load | **매 PreToolUse·PostToolUse 호출**(`_write_resource_log` 안) | 108 stat = 0.8ms [확인 probe] (보안 에이전트 개입 시 더 큼 [추정]) |
| a11 | 폴더 보장 makedirs (이미 있음) : tool/pre_commit_secrets.py:42 · enforce_file_naming.py:17 · approval_gate_detect.py:1257 · hook_01:36 · prompt/detect_deflection.py:42 · detect_repeat_request.py:42 · save_user_prompt.py:15 · lookup_history.py:21 · prompt-dispatch.py:139 · ledger_auto_register.py:277 | 대부분 매번 | mkdir 시스템 호출 1회씩 (≈10곳) |
| a12 | 빈 열기 touch: tool/enforce_file_naming.py:21 · approval_gate_detect.py:1271(위험어 명령만) · prompt/save_user_prompt.py:16 · lookup_history.py:22 | 매번 | open+close 1회씩 |
| a13 | tool/heartbeat.py:16-18 | `.claude` isdir + `orca-heartbeat` **쓰기** | 매 PostToolUse(모든 도구) | 파일 쓰기 1회 [확인] |
| a14 | tool/post_edit_ping_pong.py:24 · post_edit_bg.py:73,81 | `anti-ping-pong.py` isfile · `.claude` isdir | 매 Edit/Write post | stat 2~3회 |
| a15 | tool/approval_gate_detect.py:1267 | `approval-gate.py` isfile(항상 있음) | 위험어 명령(전체의 약 1.3%·1477 중) | — |
| a16 | prompt/ledger_auto_register.py:73,624 · inject_compact_reminder.py:25,32,36 · aggregate_rule_adherence.py:20 · lookup_history.py:39 · detect_repeat_request.py:49 · periodic:62 | 전부 «있는 파일» 확인 | 매 프롬프트 | stat 각 1회 (정상) |

### (b) 한 호출 안에서 같은 파일을 2번 이상 읽음 (총 10 지점군)

| # | 파일:줄 | 같은 파일 | 횟수 | 조건 | 비용 |
|---|---|---|---|---|---|
| b1 | prompt/ledger_auto_register.py:691 ← request-ledger.py:198(`_load`→`_parse`) · :336(`_save` 의 «before» `_parse`) · :351(`json.loads(body)` 왕복) | `state/request-ledger.json` (912KB) | **한 번 등록에 파싱 4회** | 실행 요청으로 등록될 때(조건부) | 1회 24.4ms [확인 probe] → ≈98ms [추정] |
| b2 | request-ledger.py:432 `_collab_max_id` + _common.py `independent_approvals` | `.ai-collab/state.json` (493KB) | 등록 1건에 `_collab_max_id`(캐시 없음) + 경험 주입 쪽 `independent_approvals`(프로세스 캐시) = 같은 프롬프트에서 2번 | 등록 + 경험 주입 둘 다일 때 | 24.4ms(+요청 md 49개 머리 읽기 = **open 51회**) · 7.9ms [확인 probe] |
| b3 | scripts/recall-memory.py:83-85 `_validity_tools`(`*.md` 전부) + :111-117(`feedback_*.md`) | 메모리 폴더 119개 `.md` | **88개 파일이 2번 읽힘** (open 208회 · 서로 다른 파일 120개) | auto-planner 트리거 프롬프트(2891 중 1152) | 웜 91.8ms · 콜드 237.6ms [확인 probe] · 로그 recall 구간 p50 154 · p90 669ms [확인] |
| b4 | 훅 입력 JSON 파싱: _common.py:33(`Ctx`) + prompt-dispatch.py:133(`_dedupe_session`) / tool: Ctx + log_bash_command:27 + block_dangerous_bash:167 + block_visible_windows:239 + korean_report_drift:32 + tool-dispatch.py:1040·1047 | 같은 stdin payload | 프롬프트 2회 · Bash pre 4회(Ctx·visible_windows·dangerous·log_bash) · Bash post 4회(Ctx·:1040·:1047·drift) · 위험어 명령 +3(approval_gate_detect:63·763·810) | 매번 | payload 크기 분포 [미측정] — post 는 tool_response(Bash 출력) 포함이라 커짐 [추정] |
| b5 | prompt/detect_deflection.py:59 + :70 (`read_lines(history)` 2번) + :61 재작성 | `logs/user-prompt-history.log` | 2회 읽기 + 30줄 초과 시 전체 재작성 | 매 프롬프트 | 소형 |
| b6 | prompt/detect_repeat_request.py:52 + :64 (`read_lines(hist)`) + :66 재작성 | `state/prompt-history` | 2회 읽기 + 재작성 | 매 프롬프트 | 소형 |
| b7 | tool/session_write_guard.py:90(`_load`) pre 1회 + post 1회 (+ `_save` 각 1회) | `state/session-writes.json` (58KB) | Edit/Write 1건에 읽기 2·쓰기 2 (서로 다른 이벤트) | 매 Edit/Write | 20ms p50(pre) [확인 log] |
| b8 | prompt/update_notice.py:168 + :202 | `state/update-notice.json` | 2회 (사전 확인 + 잠금 안 재확인) | Stop · 새 Claude 버전이 있을 때만 | 드묾 |
| b9 | prompt/inject_experience.py:47 + lookup_history.py:51-98 | `orca.db problem_solutions` | **같은 프롬프트에서 두 모듈이 각자 연결·조회 + 각자 `hit_count` UPDATE(2 연결·2 쓰기)** [확인 코드] | 매 프롬프트 (lookup_history 는 키워드가 있을 때) | lookup_history p50 86 · p90 195ms · inject_experience p50 8 · p90 96ms [확인 log] |
| b10 | prompt/surface_log_errors.py:79-86 + 이후 :149 | `logs/*.log` 전부 mtime 확인 + 24h 안 바뀐 것 꼬리 500줄 정규식 + `log-errors-seen.json` | 매 프롬프트 같은 로그를 같은 방식으로 다시 훑음 (변경 없어도) | 매 프롬프트 | 64~75ms · open 19회 [확인 probe] · 로그 p50 77ms [확인] |

(참고) **원장 전체 읽기 후 같은 프롬프트에서 다시 읽기**(b1)는 `box` 에 이미 방금 등록한 entry 가 있는데도 :691 에서 파일을 다시 연다 [확인:ledger_auto_register.py:687-695 · box 에 request_id 만 저장].

### (c) subprocess 로 git 호출 (총 9 지점군 + 스크립트 안 git 3)

| # | 파일:줄 | 명령 | 조건 | 빈도·비용 |
|---|---|---|---|---|
| c1 | tool/session_write_guard.py:155 | `git -C <루트> status --porcelain=v1 -- <파일>` | **매 Edit/Write pre** | hook 전체 p50 20ms · p90 34ms [확인 log] (git 기동 포함) |
| c2 | tool/decision_commit_link.py:63 | `git log -1 --format=%H %ct` | post Bash 중 `git commit` 명령일 때만 | 커밋당 1회 (hook 전체 p50 9.7ms 는 대부분 무관 명령 판정) |
| c3 | prompt/inject_compact_reminder.py:187 | `git status --porcelain` ×최대 6 저장소 | 컨텍스트 ≥75% 일 때만 + 60초 캐시(`clear-safe-cache.json`) | 조건부 |
| c4 | prompt/update_notice.py:144 | `git status --porcelain --untracked-files=normal` | Stop · 새 버전 알림 후보일 때만 | 드묾 |
| c5 | tool/approval_gate_detect.py:356,360,376,587,702,721,723,738,902 | `rev-parse HEAD:`·`--is-inside-work-tree`·`symbolic-ref`·`remote -v`·`for-each-ref`·`--show-toplevel` | 위험어 명령(push 계열)만 | 명령당 2~5회 · 위험어 명령 pre p90 67ms [확인 log] |
| c6 | tool-dispatch.py:322-343 Spawn → `.claude/hooks/secret-scan.sh` · `plugins/sec_scan/hooks/pre-commit-secrets.sh` · `.claude/hooks/pre-commit-full-check.sh`(안에서 `git rev-parse`·`git diff --cached --name-only` 등) | bash 3개 + git | **`git commit/push` 마다** | spawn 중앙값 0.98s·0.96s·2.29s · 3개 동시 이벤트 20건 평균 pre 2.6s [확인 hook-resource] |
| c7 | `.claude/hooks/stop-six-guards.sh:26,27,29,115,116` | `rev-parse HEAD`×2 · `diff HEAD` · `ls-files --others`+`xargs md5sum` · `diff HEAD --name-only` | **매 Stop** | Stop 동기 p50: six-guards 866ms · standing-gate 856ms · ledger-gate 1,987ms → 합 p50 2.03s · p90 3.8s · 346회 [확인 log] |
| c8 | scripts/suggest-command-from-context.py:90 | `git status --porcelain` | 5분 TTL 캐시 만료 시만 | 프롬프트 p50 87ms(캐시 적중 경로 포함) · 원인 분해 [미측정] |
| c9 | scripts/lib `auto_goal_from_prompt`·request-ledger gate 이후 | 미확인 | — | **[미측정]** (읽지 못함) |

### (d) 임시 파일(tmp)/원자적 교체/mktemp·삭제 (총 12 지점군)

| # | 파일:줄 | 무엇 | 조건 | 비고 |
|---|---|---|---|---|
| d1 | prompt-dispatch.py:158-161 | `<sid>.json.<pid>.tmp` 쓰기 → `os.replace` (중복 문단 해시) | 매 프롬프트(출력 있을 때) | 16개 세션 파일 · 소형 [확인] |
| d2 | request-ledger.py:361-380 `_atomic_write` ×2 | `request-ledger.json.<pid>.tmp` + `prev.json.<pid>.tmp` 각 fsync 후 replace | 원장 저장마다(등록·완료·보류 등) | 912KB ×2 · fsync 2회 [확인 코드] · 구간 시간은 표본 1건뿐이라 [미측정] |
| d3 | tool/session_write_guard.py:108-110 | `session-writes.json.<pid>.tmp` + replace | Edit/Write pre·post 각 1~2회 | 58KB |
| d4 | tool/track_agent_dispatch.py:101-104 | `active-agents.json.tmp` + replace | Agent pre·post·sub | 로그상 7+7+18건 · 소수 |
| d5 | tool-dispatch.py:293-296 | `hook-code-id.json.<pid>.tmp` + replace | 훅 코드가 바뀐 첫 호출 1회 | 드묾 (평상시는 읽기만) |
| d6 | prompt/update_notice.py:113-115,176-178 | `claude-installed-version.json.tmp` · `update-notice.json.tmp` | 새 버전 알림 때만 | 드묾 |
| d7 | `.claude/hooks/stop-standing-gate.sh:11,20` | `mktemp` ×2 + `rm -f` ×4 | **매 Stop** | [확인 grep] |
| d8 | `.claude/hooks/stop-six-guards.sh:38` | `six-guards-golden.txt.tmp.$$` + `mv` | 골든 캐시 갱신 때(지문 바뀜) | 조건부 |
| d9 | tool/post_write_pycheck.py (py_compile) | `__pycache__/*.pyc` 쓰기 (검사 부산물) | `.py` Edit/Write post 마다 | 의도치 않은 쓰기 부작용 [확인:코드 `py_compile.compile`] |
| d10 | tool/periodic_snapshot.py:57-70 | `.periodic-snapshot.running` O_EXCL 생성/삭제 | 5분마다 1회 | 정상 |
| d11 | prompt/detect_deflection.py:61 · detect_repeat_request.py:66 · periodic_rules_reminder.py:66 | **tmp 없이 직접 덮어쓰기**(truncate 후 쓰기, 비원자적) | 매 프롬프트 | 동시 세션이면 읽다가 잘린 파일을 읽을 수 있음 [추정] |
| d12 | prompt/user_prompt_auto_planner.py:116-123 · _common.py `has_jq` 캐시 | `rag-last.json.tmp` · `tool-dispatch-env.json` | 환경변수 `ORCH_RAG_RECALL=1` 일 때 / PATH 해시가 바뀔 때만 | 평상시 미실행 |

(참고) orca.db 는 **WAL 모드**(journal_mode=wal · synchronous=2) [확인 probe] → 커밋마다 롤백 저널 파일이 생기고 지워지는 비용은 없음. 다만 `lookup_history`·`inject_experience`·`log-decision`·`log-activation` 이 매 프롬프트 별도 연결로 쓰므로 연결 수 = (b9)+(log-decision)+(log-activation)+(save_user_prompt→conversation_logger) 약 5개 [확인 코드].

### 범주별 지점 수 요약

| 범주 | 지점군 | 개별 호출 지점(파일:줄 단위) |
|---|---|---|
| (a) 없는/반복 확인 | 16 | 약 42 |
| (b) 같은 파일 2회 이상 읽기 | 10 | 약 24 |
| (c) git subprocess | 9 | 약 24 (+ 셸 스크립트 안 git 약 12) |
| (d) 임시 파일/원자적 교체/삭제 | 12 | 약 20 |

(줄 수 합산은 grep 결과 기반의 근사치이며 [추정]. 지점군 수는 이 표의 행 수 [확인].)

## 2. 실측 (1회성 · 운영 상태 무변경)

방법: (1) 기존 로그 읽기 전용 집계 — `prompt-dispatch.log` 2,891건 · `hook-resource.jsonl` 2,336건 · `tool-dispatch.log` Stop 346건. (2) `sys.addaudithook`(open·scandir·glob·sqlite3·Popen 이벤트) 를 건 일회성 스크립트(스크래치 폴더 · 저장소 밖)로, **운영 파일에 쓰지 않는 순수 읽기 함수만** 직접 호출.

### 2-1. 로그 집계 [확인]

| 구간 | n | p50 | p90 | p99 | 합계 |
|---|---|---|---|---|---|
| 프롬프트 전체(`prompt-dispatch.log`) | 2,891 | 832ms | 2,744ms | 9,334ms | (평균 1,790ms 는 최대 1,320초짜리 이상치 1건이 끌어올림 — 절전·중단 추정) |
| suggest-command-from-context | 2,884 | 87 | 255 | 717 | 이상치 제외 약 250초 |
| ledger-auto-register | 2,886 | 32 | 689 | 2,852 | 718초 (최대 6.3초) |
| user-prompt-auto-planner | 2,891 | 51 | 448 | 2,053 | 598초 (트리거 1,152건) |
| surface-log-errors | 2,881 | 77 | 288 | 1,049 | 373초 |
| lookup-history | 2,888 | 86 | 195 | 519 | 288초 |
| usage-offload-notice | 2,881 | 40 | 126 | 441 | 202초 |
| save-user-prompt | 2,891 | 26 | 52 | 298 | 187초 |
| aggregate-rule-adherence | 2,888 | 3 | 145 | 649 | 186초 (TTL 10분 갱신 때만 큼) |
| collab-notice | 2,881 | 43 | 117 | 475 | 186초 |

auto-planner 내부(누적 mark 를 구간 차이로 환산, 같은 줄에 모두 있는 경우):

| 구간 | n | p50 | p90 | 합계 |
|---|---|---|---|---|
| recall(recall-memory) | 1,152 | 154ms | 669 | 328초 |
| log-activation(DB 쓰기) | 1,152 | 27 | 57 | 86초 (최대 9초) |
| log-decision(DB 쓰기) | 1,147 | 24 | 121 | 60초 (최대 5.4초) |
| rule-recall | 642 | 31 | 92 | 30초 |
| classify | 1,152 | 11 | 38 | 24초 |

도구 호출 (`hook-resource.jsonl`):

| 이벤트 | n | p50 | p90 | 합계 |
|---|---|---|---|---|
| post Bash | 662 | 96ms | 230 | 192초 (spawn 3건이 60초 상한에 걸린 것 포함) |
| pre Bash | 756 | 95ms | 294 | 160초 |
| post Write | 88 | 517 | 737 | 48초 (check-js-syntax p50 275ms 가 대부분) |
| pre PowerShell | 721 | 43 | 54 | 33초 |
| Stop 동기 3개 합 | 346 | 2,028 | 3,808 | ≈700초 |

디스패처 자체 오버헤드(총 시간 − 훅 합): pre Bash 중앙값 ≈13ms · post Bash ≈15ms [확인].

### 2-2. addaudithook 실측 (읽기 전용 함수 직접 호출) [확인]

| 함수 | 시간 | open 호출 | 비고 |
|---|---|---|---|
| surface_log_errors._scan | 64.4ms(1회째) · 75.5ms(2회째) | 19 | scandir 1 · glob 1 · 변경이 없어도 매번 동일 비용 |
| recall-memory.recall | 237.6ms(콜드) · 91.8ms(웜) | **208 (파일 120개 · 88개가 2회)** | scandir 2 · sqlite 1 |
| request-ledger `_load` | 24.4ms | 1 | 원장 912KB |
| request-ledger `_collab_max_id` | 24.4ms | **51** | requests/*.md 머리 49개 + state.json |
| independent_approvals | 7.9ms → 0.1ms(프로세스 캐시) | 1 | `.ai-collab/state.json` 493KB |
| inject_experience._find_experiences | 20.2ms | 1 (+pyc 1) | 171행 전체 SELECT 후 파이썬 필터 · sqlite 1 |
| periodic._session_id | 1.0ms | 0 | **결과 "unknown"** (세션 구분 불가) |
| standing-requirements `_turn_assistant_texts` | 13.7ms | 1 | 대화 기록 93.7MB 의 끝 1MB 만 읽음 (이번 턴 전체 역파싱) |
| ledger `_classify`·`_approval_basis` | 0.3 · 0.1ms | 0 | 순수 판정은 무시 가능 |
| tool 모듈 17개 import 합 | 25.1ms | — | 가장 큰 것: block_visible_windows·decision_commit_link 3.6ms · 매 호출 `exec_module` 로 새로 적재 |
| scripts import | classify 5.4 · recall-memory 5.2 · log-decision 13.7 · lookup-rule 2.1ms | — | |

### 2-3. 대화 기록 전체 읽기 비용 (최대 발견) [확인 — 읽기 전용 동일 루프 재현]

`ledger_auto_register.run()` 이 **모든 사용자 프롬프트**에서 `_scheduled_prompt` → `user_approval.scheduled_by_agent(prompt, transcript)` 를 부른다 (ledger_auto_register.py:651 · :69-79). 그 함수(user_approval.py:116-130)는 **대화 기록 파일을 처음부터 끝까지 줄 단위로 읽고**(+ `subagents/**/*.jsonl` 재귀 glob) 각 줄에서 `"tool_use"` 부분 문자열만 검사한다. 예약 도구 호출이 없어도 전체를 읽는다. 같은 루프를 읽기 전용으로 재현(판정 결과만 버림 · 훅 모듈은 승인 위조 경로 차단 때문에 import 하지 않음):

| 대화 기록 크기 | 줄 수 | 시간 |
|---|---|---|
| 1.6MB | 308 | 16ms |
| 8.6MB (중앙값) | 3,483 | 107ms |
| 58.9MB | 23,985 | 644ms |
| 93.9MB (현재 세션급) | 46,666 | 705ms |
| 최대 312MB (이 프로젝트 폴더) | — | [미측정 · 선형이면 약 2초대 추정] |

대화 기록 15개 중앙값 8.6MB. ledger-auto-register 로그의 p50 32ms ↔ p90 689ms 격차와 크기 분포가 맞아 보이나, **로그 한 줄과 특정 세션 크기의 1:1 대응은 하지 않았다 [추정]**.

### 2-4. 못 한 것 [미측정]

- 운영 원장·state 에 쓰는 경로 전부 (`ledger registration` 쓰기 구간 · `lookup_history` UPDATE · `log-decision` · `log-activation` · `inject_compact_reminder` 밴드 파일 · `save_user_prompt`) — 실행하지 않음. 로그 표본이 있는 것(`ledger-write` n=1 등)은 표본 부족으로 분포 [미측정].
- Stop 동기 3개의 **내부 구간** (특히 `request-ledger.py gate` p50 1,987ms 의 원인) — 총 시간만 [확인], 원인 분해 못 함.
- 훅 입력 payload 크기 분포 (b4 의 파싱 4회 비용).
- 프로세스 수준 `os.stat` 호출 수 — Python 감사 이벤트에 stat 가 없어 존재 확인 횟수는 **정적 줄 수**로만 [추정].
- 가벼운 실측 중 승인 게이트가 **한 번 차단**됨: 훅 모듈 `user_approval` 을 직접 import 하는 명령이 «사용자 프롬프트 훅 직접 실행 — 승인 위조 경로»로 분류되어 `appr-58668bd16a70` 대기 요청이 1건 생성됨. 승인하지 않았고 우회하지 않음 (같은 루프를 모듈 import 없이 재현). 사용자 /approve·/reject 불필요 — 만료되거나 `withdraw` 대상.

## 3. 개선 후보 (구현 안 함 · 기대 이득·위험만)

| # | 후보 | 기대 이득 | 위험 |
|---|---|---|---|
| R1 | `scheduled_by_agent` 대화 기록 전체 읽기 → **증분 읽기**(마지막 읽은 오프셋·크기 저장) 또는 «예약 도구가 쓴 프롬프트 집합» 을 한 번만 만들어 (transcript, size) 키로 캐시. 원장 경로는 읽기 실패=등록(fail-open)이라 캐시가 틀려도 안전한 쪽 | 프롬프트당 중앙 107ms · 큰 세션 650~700ms 절감 [확인:루프 재현] | 승인 경로는 fail-closed(user_approval.py:131-132) 라 캐시 신선도 규칙 필요 — **원장 호출부만 먼저**, 승인 호출부는 그대로 두면 위험 낮음 |
| R2 | recall-memory `_validity_tools` + `_recall_long_term` 이 같은 `.md` 를 2번 읽음 → 한 번 읽어 frontmatter+본문 보관 (또는 폴더 mtime 키 캐시) | 웜 92ms → 수십 ms 예상 · 트리거 프롬프트 1,152건×수십 ms [추정] | 낮음 (읽기 전용 · 결과 동일 검증 가능) |
| R3 | surface_log_errors `_scan` 을 **로그별 (mtime,size) 변경 시에만** 재스캔 (이전 결과 캐시) | 프롬프트당 64~75ms → 변경 없을 때 ≈2ms [추정] · 합계 373초분 | 낮음~중간 — «새 오류만 알림» 판정이 캐시 키(파일 변경)와 어긋나지 않게 시험 필요 |
| R4 | Stop 동기 3개(ledger-gate python · six-guards bash+git×5 · standing-gate bash+mktemp×2)를 디스패처 안 in-process 호출 또는 최소 1개 프로세스로 | Stop p50 2.03s → 프로세스 기동(≈0.5s/개) 절감 몫 [추정 · docstring 근거] · 346회 | 중간 — 필수 게이트라 정확히 같은 판정 필요 (REQUIRED_STOP) · gate 내부를 먼저 분해해야 함 [미측정] |
| R5 | 원장 등록의 재읽기 제거: ledger_auto_register.py:691 은 `box` 정보로 대체 · `_save` 의 «before» 파싱과 `json.loads(body)` 왕복은 정책상 필요한지 재검토 · `_collab_max_id` 의 49개 md 머리 읽기는 requests 폴더 mtime 키 캐시 | 등록당 ≈24ms(:691 제거만) ~ 70ms+ [추정] | **높음** (원장 무결성·prev.json 복구 설계) — :691 재읽기 제거만 낮은 위험 |
| R6 | 프롬프트·도구 입력 JSON 을 `ctx.payload` 로 일원화 (b4) — `json.loads(ctx.raw)` 재호출 제거 | Bash pre 3회·post 3회 파싱 감소. payload 크기에 비례 [미측정] | 낮음 (동작 동일 · fail-closed 훅은 기존 예외 처리 유지) |
| R7 | `lookup_history` ↔ `inject_experience` 가 같은 테이블을 각자 조회·UPDATE → 한 곳에서 1회 조회하고 `hit_count` 갱신 1회로 | 연결 1·UPDATE 1 감소 · lookup_history p50 86ms 중 LIKE 풀스캔(20,305행) 몫 | 중간 — 두 훅 출력 문구가 다름 · 순서 보존 필요 |
| R8 | 단순 정리: scope_lock 비활성이면 import 생략(설정 파일 mtime 캐시), periodic_rules_reminder 세션 id 를 payload `session_id` 로(세션 구분 정상화), `failure-circuit.json` 이 «빈 상태»면 성공 경로 단축, `has_plugins()` 결과를 ctx 에 1회 캐시 | 각 수 ms · 정확도 개선(a6) | 낮음 |

결론: **정적 전수는 완료**(4개 범주 모두 표로 확정). 단 gate 내부·payload 크기·쓰기 구간 분포는 [미측정] 이라 «전부 측정 완료» 가 아니라 «정적 전수 + 읽기 전용 실측 완료, 쓰기 경로·gate 내부는 미측정» 으로 닫는 것이 정직하다.
