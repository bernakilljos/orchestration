# T2 동반 파일 누락 사전 차단 증거

## 수정 전 실패 재현

- 시험: `test_staging_preflight_blocks_before_worktree_and_lists_repair`
- 실행: `python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_gate_isolated.py::test_staging_preflight_blocks_before_worktree_and_lists_repair`
- 결과: 실패 재현. 기대 종료 코드 1, 실제 0; 캡처 출력에 `트리 ... 시험 시작 · 폴더 ...\wt`가 있어 누락 상태에서 worktree 및 실행기가 시작됨.

## 구현 및 시험

- `gate-isolated.py`가 worktree·상태 디렉터리 생성 전에 기존 `independent_verifier.staging_preflight(repo)`를 실행.
- 누락 목록이 있으면 누락 경로를 조합한 `git add -- ...`와 파일별 절/이유를 출력하고 종료 코드 1로 중단.
- `REGRESSION_GATE_NO_PREFLIGHT=1`은 계속 존중. 기존 검사 함수 외 별도 동반 파일 수집/규칙을 추가하지 않음.
- 표적시험: `test_gate_isolated.py` 21 passed/1 skipped. 실제 CLI와 기존 commit hook을 이용한 시험에서 `guide.txt` 누락 안내와 worktree 미생성을 확인.
- 변경 파일 계약시험 11개 파일 + `test_r350_staging_preflight.py`: 195 passed/49 skipped.

## 격리 게이트

- 명령: `python -X utf8 .claude/scripts/gate-isolated.py`; 사전검사 통과 후 worktree에서 실행.
- 결과: 종료 코드 0, `.claude/state/regression-gate.dd50b864f482.json`, status `preexisting`, 격리 유효성 `yes`.
- 영향 시험 195 passed/9 skipped/157.70초; 나머지 전체 3 failed/2705 passed/153 skipped/1270.70초; 시간 민감 직렬 격리 1 failed/4 passed/94.99초.
- `new_failures=[]`; 기준 실패 4건은 기존 기록과 동일: `test_phase17_ops_fixes.py` 2건, `test_r258_own_cleanup.py` 1건, `test_trace_events.py` 1건.
- §8이 요구하는 게이트 `pass` 상태는 충족되지 않음. 기존 전체 기준 실패 때문에 gate status는 `preexisting`이며 이를 pass로 바꾸거나 실패를 숨기지 않음. T2 구현 자체의 직접·계약 시험은 통과했고 신규 게이트 실패는 0.
