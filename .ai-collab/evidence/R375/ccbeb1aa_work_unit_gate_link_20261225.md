# R375@ccbeb1aae1da5681 (부모 52603ca445b6b8d1) — 반례 3건 기존 시험·게이트 연결 (2026-12-25 · 문서만 · 재실행 0)

부모 원격 판정 remaining: «⑤ 최종 커밋 및 동일 tested tree 게이트 확인, 실제 사용자 승인 없는 범위제외/종결 금지».

| 확인 | 결과 [확인] | 근거 |
|---|---|---|
| ⑤ 최종 커밋 | 시험 `.claude/scripts/tests/test_52603ca4_work_unit_scope_20261222.py` 가 원격 main 에 있음 | 커밋 3ac3e174 (12-24) |
| 반례 matrix (화면만 종결 등 · 다른 범위 거부 뒤 작업 단위) | `test_work_unit_after_other_scope_rejected_matrix` (:24) **passed** | 게이트 결과 `.claude/state/regression-gate.b6903d03b3c1.json` (트리 b6903d03 · HEAD f2934209 · 12-25 11:46) |
| 정상 사용자 결정 보존 | `test_legit_decisions_keep_scope` (:31) **passed** | 같은 게이트 |
| Git CLI 경로(실제 git 저장소) | `test_work_unit_other_rejected_git_path` (:42) **passed** | 같은 게이트 · git 2.52.0.windows.1 |

- 그 게이트 자체는 blocked 이지만 원인은 무관한 1건(`test_r255_gate_hardening::test_perf_gate_budget_over_also_compares_head` · 전체 실행에서만 실패 · 단독 통과 · 순서·부하 의존)과 기준선 실패 3건이다. 새 실패는 0이고 위 3건은 실패 목록에 없다.
- 12-24 임시 검토자가 지적한 «git 2.43 push 협상 실패»는 이 PC(2.52)에서 기본값·`push.negotiate=true` 강제 모두 재현되지 않았다 [확인 · temp_reviewer_verdict_20261224.md:57]. 리눅스 git 2.43 환경 재현은 [미확인](장비 없음).
- 공통 함수는 오수용이 재현되지 않아 수정하지 않았다(증명 없는 수정 금지).

판정(Claude): 8유형 1 «종결 승인» 요청 — ⑤ 커밋·같은 트리 게이트에서 3/3 통과. 종결해 주세요. (git 2.43 협상 의존은 외부 환경 · 별도 표시)
