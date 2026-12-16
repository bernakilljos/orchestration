# T1 시간 민감 학습 입력의 실행 여부 필터

- 수정 전 시험: `python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_r824_timing_isolation_20261214.py::test_timing_learning_ignores_runs_without_completed_test_summary`
- 수정 전 결과: exit 1, `1 failed in 10.27s`.
- 실패 원문: `timing_sensitive_tests()`가 요약 실행 결과가 없는 `incomplete_staging`, `unverified`, skip 회차의 `full_only_failures`도 학습 목록에 포함해 4개를 반환했으나 실제 실행을 증명하는 회차는 `1 failed in 2.0s` 요약이 있는 1개뿐이었다.
- 실패 단언: `assert iv.timing_sensitive_tests(tmp_path) == [learned]`; 실제 반환에는 `tests/test_incomplete.py::test_x`, `tests/test_skip.py::test_x`, `tests/test_unverified.py::test_x`가 추가됨.
- 원인 파일: `.claude/scripts/lib/independent_verifier.py`, `timing_sensitive_tests()` 내부 `_add()`가 결과 요약에 실행 건수(`N passed` 또는 `N failed`)가 있는지 확인하지 않고 전체 실패 목록을 읽음.
- 수정 방향: 해당 정규식이 있는 회차만 최근 학습 창에 넣고, 기존 성공·실패 실행 요약 시험은 그대로 유지한다.
- 수정 후: `test_r824_timing_isolation_20261214.py` 24 passed/1 skipped; 전체 게이트 영향 시험 617 passed/51 skipped, 신규 실패 0.
- 회귀 게이트 `33f1ef217075260dba2d9338df85f99a1872bb39`: `preexisting`, 종료 코드 0; 전체 3 failed/2257 passed/109 skipped, 기존 기준 실패 4건 동일, 시간 민감 격리 1 failed/4 passed.
