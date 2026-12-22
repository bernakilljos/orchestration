# 7d59cb7b — 판정 3369 «공용 admission» 잔여 보완 (2026-12-23)

판정 3369행이 요구한 확인 8개(root · flag off · unknown cap · CLI rc · atomic lock/restart · .cmd · **공용 admission** · 정책 SHA) 중
12-17 보완표(`7d59cb7b_wrapper_contract_20261217.md`)에 `공용 admission` 이 없었다.

## 결함 [확인 · 실행]
`worker_cap` (자동 개발 래퍼·codex-auto·gemini-auto·router 가 쓰는 동시 실행 상한) 은 물리 RAM 표·CPU 만 보고
공용 `memory_admission`(commit·물리 여유 판정)은 보지 않았다.

| 조건 | memory_admission | worker_cap (수정 전) |
|---|---|---|
| commit 96% (여유 0.99GB) · 물리 RAM 50% · CPU 10% | blocked · 새로 시작 0 | **2** |

→ commit 이 바닥인데도 무인 자동 개발·워커가 새로 시작.

## 수정 (`.claude/scripts/lib/repair_sandbox.py` `worker_cap` +9줄)
- `memory_admission(cm, pol)` 이 `blocked` 면 0 · 사유 끝에 `공용 admission blocked → 0`
- constrained·unknown(측정 불완전)은 종전 값 유지 — 측정 불완전이 필수 실행을 막지 않게 (memory_admission 의 unknown 계약과 같음) · 판정 실패 = 종전 값
- 소비자 4곳(auto-dev-wrapper.bat · codex-auto.bat · gemini-auto.bat · router `_worker_count`)은 그대로 — 정본 함수 한 곳만.

## 역검증
- 새 시험 `test_agent_counts_by_memory.py::test_7d59_worker_cap_honors_common_admission_blocked` (반례 2: commit 여유 = 종전 값 · commit 필드 없음 = 막지 않음)
- 수정 전 판: 1 failed (`assert (2 == 0)`) → 수정 후 통과
- 기존 계약 시험 3파일 (test_agent_counts_by_memory · test_a9a4cd89_route_worker_cap_20261219 · test_adaptive_shadow_20261218): 수정 전 93 passed → 수정 후 94 passed (새 1)
- 실제 CLI (00:5x · 물리 RAM 61% · CPU 41%): `worker-cap claude` = 2 (정상 구간 값 불변)

## 남은 것
- 정책 SHA 확인 [미확인 · 다음 착수] · 확장 OFF/최소/PowerShell 비교 (ac9d67bc 공통 실측 · 유휴 필요)
- 코드 커밋은 gate117 묶음 (gate 뒤 SHA 기록)
