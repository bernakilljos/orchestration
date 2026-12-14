# R824 회귀 병목 1차 실측 (2026-12-14 · 게이트 트리 d308b19c 기록 + 게이트 e314d981 실행 중 측정)

| 항목 | 값 | 근거 |
|---|---|---|
| 전체 | 병렬 1361.66s(22:41) + 직렬 256.21s(4:16) · 2765 pass | regression-gate.d308b19cbd5b.json summary |
| worker | 7 (loadfile) · 일꾼 최대 465MB | parallel |
| 가장 느린 시험 | 23.58s (상위 15 합 < 3분) → 단일 시험 병목 아님 | parallel.slowest |
| CPU | 평균 79% · 90%↑ 174/316 샘플 | memory_during |
| 포화 때 1위 프로세스 | MsMpEng.exe(Defender 실시간 검사) 19~25% · msedge 5~13% | memory_during.cpu_top_when_saturated |
| 하위 프로세스 띄우는 시험 파일 | 116/163 · 호출 지점 681 | grep subprocess/Popen/sys.executable |
| 임시 폴더 쓰는 시험 파일 | 140/163 | grep tmp_path/TemporaryDirectory |
| 프로세스 생성 비용 (게이트 부하 중 · p50) | python 200ms · python -S 118ms · git 123ms · bash 95ms | 이번 측정 · 부하 없는 재측정 필요 [미확인] |

[추정] 병목 가설: 시험이 시험당 여러 번 python/git 프로세스와 임시 파일을 만들고, Defender 가 그것을 매번 검사해 CPU 1/4 을 쓴다. 단일 느린 시험이 아니라 «많은 작은 비용» 의 합.
다음: 게이트 종료 뒤 부하 없는 조건에서 ① --durations=0 전체 분포 ② 프로세스 생성 횟수 계수 ③ loadfile vs worksteal 같은 SHA 비교.

## 2차 정적 분석 (게이트 실행 중 · 읽기 전용)
| 항목 | 값 |
|---|---|
| 프로세스 호출 지점 상위 | test_r325_ai_collab 101(git 85) · test_phase20_v10_safety 95(git 47) · test_phase17_ops_fixes 55 · svn_push 18 · approval_gate_p0 16 |
| 시험마다 새 git 저장소 만들기 (`git init`) | 134곳 · 49파일 |
| 파일마다 자체 `_git` 헬퍼 | 29파일 (공통 fixture 없음 → 중복) |
| Defender 상태 | 실시간 켜짐 · 변조 방지 켜짐 (끄기 명령 무시됨 → 경로 제외 방식) · 승인 appr-0aff027304d2 대기 |

[추정] 개선 후보 순서: ① Defender 경로 제외(사용자 지시 · 승인 대기) ② 미리 만든 git 저장소 원본을 복사해 쓰는 공통 fixture (init·config·첫 commit 3~5회 프로세스 → 0회) ③ xdist worksteal. 각각 같은 SHA 전후 측정 후 채택.
| 새 git 저장소 1개 생성(init+config 2+add+commit = 5 프로세스) p50 | 1051ms · 미리 만든 원본 복사 119ms (게이트 부하 중 · 6회) |

## 게이트 e314d981 결과 (12-14 · Defender 제외 도중 적용 → 비교 기준 아님)
- 2 failed · 2773 passed · 병렬 1439.80s(23:59) + 직렬 298.51s(4:58) · 포화 때 MsMpEng 11.7~23.4%
- 새 실패 1 + 기준선 실패 1 = 둘 다 «환경이 새는 시험» (코드 회귀 아님 · 고립 재실행 통과):
  1. test_phase20_v10_safety::test_full_regression_waits_on_memory — 대기 루프의 원인 수집(_gate_conditions · 실제 프로세스 목록·CPU 측정)이 부하 중 5초 상한 초과 → 82% 에서 «보류» · 역검증: 6초 지연 주입 시 보류 / 고정값 시 None
  2. test_gate_parallel_measure::test_explicit_env_overrides_dynamic_and_memory_caps — 일꾼당 메모리 추정이 실제 이력(gate-worker-peak.jsonl · 게이트에선 ORCH_GATE_HISTORY_DIR=메인 state)을 읽어 4→9 · 빈 이력 폴더로 격리 → 실제 이력 env 를 켜도 22 pass
- Defender 제외 적용: 14:35 (저장소+TEMP 전체) → 14:41 축소 (저장소 · TEMP\orch-gate-* · TEMP\pytest-of-*) · 다음 게이트가 «제외 후» 첫 측정

## Defender 제외 경로 정본화 (12-14 · 사용자 «예외도 통일·증명 후 반영»)
- 정본 = gate-isolated.scan_paths (worktree_path 와 같은 규칙) → [저장소, <게이트 기본 폴더>*, <TEMP>\pytest-of-*] · defender-test-exclusion.ps1 Need 가 사용자 권한으로 계산·기록 → Add(관리자)는 기록을 «좁은 경로 검사» 뒤 적용
- 예외 ORCH_GATE_WORKTREE 자동 추종 · 역검증: 예전 고정 규칙(TEMP\orch-gate-*)은 사용자 지정 작업 폴더를 못 덮음(False) / 정본은 덮음(True)
- 넓은 경로 거부: 드라이브 루트·사용자 폴더·Windows·Program Files 바로 아래 «*» · 5자 미만 접두 · 중간 «*» · 상대 경로 → 12 사례 시험
- 시험 tests/test_r824_defender_scan_paths_20261214.py 4 pass (Defender 실시간 주체가 아닌 PC 는 Need=10 skip)
