# 996f622c — 실제 훅 호출의 자식 프로세스·창 관측 (2026-12-18)

- 검토 3060행 잔여 기준: 간접호출_자식상속 · 실제호출그래프 · 미관측UNKNOWN — 정적 AST 지도(`996f622c_spawn_ast_map_20261217.*`, 13a7d989)에 **실제 실행 기록**을 잇는다.
- 기준 HEAD d11cc15e · Python 3.14.2 · psutil 7.2.2 · 회귀 게이트 등 다른 무거운 작업 없이 단독 실행 · 메모리 commit 84.9%
- 재현: `python -X utf8 .ai-collab/evidence/R375/996f622c_runtime_child_trace_20261218.py <kit 루트> <결과 json>`
- 자체 측정(구현자) = 독립 판정 아님

## 방법
등록 훅 진입점(`pre-dispatch-guard.py … pre` · `tool-dispatch.py post`)을 Claude Code 와 같이 stdin JSON 으로 부르고, 끝날 때까지 2ms 마다 자손 프로세스(psutil `children(recursive=True)`)와 그 pid 의 최상위 창(EnumWindows · IsWindowVisible)을 수집했다. 사용자 입력 훅(prompt-dispatch)은 운영 원장에 시험 요청을 등록할 수 있어 제외했다.

## 결과 [확인 · `996f622c_runtime_child_trace_20261218.json`]

| 경우 | rc | 시간 | 자식 | 창 소유 | 보이는 창 |
|---|---|---|---|---|---|
| pre · `git status -s` | 0 | 490ms | 1 (conhost) | 0 | 0 |
| pre · `python -c print(1)` | 0 | 495ms | 1 (conhost) | 0 | 0 |
| post · Bash | 0 | 389ms | 1 (conhost) | 0 | 0 |
| pre · `git commit -m probe` (판정만 · 커밋 실행 안 됨 · HEAD 그대로) | 0 | 3,143ms | 75 | 0 | 0 |

커밋 판정 경로 75개 내역: bash.exe 26 (깊이 1: 3 · 2: 18 · 3: 5) · gitleaks.exe 1 (깊이 3) · git.exe 1 (깊이 4) · conhost 1 · 정보 수집 전에 끝난 것 46.

## 해석
- 평소 도구 훅은 판정을 같은 프로세스 안에서 끝낸다 — 자식은 관측기가 창 없이 띄울 때 생긴 conhost 하나뿐 (a60ef0ea 측정 «평소 입력 프로세스 수 2 → 2» 와 일치).
- 자식이 많은 경로(커밋 전 비밀값 검사: bash → bash → gitleaks/git, 깊이 4까지)에서도 **창을 소유한 자식 0** → AST 지도의 «깊이 2 이상 간접 호출» 후보가 실제로 깊이 4까지 상속되며 창 없음이 유지됨을 1회 관측.

## 한계 (UNKNOWN 유지)
- creationflags 값은 바깥에서 볼 수 없다 — «창이 생겼는가» 로만 판정.
- 2ms 보다 짧게 산 자식은 놓칠 수 있다 · 46개는 목록에는 잡혔으나 exe 를 읽기 전에 끝났다(창 판정은 수집 시점 기준).
- 4개 경우 1회씩 · Stop·SessionStart·예약 작업·MCP 경로는 이번에 관측하지 않음.
- 가짜 세션 id·빈 transcript 라 세션 기록을 읽는 분기는 일찍 끝났을 수 있다.
