# R340#2 재발 · 예약 프롬프트 주입 구조 차단 (2026-12-25 · 작업본 · B7 묶음)

## 실측 (세션 116ad088 대화 기록 · UserPromptSubmit `hook_additional_context`)
| 출처 | 횟수 | 글자 | 평균 |
|---|---|---|---|
| 예약(`wakeupSource` 있음 · CronCreate) | 628 | 1,784,149 (78%) | 2,841 |
| 사람 입력 | 301 | 395,892 | 1,315 |
| 그 밖 meta | 89 | 114,981 | 1,291 |

일별 예약 몫: 12-18 375,340 · 12-19 373,248 · 12-20 369,179 · 12-21 474,106 · 12-22 115,262 · 12-25 77,014 (12-25 는 오후 일부).

## 원인
- 12-18 측정(`prompt_inject_effect_20261218.md`)의 조치는 «크론 문구를 `[LOOP] ` 로 시작» 이라는 운영 약속뿐(코드 변경 없음).
- 세션마다 인계 문구로 크론을 새로 만들며 이 약속이 빠짐(현재 크론 3개 모두 `[10분 주기 …]` 로 시작) → 재발.
- 공식 hooks 문서(https://code.claude.com/docs/en/hooks · 12-25 확인): UserPromptSubmit 입력은 공통 필드 + `prompt`·`session_title`·`attachments` 뿐 — 예약 발동을 구분하는 필드 없음(«A session-scoped scheduled task firing, including a /loop iteration» 은 서술만).
- 대화 기록에는 `wakeupSource`·`turnOrigin: scheduled` 가 남지만 훅 입력이 아님.

## 수정 (`.claude/hooks/prompt-dispatch.py`)
- `_agent_scheduled(ctx)`: `[LOOP]`·`<task-notification>` 시작 또는 정본 `ledger_auto_register._scheduled_prompt`(대화 기록의 CronCreate·ScheduleWakeup `input.prompt` 와 공백 정규화 일치 · 증분 캐시) → 예약.
- 예약이면 필수 훅(user-approval·ledger-auto-register) + `save-user-prompt` 만 실행 · 보조 주입 0 · 로그에 `scheduled=1`.
- 판정 실패(기록 없음·못 읽음) = 사람 입력으로 보고 전부 실행(fail-open).

## 시험
- 새 시험 `test_r340_scheduled_prompt_no_inject_20261225.py`: 옛 판 8 failed → 새 판 10 passed (설계 검증 반례 2 추가: ScheduleWakeup 자리표시 문구 불일치 = 전부 실행 · 개행 없는 반쯤 쓴 줄 = 예약 아님).
- 기존 계약 시험(분배기 참조 10파일) 457 passed · 2 skipped (12:5x · 6분) · 전체 회귀는 B7 게이트.

## 한계 · 안 한 것
- 사람이 크론 문구를 글자 그대로 다시 입력하면 예약으로 판정(원장 판정과 같은 한계).
- 개별 훅의 `[LOOP]` 판정·주입 내용 축소·사람 입력 주입은 손대지 않음.
- 효과(주입 감소량)는 B7 반영 뒤 다음 날 같은 집계로 재측정.
