# R824 · c1f33f5f — RAM·CPU·I/O 통합 자원 제어 및 실측 보완 · 1단계 읽기 전용 대조

- 지시 원문: `git show c1f33f5f -- .ai-collab/reviews/R375.md` 추가 줄 (7항목) · R824/ce4fcf09·9764da29·49e857ea 통합 (짝 문서: `R824_9764da29_file_io_inventory_20261218.md` · `R824_49e857ea_accel_tech_applicability_20261218.md`)
- 작성 2026-12-18 14:3x KST · 소스·시험·설정 수정 0 · git 쓰기 0 · 페이지 파일·보안·임계값 변경 0 · 무거운 실행 0 (회귀 게이트 진행 중)
- 사용자 전달 Claude 보고(«16GB · commit 88% 에서 2회 중단 · 워커 4 · 25~30분») 는 **미검증 주장**으로 두고 기록으로 확인/반증했다.
- 표기: [확인] 직접 관측(명령·기록 인용) · [추정] · [미확인]/미측정
- 원시 자료·스크립트: `%TEMP%\claude\s\516258475300\scratchpad\r824_io\` (bench_workers.py(미실행) · record_ev2.py)

## 0. 요구사항 체크리스트

| # | 원문 요구 | 상태 | 근거 |
|---|---|---|---|
| 1 | admission/worker/reservation/Stop-reentry/상태줄 호출부와 `_gate_mem_need`·`_mem_reading`·`_gate_other_reserved`·`_live_reservations` 구현·설정·시험 대조 · 물리 vs commit 분리 · 트리 중복 합산 · psutil 의미/UNKNOWN · 사양 탐지 | 완료(정적+1회 읽기) · hard fault/디스크 지연은 1회 표본만 | §1 |
| 2 | 메모리 프로파일링·누수 (워커별 import/collection/setup/call/teardown peak) | 미측정 | 계획만 §3 |
| 3 | Memory-aware scheduling·backpressure·hysteresis 반례 | 정적 대조만 (기존 구현 확인) · 반례 시험 미실행 | §1.3 · §3 |
| 4 | 88% 중단 2회 실제 이벤트·임계값·시점·재개 대조 · 정상/과잉 구분 · 4워커 근거 | 완료 | §2 |
| 5 | 워커 수별 cold/warm 3회 교차 · 32/64GB 조건부 | 미측정 (스크립트만) · 조건부 모델만 | §3 · §4 |
| 6 | 공식 URL 5개 · 해외 사례 원문 확인 | 5개 read · 해외/국내 사례 미확인 | §5 |
| 7 | 기존 7계층·force_full·NO_REUSE·7200초·보안·승인 유지 | 준수 (변경 0) | §6 |

## 1. (지시 1) 구현·설정·시험 대조 [확인]

### 1.1 이 PC 사양 (읽기 전용 탐지)
| 항목 | 값 | 출처 |
|---|---|---|
| CPU | 12th Gen Intel Core i7-1260P · 물리 12 · 논리 16 | `Win32_Processor` · `psutil.cpu_count(logical=False)`=12 |
| RAM | 15.69 GB (OS 기준) | `commit_memory()` phys_total_gb |
| 페이지 파일 | C:\pagefile.sys **고정 10,240 MB** (Initial=Max · AutomaticManagedPagefile=False) · 현재 사용 768 MB · 최대 1,786 MB | `Win32_PageFileUsage`·`Win32_PageFileSetting` |
| Commit 한도 | 27,584,745,472 B (= 25.69 GiB ≈ RAM + 페이지 파일) | `Get-Counter \Memory\Commit Limit` |
| 디스크 | Samsung MZVL4256HBJD NVMe SSD · C: NTFS | `Get-PhysicalDisk`·`Get-Volume` |
| GPU | Intel Iris Xe (공유 메모리) · NVIDIA 없음 | `Win32_VideoController` · `nvidia-smi` 없음 |
| 1회 표본 (게이트 진행 중 · 14:3x) | Pages Output/sec **0** · Pages/sec ≈1,576~1,649 · Page Faults/sec ≈126k~136k · Available 3,315 MB · Committed 19.56 GB · Avg Disk sec/Transfer 0.14~0.18 ms | `Get-Counter` 2표본 |

→ 사용자 보고 «16GB» 는 [확인] (15.69 GB). 1회 표본 시점에는 페이지 아웃(Pages Output/sec) 0 · 디스크 지연 0.2 ms 미만 — 그 순간 물리 압박에 따른 쓰기 페이징은 없었다 [확인 2표본 · 일반화 금지].

### 1.2 측정 경로 — 물리 vs commit 분리
| 지표 | 읽는 곳 | API/필드 | 실패 처리 |
|---|---|---|---|
| 시스템 commit 사용/한도/여유, 물리 여유·총량 | `lib/repair_sandbox.py:119-163` `commit_memory()` | Windows `psapi.GetPerformanceInfo` (CommitTotal·CommitLimit·PhysicalAvailable·PhysicalTotal × PageSize) — **psutil 아님** | 예외·실패 → `{"measured": False, "reason": …}` (0 으로 채우지 않음) |
| 측정값 검증 | `repair_sandbox.py:818-841` `_measure_problems` · `independent_verifier.py:1249-1262` `_mem_reading` | 유한·범위·신선도 60초 | `unknown` 단계 (선택 작업 제한 · 필수는 계속) |
| 게이트 프로세스 트리 피크 | `independent_verifier.py:2404-2447` `_run_with_peak` | psutil `memory_info()` · `rss` 합(2421-2422) + Windows `private` 합(2423-2425) · 1초 표본 | psutil 없음 → 기록 안 함(UNKNOWN) |
| CPU 부하 | `independent_verifier.py:2347-2388` `_gate_cpu_budget` | `psutil.cpu_percent(interval=0.5)` · affinity | 실패 → step-2 fallback min(3, 스레드×80%) + `[UNKNOWN]` |

- 트리 `rss` 합은 공유 페이지(DLL·파이썬 런타임)를 프로세스마다 다시 셈 → **과대** [확인 코드 2421] · `private`(=PrivateUsage) 합은 commit 몫이라 중복 없음 [확인 공식: psutil «On Windows maps to PrivateUsage (private committed pages only)»].
- **호환 위험 [확인]**: psutil 개발 문서(https://psutil.io/api/)에 «eliminated old aliases: `wset` → `rss`, … `pagefile` and `private` → `vms`». 설치판 7.2.2 에는 `private` 필드가 있음(`memory_info()._fields` 출력에 'private') — 상위 버전으로 올리면 `getattr(i, "private", None)` 가 None 이 돼 peak_commit 이 조용히 미기록될 수 있음 [추정 · 기록은 UNKNOWN 쪽이라 안전 방향].

### 1.3 판정·예약·재진입 호출부
| 구성 | 파일:줄 | 핵심 | 시험(파일 수 · 예) |
|---|---|---|---|
| 임계값 정본 | `repair_sandbox.py:790-815` `admission_thresholds` | constrained 80 · block 90 · resume 75 · min_commit_free 2 GB · min_phys_free 1 GB · 작업당 1.0 GB × margin 1.2 · min_hold 60초 (정책 `.claude/config/sandbox-policy.json` `max_commit_percent`·`mem_constrained_percent`·`mem_resume_percent`·`min_commit_free_gb`·`agent_est_gb`) | `memory_admission` 9개 (test_agent_counts_by_memory · test_gate_r375_b2 · test_gate_parallel_measure_20261214 …) |
| 공통 admission | `repair_sandbox.py:844-907` `memory_admission` | blocked = commit% > 90 **또는** commit 여유 − 1.2 GB < 2 GB **또는** 물리 여유 − 1.2 GB < 1 GB **또는** RAM 표 0 구간 · hysteresis(prior) | 위와 같음 |
| RAM 표 | `repair_sandbox.py:424-470` `agent_counts_by_memory` + 정책 `agent_counts_by_memory.multiagent` | 물리 RAM % ≤40→4~6 · <50→3~4 · <60→2~3 · <70→1~2 · <80→1 · **≥80 → 0 (신규 실행 제한)** · 16GB 기준 배수(8GB 0.5 · 32GB 2 · 64GB↑ 4) · 상한 논리 코어 | 2개 (test_agent_counts_by_memory · test_phase20_v10_safety) |
| 예약 장부 | `repair_sandbox.py:1014-1513` (`reserve_memory` 1237 · `release_memory` 1398 · `_live_mem` 1092 · `_live_reservations` 1494) | OS 잠금 안에서 판정+예약 · 손상 = 장부 사용 불가(덮어쓰지 않음) | `_live_reservations` 3개 (test_shared_admission_20261217 …) |
| 게이트 예약 | `independent_verifier.py:2634-2700` `_gate_other_reserved`·`_gate_reserve`·`_live_reservations`(2682) | 손상 = `-1, [UNKNOWN]` → 호출자 보수값 | `_gate_other_reserved` 4개 (test_gate_parallel_r375 · test_r824_timing_isolation_20261214 …) |
| 게이트 시작 여유 | `independent_verifier.py:831-849` `_gate_mem_need` (호출 1187·4746) | commit 필요 = 이력 최대 증가량 × 1.5 + 0.5 (최소 1.0 · 이력 없으면 2.0) · 물리 3.0 GB | 1개 (test_phase20_v10_safety) |
| 게이트 일꾼 수 | `independent_verifier.py:2922-3010` `_gate_workers` ← `_gate_cpu_budget` 2347 · `_gate_worker_est_gb` 2507 | CPU: floor(16 × (80 − 현재부하)/100) − 개발 몫 2 스레드 ÷ 일꾼당 스레드(정책 1) → 메모리 상한 min(물리 남음, commit 90% 아래 남음) ÷ 일꾼당 추정 · commit ≥ 80% 면 직렬 | `_gate_workers` 5개 |
| Stop 재진입·개발 중지 기록 | `request-ledger.py:1690-1765` `_memory_state`·`_note_dev_pause` (호출 2390·2395 `independent_next`) | memory_admission=blocked → dispatch-log `pause`(detail = 그 순간 commit%·여유·물리%) · 해제 때 `resume` | `_note_dev_pause` 1개 (test_r375_stop_reentry_20261215) |
| 상태줄 | `statusline_context.py:1517-1560` | 색 기준만 `admission_thresholds` 재사용 (판정 X) | — |

`_mem_reading` 을 직접 부르는 시험 파일은 0개 [확인 grep] — 분할 고부하 admission 경로의 측정값 검증이 시험으로 직접 고정돼 있지 않음 (발견사항 기록만).

## 2. (지시 4) 12-18 «메모리 부족 개발 중지» 실제 이벤트 대조 [확인]

출처: `.claude/state/dispatch-log.jsonl` 의 `why: memory` 행 (UTC → KST 변환) · 게이트 피크 `.claude/state/gate-worker-peak.jsonl` · 게이트 이력 `.claude/logs/regression-gate-history.jsonl` · 게이트 결과 `regression-gate.<tree>.json` run_events.

### 2.1 실제 pause (시험이 남긴 가짜 행 제외 — §2.3)
| pause (KST) | 세션 | 기록된 그 순간 값 | resume | 중지 시간 | 그때 게이트 | blocked 원인 (기록값으로 `memory_admission` 재생) |
|---|---|---|---|---|---|---|
| 09:22:59 | e5616edc | commit 83.0% · 여유 4.37 GB · 물리 80.2% | 09:24:18 | 1분 | 3e3954a6b89d (08:59 시작 · 일꾼 **4** · 09:39 피크 rss 1,664 MB · private 3,662 MB) | **RAM 표**: 물리 80.2% ≥ 80 → 0 구간 «신규 실행 대기» (commit 조건은 통과) |
| 09:24:33 | e5616edc | commit 85.2% · 여유 3.79 GB · 물리 80.5% | 09:29:23 | 4분 | 같은 게이트 | RAM 표 (≥80%) |
| 09:30:00 | e5616edc | commit 84.6% · 여유 3.97 GB · 물리 80.1% | 09:38:59 (116ad088 이 닫음) | 8분 | 같은 게이트 (09:43 종료) | RAM 표 (≥80%) |
| 12:55:16 | 116ad088 | commit **90.0%** · 여유 2.56 GB · 물리 70.5% | 12:57:01 | 1분 | 12:38 시작 게이트 (일꾼 9~10 · 13:08 피크 rss 2,987 MB · **private 8,270 MB**) | **commit 여유**: 2.56 − 1.2 = 1.36 GB < 2 GB (90.0% 는 `> 90` 아님) |
| 14:31:31 | 116ad088 | commit 71.3% · 여유 7.36 GB · 물리 80.0% | 즉시 | 0분 | 진행 중 게이트 | RAM 표 (≥80%) |

재생 명령(기록 값 → `repair_sandbox.memory_admission(cm, prior='normal')`): 83.0/80.2 → `blocked 0 … RAM 표: 물리 RAM 80.2% … 구간 그 이상 기준 0~0 → 0~0 · 신규 실행 대기` · 90.0/70.5 → `blocked 0 … commit 여유 부족` · 71.3/80.0 → `blocked 0 … 구간 그 이상 기준 0~0` [확인]. (재생 입력의 used_gb·phys_free_gb 는 기록된 %·여유에서 역산한 값 [추정] — 판정 원인은 기록된 % 만으로 결정됨)

### 2.2 사용자 보고와 대조
| 주장 | 판정 | 근거 |
|---|---|---|
| RAM 16GB | 확인 | 15.69 GB |
| «commit 88% 에서 2회 중단» | **반증(값)** · 횟수는 해석 차 | 기록에 88% 는 없음. 실제 중지 구간은 09:22~09:38(연속 3건 · 83~85% · 원인 = 물리 RAM ≥80% RAM 표) 와 12:55~12:57(90.0% · commit 여유 < 2 GB) — «오전 1묶음 + 낮 1건» 으로 보면 2회와 맞음. 88% 라는 임계값은 정책·코드에 없음 (`sandbox-policy.json` 에 88 없음 · 임계 80/90/75) |
| 워커 4 | 부분 확인 | 12-18 00:42~09:39 게이트 12회 모두 일꾼 4 · 10:58 이후 6~10 (gate-worker-peak.jsonl) |
| 25~30분 | 확인(범위) | 12-18 게이트 sec: 1,017~2,317 (17~39분) · 일꾼 4 게이트 3e39: 대상 661 s + 나머지 1,662 s · 일꾼 9/10 최신 게이트: 278 s + 1,470 s |

### 2.3 정상 보호인가 과잉 차단인가
- 12:55 건 = **정상 보호** [확인]: 일꾼 10 게이트의 트리 private 피크 8.27 GB 와 같은 시간대, commit 여유 2.56 GB. 공식 문서: «If the system commit charge reaches the system commit limit … can cause freezing, crashing». 페이지 파일이 고정 10 GB(자동 증가 없음)라 한도가 늘지 않는 환경.
- 09:22~09:38 건 = **보수적 차단 (과잉 가능성 있음)** [추정]: commit 은 83~85% 로 차단선(90) 아래였고 commit 여유 3.8~4.4 GB 로 commit 조건은 통과. 막은 것은 12-11 사용자 RAM 표의 «물리 80% 이상 = 신규 0» 구간. 같은 시각 물리 여유 ≈3.1 GB [추정 역산] — 작업 1건(1.2 GB) 에 하한 1 GB 를 더해도 들어갈 여유였다. 다만 RAM 표는 사용자 결정(12-11)이므로 완화는 이 지시 범위 밖(임계값 임의 완화 금지). 기록만.
- 페이지 아웃 압박 여부: 그 시각 Pages Output/sec 기록은 없음 [미측정] — 오늘 이벤트가 «실제 메모리 압박(페이징)» 이었는지는 판정 불가.

### 2.4 시험이 실제 dispatch-log 에 남긴 가짜 행 [확인] — 발견사항
- `why: memory` 1,671행 중 **828행**이 `commit 25.0% · 여유 24.0GB · 물리 None%` (12-15 16:50 ~ 12-18 14:31 KST). 이 값은 `tests/conftest.py:187-197` autouse 고정값 `{"used_gb": 8.0, "limit_gb": 32.0, "free_gb": 24.0, "phys_free_gb": 24.0, "percent": 25.0}` 과 같음 → **시험 실행이 실제 `.claude/state/dispatch-log.jsonl` 에 pause/resume 를 쓰고 있음** [확인 값 일치 · 어떤 시험인지는 미특정 [추정]]. 세션 ID 가 이 세션(116ad088)으로 찍혀 사용자 화면의 «개발 재개 0분» 반복(10:30·11:24·11:46·12:57·13:54·14:02·14:12·14:31 묶음)의 원인으로 보임 [추정].
- 실제 pause 판정·통계를 오염하므로 §2.1 에서 제외. (수정은 이 지시 범위 밖 — 소스·시험 수정 금지 · 다음 단계 후보)

### 2.5 «워커 4» 는 어디서 오나
- 12-18 게이트 결과 파일에는 일꾼 결정 사유 문자열이 남아 있지 않음 (12-15 판까지는 `budget` 필드 존재) [확인] → 오늘 4 의 직접 근거는 [미확인].
- 같은 코드·같은 PC 의 12-15 18:47 기록: `step-1 (동적) 스레드 16 · 목표 80% · 현재 부하 38% → 6 · … · 개발 몫 스레드 2 예약 → 4` [확인] — **CPU 예산식**이 4 를 만든 실례. 지금 1회 호출: `현재 부하 86% → 0` [확인].
- 메모리 상한 쪽: 일꾼당 추정 `_gate_worker_est_gb()` = `이력 최근 20건 일꾼당 최대 416MB × 안전 1.2 = 0.49GB` [확인] (RSS 기준) · commit 차원 추정 `_gate_worker_commit_est_gb()` = `(None, '')` (정책 `gate_worker_commit_floor_gb: 0` → 꺼짐) [확인].
- 결론: 워커 4 는 RAM 표가 아니라 **CPU 예산(목표 80% − 시작 부하) − 개발 몫 2 스레드** 로 정해지는 구조 [확인 코드 + 12-15 실례] · 오늘 개별 회차의 부하값은 [미확인].
- 관측 [확인]: 일꾼당 private 피크는 w4 ≈ 3.4~3.7 GB/4 = 0.85~0.92 GB · w10 ≈ 8.0~8.3 GB/10 = 0.80~0.83 GB 인데, 일꾼 수 산정의 일꾼당 추정은 RSS 기반 0.49 GB. → commit 차원에서 일꾼당 비용을 ≈1.7배 낮게 잡고 있음 [추정: 12:55 commit 여유 부족 차단과 같은 방향]. 일꾼 4→9/10 로 늘어도 게이트 sec 은 뚜렷이 줄지 않음 (4: 1,017~2,317 s · 9/10: 1,194~1,743 s) [확인 기록 · 시험 수·동시 개발 부하가 달라 인과 판정 불가].

## 3. (지시 2·3·5) 측정 계획 — 스크립트만 (미실행)

`bench_workers.py <저장소> <출력 폴더> [시험 경로…]` · `py_compile` 통과만:
- 후보 워커 `R824_WORKERS=1,2,4,6,8` 중 **지금 `memory_admission` 이 blocked/unknown 이 아니고 논리 CPU 절반 이하인 것만** 실행 (admission 우회 X)
- 회차마다 순서 회전 3회 · 단계 분리: `--collect-only` 시간 → 실행(`--durations=0` 로 setup/call/teardown · `--junitxml` 로 nodeid·결과 동등성) · nodeid 집합 sha256
- 1초 표본: 시스템 commit%·물리 여유(GetPerformanceInfo) · 트리 RSS 합(중복 포함 표시) · private 합 · 코어별 CPU · 트리 page fault 증분 · Pages Output/sec 는 별도 1회 (외부 프로세스 부하 회피)
- 누수·회수: 실행 종료 후 30초 뒤 고아 python 프로세스 수·commit 회복량 (스크립트에 추가 예정 · 미구현)
- 실행 조건: 회귀 게이트·개발 lane 이 없을 때 단독 · 실행 중 강제 종료 X · 전체 회귀를 옵션마다 반복하지 않도록 고정 하위 묶음 사용

## 4. (지시 5) 32/64GB 조건부 모델 [추정 — 실측 아님]

| 가정 | 16 GB (현재) | 32 GB | 64 GB |
|---|---|---|---|
| RAM 표 배수 (정책) | 1.0 | 2.0 | 4.0 |
| commit 한도 (RAM + 고정 10 GB 페이지 파일) | 25.7 GB | ≈41.7 GB | ≈73.7 GB |
| 일꾼당 private ≈0.85 GB 일 때 commit 90% 선까지 남는 일꾼 몫 (기본 사용 18 GB 가정) | ≈5 | ≈22 | ≈55 |
| CPU 예산 상한 (16 스레드 · 목표 80% · 개발 몫 2) | 부하 0% 에서 최대 10 | 같음 | 같음 |

→ 메모리를 늘려도 **일꾼 상한은 CPU 예산식(최대 10)에 먼저 걸림** [확인 코드] · 오늘 4→10 증가에도 게이트 시간이 뚜렷이 줄지 않은 기록 [확인] 과 합치면 «32GB 즉시 가속» 가정은 근거 없음 [추정]. 효과는 메모리 차단(개발 중지) 빈도 감소 쪽일 가능성 [추정]. 실제 장비 실측 전에는 단정하지 않음.

## 5. (지시 6) 공식 근거 (확인일 2026-12-18) · external-evidence 기록 [확인 ok:true]

| 출처 | 결과 | 인용 | 적용 |
|---|---|---|---|
| learn.microsoft.com … introduction-to-the-page-file (updated 2026-02-19) | read | "The system commit memory limit is the sum of physical memory and all page files combined." · "If the system commit charge reaches the system commit limit … This condition can cause freezing, crashing, and other malfunctions." · 시스템 관리 페이지 파일은 90% 에서 자동 증가 | 이 PC 는 고정 10 GB(자동 증가 X) → commit 차단 유지 근거 · 페이지 파일 변경은 금지 범위 |
| pytest-xdist how-it-works (stable · 설치 3.8.0) | read | "Each worker is responsible for performing a full test collection and afterwards running tests as dictated by the controller." · 모든 일꾼 수집 동일성 검사 | 일꾼마다 전체 수집 = 일꾼 수에 비례하는 수집 비용·메모리 [추정] → §3 수집 단계 분리 측정 |
| pytest-xdist distribution | read | "--dist loadfile: Tests are grouped by their containing file … all tests in a file run in the same worker." · "With -n auto, pytest-xdist will use as many processes as your computer has physical CPU cores." | 현행 loadfile 일치 (`_gate_workers` 주석) · 큰 파일이 꼬리 지연을 만들 수 있음 [추정] |
| psutil.io/api (readthedocs 301 이동 · dev 문서 · 설치 7.2.2) | read | `available` = "memory that can be given instantly to processes without the system going into swap" · "eliminated old aliases: wset → rss, … pagefile and private → vms" · vms "On Windows maps to PrivateUsage (private committed pages only)" | §1.2 호환 위험 |
| learn.microsoft.com … windows-hardware/test/wpt (updated 2022-04-21) | read | "Included in the Windows Assessment and Deployment Kit, the Windows Performance Toolkit … Windows Performance Recorder (WPR) and Windows Performance Analyzer (WPA)." | ADK 설치 필요 → 설치 금지 범위 · Get-Counter 표본으로 대체 |

해외(EXANTE·Trail of Bits·Ramp·Meadowrun)·국내 pytest 개선 사례: 원문 검색·확인하지 않음 [미확인] — 외부 개선율은 쓰지 않는다.

## 6. 결론 · 다음 단계

- 자원 제어 구조(공통 admission · 예약 장부 · 히스테리시스 · Stop 재진입 기록)는 이미 단일 계약으로 존재 [확인]. 신규 스케줄러·상주 서비스 필요 근거 없음.
- 오늘 중지 2묶음: 낮 1건은 commit 여유 기준의 정상 보호, 오전 묶음은 RAM 표(물리 ≥80%) 기준의 보수적 차단 [확인 재생]. «88%» 는 기록에 없음.
- 최소 변경 후보 (구현 X · 실측 후 결정): ① 일꾼 수 산정에 commit 차원 실측(private 피크/일꾼)을 쓰는 기존 정책 키(`gate_worker_commit_floor_gb`·`_gate_worker_commit_est_gb`) 활성화 검토 — 오늘 기록상 RSS 추정이 commit 을 ≈1.7배 낮게 봄 ② 시험이 실제 dispatch-log 에 쓰는 누수 차단 (원인 시험 특정 → `DISPATCH_LOG` monkeypatch 누락 확인) ③ 게이트 결과에 일꾼 결정 사유(budget 문자열) 다시 남기기 (12-15 판엔 있었음).
- 다음: 게이트 종료 뒤 `bench_workers.py` 를 admission 허용 범위로 3회 교차 실행 → §2.5·§4 갱신.
- 금지 준수: 임계값 완화·페이지 파일·보안 제외·하드웨어·드라이버·ADK 설치 0 · 실행 중 작업 강제 종료 0 · 소스/시험/설정/git 쓰기 0.
