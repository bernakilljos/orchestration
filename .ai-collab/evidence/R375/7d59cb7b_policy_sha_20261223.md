# R375 7d59cb7bc38b715b — 정책 SHA 확인 (2026-12-23)

판정 3369행 확인 8개 중 마지막 항목 «정책 SHA 확인».

## 1. 실측 (고치기 전)

- AUTO_DEV 실행기 `setup/scripts/auto-dev-wrapper.bat` 2.5단계는 `repair_sandbox.py worker-cap claude` 의 stderr 를 `auto-dev.log` 에 붙인다 (`2^>^>"%LOG%"`).
- worker-cap 값은 정책 파일 2개로 정해진다 [확인 · 코드]: `.claude/orca-workers-config.json` (모델별 설정 · `worker_cap`), `.claude/config/sandbox-policy.json` (RAM 표·CPU 목표·admission 임계 · `_policy`).
- 종전 stderr = 사유 문장만 → 실행 기록만으로는 **어느 정책 판으로 상한을 정했는지 알 수 없음** [확인].
- 정책 판 정본은 git 이력뿐 (템플릿 안 버전 필드 없음 · 판정에서 인정한 기존 상태).

## 2. 변경 (최소)

- `repair_sandbox.py` `main` worker-cap 분기: stderr 사유 끝에 ` · 정책 orca-workers-config.json=<sha12> sandbox-policy.json=<sha12>` 추가 (`_policy_fingerprint` · 파일 없음 = «없음» · 읽기 실패 = «읽기 실패(종류)» · 추정값 X).
- stdout 숫자 한 줄은 그대로 → bat 실행기(auto-dev·codex-auto·gemini-auto) 소비 계약 불변. `worker_cap()` 반환 dict(reason)도 그대로 → 기존 단언 영향 없음.
- 이 PC 실제 출력: `… → 1 · 정책 orca-workers-config.json=3afdc5526152 sandbox-policy.json=ff7b62401ed6` (각 파일 마지막 커밋 1b9fd508 · 3693c944).

## 3. 역검증

- 새 시험 `test_agent_counts_by_memory.py::test_7d59_worker_cap_cli_logs_policy_fingerprint` — 기대값은 시험이 파일을 직접 sha256 (모듈 함수 결과를 믿지 않음).
- 고치기 전 판(스테이징 판 repair_sandbox.py) → **1 failed** · 고친 판 → **1 passed**.
- 기존 계약 시험(worker_cap 계열 3파일·repair_sandbox 39파일): 실행 결과는 코드 묶음 커밋에 함께 적는다 (이 문서 시점 실행 중).

## 4. 남은 것

- 코드는 다음 게이트 묶음 (gate118 뒤) · 이 문서는 문서만.
- 확장 OFF/최소/PowerShell 비교 = ac9d67bc 공통 실측 · 유휴 필요 · 미측정 유지.
- 병렬도 전달 경로 없음(래퍼는 Claude 1개만 실행) — 상태 명시 유지 · 필요 여부 판정 요청.
