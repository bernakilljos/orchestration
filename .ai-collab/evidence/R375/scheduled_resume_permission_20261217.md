# 예약 재개·권한 차단 — P0 첫 산출 (URGENT-SCHEDULED-RESUME-PERMISSION-20261217)

- 작성: 2026-12-17 · 기준 HEAD `e5923a79` (지시문이 인용한 7개 파일 blob 은 이 HEAD 에서도 같은 값)
- 범위: ① 공식 문서 대조 ② 지시문 2절 소스 주장 판정 ③ 차단 계층별 기록 위치·누락 ④ 기존 자산 재사용표 ⑤ 관측 슬라이스(구현·시험) ⑥ 예약 재개 계약 매핑(설계만)
- 하지 않은 것: `.claude/settings.json` 변경(등록) · 예약 작업 등록 · 다른 프로젝트 현장 조사(**미실시**) · 실제 provider 거부 재현 · commit/push
- 표기: [확인] 이번에 직접 관측 · [추정] 근거 있는 가설 · [미확인] 확인 못 함 · UNKNOWN 문서·실측 어디에도 없음
- 사건은 비식별로만 적는다 (소비 프로젝트 A · 사용자 지정 재개 시각 T · 시험 DB 초기화 단계).

## 1. 공식 문서 대조 (조회일 2026-12-17 · 본문 읽음)

출처: `https://code.claude.com/docs/en/hooks` · `/permissions` · `/scheduled-tasks`. 이 PC 설치 버전 [확인]: `claude --version` → `2.1.348 (Claude Code)`.

### 1.1 이벤트 지원표

| 이벤트 | 발생 조건 (문서 인용) | 입력 필드 (공통 필드 외) | 훅이 할 수 있는 것 | 문서의 버전 조건 | 설치본 2.1.348 |
|---|---|---|---|---|---|
| `PermissionDenied` | "Runs when the auto mode classifier denies a tool call. That includes a denial with no verdict…" / "The hook doesn't run when you deny a permission dialog, when a `PreToolUse` hook blocks a call, or when a `deny` rule matches." | `tool_name`, `tool_input`, `tool_use_id`, `reason` (예시 `permission_mode: "auto"`) | `hookSpecificOutput.retry: true` 로 «다시 시도해도 됨» 을 모델에 알림(거부 자체는 안 뒤집힘). "Exit code and stderr are ignored because the denial already occurred." | 이벤트 자체의 최소 버전 표기 없음 → **UNKNOWN** | 실행 파일에 문자열 `PermissionDenied` 존재 [확인] · 실제 발화는 [미확인] |
| `PermissionRequest` | "Runs when Claude Code is about to ask you for permission to use a tool." / "…run only when Claude Code is about to ask you for permission, or when it would otherwise auto-deny a call that can't prompt." | `tool_name`, `tool_input` ("but without `tool_use_id`"), 선택 `permission_suggestions` | `decision.behavior` allow/deny · `updatedInput` · `updatedPermissions`. "Claude Code doesn't read exit code 2 as a decision on this event." | 이벤트 최소 버전 표기 없음 → **UNKNOWN** (auto mode 에서 skill·command·subagent 훅의 allow 무시는 v2.1.345+) | 문자열 존재 [확인] · 발화 [미확인] |
| `Notification` (`permission_prompt`) | "Claude needs you to approve a tool use…, and the prompt has waited about six seconds" | `message`, 선택 `title`, `notification_type` (예시에 `permission_mode`·`tool_use_id` 없음) | "Notification hooks can't block or modify notifications." "Exit code and stderr are ignored" | canUseTool 호스트(데스크톱·VS Code)에서는 v2.1.233 이전엔 미발생 · 샌드박스 네트워크 요청은 v2.1.246+ | 2.1.348 ≥ 2.1.246 → 조건 충족 [확인: 버전 비교] · 발화 [미확인] |
| `PostToolUseFailure` | "Runs when a tool that started executing fails…" / "Permission denials fire `PreToolUse` but not this event; see PermissionDenied." | `tool_name`, `tool_input`, `tool_use_id`, `error`, 선택 `is_interrupt`, `duration_ms` | `additionalContext` 추가만. exit 2 = "Shows stderr to Claude; the tool already failed" | 표기 없음 → UNKNOWN | 이미 등록·동작 중(Bash) [확인] |

공통 입력 필드(문서 표): `session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`(v2.1.257+), `permission_mode`("Not all events receive this field"), `effort`, `hook_event_name`.
명령 훅 기본 시간 제한: "a `command`, `http`, or `mcp_tool` hook can run for 600 seconds".

`reason` 형식(문서): 분류기 판정은 대괄호 안 정책 이름(예 `[Destructive or Unwanted Actions]`) · 판정 없음은 `Auto mode could not evaluate this action and is blocking it for safety` 로 시작 · 분류기 불가는 `Classifier unavailable`. 이 세 형식만 분류에 쓰고 그 밖은 `unknown`.

### 1.2 권한 문서에서 설계에 영향을 주는 것

- 권한 모드: `default`(=Manual) · `acceptEdits` · `plan` · `auto` · `dontAsk` · `bypassPermissions`. `auto` = "a background classifier checks that they align with your request".
- "PreToolUse hook decisions don't bypass permission rules… a matching deny rule blocks the call" — 훅으로 거부를 뒤집는 경로는 설계에서 제외.
- **결론**: 훅으로 관측되는 것은 «auto mode 분류기 거부» 뿐이다. 사용자가 승인 창에서 거부한 것 · deny 규칙 · `dontAsk` 자동 거부는 문서상 `PermissionDenied` 가 오지 않는다 → 훅만으로는 **관측 불가**(UNKNOWN 으로 남김 · 성공으로 보지 않음).

### 1.3 예약 문서에서 설계에 영향을 주는 것

| 문서 문장 | 뜻 |
|---|---|
| "A scheduled prompt fires between your turns, not while Claude is mid-response. If Claude is busy when a task comes due, the prompt waits until the current turn ends." | 예약 시각 ≠ 실행 시작 |
| "A one-shot task scheduled for `:00` or `:30` runs up to 90 seconds early." | 정각·30분 일회성 예약은 최대 90초 이르게 — 사건의 «T 지정 → next run T−1분» 표시와 **모순되지 않음** [추정: 원본 기록 미확인] |
| "Tasks only fire while Claude Code is running and idle." / "No catch-up for missed fires." | 세션 예약은 best-effort · 놓친 실행 보충 없음 |
| 비교표 "Permission prompts — Inherits from session" | 예약 프롬프트도 그 세션의 권한 모드·분류기를 그대로 탄다 → 예약이 승인을 대신하지 않음 |
| "Next run times in these rows require Claude Code v2.1.299 or later." / 반복 예약 만료 30일(v2.1.330 전 7일) | 2.1.348 은 둘 다 해당 |
| `CronCreate`·`CronList`·`CronDelete` · 세션당 50개 · `CLAUDE_CODE_DISABLE_CRON=1` | 예약 목록의 정본은 provider 도구 (kit 가 따로 스케줄러를 만들 이유 없음) |

## 2. 지시문 2절 소스 주장 판정 (현재 판 대조)

| 주장 | 판정 | 근거 |
|---|---|---|
| settings.json blob `228e96b4…` · hooks 에 PermissionDenied·PermissionRequest·Notification 키 없음 | **사실** | 현재 blob 동일. hooks 키 = SessionStart·UserPromptSubmit·Stop·PreToolUse·PostToolUse·PostToolUseFailure·PreCompact·SessionEnd·PostCompact·SubagentStart·SubagentStop·FileChanged |
| 283~300 = Bash 실패 훅·outbox | **사실** | 283 `"PostToolUseFailure"` · matcher `Bash` · hook-worker-failure.sh / outbox-write.sh PostToolUseFailure / on_error.sh (각 timeout 10) |
| 다른 설정 층에 해당 훅이 있는지는 대조 필요 | **대조함 → 없음** | 프로젝트 settings.local.json · 사용자 설정(설정 폴더 2곳) 모두 hooks 키 없음 · `plugins/*/hooks/hooks.json` 0개 [확인: 이 PC] |
| tool-dispatch.py blob `48d86882…` 851~856 = post 성공 또는 pre rc 2 차단 trace | **사실** (수정 전 판) | `if event == "post" or (event == "pre" and rc == 2)` → `trace_emit("tool", status="success"|"blocked")`. 이번 수정으로 줄 번호는 뒤로 밀림 |
| auto-save-next-actions.py `6cf518f9…` 585 resume_text · 672~684 BLOCKED goal 제외 | **사실** | 585 `def resume_text` · 673 `active = [… != "BLOCKED"]` · 682 «BLOCKED goal N 건 — … 자동 재개 대상 아님» |
| resume-last-24h.py `99e56563…` 171~238 SessionStart 요약 | **사실** | 171 `def main()` 6개 절 합성 · next-actions 는 정본 writer 로 읽음 |
| supervisor.py `10c934b9…` 34~49 상태 · 192~ scheduler/blocked skip · 456~ lease · 1084 execute_goal | **사실** | 34 `VALID_STATES` · 192 `advance_all_pending(trigger_source)` · 456 `_try_claim_goal(lease_s)` · 1084 `execute_goal` |
| self_healing.py `72fa1f92…` 149 permission · 185~206 failure_policy · 551/623 event queue | **사실** | 149 `PermissionError|Permission denied → permission` · 188 «권한 문제 — 우회하지 않고 보류» · 551 `enqueue_failure_event` · 623 `process_events` |
| failure_circuit.py `8cc28ad2…` 84 classify · 108 fingerprint · 243 bounded retry | **사실** (수정 전 판) | 이번 수정으로 +45줄 (classify 84 그대로 · fingerprint 153 · try_bounded_retry 288) |
| trace.py `3b2f0735…` 245 statuses · 252 mask | **사실** | 245 `_STATUSES` · 252 `_mask` |
| outbox-write.sh `f81cedf1…` plugin 없으면 no-op · Notion/Slack · PostToolUseFailure critical | **사실** | `[ -d plugins ] || exit 0` · PostToolUseFailure 면 Slack 큐(danger) · webhook 없으면 큐만 |
| auto-register-scheduled-tasks.sh `241d92e8…` = 공식 기능 갱신 예약 중심 | **사실** | register-official-features-task.ps1 등록용 · 사용자 지정 시각 개발 재개와 무관 |
| auto-dev-wrapper.bat `acb2d7cd…` 자원 cap/lock · exit 0 skip · 권한 건너뛰기 옵션 존재 | **사실** | 27~30 cap 0 → `exit /b 0` · 36~40 lock → `exit /b 0` · 48 줄에 해당 옵션. 실제 예약 등록·소비 여부는 **UNKNOWN**(이번에 조회 안 함) · 이 래퍼로 거부된 작업을 돌리는 것은 금지 대상 |
| «현재 root 설정만으로 auto classifier 거부 직접 수집 보장 못 함» | **사실** | PermissionDenied 미등록 + PostToolUseFailure 는 문서상 권한 거부에 오지 않음 |

추가로 확인된 것 (지시문에 없던 사실):
- 프로젝트 `permissions.defaultMode` = `bypassPermissions` [확인]. 이 모드에서는 분류기가 돌지 않으므로 `PermissionDenied` 는 세션이 **auto mode 일 때만** 온다. 등록해도 다른 모드에서는 0건이 정상이며 «0건 = 거부 없음» 이 아니다.
- `PostToolUseFailure` matcher 가 `Bash` 뿐 → PowerShell·MCP·Edit 실행 실패는 실패 훅 3종에 안 온다 (누락 경로 · 이번 범위 밖 · 제안만).
- 실제 사건 trace: 이 저장소에는 소비 프로젝트 A 의 기록이 없다 → 사건 원본(예약 발화·첫 도구·거부 원문)은 **UNKNOWN**. 최초 지연 원인·추가 지시와 이후 실행의 인과도 UNKNOWN.

## 3. 차단 계층별 — 지금 어디에 기록되고 어디서 빠지나

| 계층 | 훅 신호 (문서) | 수정 전 기록 | 수정 전 누락 | 이번 슬라이스 뒤 |
|---|---|---|---|---|
| 자체 훅 차단 (PreToolUse rc 2) | PreToolUse 자체 | `tool-dispatch.log`(훅별 ms) · `hook-resource.jsonl` outcome=block · `trace_events` status=blocked(요청 추적번호 있을 때만) · stderr 사유가 모델에 전달 | 추적번호 없으면 사건 단위 기록 없음 | `permission-blocks.jsonl` 에 layer=`self_hook` · status=`BLOCKED_HOOK` (등록 불필요 · 이미 동작) |
| provider 거부 (auto mode 분류기) | `PermissionDenied` | **없음** (PreToolUse 통과 기록만 남고 그 뒤가 비어 «성공도 실패도 아닌 공백») | 전부 | `observe` 가 layer=`provider_classifier` · status=`BLOCKED_PERMISSION` 기록 + 이어서 할 일 1줄 — **settings 등록 후에만** |
| 승인 창 대기 | `PermissionRequest` · `Notification`(permission_prompt · 약 6초 뒤) | 없음 | 전부 | `observe` 가 status=`PENDING_PERMISSION` 기록(등록 시) |
| 사용자 거부 (승인 창에서 거부) | 문서상 전용 훅 없음 | 없음 | 전부 | **관측 불가 → UNKNOWN** (PermissionRequest 를 등록하면 «대기 시작» 만 보이고 결과는 PostToolUse 유무로 추정만) |
| deny 규칙 · dontAsk 자동 거부 | 문서상 PermissionDenied 안 옴 | 없음 | 전부 | 관측 불가 → UNKNOWN |
| OS·DB·도구 실행 오류 (실행은 됨) | `PostToolUseFailure` | Bash 만: hook-worker-failure.sh · outbox(Slack 큐) · on_error.sh | Bash 외 도구 · 사건 묶기 없음 | 변경 없음 (기존 `failure_circuit.classify` 가 `permission` 등으로 분류 — provider 거부와 다른 경로로 유지) |
| 훅 미지원 버전·훅 실패 | — | — | — | 기록 없음 = UNKNOWN (성공 아님) · 시간 초과는 `tool-dispatch.log` 에 TIMEOUT 1줄 |

실측 1건 [확인]: 수정 반영 뒤 다른 세션의 실제 자체 훅 차단(approval-gate-detect)이 `.claude/logs/permission-blocks.jsonl` 에 `self_hook / BLOCKED_HOOK` 으로 남았다 (17:53 · 합성 아님).

## 4. 기존 자산 재사용표

| 필요 | 재사용한 기존 자산 | 새로 만든 것 |
|---|---|---|
| 훅 진입점 | `tool-dispatch.py` (모드 1개 추가 `observe`) | 새 훅 파일·새 프로세스 없음 |
| 비밀 가림 | `trace._mask` → `lib/redact.py` 정본 | 없음 |
| 요청 추적 연결 | `trace.emit` (kind=`permission`) · `_STATUSES` 에 값 2개 추가 | `blocked_permission` · `pending_permission` |
| 실패 분류 | `failure_circuit` 모듈에 순수 함수 1개 | `classify_permission` (기존 `classify` 는 손대지 않음) |
| 로그 | `_common.write_dispatch_log` → `tool-dispatch.log` | append 기록 1개 `.claude/logs/permission-blocks.jsonl` (5MB 넘으면 .1) |
| 사용자 표시 | `auto-save-next-actions.py manual-add` (이어서 할 일의 유일한 writer · 의도 보류·멱등 내장) → SessionStart `resume-last-24h` 가 주입 | 없음 (직접 파일 쓰기 X) |
| 같은 사건 묶기 | — | 표식 파일 `.claude/state/permission-blocks.d/<key>.json` (O_EXCL · 잠금 없음 · 24시간) |
| 재시도 정책 | `self_healing.failure_policy` 의 permission = hold «우회하지 않고 보류» 와 같은 방향 | 관측 코드는 재시도·실행을 하지 않음 |
| 외부 알림 | `outbox-write.sh` (Slack/Notion 큐) — **이번엔 연결 안 함** (외부 전송 경로 확대 금지) | 없음 |
| DB·상주 프로세스·스케줄러 | — | 없음 |

## 5. 관측 슬라이스 (구현)

바꾼 파일 3개 · 새 시험 1개.

| 파일 | 함수·상수 | 하는 일 |
|---|---|---|
| `.claude/scripts/lib/failure_circuit.py` | `classify_permission(payload)` · `BLOCKED_PERMISSION` · `BLOCKED_HOOK` · `PENDING_PERMISSION` · `LAYER_*` | 훅 입력 → 계층·상태·사유 분류 (순수 함수). PostToolUseFailure 는 대상 아님(None) |
| `.claude/scripts/lib/trace.py` | `permission_record` · `record_permission_event(rec, root, mark)` · `permission_incidents` · `_STATUSES` 2개 추가 | 한 줄 만들기(가림·지문) · append + 첫 사건 판정 + trace 연결 · 사건별 묶음 읽기 |
| `.claude/hooks/tool-dispatch.py` | `_observe_main` · `_observe_work` · `_observe_notify` · `_observe_line` · `_observe_self_block` · `OBSERVE_BUDGET_SEC` · `main()` 에 `observe` 분기와 pre rc 2 기록 1줄 | 진입점 · 기록 · 첫 provider 거부만 1줄 표시 · 자체 훅 차단을 같은 기록에 별도 계층으로 |

기록 한 줄: `at`(epoch) · `at_utc` · `at_local`(시간대 포함) · `event` · `layer` · `status` · `tool` · `tool_use_id` · `permission_mode` · `session` · `prompt_id` · `reason_category` · `reason_label`(가림) · `reason_fp` · `input_fp`(sha256 앞 16자) · `input_keys` · `what`(description 가림 80자) · `key`(사건).
도구 입력 원문(`command` 등)은 저장하지 않는다. 사건 키 = 세션·계층·도구·사유 분류·사유 이름·입력 지문 (시각·tool_use_id 제외 → 같은 작업 재시도가 한 사건).

불변 (시험으로 고정):
- 표준 출력 없음 → `retry`·allow·deny·`decision`·`updatedPermissions` 를 내지 않는다. 거부는 그대로다.
- 종료 코드 항상 0 · 내부 상한 2.0초(넘으면 버리고 0 · 로그 TIMEOUT) · 등록 제안 timeout 10초(기존 실패 훅과 같은 값).
- 띄우는 프로세스는 `manual-add` 하나뿐(창 없음 · 기다리지 않음) · 거부된 작업을 다시 실행하는 코드 없음 · settings·권한 모드 변경 없음.
- 거부 = `BLOCKED_PERMISSION` (trace `blocked_permission`) — success·fail·자체 훅 `blocked` 와 다른 값. 깨진 입력 = `UNKNOWN`.

실측: 합성 입력 1건 내부 처리 187ms (프로세스 기동 제외) [확인].

알려진 한계:
- 표시 줄은 «수동 작업 지시» 구역에 들어가며 자동으로 지워지지 않는다 (사건당 1줄 · 24시간 안 반복 없음). 자동 정리 여부는 본 작업자 결정.
- `PermissionRequest` 등록은 권하지 않는다 — 매 승인 창마다 python 1개(이 PC 기동 약 0.5초)가 뜨고, 결과(승인/거부)는 어차피 안 보인다.
- 등록 전에는 provider 거부가 계속 미관측이다. 등록 후 실제 발화 여부는 auto mode 세션에서 실제 거부가 났을 때만 확인된다 (의도적으로 거부를 유발하는 실험은 하지 않음).

### 5.1 settings.json 변경안 (적용하지 않음 · 등록 여부는 본 작업자 결정)

```diff
--- a/.claude/settings.json
+++ b/.claude/settings.json
@@ "hooks" 안 · "PostToolUseFailure" 블록 바로 뒤
       }
     ],
+    "PermissionDenied": [
+      {
+        "hooks": [
+          {
+            "type": "command",
+            "command": "python -X utf8 \"$CLAUDE_PROJECT_DIR/.claude/hooks/tool-dispatch.py\" observe",
+            "timeout": 10
+          }
+        ]
+      }
+    ],
+    "Notification": [
+      {
+        "matcher": "permission_prompt",
+        "hooks": [
+          {
+            "type": "command",
+            "command": "python -X utf8 \"$CLAUDE_PROJECT_DIR/.claude/hooks/tool-dispatch.py\" observe",
+            "timeout": 10
+          }
+        ]
+      }
+    ],
     "PreCompact": [
```

- `PermissionDenied` 만으로 P0 목적(provider 거부 관측)은 충족. `Notification` 블록은 선택(승인 대기 관측).
- 대상 프로젝트 전파는 settings 병합 경로를 타므로 별도 승인·전파 절차 대상 (이 문서는 승인이 아님).

## 6. 예약 재개 계약 — 기존 저장소 매핑 (설계만 · 구현 없음)

새 DB·상주 프로세스·스케줄러 없음. 예약의 정본은 provider 도구(`CronCreate`/`CronList`), kit 는 «무엇을 언제 하기로 했고 실제로 어디까지 갔나» 만 기존 저장소에 남긴다.

### 6.1 상태 매핑

| 계약 상태 | 증거가 되는 사실 | 기존 저장 위치 | 부족 |
|---|---|---|---|
| REQUESTED | 사용자 지시 원문·시각 | 원장 `request-ledger.json` 요청 행 `ts`·`ts_epoch`·`desc`·`session_id` | 없음 |
| SCHEDULED | 예약 도구 호출 성공 + provider `next run` | `trace_events` kind=tool step=CronCreate (PostToolUse 가 이미 기록) · 원장 `reservation` | `due_at`·`schedule_id`·`next_run` 을 담을 칸 → `reservation` 안 키로 (스키마 변경 없이 JSON) — 실제 `reservation` 의 현재 쓰임과 충돌 여부 **UNKNOWN** (request-ledger.py 는 다른 작업자가 수정 중이라 이번에 읽기만) |
| DUE | 시각 도달 (벽시계) | 계산값 (저장 안 함) | — |
| DISPATCHED | 예약 프롬프트가 턴으로 들어옴 | UserPromptSubmit `prompt-dispatch.py` 가 남기는 대화·원장 기록 | 예약발 프롬프트와 사용자 입력을 구분하는 필드가 훅 입력에 있는지 **UNKNOWN** (문서 미확인) |
| ACK/RUNNING | 첫 도구 호출 · 첫 «효과 있는» 단계 | `trace_events` kind=tool 첫 행(ts) · `hook-resource.jsonl` | «첫 효과 단계» 표지 없음 → trace `detail` 에 표시 1개로 충분 (설계 제안) |
| BLOCKED | 권한 거부·승인 대기·자원 | `permission-blocks.jsonl`(이번 슬라이스) · `approval_requests` · goals.status=BLOCKED+`failure_reason` · 원장 `verification=BLOCKED` | 없음 |
| VERIFIED/COMPLETED | 검증 증거 | 원장 `status`·`verification`·`evidence`·`completed_at` · goals VERIFIED | 없음 |
| FAILED | 실행 실패 | goals FAILED · `failure_circuit` 상태 · 원장 FAIL | 없음 |
| CANCELLED | 사용자 취소·더 최신 지시 | 원장 `report_mode=stop` · `CronDelete` trace | 예약 취소와 요청 취소를 잇는 키(`schedule_id`) — 위 `reservation` 제안과 같음 |
| UNKNOWN | 위 증거 없음 | — | 기록이 없으면 UNKNOWN (RUNNING·완료로 올리지 않음) |

### 6.2 시각 필드 매핑

| 필드 | 출처 | 저장 위치 |
|---|---|---|
| requested_at | 사용자 프롬프트 | 원장 `ts_epoch` |
| due_at (사용자 목표 · 시간대 포함) | 사용자 문장 해석 | 제안: 원장 `reservation.due_at` (UTC + 원 시간대) |
| provider next_run | `CronCreate`/`CronList` 출력 (v2.1.299+) | 제안: `reservation.next_run` · 근거 = trace tool 행 |
| enqueued / turn_start | 예약 프롬프트 도착 | 대화 기록 ts (UserPromptSubmit) |
| first_tool | 첫 PreToolUse | `hook-resource.jsonl` at · `trace_events` ts |
| first_effectful_step | 읽기 아닌 첫 도구 | trace 에서 유도 (별도 저장 X) |
| denied_at | PermissionDenied | `permission-blocks.jsonl` at/at_utc/at_local |
| notification_at | 표시 줄 대기열 등록 | `tool-dispatch.log` observe 줄 `notify=queued` (수신 확인은 별개) |
| approval_at | 사용자 `/approve` | `approval_requests.approved_at` |
| resume_at / finish_at | 재개 뒤 첫 도구 · 완료 | trace ts · 원장 `completed_at` |
| 실행 SHA·attempt·session/trace ID | — | trace `trace_id`·`attempt` · 원장 `session_id` · git HEAD(기록 시점) |

지연 지표(예정→첫 실행 p50/p95 등)는 위 필드가 쌓인 뒤 `trace_events` + `permission-blocks.jsonl` 로 계산 — 지금은 표본 0건이라 **미측정**.

### 6.3 예약 시 고지할 한계 (문서 근거 · 정시 보장 금지)

세션 예약은 세션이 살아 있고 idle 일 때만 · 진행 중 턴이 끝나야 · 정각/30분 일회성은 최대 90초 이르게 · 놓친 실행 보충 없음 · 권한은 세션 것을 그대로 → **예약 성공 ≠ 실행 ≠ 핵심 단계 시작 ≠ 완료**. 거부된 작업을 다른 실행 주체(새 CLI·OS 스케줄러·권한 건너뛰기 옵션 래퍼)로 돌리는 것은 우회이며 설계에서 제외.

## 7. 시험

- 새 시험: `.claude/scripts/tests/test_permission_denied_observe_20261217.py` — 40 통과 / 40 (최종 실행 · `-n 2`)
  - 정상 기록 · 비밀 가림(전 파일 검색) · 같은 사건 묶기/1회 표시/24시간 뒤 재표시 · 깨진 입력 5종 · 저장 실패 · 알림 실패 · 시간 초과(exit 0·출력 없음) · 계층 구분(자체 훅/provider/승인 대기/실행 실패) · 판정 불변(출력 없음·정적 확인) · trace 연결
  - 역검증: 고치기 전 blob `48d86882` 로 같은 입력 → 기록 0건(검사기 실패) · 주입 위반 4종(success·fail·비밀·원문) 검출 · retry 출력·rc 2 검출 · 분류기 오분류 주입 검출
- 관련 기존 시험: 19개 파일 `-n 2` 1회 → 516 통과 · 1 실패 · 13 오류 (16분 12초)
  - 통과: tool-dispatch·trace·failure_circuit 를 쓰는 시험 전부 (failure_circuit 3파일 · trace_events · trace_reconstruct · hook_resource · hook_fuzz · r259 · update_notice · r338 · phase20 · edit_syntax · r322 · r354 · phase17 · r375h · stop_gate_slow_trace)
  - 실패 1: `test_claude_env_r375.py::test_rule_lookup_indexes_only_this_projects_memory` — `lookup-rule.py` 를 하위 프로세스로 부르는 시험. 그 파일은 다른 작업자가 수정 중(작업본 M)이고 이번에 바꾼 3개 파일을 참조하지 않음(grep 0건). 원인은 이번에 증명하지 않음 [미확인]
  - 오류 13: `test_phase5_self_healing.py` 전부 `fixture 'r' not found` — pytest 수집 대상이 아닌 단독 실행 스크립트를 목록에 넣은 선택 실수 (이번 변경과 무관 · 시험 기준은 바꾸지 않음)
- 실행 조건: `-n 2 -p no:cacheprovider` · 합성 입력만 · 격리 폴더(tmp) · 실제 provider 거부 유발 없음.

## 8. UNKNOWN·미확인 목록

1. `PermissionDenied`·`PermissionRequest` 의 최소 지원 버전 (문서에 표기 없음).
2. 설치본 2.1.348 에서 `PermissionDenied` 훅이 실제로 발화하는지 (문자열 존재만 확인 · 등록·실제 거부 전까지 미확인).
3. 사용자 거부·deny 규칙·dontAsk 자동 거부를 알리는 훅 (문서상 없음 → 훅으로는 관측 불가).
4. 예약발 프롬프트를 훅 입력에서 구분하는 필드 유무.
5. 소비 프로젝트 A 사건의 원본: 예약 등록·발화 시각, 첫 도구, 거부 원문·정책 이름, 최초 지연 원인, 추가 지시와 이후 실행의 인과 — 현장 조사 **미실시**.
6. `auto-dev-wrapper.bat` 가 이 PC·대상 PC 에 실제 예약 등록돼 소비되는지.
7. 원장 `reservation` 필드의 현재 의미와 6.1 제안의 충돌 여부.
8. Windows 예약 작업의 missed-start 동작 · MySQL 초기화 의미 (지시문이 든 두 문서는 이번 범위 밖이라 읽지 않음).
9. 등록 뒤 훅 추가 비용(프로세스 기동 포함 벽시계) · 지연 지표 baseline — 표본 0건.
