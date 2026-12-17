# T1 잔여 표적 반복 시험 증거

- 실행 명령: `python -X utf8 -m pytest -q -p no:randomly -p no:cacheprovider -n 5 --dist loadfile <대상 nodeid>`
- 반복 횟수: 독립 실행 5회, 각 실행 5개 xdist worker
- 대상: `test_render_motion_r375.py` 전체, `test_ab_compare_r375.py::test_run_once_measures_tree`, `test_phase17_ops_fixes.py::test_r363_stop_dispatcher_blocks_runs_async_and_kills_timeout`, `test_r375_791c_circuit_concurrency_20261214.py` 전체, `test_cli_sentinel_r375_20261213.py` 전체
- 결과: 5회 모두 종료 코드 0, 각각 46 passed (16.07s, 15.77s, 15.40s, 15.27s, 15.75s)
- 원문: `run-1.txt`부터 `run-5.txt`
- 앞서 별도 증거 `T1_fault_github_parallel_20261216.md`의 첫 세 지정 파일도 5회 반복 각각 168 passed. 지정된 T1 표적 총 13개에서 실패 재현은 0/5.
- 원인 분류: 실패가 재현되지 않아 간헐 장애의 실제 원인은 `UNKNOWN`; timeout·sleep·전역 상태 결함으로 추정하거나 시험을 완화하지 않음.
- 추가 T1 결함: 불완전/skip-only 실행이 timing-sensitive 학습에 들어가는 것을 수정 전 실패 시험으로 재현한 뒤 필터를 적용. 표적 계약 시험 24 passed/1 skipped.
- 종합 게이트 `.claude/state/regression-gate.33f1ef217075.json`: 명령 종료 코드 0, 전체 상태 `preexisting`, 신규 실패 없음. 전체 회귀 실패 3건 및 시간 민감 격리 실패 1건은 기준 실패 4건과 동일. 따라서 새 회귀 없음은 확인했으나 상태를 `pass`로 표기하지 않음.
