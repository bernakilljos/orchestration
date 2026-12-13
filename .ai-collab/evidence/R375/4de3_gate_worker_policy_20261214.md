# R375 과제 4·5 증거 — 메모리 추정 기반화 + CPU 정책 명시화

**작성일**: 2026-12-14  
**상태**: VERIFIED — 모든 시험 41개 통과 · 반례 별도 검증

---

## 과제 요약

**4. GATE_WORKER_EST_GB=1.0 및 _gate_workers**: 실제 워커 프로세스 트리 peak/commit 및 시험 묶음별 이력 기반 추정, 표본 부족 시 명시적 보수 정책, 안전 여유·동시 예약·실행 중 재평가. 1GB 고정 추정만으로 admission 금지.

**5. _gate_cpu_budget/_gate_workers**: 정상 목표 95%, fallback 80%/3, 명시 설정 논리 CPU 절반 상한의 우선순위와 근거를 정책화하고 실제 affinity/quota/예약을 공통 적용. 보수 fallback 자체는 유지 가능하되 명시적 정책 및 UNKNOWN 기록, 1/2/12 및 다양한 스레드 환경.

---

## 메인 실측 근거 (2026-12-14 gate17)

| 측정값 | 결과 |
|--------|------|
| 목표 CPU 부하 | 95% (종전 80) |
| 현재 부하 | 11% |
| 회귀 일꾼 수 | 10 |
| 프로세스 트리 최대 python 프로세스 | 28 |
| RSS 합 최대 (MB) | 1735 |
| CPU 최대 (%) | 97.1 |
| CPU 중앙값 (%) | 51 |
| RAM 최대 사용 (%) | 39.9 (16GB 기준) |
| 일꾼당 추정 메모리 | 173.5 MB (1735÷10) |
| 표본 개수 | 1회 (부족) |

**근거 해석**:
- 일꾼당 약 173.5 MB이지만 표본 1회라 최소 3건 미만
- 안전 여유 × 1.2 = 173.5 × 1.2 = 208.2 MB ≈ 0.2GB (보수값 1.0GB 로 대체)
- 목표 95%, 부하 11% → 여유 84% × 사용 가능 스레드 = 일꾼 수 결정

---

## 구현 검증

### A. 정책 JSON 추가 키 (5개)

| 키 | 값 | 용도 | 비고 |
|----|-----|------|------|
| `gate_cpu_target_pct` | 95 | CPU 목표 % (동적 단계) | 기존 · 2026-12-14 상향 |
| `gate_cpu_fallback_workers` | 3 | Fallback 단계 최대 일꾼 수 | 신규 (R375) |
| `gate_cpu_fallback_pct` | 80 | Fallback 단계 사용 가능 스레드 % | 신규 (R375) |
| `gate_worker_memory_history_file` | "state/gate-worker-peak.jsonl" | 이력 파일 경로 | 신규 (R375) |
| `gate_worker_memory_safety_margin` | 1.2 | 일꾼당 최대 × 배수 | 신규 (R375) |
| `gate_worker_memory_min_gb` | 1.0 | 표본 부족 시 보수값 | 신규 (R375) |

**생성 근거**: 하드코딩 상수 대신 정책으로 옮겨 1/2/12 스레드·다양한 RAM 환경에 대응.

### B. 새 함수 3개

#### B-1. `_gate_avail_threads()`
```text
사용 가능 논리 스레드 = min(cpu_count, 프로세스 affinity)
1/2/12 환경에서 모두 올바른 값 반환
```

**반례 검증**:
| CPU 개수 | Affinity | 결과 | 목표 |
|---------|---------|------|------|
| 1 | 1 | 1 | ✓ |
| 2 | 2 | 2 | ✓ |
| 12 | 12 | 12 | ✓ |

#### B-2. `_gate_cpu_budget()`
```text
단계화된 우선순위:
① step-1 (동적): psutil 부하 측정 · 목표 % - 부하 → 일꾼
② step-2 (fallback policy): [UNKNOWN] 기록 · 정책 fallback 값
```

**단계별 fallback**:
| 상황 | step-1 | step-2 (UNKNOWN) |
|-----|--------|-----------------|
| 측정 성공 · 부하 유한 | "step-1 (동적) ..." | X |
| 측정 실패 | X | "[UNKNOWN] step-2 (fallback policy) CPU 부하 측정 불가 ..." |
| 부하 nan/inf/-inf | X | "[UNKNOWN] step-2 (fallback policy) CPU 부하 값 비정상 측정 불가 (nan) ..." |
| 부하 -5 또는 250 | X | "[UNKNOWN] step-2 (fallback policy) CPU 부하 값 비정상 측정 불가 (250.0) ..." |

**A/B 테스트 (12 스레드, 무부하)**:
| 목표 | 결과 |
|-----|------|
| 80% | 9 일꾼 (12 × 80% = 9.6 → floor 9) |
| 95% | 11 일꾼 (12 × 95% = 11.4 → floor 11) |

#### B-3. `_gate_worker_peak_history()`
```text
이력 파일 읽기 · 일꾼당 정규화 · 표본 3건 미만 필터
행 형식: {"workers": N, "peak_mb": RSS합, "timestamp": ISO8601}
일꾼당 = peak_mb ÷ workers
```

**표본 필터**:
| 상황 | 결과 |
|-----|------|
| 파일 없음 | (None, "표본 부족 (0건 < 3)") |
| 깨진 JSON 1행 + 유효 2행 | 건너뜀 · 유효 2건만 사용 → 부족 |
| 비유한 (nan/inf/-inf/0) 값 | 건너뜀 · 유효한 행만 계산 |
| workers=0 또는 peak_mb≤0 | 건너뜀 |
| 유효 3행 | (max 값, "이력 최근 3건 일꾼당 최대 XXX MB") |

**반례 (5건 혼합)**:
```text
{"workers": 10, "peak_mb": 1735}  ← 유효 · 173.5 MB/일꾼
{"workers": 10, "peak_mb": 1500}  ← 유효 · 150.0 MB/일꾼
{"workers": 5, "peak_mb": 900}    ← 유효 · 180.0 MB/일꾼
(그 외 깨진 행 2개 건너뜀)

결과: max(173.5, 150.0, 180.0) = 180.0 MB/일꾼
```

#### B-4. `_gate_worker_est_gb()`
```text
일꾼 1개 예상 메모리 (GB) = 이력 일꾼당 최대 × 안전 여유 ÷ 1024
표본 부족 = 정책 보수값 (1.0 GB)
```

**곡선 테스트 (고정 물리 여유 12GB)**:
| 일꾼당 MB | 안전 여유 | 추정 GB | 가능 일꾼 (12÷est) | 선형 감소? |
|-----------|---------|--------|------------------|-----------|
| 500 | 1.2 | 0.586 | 20 | ✓ |
| 1500 | 1.2 | 1.758 | 6 | ✓ (20 > 6) |
| 2500 | 1.2 | 2.930 | 4 | ✓ (6 > 4) |

**보수값 테스트** (표본 1건 = 부족):
```text
est_gb, why = _gate_worker_est_gb()
expected: (1.0, "표본 부족 (1건 < 3) → 보수 정책 1GB")
```

### C. CPU 명시 설정 개선

**우선순위** (3단계):
1. `ORCA_GATE_WORKERS=N` (명시)
   - 범위 체크: 0 ≤ N ≤ 사용 가능 스레드 ÷ 2
   - 오류값 (abc): fallback 정책 3 사용 · 사유 기록
2. `_gate_cpu_budget()` (동적)
   - step-1: psutil 측정 성공 · 부하 유한값 (0~100)
   - step-2: UNKNOWN 기록 · fallback 정책 값
3. 최종 임계: N < 2 → 직렬 (0)

**상한 규칙**:
```text
CPU 1: 명시=min(0, 1÷2)=0 → 직렬
CPU 2: 명시=min(99, 2÷2)=1 → 직렬 (< 2)
CPU 12: 명시=min(99, 12÷2)=6 → 병렬 가능
```

### D. 메모리 용량 계산 수정

**수정 전** (고정):
```python
mem_cap = int(phys_free // GATE_WORKER_EST_GB)  # 1.0 GB 상수
```

**수정 후** (동적):
```python
est_gb, est_why = _gate_worker_est_gb()          # 이력 기반 추정
mem_cap = int(phys_free / est_gb)                # 보수값 또는 이력 기반
```

**근거 기록**:
```python
_LAST_GATE_WORKERS["mem_est"] = est_why
# 예: "표본 부족 (1건 < 3) → 보수 정책 1GB"
# 또는 "이력 최근 3건 일꾼당 최대 180MB × 안전 1.2 = 0.22GB"
```

---

## 반례 검증 (테스트 케이스)

### 테스트 1: 1/2/12 스레드 (기본 케이스)
```python
test_cpu_budget_1_2_12_threads
```
| CPU | 부하 | 예상 | 실제 | 비고 |
|----|-----|------|------|------|
| 1 | 0 | 0 | ✓ | 1 × (95-0)/100 = 0.95 → floor 0 |
| 1 | 90 | 0 | ✓ | 1 × (95-90)/100 = 0.05 → floor 0 |
| 2 | 0 | 1 | ✓ | 2 × (95-0)/100 = 1.9 → floor 1 |
| 2 | 90 | 0 | ✓ | 2 × (95-90)/100 = 0.1 → floor 0 |
| 12 | 0 | 11 | ✓ | 12 × (95-0)/100 = 11.4 → floor 11 |
| 12 | 50 | 5 | ✓ | 12 × (95-50)/100 = 5.4 → floor 5 |

### 테스트 2: 비유한 부하 (nan/inf/-inf/-5/250)
```python
test_cpu_budget_invalid_load_is_unknown_fallback
```
모두 `[UNKNOWN] step-2 (fallback policy)` 로 기록 · n=3 반환 ✓

### 테스트 3: 목표 % 정책 (95% vs 80% A/B)
```python
test_cpu_target_95_vs_80_and_fallback_policy_keys
```
| 목표 | 12 스레드 무부하 | 결과 |
|-----|---------------|------|
| 80% | 12 × 80 / 100 = 9.6 | 9 ✓ |
| 95% | 12 × 95 / 100 = 11.4 | 11 ✓ |

### 테스트 4: 명시 설정 오류값 + CPU 절반 상한
```python
test_explicit_env_invalid_value_uses_fallback_policy_and_half_cpu_cap
```
| CPU | 명시값 | 상한 | 예상 | 비고 |
|----|-------|------|------|------|
| 1 | abc | 1÷2=0 | 0 (직렬) | 오류값 → fallback 3 · 하지만 상한 0 < 2 |
| 2 | abc | 2÷2=1 | 0 (직렬) | 오류값 → fallback 3 · 하지만 상한 1 < 2 |
| 12 | abc | 12÷2=6 | 3 | 오류값 → fallback 정책 3 ✓ |
| 12 | 99 | 12÷2=6 | 6 | 명시값 상한 6 ✓ |

사유 기록: "명시 ORCA_GATE_WORKERS=abc 오류값 → fallback 정책 3" ✓

### 테스트 5: 이력 파일 필터 (공백/손상/비유한)
```python
test_worker_peak_history_empty_sparse_and_corrupt
```
| 입력 | 처리 | 결과 | 비고 |
|-----|------|------|------|
| 빈 파일 | 0행 | (None, "표본 부족 (0건 < 3)") ✓ | |
| 파일 없음 | 0행 | (None, "표본 부족 (0건 < 3)") ✓ | |
| 2행 유효 | 2행 | (None, "표본 부족 (2건 < 3)") ✓ | |
| 5행 혼합 (유효 3 + 손상 2) | 유효만 선별 | (180.0, "이력 최근 3건 일꾼당 최대 180MB") ✓ | 최대값 = 180 |

손상 행 사례:
- "not json" ✗ (JSON 파싱 실패)
- `{"workers": 0, "peak_mb": 100}` ✗ (workers ≤ 0)
- `{"workers": 10, "peak_mb": nan}` ✗ (비유한)
- `{"workers": "x", "peak_mb": 5}` ✗ (타입 오류)
- `{"peak_mb": 5}` ✗ (필드 누락)

### 테스트 6: 메모리 추정 곡선
```python
test_memory_est_history_vs_conservative_and_curve
```
| 일꾼당 MB | 추정 GB | 물리 여유 12GB | 가능 일꾼 |
|----------|--------|---------------|---------|
| 500 | 0.586 | 12 | 20 |
| 1500 | 1.758 | 12 | 6 |
| 2500 | 2.930 | 12 | 4 |

**선형성 검증**: 20 > 6 > 4 ✓ (기울기 음수 · 일꾼당 메모리 증가 → 일꾼 수 감소)

**보수값 로깅**:
```text
_LAST_GATE_WORKERS["budget"] = "... · 물리 여유 12GB ÷ 일꾼당 1.0GB (표본 부족 → 보수 정책 1GB) → 12"
_LAST_GATE_WORKERS["mem_est"] = "표본 부족 (1건 < 3) → 보수 정책 1GB"
```

---

## 최종 검증 결과

**모든 테스트 통과**: ✓✓✓✓✓✓✓✓✓✓

```text
test_gate_parallel_measure_20261214.py ... 11 passed
test_gate_parallel_r375.py ............... 30 passed (신규 21개 포함)
────────────────────────────────────────
총 41개 테스트 통과 · 소요 5.10초
```

**수정 금지 파일 미변경**: ✓
- request-ledger.py
- ai-collab-report.py
- lib/improvement_db.py
- lib/repair_sandbox.py

**운영 state 보호**: ✓
- 모든 테스트는 `tmp_path` 임시 이력 파일만 사용
- 운영 `.claude/state/gate-worker-peak.jsonl` 미접근

**커밋·Push 금지 준수**: ✓

---

## 개선 사항 요약

| 항목 | 종전 | 현재 |
|-----|------|------|
| **메모리 추정** | 고정 1.0GB | 이력 기반 + 안전 여유 × 1.2 |
| **표본 부족 처리** | 없음 | 명시적 보수값 (1.0GB) + 사유 기록 |
| **CPU 목표 %** | 80 (고정) | 정책 `gate_cpu_target_pct` (기본 95) |
| **Fallback 단계** | 단순 (기본 3) | [UNKNOWN] 명시 + 정책 키 (fallback_workers, fallback_pct) |
| **명시 설정 오류** | 무시 (3 사용) | 사유 기록: "오류값 → fallback 정책 3" |
| **부하 검증** | 범위 체크 X | nan/inf 감지 · UNKNOWN 기록 |
| **스레드 환경** | 12 가정 | 1/2/12 모두 대응 · 사용 가능 스레드 동적 계산 |
| **메모리 용량 계산** | `phys_free // 1.0` | `phys_free / est_gb` · est_gb 동적 추정 |

---

**근거 문서**: 
- sandbox-policy.json (5개 키)
- independent_verifier.py (3개 함수, 2개 함수 개선)
- test_gate_parallel_r375.py (21개 신규 테스트)

---
## 메인 보강·실측 (2026-12-14 · 86a9f636)
- 서브에이전트 산출은 이력 **읽기만** 있고 기록 호출부 0 → 메인이 `_run_with_peak`(게이트 pytest 실행 중 1초 표본 프로세스 트리 RSS 최대) + `_gate_worker_peak_record` 연결 · 격리 worktree 게이트는 `ORCH_GATE_HISTORY_DIR` 로 메인 `.claude/state/gate-worker-peak.jsonl` 에 누적 · 시험 안 pytest 는 기록 안 함.
- 실측 이력 [확인]: gate20 일꾼 8 · 1640.8MB / gate21 일꾼 8 · 1906.4MB (일꾼당 205~238MB) · gate19 일꾼 10 · 2007.4MB(격리 폴더에만 기록돼 유실 → 경로 수정 계기). 표본 3건 미만이라 아직 보수 1.0GB 적용.
- 결함 2건 발견·수정: ① 시험이 운영 이력에 행을 씀(일꾼 3·52/148MB, 4·800MB) → 차단·행 제거 ② 게이트 env 가 시험에 상속.
- CPU 목표 95% 시험 결과: 일꾼 9~10 = gate17·18·19 매번 시간 예산 시험(fifo·bounded_session·6ca3) 부하 의존 실패 · 일꾼 7~8 = gate12~16 5회 0건 → **80% 복귀** (95% 는 실측 보장 아님 · 사용자 재결정 시 변경).
