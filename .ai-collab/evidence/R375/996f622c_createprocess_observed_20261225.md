# R375@996f622c (검토 N1) 창 방지 — CreateProcess 실측 관측 1차 (2026-12-25 · 증거 전용 · kit 코드 변경 0)

- 도구: `996f622c_createprocess_probe/sitecustomize.py` (PYTHONPATH 에 넣을 때만 켜짐 · `_winapi.CreateProcess` 를 감싸 flags·env·호출 위치·부르는 쪽 콘솔 유무를 jsonl 로 기록 · 기록 실패여도 원래 실행)
- 범위: PreToolUse Bash 진입점(`.claude/hooks/tool-dispatch.py pre`) 에 명령 3종(스크립트 경로 · git commit · python 스크립트) · 부모 3조건(콘솔 그대로 · CREATE_NO_WINDOW · DETACHED)

## 관측 도구 보완 (이번)
| 항목 | 전 | 후 |
|---|---|---|
| c4 동시 쓰기(8 프로세스 × 10) | 80줄 중 1줄 깨짐 (Windows «a» 덧붙이기는 프로세스 사이 원자적 아님) | 옆 잠금 파일(`msvcrt.locking`) → 3회 모두 80/80 · 깨짐 0 · 반례 4/4 PASS |
| 부르는 쪽 콘솔 판정 | 없음 → GetConsoleWindow 로 넣었더니 숨은 콘솔도 «없음» 으로 나와 오판 | 정본 `_common.child_creationflags` 와 같은 GetConsoleProcessList |

## 결과 [확인]
| 호출 위치 | 건수 | flags (부모 DETACHED) | 부르는 쪽 콘솔 |
|---|---|---|---|
| `.claude/hooks/tool-dispatch.py:335` (훅 bash 실행) | 3 | 0x8000000 | 없음 → 숨김 플래그 붙임 |
| `.claude/hooks/tool/approval_gate_detect.py:361·365` (HEAD 대조 git) | 2 | 0x8000000 | 없음 → 숨김 플래그 붙임 |
| `.claude/hooks/pre-commit-full-check.sh:157·203` 속 Python 의 git | 21 | 0x0 | 있음(숨은 콘솔 물려받음) |
| 콘솔 없는 쪽이 숨김 플래그 없이 띄운 것 | **0** | | |

- 읽기 명령(`git status`·`ls`·`git log`) 3건은 훅 진입점이 Python 자식을 하나도 만들지 않았다(대조 실행 = 같은 환경 자식 1개 기록 · 탐침 정상).
- 최소 재현: 콘솔 없는(DETACHED) 부모가 flags 0 으로 띄운 자식 = 새 콘솔 1 · CREATE_NO_WINDOW 부모 아래 flags 0 자식 = 새 콘솔 0. 훅 사슬은 `tool-dispatch.py:335` 가 bash 를 숨김 플래그로 띄우므로 뒤쪽 flags 0 은 새 창을 만들지 않는다.

## 한계 [미확인]
- 관측한 진입점은 PreToolUse Bash 하나. Stop(훅 18개)·statusline·launcher·스케줄러·MCP·전파는 아직 관측하지 않았다.
- Claude Code 가 실제로 훅을 어떤 콘솔 조건으로 띄우는지는 이 관측 밖이다(부모 3조건을 모두 돌려 어느 조건이어도 0건임을 보인 것).
- bash(MSYS)·git 같은 Python 밖 프로세스의 CreateProcess 는 기록되지 않는다.

## 다음
- Stop 진입점·statusline 을 같은 3조건으로 관측 → `map_observed.py` 로 정적 지도(`996f622c_spawn_ast_map_20261217.json`) 와 대조해 «지도 밖» 호출 수 기록
