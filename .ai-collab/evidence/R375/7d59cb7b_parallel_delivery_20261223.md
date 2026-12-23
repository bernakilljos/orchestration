# R375 7d59cb7bc38b715b — 정책 → 실제 병렬도 전달 경로 (자연 실행 gate120 · 12-23)

리뷰 63d48c02 잔여: «확장 OFF/최소/PowerShell 동일조건 비교·실제 병렬도 전달·자연 로그». 이 문서는 **실제 병렬도 전달**과 **자연 로그**만 다룬다 (동일조건 비교는 유휴 PC 필요 · [미측정]).

자연 실행 = 12-23 09:34 사용자 작업 흐름의 gate120 (시험용으로 띄운 것 아님) · 결과 `regression-gate.23cbe2a75381.json`.

| 단계 | 값 | 근거 |
|---|---|---|
| 정책 파일 | `.claude/config/sandbox-policy.json` sha256 앞 12 = `ff7b62401ed6` · `mem_constrained_percent` 80 | 12-23 08:45 worker-cap stderr 지문과 같은 값 (보고 8937) |
| 환경 변수 덮어쓰기 | `ORCH_MEM_CONSTRAINED_PERCENT` 없음 | 셸 확인 |
| 정본 함수 | `repair_sandbox.admission_thresholds()` → constrained_pct 80.0 · block 90.0 · resume 75.0 · constrained_parallel 1 | 실행 출력 |
| 게이트 판정 | `independent_verifier.py:3479-3481` 같은 함수 호출 → commit 82.4% ≥ 80.0% → 직렬 | gate120 로그 «직렬 실행 — 메모리 빠듯 (commit 82.4% ≥ 80.0%)» · json commit_memory_pct 82.4 |
| 실제 일꾼 수 | 실행 기록 `worker_counts` [1, 1] · 시간 민감 단계 workers 0(직렬) | gate120 json |

판단: 정책 값 → 공용 admission → 게이트 일꾼 수까지 같은 정본이 끊김 없이 전달됨을 자연 실행 1건으로 확인 [확인] · 병렬(일꾼 ≥2) 쪽 전달은 이번 실행에 없었음 → gate119(commit 65.4% · worker_counts [6,1,8,1,8,1]) 기록이 반대편 사례 · 확장 OFF/최소/PowerShell 동일조건 비교는 [미측정].
