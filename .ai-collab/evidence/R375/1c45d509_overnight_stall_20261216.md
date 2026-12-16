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

## 원인 2 판정 경로 실측 (12-16 · 코드 대조 [확인])
- `request-ledger.py:2300` `mine` = 이 세션 요청 중 `GATE_PASS_STATUS` 밖(미완료)만 · 23:51 R902 는 PARTIAL 기록(verified) → mine 비어 있음
- `request-ledger.py:2310` 게이트 백그라운드가 없으면 실행 후보 `run` 을 «열린 요청이 언급한 후보» 로만 걸러냄 · mine 이 비면 `run = []` → 후보가 있어도 안내 0 → Stop 허용
- 설계 의도(같은 docstring «무관한 세션 강제 X») 와 «기다리는 동안 독립 작업 계속» 이 충돌하는 지점 · next-actions.md 수동 항목(R824 등)은 이 판정에 들어가지 않음
- 최소 보완 후보(미적용 · 독립 판정 뒤): 이 세션이 next-actions 에 남긴 수동 항목이 있으면 mine 이 비어도 정지 안내 1회 (기존 _dev_backlog 재사용)

## 원인 정정 (12-16 11:5x · 읽기 전용 실측 [확인])
- 세션 JSONL e5616edc 의 프롬프트 주입 줄 «[사용량 위임 L2] … 주간 N%» 시각(UTC): 주간 95%(L2) 진입 **12-15 13:21 UTC = 22:21 KST** · 정지 직전 23:48 KST(14:48 UTC) 95% · 00:22~ 96~97%.
- `request-ledger.independent_next` 판정 순서: 후보 연결(_linked) **뒤** `if blocked or _usage_exhausted(): return ""` — `_usage_state` 가 위임 2단계(GEMINI_PCT 95%)를 exhausted 로 써서 22:21 KST 이후 모든 Stop 에서 자동 이어하기 안내가 빈 값 → 계약 시험 반복 차단 3회 해제(stop-gate-loop.log 22:44·23:11·23:17·23:23·23:31 KST) 뒤 그대로 Stop 허용.
- 따라서 야간 7시간 29분 정지의 **결정 원인 = 사용량 위임 단계(95%)를 멈춤으로 쓴 것** (사용자 멈춤선 99%와 불일치) · 1c45(PARTIAL 근거 key 미연결)는 같은 경로의 보조 결함 (고쳐도 그 밤엔 usage 분기에서 빈 값).
- 수정: d22e5db8 (`usage_offload.STOP_PCT` 99 · `stop_reached` · 시험 r338 반례 95·97 계속/99 멈춤 · 수정 전 2 실패) · 증거 `stop_usage95_root_cause_20261216.md` · 12-16 11:15·11:20 KST Stop 에서 «[병렬 진행] 다음 작업 …» 안내 실제 출력 확인 (수정 후 실경로).
