# R375-P0-PROMPT-STALL-20261212 대응 — UserPromptSubmit 디스패처 (2026-12-13 · 대체 PC)

지시: `.ai-collab/reviews/R375.md` blob 37db75a2 § R375-P0-PROMPT-STALL-20261212
기존 key 연결 후보: 544b050ee594a853(문맥 품질·prompt-dispatch) · 83ba34cc(개발/회귀 분리 — 승인 완료, 재개발 없음). 신규 key 생성 없음.

## 조사 결과 (실제 소스 · 수정 전 HEAD dd20b4bc `.claude/hooks/prompt-dispatch.py`)
| # | 결함 | 위치 | 판정 |
|---|---|---|---|
| 1 | 각 훅 `th.join(HOOK_TIMEOUT_SEC=6)` 에 남은 예산 미반영 → 12초 상한 넘어 최대 18초 (settings timeout 15초에 강제 종료될 수 있음) | 수정 전 168~177행 | [확인] 재현 (시험 total 1610ms > 기한 1000ms) |
| 2 | 필수 `ledger-auto-register` 가 HOOKS 맨 끝 → 앞 훅이 느리면 «전체 상한 초과» SKIP · 실패/누락이 문맥에 안 보임 | 수정 전 56·168~171행 | [확인] 재현 (느린 보조 3개 뒤 원장 훅 출력 없음) |
| 3 | 시간 초과 daemon 스레드가 공유 ctx 사용 → `ctx.start_hook` 이 다음 훅 이름으로 바뀐 뒤 늦은 `ctx.mark` 가 엉뚱한 훅에 기록 | 수정 전 172·175행 · `_common.Ctx.mark` | [확인] 재현 (`b.late` 기록) |
| 4 | 출력 뒤 로그·trace(DB) 가 상한 없이 프로세스 종료를 붙잡음 (Claude Code 는 종료까지 대기) | 수정 전 214~230행 | [확인] 재현 (trace 10초 → 전체 10.07초) |

## 수정 (`.claude/hooks/prompt-dispatch.py` 한 파일 · 신규 모듈 없음)
- 전체 기한 `deadline = t_start + TOTAL_BUDGET_SEC` (perf_counter = monotonic) · 보조 훅 대기 = `min(HOOK_TIMEOUT_SEC, 남은 예산)` · 0.05초 이하면 SKIP 기록
- `REQUIRED_HOOKS` (user-approval · ledger-auto-register) 먼저 실행 · 예산 때문에 건너뛰지 않음 · 출력 순서는 HOOKS 순서 유지 · 시간 초과/예외 시 `[필수 훅 실패 · 이름] 안전 판정` 을 문맥에 명시 (승인 무효 / 원장 확인 필요)
- 훅마다 ctx 얕은 사본(`_hook_ctx`) — 버려진 스레드가 다음 훅의 hook 이름·시작 시각을 못 바꿈
- 출력 뒤 로그·trace 를 daemon 스레드로 `POST_BUDGET_SEC=1.0` 상한
- 보안·승인 판정 로직 변경 없음 (훅 모듈 본문 미수정)

## 시험 `.claude/scripts/tests/test_r375_prompt_stall_20261213.py`
| 시험 | 수정 후 | 수정 전 판 |
|---|---|---|
| test_normal_all_hooks_fast | PASS | PASS |
| test_slow_optional_cannot_exceed_budget_and_required_still_runs | PASS | FAIL (원장 훅 출력 없음) |
| test_remaining_budget_shortens_each_wait | PASS | FAIL (total 1610ms) |
| test_required_failure_is_explicit | PASS | FAIL (실패 표시 없음) |
| test_abandoned_thread_does_not_hijack_next_hook_marks | PASS | FAIL (b.late) |
| test_post_output_logging_is_bounded | PASS | FAIL (10.07초) |
[확인] 수정 후 6 passed in 4.73s · 수정 전 5 failed / 1 passed (HEAD 판을 임시 폴더에 복사해 같은 시험 실행)

## 실제 훅 지연 (대체 PC · 같은 페이로드 · PROMPT_DISPATCH_NO_SPAWN=1 · n=8)
- 수정 전: p50 292ms · p95 351ms · max 362ms
- 수정 후: p50 309ms · p95 332ms · max 400ms
- [확인] 정상 경로 차이는 오차 범위 · 정상 전체 1초 목표 안
- 최악 경로 상한: 필수 2개 × 6초 + 보조는 같은 12초 기한 안 + 출력 뒤 1초 → 약 13초 < settings timeout 15초 [추정 — 산식]

## 미완료 (이 PC 에서 불가 · 보류)
- [미확인] 대상 C.ICM_Agent_Go 실제 전파 SHA·유효 Hook 5개 출처·SVN PID/잠금 — 대상 프로젝트가 기존(장애) 개발 PC 에 있음
- [미확인] 사용자 화면의 55초 원인 — 캡처 간 인과 미확정 그대로 (추측 확정 안 함)
- SVN 잠금/승인/네트워크 대기 표적시험 — 네트워크 관련 시험은 사용자 지시(12-13)로 일시 보류
