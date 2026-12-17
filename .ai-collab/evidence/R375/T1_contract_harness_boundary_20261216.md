# T1 기존 계약 시험 실행 범위와 안전 경계

- 계약 수집기 명령은 `independent_verifier.py`의 검색 결과 30개 파일이다.
- 이를 전부 `pytest.main()`에 넘긴 시도는 exit 1, `643 passed, 52 skipped, 33 errors in 951.62s`로 끝났다. 33건 모두 세 standalone runner에 pytest fixture 인자를 그대로 넘긴 setup 오류였다: phase2/phase3는 `fixture 'result' not found`, phase5는 `fixture 'r' not found`.
- 세 파일의 실행 주석은 `python .claude/scripts/tests/<파일>`이며 파일 상단에서 `DB = ROOT / '.claude' / 'state' / 'orca.db'`를 직접 지정한다. `repair_sandbox.use_test_root()`는 repair sandbox root만 바꾸고 이 DB 상수는 바꾸지 않는다. 현재 저장소에서 직접 실행하면 금지된 운영 DB 수정 위험이 있어 실행하지 않았다.
- 나머지 27개는 pytest 계약 실행으로 다시 수행했고 `643 passed, 52 skipped in 936.64s`였다. 기존 R824 timing 계약 파일도 이 결과에 포함된다.
- 세 runner의 안전한 임시 저장소 실행은 현재 작업서의 별도 실행 환경 권한이 확인되지 않아 UNKNOWN으로 남긴다.
