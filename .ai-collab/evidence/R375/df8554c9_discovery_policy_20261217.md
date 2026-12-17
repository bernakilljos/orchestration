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

- 대상 생산 코드: `merge-to-target.py` blob d0a7ecfc6491 (d823bf34). **2차의 하위 폴더 발견은 이 blob 에 없다** — 작업본이며 다음 묶음 게이트·push 뒤 SHA 를 따로 보고한다.
- 미실시: 실제 다른 대상 전파 (R375 종결 뒤 단계)
