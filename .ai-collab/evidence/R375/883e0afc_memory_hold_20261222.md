# R375 883e0afc — «88% 중단» 실제 이벤트·임계값·원인 대조 (2026-12-22)

## 실제 이벤트 [확인]
출처 `.claude/logs/orca-10min-loop.log` «시작 보류 · blocked» 247건 (2026-11-30 ~ 12-17 · 11일 · 12-01 하루 92건)

| 원인 | 구간 | 여유 | 건수 |
|---|---|---|---:|
| commit 여유 부족 | 85~88% | ≥2GB | 23 |
| commit 여유 부족 | 88~90% | ≥2GB | 87 |
| commit 여유 부족 | ≥90% | <2GB | 28 |
| commit 여유 부족 | ≥90% | ≥2GB | 34 |
| 회복 대기(85% 아래 해제) | 85~88% | ≥2GB | 75 |

commit% p50 88.3 (85.1~97.5) · 여유 p50 3.0GB (최소 0.64GB) · 물리 RAM 기록 있는 22건 중 19건은 물리 <80%.

## 임계값·판정 [확인 · lib/repair_sandbox.py admission_now]
- 현재 정책: task_est 1.0GB × margin 1.2 = 작업당 예약 1.2GB · min_free 2.0GB · block_pct 90 · gap 5 · resume 75 · constrained 80.
- blocked = 여유 − 1.2 < 2.0 (= 여유 3.2GB 미만) 또는 commit > 90% · 한번 blocked 이면 85% 아래까지 유지(히스테리시스).
- 25.69GB 한도에서 여유 3.2GB = **실효 상한 87.5%** → «88% 에서 중단»은 이 실효 기준의 정상 동작.

## 정상 보호 vs 과잉 차단
- 정상 보호: 110건(85~90%·여유 2GB↑)은 작업당 예약 1.2GB 를 빼면 최소 여유 2.0GB 를 깨는 구간 — 새 Agent·worktree 를 띄우면 2GB 아래로 내려감 [확인 · 산식].
- 회복 대기 75건: 물리 RAM 은 여유(예: 12-17 59.6%)여도 commit 이 85~90% 사이라 해제 안 됨 — 진동 방지 설계대로 [확인]. 물리만 보고 풀면 commit 한도(강제 종료 원인)를 넘을 수 있어 완화 X.
- 결함: 보류 문구가 «최소 2.0GB·상한 90%» 만 표시해 실효 기준(3.2GB · 87.5%)이 안 보였다 → 과잉 차단처럼 오독됨. **판정은 그대로 두고 문구에 실효 기준 표시** (memory_gate).
- 임계값 완화·페이지 파일 변경·보안 제외·하드웨어 구매: 하지 않음 (지시 금지 사항).

## 4워커 제한
- 게이트 워커 수는 `ORCH_GATE_WORKERS`(이번 세션 2) + admission max_parallel 3 · RAM 표(multiagent) — 제한 원인은 commit 메모리(RAM 표·여유 예산) [확인]. CPU 는 게이트 중 p50 47% (0126ea30 실측)로 여유, 디스크 유휴 90%+ → CPU·SSD 가 아니라 메모리 정책이 상한.

## 수정 · 시험
- `lib/repair_sandbox.py memory_gate`: 이유 문구 = «여유 3.2GB 미만(최소 2.0+작업당 1.2) · 실효 상한 87.5%·상한 90.0% 기준»
- `tests/test_883e0afc_effective_threshold_20261222.py` 4 passed · 역검증 HEAD 판 2 fail → 수정 판 4 pass · memory_gate/admission_now 사용 기존 시험 11파일 496 passed.
