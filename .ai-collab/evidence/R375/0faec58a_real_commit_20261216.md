# R375 0faec58a — commit 근사 → 실제 GetPerformanceInfo 연결 · 누락 종료 반례 기록 (46d2b9f6·535e0f61 후속 · 2026-12-16)

## 1. 확인 (원문·코드)

| 항목 | 근거 |
|---|---|
| 공식 계약 | Microsoft `GetPerformanceInfo` / `PERFORMANCE_INFORMATION`: CommitTotal·CommitLimit·CommitPeak = **페이지 수**, PageSize 로 바이트 환산 (46d2b9f6 ChatGPT 본문 열람 인용) |
| 기존 정본 | `.claude/scripts/lib/repair_sandbox.py:119 commit_memory` — `GetPerformanceInfo` → `CommitTotal*PageSize`·`CommitLimit*PageSize` → percent · 실패 = measured False (0 으로 채우지 않음) [확인] = 공식 계약과 일치 |
| 계측기 결함 1 | `0faec58a_proc_timeseries_measure.py:44` 이 정본을 안 쓰고 `commit_like_pct = (total−available+swap.used)/(total+swap.total)` 근사만 기록 |
| 계측기 결함 2 | `:59` `except (NoSuchProcess, AccessDenied): pop` — 종료와 권한 거부를 같이 조용히 버림 → 누락 종료 반례를 구별 불가 |

## 2. 보완 (읽기 전용 유지 · 종료·변경 없음)

- `real_commit()` = 기존 `repair_sandbox.commit_memory` 재사용 → 표본마다 `commit_pct`(실제) · `commit_source` · 실패 = None + 사유 (근사로 대체 X) · 종전 `commit_like_pct` 는 비교용으로 유지
- `NoSuchProcess` → `exited` 에 PID + 생성 시각 기록 (PID 재사용 구분) · `AccessDenied` → `denied` (종료 아님 · 추적 유지)

## 3. 동작 확인 (필드 검증 · 비교 측정 아님)

`python -X utf8 0faec58a_proc_timeseries_measure.py <out> 6 2` (회귀 게이트 실행 중 · 부하 대표성 없음 → 수치 비교에 쓰지 않음):

| t | commit_pct (실제) | commit_like_pct (종전 근사) | procs | exited |
|---|---|---|---|---|
| 3.0 | **56.2** | 36.9 | 33 | pid 12460 (created 1797379042.6) |
| 5.3 | 56.2 | 37.0 | 33 | — |
| 7.3 | 56.2 | 37.0 | 33 | — |

- [확인] 실제 commit 과 종전 근사가 **약 19%p 차이** — 근사는 commit 을 낮게 보고했다 (12-14/12-15 보고의 commit 수치는 근사값이었음을 명시 · 재해석 필요).
- [확인] 짧은 수명 프로세스 종료가 표본에 기록됨 (종전 = 조용히 소실).
- 계측 부하 1.04% (6초 짧은 실행 · 시작 비용 포함 · 종전 300초 0.12% 보고와 동일 조건 아님).

## 4. 남은 것 (숨기지 않음)

- 표본 간격(기본 10초)보다 짧게 살다 간 프로세스는 여전히 관측 불가 (폴링 한계 · ETW 등 이벤트 기반은 범위 밖) [미관측 한계].
- 12-14(12코어 표기)·12-15(16코어) 비교는 동일 조건 아님 — 판정 그대로 인정 · 동일 PC 단독 300초 재측정은 게이트·무거운 작업 없는 시점에 1회만 (이미 충분한 단독 측정 반복 금지 지시 → 실제 commit 필드 확보 목적일 때만).
- 독립 판정 요청 (Claude 자체 합격 아님).
