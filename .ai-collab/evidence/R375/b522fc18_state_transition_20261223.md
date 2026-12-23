# R375 b522fc181f818b59 잔여 — admission 상태 전이·경계·예약 실행 증거 (2026-12-23)

## 요구 원문 (state.json review_items_seen)
> Microsoft 공식 … memory-performance-information 및 … introduction-page-file , Kubernetes 해외 운영 설계 … node-pressure-eviction 의 soft/hard threshold·grace·oscillation 방지 원문 확인. 설치 버전 및 국내외 관련 사례 추가 조사. 타 시스템 임계값 그대로 적용 금지.

최신 부분 판정 잔여 (리뷰 5160행): «국내 운영 사례·71.3/80 반례 실제 재현 및 상태 전이 근거 미확인. 임계치 완화 금지.»

## 이번 범위 (Claude 몫)
- 71.3/80 반례: 이미 eef8804a(커밋 d5202647 · gate32 pass · 보고 7115행)에서 재생·시험 8건으로 제출됨 → 재제출 아님. 이번엔 같은 입력의 판정 사유만 다시 확인하고, 아직 없던 **시간 순 상태 전이**(히스테리시스·최소 유지)·경계 스윕·측정 이상·예약 장부를 실제 함수로 실행했다.
- 국내 운영 사례 조사: 수행하지 않음 [미확인] (공개 패키지명 외 검색 제한 · 이번 범위 밖).
- 임계값 변경 없음 · 코드 수정 없음.

## 실행
`python -B .ai-collab/evidence/R375/b522fc18_state_transition_20261223.py` → `b522fc18_state_transition_20261223.json`
- 판정 = 실제 `repair_sandbox.memory_admission / admission_now / reserve_memory` · 정책 = 실제 `sandbox-policy.json` (읽기만).
- 측정 입력은 [예시] 합성값 (현재 실측 1건만 [확인]) · 상태 파일은 임시 폴더 (`ORCH_MEM_ADMISSION_STATE`·`ORCH_MEM_RESERVATIONS`) · 감사 훅으로 운영 `.claude/state` 쓰기 열기 0건 [확인].

정책 정본 값 [확인]: 진입 80 · 차단 90 · 재개 75 · gap 5 · 최소 유지 60초 · 정상 병렬 3 · 제한 1 · commit 최소 여유 2GB · 물리 최소 여유 1GB · 작업당 1.0GB×1.2.

### 1. 현재 실측 [확인] (12-23 12시대)
commit 80.5% (20.69/25.69GB · 여유 5.0GB) · 물리 68.8% (여유 4.9GB) → `constrained` · 새로 시작 1.

### 2. 71.3/80 사례 [확인 · 입력 예시]
commit 71.3% · 물리 80.0% → `blocked` 0 · 사유 «RAM 표: 물리 RAM 80.0% · 구간 그 이상 기준 0~0 → 신규 실행 대기». commit 기준이 아니라 사용자 RAM 표(물리 80%↑ = 0)가 차단 원인 — eef8804a 결론과 같음.

### 3. 경계 스윕 [확인]
| 물리 RAM % (commit 71.3) | 69.0~79.9 | 80.0 | 80.1·81.0 |
|---|---|---|---|
| 단계 | normal | blocked | blocked |

| commit % (물리 60) | 74.9~79.9 | 80.0~90.0 | 90.1·91.0 |
|---|---|---|---|
| 단계 | normal | constrained | blocked |

경계 포함 방식: 진입 `pct >= 80` · 차단 `pct > 90` · RAM 표 0 구간은 80.0 포함.

### 4. 시간 순 상태 전이 (admission_now · 직전 단계 = 임시 상태 파일) [확인]
| 단계 | 입력 (commit/물리) | 결과 | 등급 | 근거 |
|---|---|---|---|---|
| t0 | 60/55 | normal | S | |
| t1 | 92/55 | blocked | C | 강화는 즉시 |
| t2 | 86/55 · 120초 경과 | blocked | C | blocked 해제선 = 90−5 = 85% 위 → 유지 (히스테리시스) |
| t3 | 84/55 · 120초 경과 | constrained | B | 85% 아래 · 재개선 75% 위 |
| t4 | 70/55 · 0초 | constrained | B | 최소 유지 60초 미충족 |
| t5 | 70/55 · 30초 | constrained | B | 최소 유지 미충족 |
| t6 | 70/55 · 61초 | normal | S | 최소 유지 충족 |
| t7 | 70/80 | blocked | C | RAM 표 0 구간 즉시 |
| t8 | 70/70 · 0초 | blocked | C | 최소 유지 미충족 |
| t9 | 70/70 · 61초 | normal | S | |

K8s 원문의 «evictionPressureTransitionPeriod(진동 방지 유지 시간)» · soft/hard 2단계 구조와 대응: 진입 80(soft 성격)·차단 90(hard 성격) · 완화 전 최소 유지 60초 · 값은 이식하지 않음 (기존 `b522fc18_k8s_eviction_vs_admission_20261220.md` 의 구조 대조를 실행으로 확인).

### 5. 측정 이상 [확인]
120초 지난 측정 → unknown(1) · commit NaN → unknown(1) · 물리 NaN → unknown(1) · free 누락+commit 95% → blocked(0) · 미측정 → unknown(1). normal 로 새는 경우 0.

### 6. 예약 장부 reserve_memory (별도 프로세스 · 30초 제한)
| 조건 | 결과 |
|---|---|
| B: 장부 경로만 + PYTEST_CURRENT_TEST (기존 시험 test_r375j 와 같은 조건) · 4 스레드×2개 요청 | 0.81초 반환 · 총 3개 허가 = 공식 용량 3 이하 [확인] |
| A1: 히스테리시스 기록 경로 + 장부 경로 둘 다 (pytest 밖 기본 분기) · 1 스레드 | **30초 시간 초과 (반환 없음)** [확인] |
| A2: 환경 변수 없이 임시 root (REPAIR_SANDBOX_ROOT) · 1 스레드 | **30초 시간 초과** [확인] |

## 발견 결함
**reserve_memory 가 pytest 밖에서 자기 잠금으로 멈춤 (단일 스레드에서도 재현).**
- `.claude/scripts/lib/repair_sandbox.py:813` `_ADM_THREAD_LOCK = threading.Lock()` (재진입 불가)
- `.claude/scripts/lib/repair_sandbox.py:1166` `_MemBook.__enter__` 가 `_ADM_THREAD_LOCK.acquire()` 를 잡은 채
- `.claude/scripts/lib/repair_sandbox.py:1327` `reserve_memory` → `admission_now(...)` → `:1018` `with _ADM_THREAD_LOCK:` 에서 같은 잠금을 다시 기다림 (히스테리시스 기록 경로가 None 이 아닐 때 = pytest 밖 모든 실행 · 운영 경로 포함)
- 기존 시험은 `test_r375j_memory_admission.py:229-230` 처럼 `ORCH_MEM_ADMISSION_STATE` 를 지우고 pytest 안(기록 경로 None)에서만 장부를 시험 → 이 분기를 한 번도 지나지 않음.
- 영향 호출부: `.claude/scripts/lib/agent_registry.py:251` `run_dag` 의 `_sbp.reserve_memory(...)` (운영 진입 = `agent_registry.py resume` CLI) [확인: 호출부 · 운영 실제 멈춤은 운영 state 에 쓰게 되어 미실행 → 같은 분기라 [추정]].
- 재현 명령 (임시 폴더만 씀):
```text
cd C:\pjt\orchestration_v1
T=$(mktemp -d); REPAIR_SANDBOX_ROOT=$T timeout 30 python -B -c "import sys,time; sys.path.insert(0,'.claude/scripts/lib'); import repair_sandbox as rs; cm={'measured':True,'percent':60.0,'free_gb':8.0,'phys_free_gb':8.0,'phys_percent':55.0,'phys_total_gb':15.7,'ts':time.time()}; print(rs.reserve_memory(1,owner='probe',cm=cm)['level'])"; echo rc=$?
```

- 출력: `rc=124` (출력 없음 · 남은 파일 `_memory-reservations.json.lock` 1개) · faulthandler 스택: `repair_sandbox.py:1018 in admission_now ← :1327 in reserve_memory`.
- 코드 수정 금지 범위라 고치지 않음.

## 판정
**부분 (PARTIAL)** — 상태 전이·히스테리시스·최소 유지·경계·측정 이상은 실행으로 확인 [확인] · 71.3/80 은 eef8804a 기존 근거 연결 · 국내 사례 [미확인] · 실행 중 예약 장부 자기 잠금 결함 발견(개발 필요 · 별도 수정 후 역검증 대상).
