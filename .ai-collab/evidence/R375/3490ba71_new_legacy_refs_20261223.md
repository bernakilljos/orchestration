# R375 3490ba71 — 12-22 이후 새 구형 명칭 참조 48건 파일별 대조 · 변환기 사용 보완 (2026-12-23)

판정 잔여(9f12eb40): «새 구형 참조의 기존 resolver 사용 및 승인된 명칭 정책 점검; 물리전환/삭제 승인 금지.» (아침 문서는 «+45 · 개별 파일 대조는 안 함»)
방법: 기존 생성기 `orch_naming_inventory_20261218.py` 를 작업 트리에 재실행 → 12-22 결과(`9bb9e8c3_naming_inventory_20261222.json`)와 (종류, 파일) 단위 차이.

## 증가 48건 (20곳) 분류 [확인]
| 종류 | 건수 | 예 | 변환기 키 | 처리 |
|---|---|---|---|---|
| state_db (`"orca.db"` 글자) | 13 | 시험 임시 DB 경로 · 시험 대상이 찾는 실제 경로 흉내 | `orch_names.state_db_filename()` / `state_db_path(root)` **있음** | **8곳 교체** (시험 5파일) · 설명 문장 5곳은 유지 |
| python_identifier (`orca_batch_outcomes` 플러그인 모듈명) | 10 | `-p orca_batch_outcomes` · 생산 코드 `independent_verifier.py:1649·4514` 도 글자 | **없음** (PHYSICAL 표에 키 없음) | 기록만 — 키 추가 = 변환기 설계 변경 |
| script_name (`orca-10min-loop` 등) | 11 | 시험이 설치 모듈·래퍼 파일 이름 직접 | **없음** | 기록만 (물리 이름 = 5단계 전환 대상) |
| flag_or_config_file (설치·setup .bat/.iss/BUILD) | 14 | `orca-enabled` 등 | `enabled_flag` 키는 있으나 .bat 은 파이썬 변환기를 못 씀 | 기록만 (물리 전환 단계) |

## 교체 결과
- 시험 5파일(`test_r802_spool_test_context`·`test_r795_failed_goal_tasks`·`test_dec173d3_same_name_reclaim`·`test_a14ab928_failure_recovery`·`test_8c1425cd_batch_io`) 수정 전 64 passed 1 xfailed → 수정 후 64 passed 1 xfailed (동작 불변 정리 · 역검증 대신 전후 동일)
- 활성 구형 참조 1,538 → **1,530** · 물리 대기 1,008 → 1,000 (`3490ba71_naming_inventory_20261223.json`)
- 물리 전환·삭제·alias 제거: 안 함 (승인 사안 그대로)

## 남은 것
- 플러그인 모듈명·스크립트 이름은 변환기에 키가 없어 글자로만 존재 — 키를 둘지(설계) 검토자 판단 필요.
