# T7 · VCS 4환경 소비자 합격 행렬

실행 일시: 2026-12-17 KST
대상: `vcs_capability.detect`와 일곱 소비자 경로
시험 도구: Git `2.52.0.windows.1`, SVN `1.14.2`, Python `3.14`

## 격리 fixture와 실행 방식

임시 디렉터리에 같은 작은 프로젝트를 네 번 만들었다. `calc.py`, `test_calc.py`, `.claude/commands/probe.md`를 기준 커밋/리비전으로 만들고, `calc.py`와 명령 파일을 수정했다. 감사 기록 DB도 각 임시 프로젝트 안에만 만들었다. 운영 `.claude/state/orca.db`, 사용자 홈, 원격 저장소는 시험 데이터로 쓰지 않았다.

`svn` 및 `both` fixture의 경로는 SVN의 로컬 인코딩 문제를 피하도록 영문과 공백을 썼다. `both`는 동일 루트에 Git과 SVN 표식을 두어 파일 소유권이 모호한 경우도 확인했다. `none`은 Git/SVN 표식 없이 fixture의 `file_audit`만 사용했다.

기존 `.claude/scripts/tests/env_matrix_driver.py`도 기준 실행했으나, kit 전파 단계가 `merge-to-target.py`의 사용자 스타일 메모리 쓰기에서 `FileNotFoundError`로 rc 2를 내며 시나리오 전에 종료했다. 이 오류 뒤 발생한 `TypeError: expected str, bytes or os.PathLike object, not NoneType`도 확인했다. T7에서는 kit 전파를 거치지 않고 저장소 정본 스크립트를 격리 fixture에 연결해 일곱 실제 함수를 실행했다. 세션 스냅샷 소비자가 대상 프로젝트에서 정본 `vcs_capability.py`를 동적 로드하므로 해당 단일 정본 파일만 fixture에 복사했다.

## 수정 전·후 확인

수정 전에는 `svn`·`none` fixture의 세션 스냅샷이 대상 경로의 `.claude/scripts/lib/vcs_capability.py` 부재로 `(변경 확인 실패: FileNotFoundError)`를 기록했다. 기존 매트릭스도 위 전파 오류로 소비자 시험에 도달하지 못했다.

수정 후 같은 fixture에 기존 정본 모듈을 연결하고 네 환경을 다시 실행했다. Git/SVN/both/none 모두 핵심 변경 목록과 일곱 소비자 결과가 통과했으며, 전체 결과는 28/28 PASS다. 빈 수집이나 결과 없는 소비자는 없었다.

## 환경별 행렬

| 환경 | 탐지 기대/실제 | 변경 목록 | ACR heartbeat | 요청 원장 | 경험 저장 | 스냅샷 | 플러그인 보호 | 독립 판정기 | CLI | 합계 |
|---|---|---|---|---|---|---|---|---|---|---|
| Git only | git / git | known·complete | PASS | PASS | PASS | PASS | PASS | PASS | PASS | 8/8 |
| SVN only | svn / svn | known·complete | PASS | PASS | PASS | PASS | PASS | PASS | PASS | 8/8 |
| Git + SVN | git+svn / git+svn | known·complete | PASS | PASS | PASS¹ | PASS | PASS | PASS | PASS | 8/8 |
| Neither | none / none | known·partial | PASS | PASS | PASS | PASS | PASS | PASS | PASS² | 8/8 |

각 행의 8개 항목은 핵심 `detect` 1개와 일곱 소비자다. 실제 소비자 함수는 다음과 같다.

| 소비자 경로 | 호출 증거 | 기대 결과 |
|---|---|---|
| `ai-collab-report.py` | `vcs_capability.last_edit_at(root, session, "calc.py")` | fixture 세션의 UTC 감사 시각 반환 |
| `request-ledger.py` | `_change_list()` | 요청 이후 `calc.py`를 변경 목록에서 관측 |
| `save_solution.py` | `_session_evidence()` | Git/SVN/none은 `calc.py` 근거, 둘 다이면 동률 소유권을 모호로 기록하고 근거 제외 |
| `session-snapshot-save.py` | `main()` → `_other_status()` | snapshot에 `calc.py`와 명령 파일 변경 기록 |
| `sync-plugins.py` | `_uncommitted_paths()` | `.claude/commands/probe.md` 수정 보호 목록에 포함 |
| `independent_verifier.py` | `changed_paths(root)` | `calc.py`와 명령 파일 변경 반환 |
| `vcs_capability.py` CLI | `kind`, `changed` | 종류 및 파일 목록 출력; none은 불완전 목록 코드 4 |

¹ `save_solution`은 Git/SVN이 같은 깊이에서 모두 관리하는 `calc.py`의 근거를 모호하다고 기록해 제외했다. 모호성을 성공 근거로 잘못 승격하지 않는 것이 기대 결과다.
² 형상관리 없는 환경의 목록은 감사 로그만 기준으로 하므로 `known=true`, `complete=false`; CLI 종료 코드 4는 이 부분 목록 계약과 일치한다.

## 실행 증거와 한계

상세 결과는 `a56dc4a2_vcs_consumer_matrix_20261217.json`, 재실행 가능한 격리 runner는 `a56dc4a2_vcs_consumer_matrix_20261217.py`다. runner는 SVN 또는 svnadmin이 없으면 해당 행을 `UNKNOWN`으로 기록하고 전체 통과로 세지 않는다.

기존 전파 기반 전체 시나리오는 전파 전제 실패 때문에 이번 증거에 포함되지 않았다. 따라서 이 문서는 일곱 VCS 소비자와 핵심 탐지의 격리 E2E 결과이며, kit 전파·설치 매트릭스 전체의 합격 주장으로 확대하지 않는다.

추가 작업 오류: fixture 실행 전 수동으로 `merge-to-target.py`를 fake HOME 없이 실행해 GUID가 포함된 사용자 `.claude/projects/...` 경로를 생성했다. 이후 정리 `Remove-Item -LiteralPath <검증한 GUID 경로> -Recurse -Force`는 실행 도구가 `Rejected(...blocked by policy)`로 거부했다. 이어진 격리 명령은 PowerShell 자동 변수 `$HOME`/`$home` 충돌로 `HOME 변수는 읽기 전용이거나 상수이므로 덮어쓸 수 없습니다`가 발생했고, 사용자 프로필 밑 두 번째 GUID 경로의 생성 여부는 UNKNOWN이다. 금지 경로를 더 조사·수정하지 않았으며, 이 정리 불가 항목은 진행 기록에도 남긴다.

Confidence: 7/10 — Claude 검토 필요. 격리된 일곱 소비자 경로의 결과는 직접 확인했으나 전체 kit 전파 fixture는 실행기 전제 오류로 확인하지 못했다.

## 추가 (12-17 09:30): kit 전파 포함 전체 E2E 와 전파 실패 원인

`env_matrix_driver.py <짧은 임시 폴더> --overlay` 실제 실행 — 전파부터 응답 종료 검사까지 18단계.

| 환경 | PASS | FAIL | 해당 없음 |
|---|---:|---:|---:|
| git | 18 | 0 | 0 |
| svn | 18 | 0 | 0 |
| 둘 다 | 18 | 0 | 0 |
| 없음 | 16 | 0 | 2 (커밋 자체가 없는 단계) |

위 본문의 `FileNotFoundError` 원인은 **경로 길이**다. 대상 폴더가 깊으면 프로젝트 기억 경로(홈 + 대상 경로를 이름으로 편 폴더)가 261자가 돼 Windows 제한을 넘는다 (`LongPathsEnabled=0`). 같은 시험을 긴 폴더에서 돌리면 재현되고(rc 2), 되돌림은 1706/1706 으로 실행 전과 같다. 원인이 드러나지 않던 안내문에 길이와 조치를 넣었다(`merge-to-target._long_path_cause`).
남음: 중첩 저장소·읽기 전용·동시 세션 행은 이 실행에 포함되지 않음. 네트워크 시험은 사용자 보류.

## 추가 2 (12-17 10시): 중첩·분리·읽기 전용·동시 세션

`env_matrix_driver.py` 에 단계 5개(`layout_scenario`)를 더해 전파된 실제 대상에서 실행.

| 단계 | git | svn | 둘 다 | 없음 |
|---|---|---|---|---|
| 중첩 저장소: 안쪽 변경만 정확히 | PASS | PASS | PASS | PASS |
| 분리 저장소(옆 폴더) | PASS | PASS | PASS | PASS |
| 바깥 프로젝트와 섞이지 않음 | PASS | 수정 전 **FAIL** → PASS | 수정 전 **FAIL** → PASS | PASS |
| 읽기 전용 파일: 훅 정상·내용 불변 | PASS | PASS | PASS | PASS |
| 동시 세션 4개(훅 프로세스 8개 동시): 지시 4/4·번호 중복 0·수정 기록 4/4 | PASS | PASS | PASS | PASS |

- 찾은 결함: SVN 작업본 안에 따로 둔 git 저장소의 파일(`inner repo/lib.py`)이 바깥 프로젝트의 변경 목록에 섞여, 범위 검사·경험 저장이 남의 파일을 자기 변경으로 셀 수 있었다.
- 수정: `vcs_capability._expand` 가 다른 저장소의 루트를 만나면 git status 와 같게 폴더 이름만 남긴다. 표식을 확인하지 못하면 종전대로 펼친다(변경을 숨기지 않음). 시험 `test_nested_git_repo_files_are_not_outer_svn_changes`.
- 첫 실행에서 «안쪽 = git» 으로만 기대한 시험 단계는 기존 계약(안쪽 종류 = `git+svn` · `test_both_nested_and_same_depth`)에 맞춰 고쳤다.
- 남음: 네트워크 시험(사용자 보류) · 다른 PC 실측(범위 밖). 그 밖의 조건은 판정 요청.
