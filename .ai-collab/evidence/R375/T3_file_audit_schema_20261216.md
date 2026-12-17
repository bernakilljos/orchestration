# T3 file_audit 정본 DDL 연결 및 훅 실측

## 수정 전 실패 재현

- 시험: `test_r375_audit_file_write_bootstraps_empty_db_and_replays_spool`
- 실행: `python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_phase17_ops_fixes.py::test_r375_audit_file_write_bootstraps_empty_db_and_replays_spool`
- 결과: 실패 재현; 두 호출 모두 `[audit-file] spooled`, 이후 `sqlite3.OperationalError: no such table: file_audit`.

## 구현 및 표적시험

- `state_db.FILE_AUDIT_DDL`을 정본 한 곳에 두고 `ensure_history_tables()`와 `audit_file_write.log_action()`의 기존 `bounded_insert(setup=...)`가 같은 DDL 튜플을 사용.
- `bounded_insert`가 스풀에 setup DDL을 함께 보존하므로, 빈 DB에 테이블이 없는 상태에서 잠금 중 접수한 기록도 이후 테이블 생성과 함께 재생 가능.
- 기존 측정기 `476974b7_hook_path_measure.py`는 임시 프로젝트의 복사된 `state_db.init_schema()`를 호출해 DB를 준비하도록 수정; 운영 DB에는 연결하지 않음.
- 수정 후 표적·FIFO 계약: 21 passed (새 빈 DB/잠금/스풀 재생 시험 포함).
- 기존 계약 13개 파일 전체 492건: 476 passed/14 skipped/2 failed. 실패는 `test_phase17_ops_fixes.py::test_r356_six_guards_golden_runs_in_background_unless_block_flag` 및 `test_r356_standing_gate_parallel_checks_and_shell_path_parse`; 둘 다 bash hook 하위프로세스 생성에서 `[WinError 2] 지정된 파일을 찾을 수 없습니다`로 실패. 두 항목은 직전 기준 게이트에도 이미 존재하는 실패이며 T3 새 실패로 분류하지 않음. 원인은 실행 환경에서 확인된 실행 파일 경로 조회/생성 실패 이상으로 입증되지 않아 `UNKNOWN`.

## 실제 훅 경로 실측 (M=4, N=50, normal + contended, 3회)

### 계약 재검증 정정

- Git Bash 경로를 pytest 프로세스 PATH에만 임시 추가해 T2/T3 계약 집합을 함께 실행: 736 passed/0 failed/0 skipped. 이전 492건 실행의 Bash 경로 실패는 보정 환경에서 재현되지 않았음.
- PATH에서 Bash가 빠져 있던 이유는 UNKNOWN; 시스템 PATH를 수정하지 않았음.

세 회차 각각 200 normal + 200 contended 이벤트를 실행. 원본 JSON은 `476974b7_hook_path_T3_run{1,2,3}_20261216.json`.

| 회차 | 모드 | Hook wall p50/p95/max (ms) | 저장 행 전/후 drain | 유실 | 순서 위반 파일 | 종료 rc |
|---|---|---:|---:|---:|---:|---|
| 1 | normal | 420.5 / 498.1 / 554.2 | 200 / 200 | 0 | 0 | 200×0 |
| 1 | contended | 517.7 / 874.1 / 931.1 | 200 / 200 | 0 | 0 | 200×0 |
| 2 | normal | 409.2 / 469.0 / 611.6 | 200 / 200 | 0 | 0 | 200×0 |
| 2 | contended | 514.7 / 861.1 / 955.3 | 200 / 200 | 0 | 0 | 200×0 |
| 3 | normal | 412.4 / 466.8 / 607.1 | 200 / 200 | 0 | 0 | 200×0 |
| 3 | contended | 529.6 / 922.6 / 1176.8 | 200 / 200 | 0 | 0 | 200×0 |

- 각 시나리오에서 `file_audit`도 200행, drain 결과는 `pending=false`, `events=0`, hook `[SKIP]` 사유 없음.
- 계측기의 `spool_files_after_drain`는 모두 3이고 drain은 pending/event 0을 보고. 측정기가 경로 목록 대신 파일 수만 세며 임시 프로젝트를 정리해 실제 잔존 항목명을 확인할 수 없으므로, 이 3개가 이벤트 스풀인지 잠금/순서 메타데이터인지는 `UNKNOWN`으로 남김.
- 중복의 집합 식별자(event ID)는 두 정본 테이블에 저장되지 않음. 행 수가 요청 이벤트 수와 모두 일치해 count-based 중복 초과는 0이지만, 유실과 상쇄되는 동일 이벤트 ID 단위 중복은 `UNKNOWN`.
- Hook wall은 `tool-dispatch post` 전체 처리기와 Python 시작을 포함하며 DB 내부 0.5초 제한과 같은 수치가 아님.

## 격리 게이트

### 최신 Bash 경로 보정 게이트

- 결과: .claude/state/regression-gate.10a4ed5f6aa8.json, 종료 코드 0, status preexisting, 격리 유효성 yes.
- 표적 140 passed/1 deselected; 시간 민감 1 passed/140 deselected; 영향 383 passed; 나머지 전체 7 failed/2520 passed/16 skipped; 시간 민감 직렬 격리 5 passed/218 deselected.
- new_failures는 빈 목록. 기준 실패 7건은 아래와 같이 이 검증 프로세스에 추가한 Git for Windows Bash PATH가 시스템 경로의 도구를 노출해 실패 주입 시험의 가짜 PATH를 덮은 것임:
  - auto-stats의 가짜 git ls-files 실패 주입 대신 /mingw64/bin/git 실행.
  - git-autopull 2건의 가짜 git query/stash 실패 주입 대신 시스템 git 실행.
  - b21c 3건의 git 없음/목록 오류 fixture 대신 시스템 git이 실행되어 UNKNOWN 표식이 출력되지 않음.
  - vcs-size-limits의 가짜 mv 실패 fixture 대신 Bash 기본 경로의 실제 mv가 hook을 이동.
- 게이트가 종료 코드 0을 돌려도 status는 preexisting이며 §8 strict pass 상태는 아님. 테스트는 약화하지 않았고 시스템 PATH도 바꾸지 않음. Bash 미노출과 Bash 기본 경로의 도구 노출을 동시에 만족시킬 테스트 환경 구성은 UNKNOWN.

- `.claude/state/regression-gate.da56bf06c7ec.json`; `gate-isolated.py` 종료 코드 1, status `blocked`.
- 바뀐 함수 시험 먼저에서 1 failed/138 passed/1 skipped/1 deselected, 시간 민감 격리 1 failed/140 deselected. 실패 nodeid 2건은 기준선의 bash hook 생성 `[WinError 2]` 2건과 같고 `new_failures=[]`.
- 작업서가 명시한 `REGRESSION_GATE_NO_TARGETED_FIRST=1` 우회는 사용하지 않음. 그 때문에 필수 나머지 전체가 실행되지 않아 §8 게이트 `pass`는 미충족, 전체 영향은 `UNKNOWN`.

### 최신 전체 게이트 — Bash 경로 교정 환경

- MSYS Bash 기본 경로가 fake PATH shim보다 앞서던 원인을 확인했다. 임시 `BASH_ENV`에서 Bash가 자동 삽입한 경로를 입력 PATH 뒤로 이동하고 coreutils 경로는 보존했다. 이 프로세스 한정 보정으로 기준 환경 실패 7 nodeid가 7 passed였고, 시험·시스템 설정은 변경하지 않았다.
- staged 트리 `23a777b1e146`의 `gate-isolated.py`: 종료 코드 0, status `pass`, `new_failures=[]`, `baseline_failures=[]`, 격리 유효성 `yes`.
- 영향 시험 524 passed/1 deselected/726.07초; 나머지 전체 2527 passed/16 skipped/1219.74초; 시간 민감 직렬 격리 1 passed 및 5 passed.
- 이 결과는 T2–T5 통합 staged 코드/시험 트리에 대한 게이트다. T6 산출물은 그 트리에 포함되지 않았다.

## UNKNOWN 해소 — drain 뒤 남는 «스풀 파일 3개» (Claude 12-17 · 임시 프로젝트)

- 같은 측정기의 임시 프로젝트에서 실제 `tool-dispatch.py post` 를 2회 실행한 뒤 파일 이름을 확인: `hook-db-spool.d.lock` · `hook-db-spool.d.stream-file_audit.lock` · `hook-db-spool.d.stream-verify_after_edit_patterns.lock` — 모두 0바이트.
- 커널 잠금용 파일이며 미처리 이벤트가 아니다 (drain 결과 pending=false·events=0 과 일치). 측정기가 이름에 «spool» 이 든 파일을 모두 세어 3으로 나온 것.
- 남는 UNKNOWN: 이벤트 ID 단위 중복(두 표에 ID 열 없음 — 행 수 일치로만 확인).
