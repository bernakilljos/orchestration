# 1c45d509 — 야간 정지 시계열 (읽기 전용 · 02e1b556 P0-CLI-RECOVERY · 설정·프로세스 변경 없음)

## 시계열 [확인 · 세션 JSONL e5616edc + hook-profile 로그]
| KST | 사건 | 출처 |
|---|---|---|
| 12-15 23:51:22 | 마지막 도구 호출(원장 R902 PARTIAL 기록) 종료 | hook 프로필 로그 `post Bash` |
| 12-15 23:51:29 | 턴 정상 종료 `system/turn_duration` · Stop 훅 rc=0 (request-ledger-gate 593ms·standing 666ms·six-guards 647ms) → **정지 허용** | JSONL · `stop total=724ms ... rc=0` |
| 23:51:35 | Stop 비동기 훅 정상(snapshot·outbox·stats) | `stop-async total=6025ms` |
| 23:51:29 → 07:20:58 | **26,969초(7시간 29분) 기록 0건** — 프로세스는 살아 있고 사용자 입력 대기 | JSONL 최대 공백 |
| 12-16 07:20:58 | 사용자 «왜 계속안하고 push도 안해?» 로 재개 (같은 세션 · 대화 이어짐) | JSONL |

- 비정상 종료 기록: `cli-crashes.jsonl` 0건 · `external-watchdog.log` 빈 파일 · quota 오류 기록 없음 [확인]
- cli-sentinel: 다른 세션(31ebe16b · 백그라운드 출력 폴더 세션)을 `busy` 로 추적 · e5616edc 대화 세션의 «입력 대기 중 할 일 남음» 상태는 감시 대상 아님 [확인]

## 직접 원인 [확인]
야간 정지 = **크래시·quota 가 아니라 정상 Stop 허용 뒤 사용자 입력 대기**.
1. 마지막 보고가 «다음은 R824 7계층 실제 실행 구현입니다» 로 끝남 — 남은 일을 하지 않고 예고만 하고 턴 종료 (complete-output «이어서 할 일 남기고 끝내지 않는다» 위반 · Claude 행동 결함)
2. Stop 원장 게이트: 열린 요청이 모두 PASS/PARTIAL+증거 → 계약상 정지 허용 · `independent_next` 가 실행 가능 후보(next-actions 의 R824·후속 8건)를 보고도 막지 않음 → **«기다리는 동안 독립 작업 계속» 계약이 PARTIAL 기록 뒤에는 정지를 막지 못하는 구멍** [추정 · 판정 경로 실측 필요]
3. 감시(external-watchdog·cli-sentinel)는 «프로세스 생존·비정상 종료» 만 봄 → 정상 입력 대기 중 남은 작업은 감지 대상 밖

## 다음 (수정 아님 · 기존 key 범위 제안)
- `request-ledger.independent_next` 가 PARTIAL 뒤 정지 판정에서 next-actions 실행 후보를 실제로 세는지 재현 시험 → 구멍이면 최소 보완(기존 함수 재사용)
