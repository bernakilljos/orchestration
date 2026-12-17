# 판정 대기 4건 — 기준별 증거 연결표 (2026-12-17 · 리뷰 777a202e 대응)

새 조사·재시험 없이 이미 제출한 자료를 «기준 → 파일(blob) → 줄·필드» 로 연결했다. 파일은 모두 `.ai-collab/evidence/R375/` 아래, 커밋은 main 조상.
병합본 게이트 `779fa5c3`(계획 3,090 = 실행 3,090 · 통과 3,074 · 건너뜀 16 · 실패 0)는 전체 게이트 증거일 뿐 아래 기준의 합격 근거로 쓰지 않는다.

## 한눈에
| key (state.json 확인) | 대기 기준 | 우리 판단 | 남은 부족분 |
|---|---|---|---|
| 02e1b556326e7d94 | DB해시차이_운영쓰기하네스격리구분 | 판정 가능 | 12-13 차이를 쓴 주체 — 과거 기록이 없어 **영구 UNKNOWN** |
| 476974b7b11dbac7 | 운영예산유실중복순서집계 (+ 상위 쓰기경로전수_운영예산집계) | 판정 가능 | 이벤트 ID 단위 중복 — 표에 ID 열이 없어 행 수로만 확인 |
| 0faec58ae2ba3de9 | PID소유권_CPU핸들commit시계열_계측부하 | 판정 가능 | 단일 PC 범위 |
| 996f622c7f9e0b93 | 간접호출_버전_자식상속_원문범위매핑 | 부분 — 정적 지도까지 | 동적 호출·후보 전수 수동 판정 = UNKNOWN |

## 승인 소비 가능 여부
- 지금 쓸 수 있는 새 승인 블록은 **0건**이다(12-17 대기 루프 기록: 기존 블록은 모두 «이미 완료» 또는 «이미 사용된 승인 블록»). 따라서 4건 모두 종결하지 않았다.
- **종결을 막을 수 있는 원장 불일치 [확인]**: `review_items_required` 의 필수 이름과 `review_items_criteria` 에 기록된 이름이 다르다.
  | key | 필수 이름 | 기록된 기준 |
  |---|---|---|
  | 0faec58a | PID소유권_수명추적 · CPU핸들commit시계열 · 계측자체부하 · 누락종료반례 | PID소유권_CPU핸들commit시계열_계측부하 (1개로 묶임) |
  | 996f622c | 간접호출_자식상속 · 실제호출그래프 · 버전별원문범위매핑 · 미관측UNKNOWN | 간접호출_버전_자식상속_원문범위매핑 (1개로 묶임) |
  승인 블록은 **필수 이름 그대로** 주어야 소비된다. 아래 표는 필수 이름 기준으로 적었다. 원장을 임의로 고치지 않았다.

## 1. 02e1b556 — DB 격리 재비교
| 요구 | 증거 |
|---|---|
| 원본 snapshot | `02e1b556_db_snapshot_digest_20261217.json` (2a3aa5c74f4a): `source` = 12-16 11:23:50 / 11:29:24 전·후 2개, `files` 2, `tables` 36표별 행 수 + 정렬된 행 해시 전체의 sha256 |
| 중복 행 수 비교 | 도구 `02e1b556_db_rowdiff.py` (b8b0a3b7ef02) — 집합이 아니라 개수(Counter) 비교 · 오류가 있으면 `comparable: false` / 결과 `02e1b556_db_isolation_116_20261216.md` (269c6fdeeafa) 32~33줄: 36/36 동일 |
| 조회 오류 | 같은 문서 22·33줄: 전후 0 |
| WAL·SHM | 21·34줄: 스냅샷 쪽 WAL 은 빈 파일(자기 접속이 만든 것일 수 있음 [추정]). 하네스 기록은 «존재(0B·32768B) → 없음». SHM 은 읽기만 해도 바뀌어 비교 대상 아님 |
| 실행 SHA | 하네스 결과 `02e1b556_fuzz_result_116_20261216.md` (c7604226ab8e · 커밋 64353155) · Python 3.14.2 · SQLite 3.50.4 (36줄) |
| 증명하지 않는 것 | 35줄: 중간에 쓰고 되돌린 일, 12-13 차이의 쓴 주체 |

## 2. 476974b7 — 운영 예산·유실·중복·순서 집계
| 요구 | 증거 |
|---|---|
| 입력 | `476974b7_hook_path_measure.py` (158829a1cd62): 실제 `tool-dispatch post` 훅을 프로세스 4개 × 50건, 평시·경합, 임시 프로젝트 |
| 출력 원본 | `476974b7_hook_path_T3_run1~3_20261216.json` (e26bc22fd1cb · 65168e9792bb · 0f56dad84701) `results[0]`=평시 `results[1]`=경합 |
| 집계 | `T3_file_audit_schema_20261216.md` (e08a697124c2) 26~33줄: 3회 × 400 = 1,200건 → `rows_after_drain` 200/200 ×6 · `lost` 0 · `order_broken_files` 0 · `hook_rc` 전부 0 |
| 예산 | 0.5초 예산은 DB 쓰기 안쪽 값이며 훅 전체 시간(p95 467~923ms)과 다르다(38줄). 안쪽 값의 원인 분해: `476974b7_phase_breakdown_20261215.md` (163e6db56575): 순서 처리 최대 782 → 517ms |
| 소비자 경로 | `tool-dispatch.py post` → `audit_file_write.log_action` → `state_db.bounded_insert`(스풀) → `file_audit` · `verify_after_edit_patterns` · 시험 `test_r375_audit_file_write_bootstraps_empty_db_and_replays_spool` |
| 남은 스풀 파일 3개 | 64~68줄: 0바이트 잠금 파일 (미처리 사건 아님) |
| 한계 | 운영 DB 가 아니라 임시 프로젝트 측정 · 순서 처리 최대 517ms 는 0.5초를 17ms 넘음(그대로 기록) |

## 3. 0faec58a — 프로세스 계측 (T4)
원본: `0faec58a_proc_timeseries_during_T2_20261216.json` (ae5996260cad · 게이트 중) · `0faec58a_proc_timeseries_solo_after_T2_20261216.json` (497bd5f337f1 · 단독) · 측정기 `0faec58a_proc_timeseries_measure.py` (49487ecc5556) · 요약 `T4_proc_timeseries_20261216.md` (de6b57dfe367)
| 필수 기준 | 증거 |
|---|---|
| PID소유권_수명추적 | `samples[].procs[]` 의 `pid`·`ppid`·`created`·`owner`. (pid, 생성 시각)으로 센 고유 프로세스: 게이트 중 **500** · 단독 **49** |
| CPU핸들commit시계열 | `samples[].procs[].cpu`·`handles`·`ws_mb`·`private_mb` · 시스템 `sys_cpu`·`ram_pct`·`commit_pct`(`commit_source`=GetPerformanceInfo · 59/59·60/60 표본). 요약 10~12줄(게이트 CPU 평균 82.9%·commit 최대 90.8%) / 23~25줄(단독 6.34%·59.5%) |
| 계측자체부하 | `overhead`: 게이트 중 CPU 0.1298%·30.7MB / 단독 0.0253%·29.4MB (9·22줄) |
| 누락종료반례 | `samples[].exited`(종료를 pid+생성 시각으로 기록 · 측정기 76~77줄) · 게이트 중 663건 · 접근 거부 0 · 소유권 미확정 36건을 숨기지 않고 표시(14줄) |
| 조건 | 10초 간격 600초 · 같은 PC · 논리 CPU 16 |

## 4. 996f622c — 간접 호출 (T5)
원본: `996f622c_spawn_ast_map_20261217.json` (e8e15dbdc458) · 생성기 `996f622c_spawn_ast_map_20261215.py` (e57fab7eaa72) · 설명 `996f622c_spawn_ast_map_20261217.md` (411fae423d85) · 12-15 범위표 `996f622c_spawn_ast_map_20261215.md`
| 필수 기준 | 증거 |
|---|---|
| 간접호출_자식상속 | JSON `indirect`(104803줄~ · 479) · `wrapper_chains`(70줄~ · 2단계 이상 2,043) · 상속 조건과 실행 체인 4개 확인 = 12-15 문서 23~32줄 |
| 실제호출그래프 | JSON `spawns`(101516줄~ · 205) · `wrapper_reachable_fixed_point` 484 · `unspecified_spawn_parent_chains`(29606줄~ · 3,907). **정적 후보 지도이며 실행 확정이 아님** |
| 버전별원문범위매핑 | JSON `version_branches`(28178줄~ · 108 = os.name 91·sys.platform 8·platform 8·버전 1)와 내용 분류(28172줄) · 원문 범위별 표 = 12-15 문서 44~56줄 |
| 미관측UNKNOWN | 12-17 문서 «정확성 한계» 절: 동적 import·같은 이름 함수의 과다 포함·전수 수동 판정 안 함 |

## 판정 요청
1~3 은 독립 판정, 4 는 «정적 지도 범위로 충분한지» 를 판정해 주기 바란다. 합격이면 위 **필수 이름** 으로 승인 블록을 주면 정상 절차로 종결한다. 부족하면 부족한 기준 이름만 지목해 주면 그 부분만 보완한다.
