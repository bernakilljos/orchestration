# Q05 (R795) · 기준선 초안 «다음 단계» 주장 실제 소스 대조 (2026-12-14)

`Q05_multiagent_baseline_20261214.md` 는 서브에이전트 초안(사실 표기 없음 · 메인 메모로 [미검증 초안]) — 그 «구현 로드맵» 항목을 소스 grep·파일 확인으로 대조.

| 초안 항목 (미구현으로 적힘) | 실제 | 근거 |
|---|---|---|
| Phase 4 RAM 기반 동시 에이전트 수 | **이미 있음** | `.claude/scripts/lib/repair_sandbox.py` `agent_counts_by_memory` · `memory_admission` · `worker-cap` (execution-contract §7 정본) [확인] |
| Phase 4 backpressure (큐 가득) | 훅 기록 경로엔 있음 | `state_db.SPOOL_MAX_EVENTS` 5000 · spool-full 반환 (476974b7 실측 경로) [확인] · 에이전트 배정 큐엔 없음 [확인: grep 0] |
| Phase 5 YAML for_each/switch/when | **미구현 확인** | `.claude/scripts/workflow-run.py:16` «for_each / switch / when 복잡 구문은 TODO (현재 steps 선형만)» [확인] |
| Phase 5 step retry policy | 일부 | `agent_sdk.py` 에 retry 관련 필드 · workflow-run 단계별 retry 는 미확인 [추정] |
| Phase 2 handoff-log.md 자동 생성 | **이미 있음(셸)** | `plugins/exec_orch/hooks/hook-08-ai-handoff.sh` 가 `.claude/tasks/handoff-log.md` 에 «[HANDOFF auto]» 기록 · 실제 파일 존재(11-18 기록) [확인] · 초안은 Python 만 찾아 놓침 |
| Phase 2 implementation-report 자동 감지 | 없음 | 스크립트·훅 grep 0 [확인] |
| Phase 6 ORCH_OFFLINE_DISABLED (Local LLM OFF) | 변수 없음 | grep 0 · 단 라우터(route.py·lib/router.py)에 ollama/offline 라우팅 자체가 없음 [확인] → 로컬 LLM 은 `exec_offline` 플러그인 수동 명령만 · 정책 «Local LLM OFF» 는 현재 코드상 이미 꺼진 상태 [확인] (별도 스위치 신설 불필요 — 추가하면 표시만 있고 소비자 없는 설정 = 헌장 A3 위반) |

결론: 초안의 미구현 7항목 중 3항목은 이미 구현(초안 오류) · 1항목은 정책상 불필요 · 실제 미구현 = workflow DAG 분기 구문 · implementation-report 감지 · 배정 큐 backpressure. 다음 개발 후보 = workflow-run for_each/when (소 · 독립).

## 개발 (같은 날) — workflow-run for_each·when
- `.claude/scripts/workflow-run.py` `run_step`: when(단일 변수 · 거짓 = SKIP_WHEN) → for_each(리스트·JSON 리스트 · 항목마다 `{item}` 치환 실제 실행 · 하나라도 실패 = 그 실패 상태) · 식(`{adopt_list + gaps}`·점 경로)·없는 변수·리스트 아님 = `SKIP_*_UNRESOLVED` 로 정직 표시(종전: for_each 를 무시하고 한 번만 실행) · tool 단계는 종전대로 SKIP_TOOL · switch 미구현.
- 시험 `test_q05_workflow_foreach_when_20261214.py` 13 pass (실제 하위 프로세스 · 결과 파일 대조) · 수정 전 코드 11 fail [확인].
- 한계: 실제 `.claude/workflows/*.yaml` 의 for_each 는 대부분 tool 단계·식이라 이번 변경으로 실행되지는 않음 (정직 SKIP 표시) [확인].
