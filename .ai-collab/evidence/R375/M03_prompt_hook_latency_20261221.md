# M03 질문 처리 지연 — 프롬프트 훅 구간 분해 (2026-12-21 · 읽기 전용 실측)

대상 항목: R375@8df4da0f136b7be5 · 80c952b24a080a72 (M03 질문 p95) · 코드 변경 없음

## 1. 프롬프트 훅 총시간 (`.claude/logs/prompt-dispatch.log` · 12월 전체 2,891건)
| 구간 | 건수 | p50 | p95 | 2초 초과 |
|---|---|---|---|---|
| 회귀 게이트 실행 중 (regression-gate.*.json 265개 창) | 1,749 | 879ms | 4,948ms | 351 |
| 게이트 밖 | 1,142 | 783ms | 2,735ms | 105 |
| 12-21 (게이트 거의 없음) | 44 | 747ms | 1,935ms | 2 |

## 2. 단계별 p95 (12-20~21)
user-prompt-auto-planner 1,180ms · ledger-auto-register 572ms · aggregate-rule-adherence 309ms · suggest-command-from-context 308ms · 나머지 115ms 이하.
2초 초과 21건 공통 구간: planner `adaptive-shadow→rule-recall`(회상 2단계 · 최대 약 1초) · `log-activation→log-decision`(최대 약 1.1초) · ledger `classify→ledger-write`(최대 1.3초).

## 3. 단독 실측 (CPU 유휴 · 게이트 없음)
| 단계 | 단독 시간 | 운영 기록 최대 |
|---|---|---|
| recall-memory.recall | 25~106ms (첫 호출 106) | 회상 2단계 합 ~1,000ms |
| lookup-rule.recall | 8~9ms | (위에 포함) |
| log-decision.log (운영 DB 사본) | 13~25ms (첫 호출 127) | ~1,100ms |

## 4. 판단
- [확인] 계산 자체는 수십 ms — 운영 기록의 0.3~1.1초 급등은 같은 시각 다른 부하(게이트 3워커·Defender·같은 orca.db 쓰기) 경합 [추정 · 게이트 중 p95 4.9초 vs 밖 2.7초가 근거].
- [기각] 가설 «log-decision 의 synchronous=FULL(정본 state_db 는 NORMAL) 이 원인»: 사본 ABAB 40회×2 — FULL 중앙값 14.9/13.9ms · NORMAL 13.2/17.4ms · 차이 없음 → 코드 변경 안 함.
- [미측정] 게이트 밖 p95 2.7초의 남은 원인(게이트 밖 105건 개별 분해) · 같은 부하 ABBA · 질문 전체 p95(79.9초) 중 모델·도구 구간.
- 다음 후보(게이트 필요): 훅 쓰기 경합 시 짧은 대기 후 기록 미루기(anti-ping-pong 의 잠금 시 spool→재생 방식 재사용) — 효과 실측 뒤에만.

## 재현
`python -X utf8` 로 prompt-dispatch.log 의 `total=` 파싱 · regression-gate.*.json 의 at±sec 창과 대조 · 단계 함수는 importlib 로 단독 호출 · log-decision 은 `sqlite3.backup` 사본에서.
