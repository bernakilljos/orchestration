# 게이트 대기 중 개발 정체 — 원인 증명·수정 (2026-12-16)

사용자 지적: «게이트 완료하는 동안 왜 자동으로 개발을 안 하나 · 50번이 넘는다 · 증명해서 해결».

## 1. 재현 [확인 · 실제 원장·state.json]
- 이 세션(e5616edc) 열린 요청 37건(R841~R903 · PARTIAL/BLOCKED) · state.json runnable 42 (열림 37 · 다른 세션 배정 0).
- `request-ledger.independent_next({"session_id": e5616edc, "background_tasks": [게이트]})` → **""** (게이트 있음·없음 둘 다).
- 빈 값 = Stop 훅이 «독립 작업 없음» 으로 보고 멈춤 허용 → 턴이 «대기 중» 으로 끝남.

## 2. 원인 [확인 · 분기 추적]
| 분기 | 값 |
|---|---|
| auto_continue | True |
| _user_allows_stop | 전부 False |
| _memory_blocked | False |
| **_usage_exhausted** | **True** (`_usage_state` = exhausted) |
- `_usage_state` = `usage_offload.level_of(...)[0] >= 2` — 위임 2단계(GEMINI_PCT 95%) 를 «멈춤» 으로 사용.
- 95% = 10-17 사용자 «95%↑ gemini 도 시키자» (위임 기준) · 멈춤선 = 12-15 사용자 «99프로까지».
- 주간 사용량 95%↑ 구간(12-15 ~ 현재 97%) 동안 모든 게이트 대기 턴에서 자동 이어하기 안내가 생략됨.
- 같은 값을 쓰는 곳: independent_next(자동 이어하기) · dispatch-start 고비용 배정 admission — 둘 다 `_usage_state` 경유. router.py 는 위임 라우팅만(멈춤 아님 · 유지).

## 3. 수정
- `lib/usage_offload.py`: `STOP_PCT = env_num("USAGE_STOP_PCT", 99.0)` · `stop_reached(usage)` (위임 단계와 분리).
- `request-ledger.py _usage_state`: exhausted = `stop_reached` (99%↑).
- `rules/execution-contract.md` § 2 멈춤 허용 문구 95% → 멈춤선 99%.

## 4. 검증
- 수정 후 같은 호출 → «[병렬 진행] … 다음 작업 R375@0faec58ae2ba3de9 … 기다리지 말고 지금 시작».
- 시험 `test_r338_background_wait.py`: 기존 계약(100% 멈춤 · 40%·리셋 지남·오래된 값 계속) 유지 + 반례 95·97·98.9% 계속 · 99% 멈춤 · `test_usage_stop_line_is_separate_from_offload_level` — 수정 전 2 failed → 수정 후 2 passed.

## 5. 남는 것 (정직)
- 원인 2 (행동): 훅 안내가 없어도 실행 가능한 후보가 있으면 이어서 해야 했는데, 계약 시험 Stop 차단에 «게이트 뒤 실행» 답만 반복했다 — 코드 수정으로 안내는 복구, 행동은 다음 턴부터 안내대로 착수.
