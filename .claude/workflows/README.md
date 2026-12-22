# 9-Chain Workflow YAML (P1-A)

> **근거**: 2026-10-27 사용자 "P1~P9 빨리" · 외부 감사 `docs/ORCHESTRATION_AUDIT_1027.md § 9 체인` 미구현.
> **역할**: Goal → Discovery → Research → Plan → Execute → Verify → Repair → Learn 체인 선언형 정의.
> **실행 엔진**: `.claude/scripts/workflow-run.py` (R12 종단 테스트 + 향후 Supervisor 연결).

## 9 체인

| # | 파일 | 역할 | 트리거 |
|---|---|---|---|
| 1 | `01-goal.yaml` | 사용자 목표 수신 → Goal 등록 | UserPromptSubmit |
| 2 | `02-discovery.yaml` | 미등록 기술·도메인 탐색 | Goal 등록 후 |
| 3 | `03-research.yaml` | WebSearch·공식 docs | Discovery 결과 분류 |
| 4 | `04-plan.yaml` | Task 분해 + 라우팅 | Research 완료 |
| 5 | `05-execute.yaml` | Worker dispatch (Claude·Codex·general-purpose) | Plan 승인 |
| 6 | `06-verify.yaml` | test·build·smoke·Standing Requirements | Execute 완료 |
| 7 | `07-repair.yaml` | FAIL 시 격리 수정 + 재검증 | Verify FAIL |
| 8 | `08-learn.yaml` | solution 등재 + recurrence-tracker | 성공·실패 모두 |

**Anti-Ping-Pong**: `.claude/scripts/anti-ping-pong.py` (P1-C) — 같은 수정 3회+ 반복 감지 시 체인 중단 + rollback.

## 실행

```bash
# 단일 체인 실행
python .claude/scripts/workflow-run.py --chain 01-goal --input '{"user_prompt":"X 를 해라","session_id":"s1"}'

# 전체 체인 (goal → learn) — 앞 체인 출력(goal_id 등)이 다음 체인 입력으로 넘어간다
python .claude/scripts/workflow-run.py --full --input '{"user_prompt":"X","session_id":"s1"}'
# 중간부터 재진입 (INCOMPLETE 의 resume_chain · 필요한 값은 --input 으로)
python .claude/scripts/workflow-run.py --full --from 04-plan --input '{"goal_id":12}'

# REPAIR 종단 테스트 (P1-B)
python .claude/scripts/workflow-test-repair.py
```

## 상태·종료 코드 (2026-12-22)

| 체인 상태 | 뜻 | 종료 코드 |
|---|---|---|
| `OK` | 모든 단계를 실제 실행했거나 정상 조건 skip(`SKIP_WHEN`·`SKIP_FOREACH_EMPTY`) | 0 |
| `DRY` | `--dry` 미리보기 (실행 안 함) | 0 |
| `INCOMPLETE` | 필수 단계 미실행 — `SKIP_TOOL`(Claude 도구 단계)·`SKIP_NO_SCRIPT`·`SKIP_*_UNRESOLVED`·`SKIP_ARGS_UNRESOLVED`·`SUBCHAIN_INCOMPLETE` · 그 자리에서 멈춤 · **완료 아님** | 4 |
| `FAIL` | 단계 실패(`FAIL(n)`·`TIMEOUT`·`ERROR`) → `on_failure`(없으면 `on_halt`) 체인 | 1 |

- 이 실행기는 훅·스케줄·설치 모듈에 등록돼 있지 않은 **수동 실행 도구**다. 도구 단계(WebSearch·Edit·Agent)는 실행하지 않는다.
- 같은 체인 재진입은 `WORKFLOW_MAX_CHAIN_VISITS`(기본 3)회까지 — verify→repair→verify 복귀 허용 · 넘으면 `LOOP_DETECTED`.

## 관련

- `docs/ORCHESTRATION_AUDIT_1027.md` (외부 감사 · 9 체인 L2 상태)
- `plugins/exec_orch/skills/auto-planner.md` (기존 5 단계 확장)
- `.claude/rules/execution-contract.md § 7` (상황 적응형 실행)
- `.claude/scripts/supervisor.py` (FSM 상태 전환)
- `plugins/exec_orch/skills/skill-recurrence-detector.md` (Learn 체인 소스)
