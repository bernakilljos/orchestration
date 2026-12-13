# Q06 (R796) · 내구성 기준선 초안 주장 실측 대조 (2026-12-14)

`Q06_durable_baseline_20261214.md` (초안) 의 «멱등성 키 부재 → add() 반복 시 중복 위험» 실측:

| 주장 | 실측 | 판정 |
|---|---|---|
| request-ledger 멱등성 키 없음 · add 반복 = R2 중복 | 임시 원장에서 같은 세션 같은 글 2회 add → 1회째 `+ R1` · 2회째 `= R1 (duplicate · idempotency_key · skipped)` · 원장 1건 [확인] | **초안 오류** — 멱등 키 있음 (`cmd_add` `_idempotency_key(desc, session)` · 24시간 창) |
| (보충) 다른 세션 같은 글 | `+ R2` 로 새 항목 [확인] | 설계 — 멱등 범위 = 세션 단위 (다른 세션의 같은 문장은 다른 요청) |
| auto-save-next-actions answer 블록 중복 추가 위험 | AUTO 블록은 `<!-- AUTO:<name> BEGIN/END -->` 사이를 통째 교체하는 단일 writer 구조 (`update()` · 파일 docstring) [확인: 소스] | 초안 오류 [추정 · 중복 재현 시험 미실행] |
| FIFO ACK 크래시 뒤 중복 없음 | 기존 시험 test_r375_fifo_ack::test_crash_after_commit_before_ack_no_duplicate (초안도 [확인]) · 476974b7 부하 9회 중복 0 [확인] | 일치 |

결론: Q06 다음 개발은 «멱등 키 신설» 이 아니라 초안이 [추정]으로 남긴 실제 재시작(real-kill) 복구 시험 부재 항목(snapshot·truth-check·supervisor 상태기계) 중 하나. 이번 대조는 분석 산출물.
