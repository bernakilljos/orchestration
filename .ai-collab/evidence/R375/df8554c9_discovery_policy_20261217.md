# R375 df8554c9 잔여(2335) 보완 — 전파 대상 발견·대상 정책 (2026-12-17)

| 2335 잔여 | 고치기 전 실제 동작 | 고친 뒤 | 시험 |
|---|---|---|---|
| 다중 스택 | `elif` 사슬이라 node+python 대상에서 첫 스택만 표시 | `stacks` 에 전부 · 대표 스택 계약 그대로 | `test_multi_stack_and_worktree_git_file_are_discovered` |
| worktree `.git` 파일 | `is_dir` 만 봐서 VCS 없음 | `_target_vcs` 가 파일도 git 으로 판정 | 위와 같음 |
| override 실제 소비 | «공통정책 병합» 이라고 출력만 하고 아무 데도 안 씀 · `DRY_RUN_ONLY: true` 대상에도 씀 | `--apply` 전에 잠금 안에서 확인해 보류(대상 변경 0 · `--force` 도 못 넘음) | `test_target_policy_is_really_consumed_on_apply` 6경우 |
| override 오류 처리 | 깨진 파일 = 조용히 공통정책으로 진행 | 쓰기 허용 여부 판정 불가 → 보류 | 위와 같음 |
| 쓰이지 않는 항목(SKIP_PATTERNS·TIMEOUT_S 등) | 적용된 것처럼 표시 | «적용되지 않는 항목» 으로 표시 (파일별 제외 정본 = kit-merge-pin.txt) | 위와 같음 |
| 시험이 생산 코드가 아닌 복사본 검사 | `_discover_target_manifest` 복사본 | 실제 `merge-to-target.discover_target_manifest` 호출 | `test_r375_df85_propagate_discovery` 4건 |
| 강제 종료 중간 쓰기 · 외부 변경 경합 | (이미 구현·시험 있음) | 변경 없음 | `test_r375_df85_real_kill_20261215.py` · `test_r375_df85_txn_journal_20261214.py` · `test_merge_pin_20261130.py` |

- 결과: 두 파일 27 passed [확인] · 전체 계약 시험·게이트는 별도 기록
- 남은 것: (하위 폴더 탐지는 아래 2차에서 보완) 탐지한 시험 명령은 표시만 하고 실행하지 않는다 · 실제 다른 대상 적용 증거는 전파가 R375 종결 뒤라 없음

## 2차 — 하위 폴더 모노레포 · 기준별 원본 연결 (3029 · 3056 잔여)

| 잔여 | 고치기 전 | 고친 뒤 | 시험 |
|---|---|---|---|
| 하위 모노레포 발견 | 루트의 표식 파일만 봄 | `_sub_modules` — `tech_discovery` 의 탐색·루트 선언 해석 재사용(새 탐색기 없음) · 3단계 깊이 · 루트 선언 여부 표시 · `node_modules` 등 제외 | `test_monorepo_submodules_are_discovered_without_writing` |
| 끝까지 못 본 경우 | (해당 없음) | 파일 상한·폴더 읽기 실패·루트 manifest 형식 오류를 «일부 미확인» 으로 표시 — «하위 모듈 없음» 으로 단정하지 않음 | `test_monorepo_incomplete_walk_is_reported_not_hidden` |
| 명령 표시·실행 구분 | 명령만 나열 | 하위 모듈은 «표시만 · 실행 안 함» 으로 출력 · 미리보기 전후 대상 트리 동일 | 첫 번째 시험과 같음 |

기준별 원본 (blob = 커밋 `aed6fa94` 의 파일 · 게이트 `79f214c86cfe` pass 에서 실행됨):

| 기준 | 시험 파일 | blob | 마지막 변경 커밋 | 게이트 실행 수 |
|---|---|---|---|---|
| manifest동적발견 · dryrun_diff호환성 | test_r375_df85_propagate_discovery_20261214.py | 182989e5bd29 | d823bf34 | 10 |
| 공통정책override분리 · manifest동적발견(다중 스택·worktree) | test_r375_parallel_propagation_20261214.py | 3d28bc71e9f3 | d823bf34 | 17 |
| 격리fixture실패롤백 (중간 쓰기·외부 변경·부모 교체·기록 실패) | test_r375_df85_txn_journal_20261214.py | e463744f983a | 3a719a91 | 6 |
| 격리fixture실패롤백 (실제 프로세스 강제 종료) | test_r375_df85_real_kill_20261215.py | 6d5f3ad32c80 | 80685a70 | 1 |
| 공통정책override분리 (파일별 고정) | test_merge_pin_20261130.py | 8593a32009ae | c59b6cca | 111 |

- 대상 생산 코드: 위 표의 blob 은 `merge-to-target.py` d0a7ecfc6491 (d823bf34) 기준이고 2차의 하위 폴더 발견은 그 blob 에 없다. 2차는 커밋 `6f8a3447`(`merge-to-target.py` blob 5077e9fa3497)에 들어갔고 게이트 `9690b24a5147`(구현자 보고 3183 passed · 16 skipped · 0 failed)에 반영됐다 — 독립 Windows 전체 게이트 재실행은 아님.
- 미실시: 실제 다른 대상 전파 (R375 종결 뒤 단계)

## 3차 — 선언 경로는 깊이 고정 없이 · 못 본 범위는 사유로 (검토 INDEPENDENT-20261217-6F8A3447-TWO-CRITERIA 1번)

검토가 짚은 결함 [확인]: `_sub_modules` 가 `rel.count("/")` 1~3 만 후보로 보고 그보다 깊은 것은 `issues` 에도 남기지 않았다. 루트 `workspaces` 가 명시한 깊이 4 경로(`apps/domain/team/service`)도 조용히 빠졌다. 기존 시험은 `a/b/c/d` 가 빠지는 것을 정상으로 고정했고 선언 경로 반례가 없었다.

수정 (새 탐색기 없음 · `tech_discovery` 는 한 줄도 바꾸지 않음):

| 함수 | 내용 |
|---|---|
| `merge-to-target._declared_dirs` (신규) | `td._declared_modules` 가 돌려준 패턴을 대상 루트 안에서 조각 단위로 따라간다. `*` `?` `[]` = 한 단계 · `**` = 0단계 이상 · 깊이 고정 없음. 읽지 않는 것 = `..`·절대 경로(루트 밖) · symlink/junction(실제 경로가 기대 경로와 다름) · 제외 폴더(`td._SKIP_DIRS`·점 폴더) · 미지원 형식(중괄호·`!`·조각 안 `**`) — 전부 사유. 방문 폴더 수 예산 = `td.WALK_LIMIT`(호출 시점 값) · 넘으면 멈추고 사유 |
| `merge-to-target._sub_modules` | 선언에 맞는 폴더는 깊이와 무관하게 모듈로 올린다(`td._matches_declared` + `_declared_dirs`). 선언 없는 폴더는 종전 정책(3단계 · `_UNDECLARED_DEPTH`)까지만 모듈로 보고, 더 깊은 표식 파일은 개수·예시와 함께 사유로 남긴다. 순회가 junction 을 따라가 찾은 표식 파일은 모듈로 올리지 않고 사유로 남긴다 |
| 표시부·`discover_target_manifest` | 변경 없음 (`[하위 모듈 감지] 일부 미확인: …` 그대로 · 명령은 표시만) |

반례별 전/후 (전 = 커밋 `6f8a3447` 의 생산 코드에 새 시험을 돌린 실제 결과 · 후 = 작업본):

| 반례 | 전 | 후 | 시험 |
|---|---|---|---|
| 선언된 깊이 4 리터럴 (`apps/domain/team/service` · `./…/`) | 모듈 없음 · 사유 없음 (fail) | 모듈 표시(선언 있음) · 사유 0 | `test_declared_deep_workspace_is_found_at_any_depth` ws0·ws1 |
| 선언 `apps/**` · `apps/**/service` | 같음 (fail) | 같음 | 위 ws2·ws3 |
| 선언 `apps/*/*/*` · `apps/*/team/serv?ce` | 같음 (fail) | 같음 | 위 ws4·ws5 |
| 선언된 깊이 6 + 같은 폴더를 가리키는 선언 5개 | 깊이 6 없음 (fail) | 2건(중복 없음) · 사유 0 | `test_declared_deeper_than_four_and_duplicates_are_single_entries` |
| 선언 없는 깊은 경로 `a/b/c/d` | 모듈 없음 · 사유 없음 | 모듈 없음 · «깊이 3단계 초과 폴더 1곳 … (예: a/b/c/d)» · 미리보기에도 출력 | `test_monorepo_submodules_are_discovered_without_writing` (기존 단언 유지 + 사유 정확 일치 추가) |
| 예산: 파일 상한에 먼저 걸림 | 선언 모듈도 빠짐 (fail) | 선언 모듈 표시 + «상한 도달» 사유 | `test_declared_deep_survives_file_cap_and_glob_budget_overrun_is_reported` |
| 예산: `libs/**` 가 폴더 예산 초과 | (해당 없음) | «선언 경로 탐색 예산(폴더 5곳) 초과» 사유 · 일부만 표시 | 위와 같음 |
| 루트 밖 선언 `../x` · 드라이브 절대 경로 · `pkgs/../../x` | 사유 없음 (fail) | 읽지 않음(바깥 폴더 나열 0회) · «대상 루트 밖» 3건 | `test_declared_path_outside_target_is_never_read` |
| `/abs/x` | 사유 없음 | 선언 해석이 앞 `/` 를 떼므로 루트 안 `abs/x` 로만 해석 → «찾을 수 없음» | 위와 같음 |
| junction/symlink (선언 리터럴·glob · 선언 없음) | junction 안 표식 파일을 모듈로 표시 (fail) | 따라가지 않음 · 사유 2건 / 선언 없을 때 «링크를 거치는 폴더» 사유 | `test_declared_link_or_junction_is_not_followed` (이 PC: junction 2개 실제 생성 [확인] · symlink 는 권한이 없어 junction 으로 대체) |
| 폴더 읽기 실패(PermissionError 주입) | 사유 없음 (fail) | «libs/a/b 폴더 읽기 실패(PermissionError)» | `test_declared_dir_read_failure_is_reported` |
| 탐색 모듈 불러오기 실패 | 사유 표시 (이미 동작) | 같음 — 회귀 방지 시험만 추가 | `test_discovery_module_import_failure_is_reported` |
| 미지원 패턴 `packages/{a,b}` · `!packages/a` · `pk**g/x` | 사유 없음 (fail) | «미지원 형식» 3건 | `test_unsupported_missing_excluded_and_markerless_declarations_are_reported` |
| 없는 선언 경로 · 제외 폴더 안 선언(`node_modules/x`·`.hidden/y`) · 표식 파일 없는 선언 폴더(Cargo.toml) | 사유 없음 (fail) | «찾을 수 없음» · «제외 폴더» 2건 · «표식 파일 없음 — 형식 미확인» | 위와 같음 |
| 기존 정상 fixture 2개(`packages/web` 선언·`services/api` 미선언 · 깨진 manifest+상한) | 통과 | 통과 (모듈 목록·출력 단언 그대로) | 기존 2개 |

- 다른 소비자: `tech_discovery._declared_modules`·`_walk_files`·`_matches_declared` 는 수정하지 않았다(`git diff` 0줄) — `classify_product`·`_classify_fingerprint` 동작 불변. `test_r375_71_product_plan.py` 로 확인.
- 대상 쓰기 0: 새 시험과 기존 시험 모두 미리보기 전후 대상 트리 바이트 비교 동일.
- 실행 결과: [확인] 대상 시험 파일 32건 중 발견 관련 16건 pass (수정 전 생산 코드 `6f8a3447` 에 같은 16건 = 13 fail · 3 pass) · 관련 9개 파일 묶음(`-n 2` · `-p no:cacheprovider`) 1회차 190 passed · 4 skipped · 0 failed / 줄바꿈 정리 뒤 2회차 189 passed · 4 skipped · 1 failed — 실패 1건은 `test_merge_pin_20261130.py::test_statusline_concurrent_runs_isolated`(공용 임시 폴더의 `kit-sl-*` 잔여 0 단언 · 이번에 바꾼 코드를 부르지 않음), 단독 재실행 pass. 원인은 재현·증명하지 않았다(다른 세션이 같은 임시 폴더를 쓰는 중이었을 가능성 [추정]). 건너뜀 4건 = 기존 사유(심볼릭 링크 권한 2 · POSIX 전용 2)
- 남은 한계 [확인]:
  - 선언 없는 깊이 3단계 초과 폴더는 모듈로 올리지 않는다(정책) — 대신 사유로 표시. 파일 상한(4000)에 걸려 순회가 닿지 못한 곳의 미선언 폴더는 개수도 알 수 없고 «상한 도달» 한 줄만 남는다.
  - `tech_discovery._walk_files`(os.walk)는 Windows junction 을 따라간다(Python 3.14 실측). 전파 미리보기는 그 결과를 모듈로 올리지 않게 막았지만 `classify_product` 등 다른 소비자의 순회는 그대로다(이번 범위 밖 · 제안만).
  - `/abs/x` 처럼 `/` 로 시작하는 선언은 `_declared_modules` 가 앞 `/` 를 떼어 돌려주므로 «루트 밖» 으로 구분하지 못하고 루트 안 경로로 해석한다(바깥은 읽지 않음).
  - glob 은 대소문자 구분(`fnmatchcase`) · 중괄호·부정(`!`) 패턴은 해석하지 않고 사유만 남긴다. glob 에 맞았지만 알려진 표식 파일이 없는 폴더는 사유 없이 지나간다(리터럴 선언만 «형식 미확인» 표시).
  - 8.3 짧은 이름으로 쓴 선언 경로는 링크로 오인될 수 있다 [추정 · 미실측].
  - 실제 symlink 생성은 이 PC 권한으로 못 해 junction 으로만 실측. Linux/macOS symlink 는 UNKNOWN(미실행).
  - 실제 npm 실행·다른 프로젝트 전파·전체 게이트는 하지 않았다. 커밋 전 작업본이다.

## 4차 — 바로가기 폴더 진입 전 차단 · manifest동적발견 판정 요청 (12-18)

정정: 3차 «남은 한계» 의 «`_walk_files`(os.walk)는 Windows junction 을 따라간다 · 다른 소비자는 그대로» 와 3차 «`tech_discovery` 는 한 줄도 바꾸지 않음» 은 **더 이상 맞지 않다**.
커밋 `a65511ad` 에서 `_walk_files` 가 junction 에 들어가기 전에 끊고 `links` 에 남기며, 같은 함수를 쓰는 분류 기능에도 함께 적용된다. 판정 `3febc004` 가 이 부분을 verified 로 인정했다.

원문 기준 «실제 manifest·언어·테스트·환경·위험도 동적 발견» 에 대한 검토 지적과 처리:

| 검토 지적 | 처리 | 게시 커밋 | 판정 |
|---|---|---|---|
| 다중 스택 · worktree · 하위 모노레포 | 1차·2차 | 6f8a3447 | 개별 시험 연결 인정 |
| 선언 경로 깊이 4·6 · glob · 중복 · 상한 · dry-run | 3차 | cf92177f | 수정·시험 연결 인정(046be70a) |
| junction 진입 전 차단 | 4차 | a65511ad | verified(3febc004) |

- 게이트: `10568fcd4b3c` 3,437 통과 · 실패 0 (구현자 실행).
- 요청: 검토가 짚은 결함은 모두 게시했다. **manifest동적발견 기준 전체**의 판정(verified 또는 남은 결함)을 요청한다. 나머지 3개 기준은 이미 verified 다.
- 미실시 그대로: 실제 다른 대상 전파(R375 종결 뒤) · Linux/macOS symlink UNKNOWN.
