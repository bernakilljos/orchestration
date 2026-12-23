# R375 05d5f0dafa6b8764 — 하위 에이전트 PreToolUse permission_mode 관측 (2026-12-23)

판정 4150행 잔여: «하위 에이전트 실제 PreToolUse permission_mode 관측 미확인».

## 1. 실측 (고치기 전)

- `.claude/logs/permission-blocks.jsonl` 203건: permission_mode = bypassPermissions 104 · auto 99 [확인 · 집계].
- 메인/하위 에이전트 구분 필드 **0건** — `trace.permission_record` 가 훅 입력의 하위 에이전트 식별자를 버림 [확인 · 코드 `lib/trace.py` rec 구성].
- 같은 이유로 trace-events·hook-resource·ledger-raw 에도 `agent_id` 0건 → 하위 에이전트 권한 모드를 기록만으로 관측할 방법이 없었다.

## 2. 외부 근거 (공식 · read)

- claude-code `mods/types/claude-code.d.ts` `BaseHookInput` (context7 /anthropics/claude-code · 2026-12-23 확인):
  «agent_id — Present only when the hook fires from within a subagent … Absent for the main thread … Use this field (not agent_type) to distinguish subagent calls from main-thread calls.»
  `PreToolUseHookInput = BaseHookInput & {…}` → PreToolUse 에도 적용.
- CHANGELOG 2.1.288: InstructionsLoaded 훅의 agent_id·agent_type 누락 수정 (필드 존재 확인용 보조 근거).

## 3. 보완 (최소)

- `lib/trace.py` `permission_record`: `agent_id`·`agent_type` 를 기록 (각 64자 · 없으면 None). 다른 필드·사건 키·가림 규칙은 그대로.

## 4. 역검증·계약

- 새 시험 `test_permission_denied_observe_20261217.py::test_05d5_subagent_identity_recorded_main_thread_none`
  (하위: agent_id·agent_type·bypassPermissions 기록 · 메인: 둘 다 None). HEAD 판 **1 failed** → 고친 판 **pass**.
- 같은 파일 41 passed · trace 를 쓰는 기존 계약 10파일 **175 passed**.

## 5. 남은 것

- 코드는 다음 게이트 묶음 · 이 문서는 문서만.
- 실제 하위 에이전트 차단 사건이 생겨야 운영 기록으로 «하위 에이전트 실제 permission_mode» 값이 쌓인다 → 반영 뒤 첫 사건에서 재집계 [미측정].
- (승인어)·bypassPermissions 적용 범위 판단 자체는 기존 계약 그대로 (이번 변경은 관측만).
