# R375@a60ef0ea — 커밋 뒤 실로그 ledger-write 구간 집계 (12-23)

12-20 요청(보고 7834) 잔여 «커밋 뒤 실로그 10건+ 집계» 대응. 읽기 전용 · 생산 코드 변경 없음 (변경은 별도 묶음 · 아래 §4).

## 1. 방법
- 원본: `.claude/logs/prompt-dispatch.log` 중 `ledger-auto-register.ledger-write.lock-wait=` 가 있는 줄 (12-20 a60ef0ea 구간 표시 반영 뒤 실사용 프롬프트).
- 값의 뜻 [확인 · 코드]: `.claude/hooks/prompt/_common.py:48` `Ctx.mark` = 훅 시작부터의 **누적 ms** → 구간 소요 = 이웃 표시 차이.
- 집계 스크립트: `a60ef0ea_ledger_write_stages_20261223.py` (같은 폴더 · `python -X utf8 <파일>` 로 재현).

## 2. 결과 [확인 · 실로그 59건 · 12-20 20:40 ~ 12-23 09:18]

| 구간 | p50 ms | p95 ms | 최대 | 뜻 |
|---|---|---|---|---|
| before_lock | 48 | 211 | 404 | 직전 표시 → 잠금 획득 (잠금 대기 포함) |
| load | 18 | 57 | 171 | 원장 읽기 |
| apply | 50 | 207 | 466 | 항목 추가 (`_apply`) |
| save | 127 | 428 | 574 | 원자 저장 |
| **after_save** | **628** | **1,746** | 2,095 | 저장 뒤 → `_append_ledger_entry` 반환 |
| ledger_write 합 | 909 | 2,738 | 3,304 | |
| 훅 전체 | 1,080 | 3,471 | 4,823 | ledger-auto-register |
| 프롬프트 전체 | 2,263 | 8,522 | 10,199 | prompt-dispatch total |

- 잠금 안 4구간 합 p50 ≈ 243ms · **잠금 밖 after_save 가 ledger-write 의 약 69% (p50 628/909)**.

## 3. after_save 원인 [확인 · 코드 + 실측]
- `ledger_auto_register.py:654~666` 저장 뒤 §78 추적 시작: `tm.events(prev["trace_id"])` (660행) = `lib/trace.py` `events()` 가 `.claude/logs/trace-events.jsonl` **전체를 read_text 후 줄마다 json 해석**.
- 12-23 09:24 실측: 파일 36,036,852 바이트 · 이 PC 에서 `events()` 1회 5번 반복 = 357·317·311·337·343ms (중앙 337ms · 따뜻한 캐시 · 훅은 새 프로세스라 더 느릴 수 있음 [추정]).
- 즉 after_save p50 628ms 중 약 340ms 가 trace 파일 전체 읽기 [확인] · 나머지(set_current·emit·잠금 해제) [미분해].
- 파일은 계속 자람 → 프롬프트마다 느려지는 구조 [추정 · 크기 비례].

## 4. 다음 (개발 · 별도 게이트 묶음)
- `trace.events()` 를 줄 단위 스트리밍 + trace_id 바이트 선별로 교체 (결과 동등 · 전체 읽기 제거) · 시험 `tests/test_trace_events_stream_20261223.py` (HEAD 판 1 fail / 2 pass 확인 · 수정 뒤 3 pass 목표) · 기존 trace 계약 시험 전후 실행 → gate120.
- `M03_06동일조건비교`(유휴 PC 단독 측정)는 그대로 pending.

## 판정
- 잔여 «커밋 뒤 실로그 10건+» 충족 (59건). 새 병목(잠금 밖 trace 전체 읽기) 발견 → 개선은 §4 커밋 뒤 같은 집계로 전후 비교.
