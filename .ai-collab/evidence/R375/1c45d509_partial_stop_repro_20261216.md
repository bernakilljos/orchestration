# R375 1c45d509 / 02e1b556 — PARTIAL 뒤 세션 후속 후보 Stop 구멍 재현·최소 보완 (0b6806df · 2026-12-16)

## 1. 확인

- 코드: `request-ledger.py independent_next` `:2300` mine = 이 세션 요청 중 `GATE_PASS_STATUS`(completed·deferred·out_of_scope·invalid_registration) 아닌 것.
  **정정**: 69c50a19 의 «PARTIAL 이면 mine 이 빈다» 는 틀림 — PARTIAL 기록 = status `verified` 는 GATE_PASS_STATUS 밖이라 mine 에 남는다 [확인 :703].
- 실제 구멍 = `:2310` 게이트 없을 때 후보 필터가 후보 ID **머리(R375)** 만 요청 desc·evidence 에서 찾는다.
  R903 desc «남은 지시서 빨리하고 push해» · evidence 는 «476974b7 …» 처럼 **key** 만 적고 «R375» 글자가 없으면 후보 0 → `:2335` own_open·gate 없음 → `""` → Stop 허용.
- 공식 hooks 문서 (https://code.claude.com/docs/en/hooks · 2026-12-16 · 일부 요약본으로 수신 [본문 일부 미확인]):
  Stop 입력 `stop_hook_active`·`background_tasks` · `decision:"block"`+`reason` 또는 exit 2 = 계속 작업 · 사용자 중단은 Stop 아님(Interrupt) · API 오류 = StopFailure(출력 무시) · 연속 차단 상한 8 (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`).
  우리 게이트: exit 2 + stderr 안내 · `fresh = not stop_hook_active` · 진전 없이 반복 = `GATE_LOOP_MAX` 해제 — 무한 차단 없음 (변경 없음).

## 2. 재현 (기존 fixture · 운영 원장 미변경 · tmp 주입)

scratchpad 재현 4건 (test_r375_stop_reentry fixture 재사용 · 게이트 없음):

| 경우 | 이 세션 원장 | 후보 | 종전 rc |
|---|---|---|---|
| A | PARTIAL · 근거에 «R375» | R375@aaaa… | 2 (안내) |
| **B** | PARTIAL · 근거에 key «476974b7» 만 | R375@… | **0 (Stop 허용 = 구멍)** |
| C | 전부 completed | 있음 | 0 (정상 완료 — 유지 대상) |
| D | B 와 같음 · independent_next | | `''` |

## 3. 최소 보완

- `:2310` 후보 연결 = 머리(R375) **또는 key 앞 8자리**가 이 세션 원장 desc·evidence 에 있음 (`_linked`).
- 재사용: 기존 selector(state.json runnable)·소유(_claimed_by_other)·배정(busy·held)·반복 상한 그대로 · next-actions 문자열로 소유권 추정 X (원장 = 정본).
- 유지: 명시 중단(_user_allows_stop)·메모리·사용량 멈춤·무관 세션(연결 없는 근거 → 0)·전부 완료(→ 0)·GATE_LOOP_MAX.

## 4. 시험

- `test_r375_stop_reentry_20261215.py` 신규 3건: B 형태 → 2 + 안내 (수정 전 **FAIL**) · 무관 PARTIAL → 0 · 전부 완료 → 0 · 파일 전체 37 passed
- independent_next 기존 시험 5파일 (r338·6ca3·a79d·idle_selector·runnable_full_list) 64 passed
- 필수 회귀(게이트)·push: 코드 커밋에서

## 5. 한계 (숨기지 않음)

- 야간 원본 시점(12-15 23:51) 의 실제 원장 요청 문장은 이 보완의 B 형태와 같은지 [미확인] — 원인 «예고만 하고 턴 종료» 는 별개 (행동 교정 · 코드 아님).
- 원장 근거에 key 도 R 번호도 안 적은 세션 작업은 여전히 연결 안 됨 (무관 세션 보호와의 경계 · 문자열 추정 확대 X).
- 독립 판정 요청 (Claude 자체 합격 아님).
