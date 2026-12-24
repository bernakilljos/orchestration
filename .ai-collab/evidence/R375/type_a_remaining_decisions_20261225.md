# 유형 A 남은 의심 출구 8곳 — 결정 필요 목록 (2026-12-25 00시)

근거 시험: `.claude/scripts/tests/test_hook_early_exit_ast_20261224.py` (미추적 · 지금 16 passed / 4 failed).
12-25 처리 끝: A9~A11·A13 (block_tricks · block_korean_removal · block_dangerous_bash · scope_lock) = 판정 불가 차단 · 새 시험 18 passed · 기존 계약 414 passed.

## 남은 8곳

| # | 출구 | 지금 동작 | 차단으로 바꾸면 | 권고 |
|---|---|---|---|---|
| A1 | approval_gate_detect `_run` `not project_guard(ctx)` | plugins 없으면 승인 판정 전체 건너뜀 | kit 밖 프로젝트에 훅이 잘못 등록됐을 때도 게이트 스크립트를 찾다가 차단 | 결정 필요 — `hook-scope-separation.md` «plugins 없으면 skip» 규칙과 지시 원칙(«plugins 없음 = 의심») 충돌 |
| A14 | pre_commit_secrets `run` `not project_guard(ctx)` | plugins 없으면 커밋 전 비밀값 검사 0 | 같음 | A1 과 같음 · 실측: 전파 대상 2곳(IFRS_PJT·ICMAI_PJT) 모두 plugins 있음 = 지금 검사 빠짐 0 [확인] |
| A15 | pre_commit_full_check `run` `not project_guard(ctx)` | plugins 없으면 커밋 전 전체 검사 0 | 같음 | A1 과 같음 |
| A2 | approval_gate_detect `_run` `fp is None` | 위험 낱말 사전 거르기에 안 걸리면 승인 판정 건너뜀 | 모든 Bash 가 detect_risk 를 거침(훅 시간 증가) | 고침 가능 — `_RISKWORD` ⊇ `RISK_PATTERNS` 를 시험으로 고정(P7) · 증명 안 되면 사전 거르기 제거 |
| A3 | approval_gate_detect `_run` `not os.path.isfile(gate)` | 게이트 스크립트 없으면 위험 명령 통과 | 게이트 파일이 빠진 설치에서 위험 낱말 명령 전부 차단 — 12-25 00:08 반례: 거르기 낱말에 claude·find·update 가 있어 `ls .claude/scripts`·`find . -name x`·`python .claude/scripts/kit-stats.py` 도 차단 (진단 명령까지 막힘) | 결정 필요 — 12-25 00:3x 차단으로 고쳤다가 이 반례로 되돌림 · 읽기 전용 판정기가 있어야 안전하게 좁힐 수 있음 |
| A4 | approval_gate_detect `_run` `mod is None` | 게이트 모듈 적재 실패 = 위험 명령 통과 | 게이트 코드 오류 1개로 위험 낱말 명령 전부 차단 (A3 반례와 같이 진단 명령도 포함) | 결정 필요 — A3 과 같음 |
| A5 | approval_gate_detect `run` `except Exception > not box.get('fp')` | 지문 계산 전 예외 = 위험 여부 모른 채 통과 | 훅 내부 오류마다 Bash 차단 | 결정 필요 — 세션 멈춤 위험(모든 Bash 차단 가능) |
| A6 | session_write_guard `run_action` `not sid` | 세션 id 없으면 «다른 세션 미커밋 파일 보호» 판정 없이 통과 | 세션 id 없는 호출(일부 도구·옛 버전)에서 모든 쓰기 차단 | 결정 필요 — 공식 입력에 session_id 가 늘 있는지 확인 후 |

## 차단으로 바꿀 때 공통 위험

- 게이트·보호 코드 자체에 오류가 생기면 Bash·쓰기 전체가 막혀 세션을 Edit 로만 고쳐야 한다 (A4·A5·A6).
- 전파 대상 전부에 같은 동작이 간다.

## 다음

- 고침 가능 = A2(거르기 상위 집합 시험 고정) 뿐 · A3·A4 는 읽기 전용 명령 판정기 설계 뒤 (차단 시험 scratchpad/test_approval_gate_unloadable_20261225.py 보관)
- 결정 필요(A1·A14·A15·A5·A6)는 사용자·검토자 결정 뒤.
