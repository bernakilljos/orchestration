# R375 ce4fcf09 · gate113 — 게이트 예산 이중 차감 · 비교 재시험 미실행 오분류 (2026-12-22)

대상: `.claude/scripts/lib/independent_verifier.py` (작업 폴더 판 · 스테이징·커밋 안 함) · 새 시험 `.claude/scripts/tests/test_ce4fcf09_gate_budget_20261222.py`

## 0. 전제 정정 [확인]

지시 전제 «표적 재시험이 게이트 고정 트리가 아니라 작업 트리 판으로 돌아 통과했다» 는 실측과 다르다.

- gate113 결과 `.claude/state/regression-gate.833ba1cb8bb1.json` `comparison_timing`:
  `baseline_returncode 3 · baseline_sec 1133.5 · rerun_returncode 3 · rerun_sec 5.86 · baseline_failed_ids [] · rerun_failed_ids []`
- `baseline_summary` = `rerun_summary` = `[regression-gate] 실행 안 함 — 총 시간 예산 소진 (예약 대기 포함)`
- 즉 기준선·재시험은 **한 번도 실행되지 않았다.** 통과한 것이 아니라 rc=3(실행 오류)·빈 실패 집합이었다.
- 재시험 위치: `_pytest_failures(cwd, picks, …)` 의 `cwd` = 게이트가 도는 폴더. gate113 로그 `폴더 %TEMP%\orch-gate-635bb3afba` (gate-isolated 가 트리 833ba1cb 를 펼친 격리 worktree) — 메인 작업 트리가 아니다.
  새 시험 `test_rerun_runs_in_the_gate_tree_not_the_main_working_tree` 가 수정 전·후 모두 통과 (게이트 폴더 = 실패 판 · 메인 작업 트리 = 통과 판 → 재시험이 실패를 다시 잡아 regression).

## A. 비교 재시험 미실행 오분류

| 항목 | 내용 |
|---|---|
| 원인 (수정 전 5438~5446) | `full_only = (fails − cfails) − bfails` — 재시험이 실행되지 않아 `cfails` 가 빈 집합이면 전체 실행 실패가 전부 «전체 전용» 이 됨. rc 검사(`bad`)는 `preexisting` 분기에만 있었다 |
| 결과 | 결정적 실패 `test_repo_has_no_opaque_dynamic_import` 를 «같은 조건 표적 재시험 통과 — 순서·부하 의존» 으로 기록 + `full_only_failures` 에 넣어 시간 민감 학습 근거(`timing_sensitive_tests`)로 사용 |
| 수정 (5474~5490) | `rerun_bad = rc ∉ {0,1} 또는 (rc=1 · 실패 목록 없음)` 이면 `full_only_failures = []` · `full_only_unverified` 에 보존 · status `blocked` · 사유 «비교 근거 불완전 — 표적 재시험 미실행·실행 오류 (재시험 rc · 기준선 rc · 요약 · 폴더)» |
| 유지 | 신규 실패(regression)·유효한 재시험의 순서 의존(blocked)·preexisting 근거 검사는 그대로 · 통과로 바뀌는 경로 없음 |

## B. 예약 이중 차감

### 실측 (gate113)
기준선 단계가 20:09:13~20:28:07 (1133초) 예약 대기 후 «총 시간 예산 소진». 그 시각 예약 표에 직접 pytest(kind=pytest · workers 1) 행이 20:09:16·20:11:24·20:24:17 에 생김.

### 재현 (tmp 예약 표 · 스레드 16 · 목표 80% · 개발 몫 2 스레드) — 수정 전
```text
[부하 70.0%] CPU 예산 = 1      [부하 63.75%] CPU 예산 = 2
예약 없음 · 부하 70%          → admit = 0 (직렬 실행)
직접 pytest 1 예약 · 부하 70% → admit = None | 다른 게이트 예약 대기 0초 초과 — 실행 안 함
병렬 · 예약 없음              → 일꾼 9 (11 − 개발 몫 2)
병렬 · 직접 pytest 2 예약     → 일꾼 7 (11 − 개발 몫 2 − 다른 예약 2)
```

- 병렬: 개발 몫 2 스레드를 «개발 lane 용» 으로 먼저 빼고(3362~3372), 그 몫 안에서 도는 직접 pytest 예약 2 를 «다른 예약» 으로 또 뺀다(3444~3446) → 같은 2 스레드 이중 차감.
- 직렬(gate113 경로 · 3292~3296): `다른 예약 1 + 내 몫 1 > 예산 1` 로 대기. 게이트가 먼저 시작했다면 같은 pytest 는 `direct_test_admit` 가 개발 몫 안에서 허용한다 → 도착 순서만으로 결과가 달랐다.
- 부하 이중 반영: 실행 중인 pytest 1 스레드(6.25%)는 부하 70% 에 이미 들어 있어 예산을 2 → 1 로 깎고, 예약으로 한 번 더 센다.

### 수정
- `_gate_dev_share_covered(other)` 신설(3255): 살아 있는 kind=pytest 예약(기존 `_live_reservations` 재사용) 중 개발 몫 안의 일꾼 수.
- 직렬 admission(3320~3326): `(other − cov) + mine ≤ cap` · 시간 민감 직렬 단계(serial=True)는 종전대로 전부 센다.
- 병렬(3391·3394·3404·3477~3481): 개발 몫을 실제로 뺀 경우(`dev_taken`)에만 `want −= other − cov`.
- 보수 유지: 몫 초과분·다른 게이트(kind=gate) 예약 전부 차감 · 예약 종류 조회 불가(UNKNOWN) = 0 · 정책 개발 몫 0 = 종전 동작 · 명시 `ORCH_GATE_WORKERS` 경로 무변경 · 목표 80%·임계값 무변경.

### 수정 후 같은 재현
```text
직접 pytest 1 예약 · 부하 70% → admit = 0 (직렬 실행)
다른 게이트 1 예약 · 부하 70% → admit = None (대기 · 그대로)
병렬 · 직접 pytest 2 예약     → 일꾼 9 (…다른 게이트 예약 2 (직접 시험 예약 2 중 개발 몫 2 스레드 안 2 = 이미 뺀 몫이라 다시 빼지 않음) → 9)
병렬 · 다른 게이트 2 예약     → 일꾼 7 (그대로)
```

### 예약 표 죽은 항목 [확인]
운영 `gate-reservations.json` 25행: 죽은 PID 22 · PID 재사용 1 (4700 = RuntimeBroker.exe · 생성 시각 불일치) · 살아 있는 pytest 2.
`_gate_other_reserved`·`_live_reservations` 는 pid 존재 + 생성 시각 일치 행만 센다 → 죽은 행은 합계에 안 들어감 (결함 아님 · 수정 없음). 파일에서 지워지지 않고 쌓이기만 한다 (자기 행만 `_gate_release` 가 지움).

## 검증

| 구분 | 명령 | 수정 전 | 수정 후 |
|---|---|---|---|
| 새 시험 12건 | `python -X utf8 -m pytest -p no:xdist -p no:cacheprovider -q tests/test_ce4fcf09_gate_budget_20261222.py` | 3 failed · 9 passed (수정 전 판 거울 폴더) | 12 passed |
| 기존 계약 묶음 1 (9파일) | 같은 옵션 · shared_admission·resv_fairness·resv_numeric_edges·agent_counts·file_order·direct_admission_wired·cpu_samples_median·parallel_measure·gate_parallel_r375 | 237 passed | 237 passed |
| 기존 계약 묶음 2 (7파일) | gate_r375_b2·web_control·parallel_snapshot_gates·nodeid_sets·timing_isolation·judge_wait_dev_residual·xdist_gate_hardening | 179 passed · 1 skipped | 179 passed · 1 skipped |
| 기존 계약 묶음 3 | phase12_self_heal_ops | 19 passed | 19 passed |

수정 전 실패 3건 = `test_serial_gate_does_not_wait_for_pytest_inside_dev_share` · `test_parallel_budget_subtracts_dev_share_once` · `test_unrun_comparison_is_not_recorded_as_order_dependent`.

## 미확인·남은 것

- [미확인] 실제 게이트(격리 worktree) 한 회차에서 수정 판이 대기 없이 도는지 — 수정이 스테이징 전이라 gate114 에는 반영되지 않음.
- [미수정] 다른 게이트(kind=gate) 예약의 «부하 + 예약» 이중 반영 — 프로세스 트리 CPU 실측이 있어야 덜어 줄 수 있음 (미측정 = 보수 유지).
- [미수정] gate113 결과 파일·이력 1행에 남은 잘못된 `full_only_failures` (학습 창 30회차 안에서 그 시험을 직렬 단계로 보냄 · 판정은 그대로) — 상태 파일은 수정 범위 밖.
- [미수정] 예약 표 죽은 행 누적 (기능 영향 없음).
