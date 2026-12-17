# 서브에이전트 보고 — 기존 baseline 실패 원인 조사

- 에이전트: `baseline_failure_rootcause` (read-only; 기존 결과/traceback 부재 여부 조사)
- 관련 gate: tree `8e1120d0a1504e77f9507cced302609f9e38f58f`; status `preexisting`; 동일 7개 실패가 90f와 3fde 이력에 있음.
- 에이전트가 확인한 test blob SHA: `test_auto_stats_git_ls_files_20261205.py` `640b320f08edb4d77a55f18afd4a115dff28a031`; `test_r375_79_git_autopull.py` `72c0d25bbef42594fa6a48a4f30415fa218bba8f`; `test_r375_b21c_nongit_unmeasured_20261213.py` `05399811e2b3c4597acd113f88cc43d38b594766`; `test_vcs_size_limits_20261214.py` `164d76796d020e2a7efcf7ec98a41f7c89c9be87`.

## 에이전트의 확인

에이전트는 90f gate와 이전 3fde gate의 7개 failure/baseline nodeid가 일치함을 확인했다. 기존 progress/review에 traceback이나 root cause가 없어 안전한 수정 가능성은 UNKNOWN이라고 보고했고, 재실행·수정은 하지 않았다.

## 부모 에이전트의 후속 표적 재현

이후 부모 에이전트가 exact 7 nodeid를 격리된 8e1120 worktree에서 `python -X utf8 -m pytest -q -p no:cacheprovider --tb=short <7 nodeid>`로 한 번 실행했다. 결과 `7 failed in 23.27s`; 이는 full gate 외에서도 같은 baseline 실패가 지속됨을 확인한다.

- `test_auto_stats_git_ls_files_20261205.py:104`: 예상 `git ls-files` shim 실패가 발생하지 않아 subprocess `(returncode=0, stderr='')`; 대상 `.claude/scripts/auto-update-stats.sh:17-20`, blob `d72fb7b56c3324daf8bc54845baab833492bf2d6`.
- `test_r375_79_git_autopull.py:270,289`: expected `SKIP_QUERY_FAIL`/`RESTORE_FAIL` 대신 `auto-pulled behind=1 ahead=0 restore=ok`; 호출 hook `.claude/hooks/session-start-git-fetch.sh:129-132,198-204` (blob `5fed71b0e9521de6bccbf5103794d8ab7412d18d`) 및 같은 hook의 user-prompt 경로(blob `103ac2bb8916a625ecf966cd721b9d14a2558d11`). 테스트 fake-git shim이 기대대로 도달하지 않았다는 정황은 있으나 직접 호출 이유는 아직 미확정.
- `test_r375_b21c_nongit_unmeasured_20261213.py:151,215`: 시험 setup 자체가 `Path(shutil.which("ls"))`에서 `TypeError(None)`로 중단, hook 호출 전에 실패. 대상 `.claude/hooks/check-infra-sync.sh:8-18` (blob `32bc3530329b5ac4fc67111481b381cedcc28c98`), `pre-install-lock.sh` (blob `c44986962b673891e2c15cdd5bd6f2e7ccd27bd4`).
- 같은 파일 `:136`: 시험은 PATH에서 Git을 지웠다고 기대했지만 Windows Git Bash에서 `command -v git`은 `/mingw64/bin/git`을 반환해 전제 실패.
- `test_vcs_size_limits_20261214.py:406`: fake `mv` 실패 주입 기대와 달리 설치 스크립트가 kit `pre-push`로 덮어씀. 확인 경로 `.claude/scripts/install-git-hooks.sh:23,75-80` (blob `90f0c909490748bd91d9110228c4eabecdd3f8d9`); fake command가 실제 PATH 선택됐는지 및 생산 코드 결함인지는 추가 재현 필요.

## 결론과 한계

- **사실:** 이번 로컬 Git Bash 환경에서 일곱 nodeid가 isolated worktree에서 모두 재실패했다. 두 hook 환경 시험은 테스트 shim/실행 경로 전제가 깨진 흔적이 있고, 두 b21c 시험은 `ls` fixture setup에서 먼저 실패했다. 마지막 installer test는 사용자 훅 보존 assertion이 실제로 실패했다.
- **추론:** 여러 실패는 Windows Git Bash에서 fake command/PATH shim을 주입하는 시험의 환경 비호환일 수 있다. 그러나 `install-git-hooks.sh` 사용자 훅 보존 실패는 실제 제품 코드도 원인 후보이므로 증거 없이 환경 문제로만 분류하면 안 된다.
- **UNKNOWN:** `auto-update-stats`와 auto-pull fake Git 호출이 실제로 왜 우회됐는지, installer test에서 fake `mv`가 실행됐는지, 안전한 테스트 환경 보완 또는 production fix가 허용 scope인지. 시험 완화/수정은 하지 않았다.

공식 인터넷 조사 없음. 정확한 agent 실행 시간/token은 협업 도구에서 제공되지 않음. 분석은 gate가 완료된 뒤 진행됐으므로 그 gate와 agent 작업의 동시 수행은 관찰되지 않았고 가속량도 미측정이다.
