# 86fb5f66 — f92b1dcd 기능별 독립 판정 근거 (2026-12-22)

요구(원장 86fb5f66 원문): f92b1dcd 의 Durable reconcile/claim fencing/atomic snapshot · Adaptive shadow · Skill Distill · Decision Replay · usage trust · router 를 «각각» 표적 역검증·실제 호출부 대조 후 개별 판정 (게이트 통과 보고는 자체 증거일 뿐 · 일괄 승인 금지).

방법: `git archive f92b1dcd^` (수정 전) 와 `git archive f92b1dcd` (수정 후) 를 격리 폴더 두 곳에 풀고, 수정 후의 새 시험 파일 6개를 양쪽에 같게 둔 채 각각 직렬 실행 (`-p no:xdist`) — 수정 전 실패 / 수정 후 통과 = 그 기능이 시험이 요구하는 동작을 실제로 만든 증거. 운영 작업 폴더·원장 쓰기 없음.

## 1. 표적 역검증 (기능별)

| 기능 | 시험 파일 | 수정 전 (f92b1dcd^) | 수정 후 (f92b1dcd) |
|---|---|---|---|
| Adaptive shadow | test_adaptive_shadow_20261218 | 1 error (모듈 없음) | 6 passed |
| Decision Replay | test_decision_replay_20261218 | 6 failed | 6 passed |
| Durable reconcile·fencing·snapshot | test_durable_residual_20261218 | 7 failed · 2 passed | 9 passed |
| Skill Distill | test_skill_distill_candidates_20261218 | 7 failed | 7 passed |
| usage 경로 계약 (router·route) | test_usage_route_contract_20261218 | 15 failed · 4 passed | 19 passed |
| usage trust | test_usage_trust_20261218 | 63 failed · 2 passed | 65 passed |

수정 전 통과 8건(2+4+2)은 기존 동작 보존 대조군(수정 전에도 맞아야 하는 것) [확인 · 직렬 실행 출력 원문]. 같은 시험이 현재 HEAD 에서도 통과하는지는 gate114 전체 회귀가 확인 (진행 중).

## 2. 실제 호출부 대조 (운영 경로에서 불리는가 · 시험 제외)

| 기능 | 정의 | 운영 호출부 | 판정 |
|---|---|---|---|
| Adaptive shadow | lib/adaptive_shadow.py `decide`·`record` | lib/router.py · route.py · hooks/prompt/user_prompt_auto_planner.py | [확인] 연결됨 |
| usage trust | lib/usage_offload.py `usage_trust`·`read_usage` | lib/router.py · lib/agent_registry.py · request-ledger.py | [확인] 연결됨 |
| claim fencing | lib/task_state.py `update(..., claim_token)` | codex-auto.bat 217·257·312·326·348 · gemini-auto.bat 215·231·233 · haiku-auto.bat 184·212 — claim 출력을 받아 완료·실패에 `!CLAIM_TOKEN!` 전달 | [확인] 연결됨 |
| Decision Replay | log-decision.py `input_fingerprint`·`replay` | 기록 쪽 `log()` = hooks/prompt/user_prompt_auto_planner.py · hooks/tool/decision_commit_link.py · user-prompt-auto-planner.sh · 재생 `replay()` = log-decision.py CLI 만 | [확인] 기록 연결 · 재생은 수동 CLI |
| Skill Distill | promote-experience.py `cmd_distill`·`cmd_distill_check` | CLI 만 (`distill` · `distill-check`) — 훅·예약·다른 스크립트에서 부르는 곳 0 | [확인] 선언만 · 자동 실행 경로 없음 (설계상 «후보 기록만» · 자동 승격 금지 계약과 일치하나 주기 실행도 없음) |
| router | lib/router.py `_stop_blocked` | 같은 파일 안 (사용량 멈춤선 판정) | [확인] 내부 사용 |

## 3. 개별 판정 요청 (Claude 판단)

| 기능 | 역검증 | 호출부 | Claude 판단 |
|---|---|---|---|
| Adaptive shadow | 충족 (수정 전 fail → 후 pass) | 연결 | 종결 가능 → 판정 요청 |
| usage trust · usage 경로 계약 | 충족 | 연결 | 종결 가능 → 판정 요청 |
| Durable reconcile·claim fencing | 충족 | 연결 (워커 3종 토큰 전달) | 종결 가능 → 판정 요청 |
| Decision Replay | 충족 | 기록 연결 · 재생은 수동 CLI | 부분 — 재생 자동 소비처 없음 (설계상 조사용이면 종결 가능 · 판정 요청) |
| Skill Distill | 충족 | 자동 실행 경로 없음 | 부분 — «후보 기록만» 계약은 충족, 주기 실행 미연결 (보완 필요 여부 판정 요청) |
| router `_stop_blocked` | usage 경로 계약 시험에 포함 | 내부 | usage 항목과 함께 |

일괄 승인 요청 아님 — 기능별 개별 판정. 미확인: 5bf9e20e 의존성/Stop 변경 검토(원문 후반)는 이 문서 범위 밖 · 6874944c 는 지시이며 구현 아님(원문 그대로).
