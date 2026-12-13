# R375 · a79db046 독립 개발 실행 보장·작업 기아 방지 (2026-12-14)

지시 원문: `.ai-collab/requests/R375.md` § «사용자 추가 지시 — 독립 개발 실행 보장 및 작업 기아 방지 (2026-12-14 03:58 KST)».

## 1. 안내와 실제 실행이 달랐던 원인 [확인]

| 경로 | 파일:함수 | 실제 동작 |
|---|---|---|
| Stop 안내 | `request-ledger.py` `independent_next` | `state.json runnable` 첫 후보를 **문장으로만** 안내 · 배정·시작 기록 없음 |
| 미루기 | `request-ledger.py` `cmd_hold_next` | 사유 8자만 있으면 **횟수 제한 없이** 같은 후보를 90분씩 건너뜀 |
| 소유권 | `ai-collab-report.py` `cmd_claim` | 세션 간 중복 방지·heartbeat 는 있음 · 서브에이전트 배정·결과 기록은 없음 |

- 이 세션 실측: `hold-next` 9회 이상 · 서브에이전트 배정 0 (사용자 지적 03:5x 전까지) · 그동안 판정 보완 5회전.
- 보완 직후 `lanes` 실측: 실행 가능 후보 12건 중 **held 12 · runnable 0** — 전부 이 세션이 미뤄 둔 상태 = 기아.

## 2. 변경 (최소 · 기존 claim·hold 재사용)

| 요구 | 구현 | 시험 |
|---|---|---|
| 실제 시작 ACK·소유권·heartbeat·완료/실패/취소 | `dispatch-start --agent --lane` · `dispatch-beat` · `dispatch-end --result done\|failed\|cancelled --evidence` → `.claude/state/dispatch-log.jsonl` (append · 깨진 줄 건너뜀) | `test_dispatch_start_dedup_beat_end` |
| 중복 배정 방지·만료 복구 | 열린 배정(마지막 신호 BG_MAX_MIN 안)에 다시 start = rc 3 · 만료 = running 아님 → 재배정 가능 | `test_expired_dispatch_is_not_running_and_can_restart` |
| 안내가 실행 중 후보를 다시 지목 X | `independent_next` 가 `dispatch_running()` 후보 제외 | `test_independent_next_skips_running_dispatch` |
| 기아 방지(무기한 대기 금지) | 같은 후보 보류 `starvation_hold_max`(정책 기본 2) 초과 = 거부 rc 3 → 배정하거나 `--blocked` + 재평가 조건 | `test_hold_cap_forces_dispatch_or_blocked` |
| lane 분류·대기 | `lanes`: running·blocked·held·runnable + runnable 대기(first_at 부터) p50·p95·최장 | `test_lanes_counts_and_waits` |

수정 전 코드: 위 5건 모두 오류(기능 없음) [확인] · 수정 후 5 pass · 원장 관련 기존 시험 150 pass/1 skip.

## 3. 실제 배정 이력 (이번 세션)

| 후보 | 배정 | 결과 | 근거 |
|---|---|---|---|
| R375@02e1b556326e7d94 | 서브에이전트(worktree) 03:59 | done · 채택 | 메인 재실행 12 pass · 결함 0(특성화) · 네트워크 단절 축 = 사용자 금지로 미실행 |
| R375@a56dc4a293979aff | 서브에이전트(worktree) 03:59 | failed · 채택 거부 | 12/13 — 실패 시험을 남긴 채 «최종 PASS» 주장 · SVN 미설치는 맞게 UNKNOWN · 혼합·읽기 전용·동시 세션 축 누락 |
| R375@1521b7a741c51805 | 서브에이전트(worktree) 03:59 | failed · 채택 거부 | 1 pass/9 fail 인데 «핵심 로직 작동 증명» 주장 · worktree 정리로 산출물 소실 · 운영 원장 오염 없음 확인 |

시작 기록은 배정 뒤에 남긴 사후 기록이다 (dispatch-start 명령이 그때 없었음) — 시각은 Agent 호출 시각.

## 4. 미측정·잔여 [미확인]

- lane별 대기 p50/p95 의 **시간 추이**(보완 연속 유입 중)는 이번 1회 표본뿐 — 다음 회차부터 dispatch-log 로 누적.
- 자원 admission 교집합(CPU quota·타 세션 예약·토큰 예산·D/F 볼륨): 기존 `volume_guard`·`gpu_admission`·메모리 표만 연결 · 토큰 예산·타 세션 예약은 미연결.
- 실패 2건(a56d·1521) 재배정 필요.
