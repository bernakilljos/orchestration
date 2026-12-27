# 9243a099 — 출처 ID 수명 표적 실행 증거 (12-27 10:45)

리뷰 d144be85 «remaining: … ID 수명 표적 실행 증거 확인» 에 대한 실행 기록이다. 기존 key 만 사용한다. 재개발은 없다(시험·소스 변경 0).

- 소스: conftest.py blob a7e20bb3174ebfed073de922da1fc0d167755234 (리뷰가 본 판과 같음)
- 시험: test_9243a099_operational_db_guard_20261221.py blob 3572e0f8d4e5b90f03b0dbe576a53ac411d6e80d
- 환경: win32 · Python 3.14.2 · pytest 9.1.1 · xdist 3.8.0
- 명령: `python -X utf8 -m pytest -p no:cacheprovider -v .claude/scripts/tests/test_9243a099_operational_db_guard_20261221.py -k "c42018b0 or v87 or v88 or v91 or v93 or symlink" -rs`
- 결과: 7 passed, 1 skipped, 33 deselected (1.09s)

| nodeid | 결과 | 확인하는 것 |
|---|---|---|
| test_c42018b0_serial_setup_drops_inherited_worker_id | PASSED | 직렬 실행이 물려받은 worker id 를 지움 |
| test_c42018b0_test_id_restored_after_finish | PASSED | 시험 끝(pytest_runtest_logfinish) 뒤 세션 초기값 복원 |
| test_v87_nested_pytest_does_not_inherit_outer_xdist_worker | PASSED | 중첩 pytest 가 바깥 xdist worker 를 물려받지 않음 |
| test_v88_real_xdist_worker_id_is_recorded | PASSED | 실제 xdist worker id(config.workerinput) 우선 기록 |
| test_v88_inner_xdist_without_conftest_keeps_real_worker | PASSED | conftest 없는 안쪽 xdist 의 실제 worker 유지 |
| test_v91_inner_worker_under_outer_worker_uses_inner_id | PASSED | 바깥 worker 아래 안쪽 worker = 안쪽 id |
| test_v93_serial_outer_keeps_explicit_worker_id | PASSED | 직렬 바깥의 명시 worker id 유지 |
| test_symlink_to_operational_blocked | SKIPPED | 이 PC 는 심볼릭 링크 생성 권한 없음(WinError 1314) — symlink 모드는 미검증 그대로 |

판단(Claude): «ID 수명 표적 실행 증거» 칸은 이 기록으로 채웠다 → 그 칸 종결해 주세요. symlink 는 이 PC 에서 실행 불가라 미검증 유지 · timeout 모드 · writer capability 전체 전달은 남은 항목 그대로(부분 종결 유지).
