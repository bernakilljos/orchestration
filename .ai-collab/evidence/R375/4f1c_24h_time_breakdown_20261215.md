# 4f1cfd1e (검토 N4) 최근 24시간 작업 시간 분해 — 기존 계측만 (2026-12-15 13:10 기준)

출처: `.claude/logs/hook-resource.jsonl(.1)` (훅 디스패처 계측) · `.claude/state/regression-gate.*.json` (게이트 isolated started/ended). 새 계측 없음.
중복 집계 금지: 훅별 합은 병렬 실행이라 디스패처 시간과 더하지 않음 · 게이트 시간은 벽시계(같은 시각 다른 작업과 겹침 — 개발 시간과 더하지 않음).

## 1. 회귀 게이트 (26회 · 벽시계 합 약 585분 = 9.8시간) [확인]
| 결과 | 횟수 | 벽시계 합 |
|---|---|---|
| pass | 15 | 약 339분 |
| blocked (전체 실행에서만 실패 · 순서·부하 의존) | 4 | 122분 |
| regression | 3 | 96분 |
| preexisting | 1 | 28분 |
| incomplete_staging (시작 직후 거부) | 4 | 0.7분 |
| **통과 못 한 게이트에 쓴 시간** | 8 | **약 246분 (4.1시간 · 전체의 42%)** |

blocked 4회 중 25deba33 은 원인 실측됨: 같은 시간 훅 시험 2묶음(540건)을 겹쳐 돌려 CPU 90%↑ 184/335 표본 (d65d_parallel_dev_during_gate_20261215.md).

## 2. 훅 디스패처 (24h) [확인]
| 이벤트 | 호출 | 벽시계 합 |
|---|---|---|
| pre (도구 전) | 1845 | 557 s |
| post (도구 후) | 1684 | 394 s |
| sub | 27 | 5 s |
| 합 | 3556 | **956 s (약 16분)** |

훅별 상위 (호출 · 벽시계 합 · CPU 합): approval-gate-detect 1734·150s·87s · **approval-gate-result 1492·121s·72s** · pre-commit-full-check[spawn] 31·83s · secret-scan[spawn] 57·76s · pre-commit-secrets[spawn] 54·71s · korean-report-drift 1684·66s · pre-commit-secrets 1734·46s.
→ L6 다음 후보 실측 근거: approval-gate-result(도구 후)가 도구 전 판정을 다시 계산하는 비용 121s/일 (이번 묶음 _LazyRe 로 모듈 컴파일 비용은 줄었으나 재판정 자체는 남음).

## 3. 미측정
- 개발(편집)·분석·대기·보고 작성 시간: 작업 단위 시각 기록 없음 → **미측정** (대화 기록에서 추정하지 않음)
- 토큰: 24h 단위 집계 없음 · 일 단위 기준선만 (token_efficiency_baseline_20261215.json: 12-14 24.5M · 12-15 3.1M 진행 중) → 24h 창 **미측정**
- CPU/RAM: 게이트 중 표본만(memory_during) · 상시 시계열 없음 → 게이트 외 **미측정**
- 완료 건수: request-ledger 완료 수는 ledger 로 별도 (이 문서에서 시간과 섞지 않음)
