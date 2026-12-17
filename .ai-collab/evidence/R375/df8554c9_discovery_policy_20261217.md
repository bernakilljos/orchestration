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
- 남은 것: 탐지는 대상 루트만 본다(하위 폴더 모노레포는 미탐지) · 탐지한 시험 명령은 표시만 하고 실행하지 않는다 · 실제 다른 대상 적용 증거는 전파가 R375 종결 뒤라 없음
