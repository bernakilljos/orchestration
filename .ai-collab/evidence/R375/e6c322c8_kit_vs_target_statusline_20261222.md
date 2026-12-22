# R375 e6c322c8 · USER-STATUSLINE-PROPAGATION-20261222 — kit 와 대상의 상태줄·띠 표시 차이 진단 (2026-12-22)

판정: **PARTIAL — kit 공통 경로(전파·wrapper·statusline_context·띠 mod)의 결함은 증명되지 않음 · 수정 없음.**
캡처한 ICM AgentGo 화면을 그린 실제 실행 환경은 **UNKNOWN**: 이 PC 에는 12-22 ICM 세션이 없다.

- 실행 스크립트: `e6c322c8_kit_vs_target_statusline_20261222.py` (기존 `e6c322c8_statusline_isolated_render.py` 의 격리 렌더 방식을 재사용)
- 원자료: `e6c322c8_kit_vs_target_statusline_20261222.json`
- kit HEAD `afd6633e` · 측정 2026-12-22 20:4x · Claude Code 2.1.354 · RAM 50~67%

## 0. 표시 구조 [확인]

화면의 녹색 막대는 그리는 쪽이 두 곳이다.

| 그리는 쪽 | 코드 | 값 출처 | 색 |
|---|---|---|---|
| ① 입력창 위 띠 (mod) | `.claude/skills/token-band/hooks/register.tsx` 240~400 (`ui.render AbovePrompt`) | 엔진 `$.session.usage()` 의 `context`·`rateLimits` (상태줄 stdin 이 아님) | hex `#0DBC79`/`#E5E510`/`#CD3131` (`tone`) |
| ② 상태줄 토큰 줄 | `statusline_context.py` render 1787~ · rate_limits 2756~2850 | stdin `context_window`·`rate_limits`, 값이 없으면 계정 캐시 `<CLAUDE_CONFIG_DIR>/state/rate-limits.json` | ANSI 32/33/31/1;31 |

- 상태줄은 `band-alive-<세션>.json` 이 120초 안에 쓰였을 때만 토큰 줄을 숨긴다 (`statusline_context.py` 3560~3575).
- 프로젝트 `.claude/skills/<name>` 의 mod 는 엔진이 스스로 읽어 들이고, 대화형 세션에서는 파일을 감시한다. 근거는 번들 plugin-authoring `reference.md` 130행: "a plugin auto-loaded from a skills folder (`~/.claude/skills/<name>`, the project's `.claude/skills/<name>`)".
- 주간 막대가 양쪽에서 같은 이유: 상태줄의 주간 캐시는 프로젝트별이 아니라 계정 단위다 (2756행). 띠도 계정 사용량을 엔진에서 받는다.

## 1. 대상 목록 (분모 4) [확인]

`merge-targets.txt` 의 2개 + 보류 목록 `merge-targets.paused-until-R375.txt` 에만 있는 2개.

| 대상 | 등록 | 접근 | 유효 statusLine | python-path.txt | statusline-stdin 마지막 | band-alive 최신 |
|---|---|---|---|---|---|---|
| C:\IFRS_PJT | active | 가능 | project = wrapper | 있음 | 12-11 09:55 | 12-11 09:55 |
| C:\ICMAI_PJT | active | 가능 | project = wrapper | **없음** | **11-30 18:18** | **없음 (0개)** |
| C:\pjt\INotification | 보류 목록 | 가능 | project = wrapper | 있음 | 12-01 09:35 | 없음 |
| C:\pjt\AiTokenDash | 보류 목록 | 가능 | project = wrapper | 있음 | 11-30 18:19 | 없음 |
| (kit) | — | — | project = wrapper | 있음 | 12-22 20:40 | 12-22 20:40 |

- local 설정에는 4개 모두 statusLine 이 없다. managed-settings 파일은 없다. 그래서 유효 명령은 4개 모두 project wrapper 다.
- user 설정: `~/.claude/settings.json` 에는 `python -X utf8 "%CLAUDE_PROJECT_DIR%/…"` 가 있고, CLAUDE_CONFIG_DIR(`.claude-personal`) 에는 statusLine 이 없다. project 설정이 user 설정보다 우선이므로 위 대상에는 적용되지 않는다.
- 이 PC 의 계정 폴더 4개(`~/.claude*/projects`)를 보면 12-21 이후 대화 기록은 `C--pjt-orchestration-v1` 뿐이다. ICMAI 기록 폴더의 마지막 날짜는 10-02 다.
- 따라서 12-22 12:52 의 ICM AgentGo 화면은 이 PC 의 C:\ICMAI_PJT 에서 렌더되지 않았다 [확인]. 다른 PC 이거나 다른 경로로 추정되며, 실제 환경은 **UNKNOWN** [추정].

## 2. 사슬 파일 해시 (kit 작업본 기준 · CRLF→LF 정규화 비교)

| 파일 | IFRS·ICMAI | INotification·AiTokenDash (보류) |
|---|---|---|
| statusline-wrapper.sh | 같음 | 같음 |
| statusline_context.py | LF 판이 다름: `c3f9e558` = **kit HEAD 와 같음** (작업본 `0bca8865` 은 커밋 전 변경) | 다름: `56e229a2` (HEAD 와도 다른 옛 판) |
| lib/orch_names.py | 같음 | **없음** |
| lib/failure_circuit·trace·repair_sandbox | 줄바꿈만 다름 / 같음 | 다름 (옛 판) |
| config/sandbox-policy.json · request-ledger.py | kit HEAD 와 같음 (작업본만 커밋 전 변경) | 다름 (옛 판) |
| token-band register.tsx | **줄바꿈만 다름** (내용 `7e3388f9…` = kit HEAD `db3a2099` 판) | 줄바꿈만 다름 |
| hooks/prompt/_common.py · find-python.sh | 줄바꿈만 다름 | 줄바꿈만 다름 |

- kit 작업본과 HEAD 의 statusline_context.py 차이(스테이징된 변경)는 `_scan_save`·`_scan_fp_due`·서브 줄 `bg_ids` 3곳뿐이다. 토큰·세션·주간 막대 코드(render·_bar·rate_limits)는 바뀌지 않았다 [확인 · `git diff --cached`].
- 정적 전파 상태: active 대상 2개는 kit HEAD 와 같다 (전파 성공). 보류 목록 2개는 옛 판이다 (12-15 «전파는 375 끝나고» 결정에 따른 보류 · 결함 아님).

## 3. 같은 입력 렌더 비교 (격리 사본 · wrapper 경유)

방법: 6개 측(kit 작업본 · kit HEAD · 대상 4개)마다 `.claude/scripts`·`hooks`·`config`·`skills/token-band` 를 임시 폴더로 복사한다. 인터프리터는 하나로 고정했다 (kit python-path.txt). `CLAUDE_CONFIG_DIR`·HOME 도 임시 폴더로 두고, 케이스마다 state 를 비운다. 대상 폴더에서는 아무것도 실행하지 않았다.

| 입력 | 6개 측 토큰 줄 ANSI 바이트 | 표시 폭(wcwidth) | kit 출력 (시각 가림) |
|---|---|---|---|
| ctx 24% · 세션 4% · 주간 94% | **모두 SAME** | 92 | `\e[32m██▒▒▒▒▒▒ 24%…` · `\e[32m세션 ▒▒▒▒▒▒▒▒ 4%` · `\e[31m주간 ████████ 94%` |
| ctx 30% · 4% · 94% | 모두 SAME | 92 | `\e[32m██▒▒▒▒▒▒ 30%` … |
| 경계 0 | 모두 SAME | 87 | 3개 모두 `\e[32m▒▒▒▒▒▒▒▒ 0%` |
| 경계 50 | 모두 SAME | 93 | `\e[32m████▒▒▒▒` (50 은 초록 · `>50` 부터 노랑) |
| 경계 80 | 모두 SAME | 114 | `\e[31m██████▒▒` |
| 경계 100 | 모두 SAME | 115 | `\e[1;31m████████` |
| 값 모두 없음 | 모두 SAME | 78 | `▒▒▒▒▒▒▒▒ ⏳ · 세션 (집계 대기) · 주간 (집계 대기)` |
| rate_limits 없음 | 모두 SAME | 91 | 컨텍스트만 초록 · 세션/주간 (집계 대기) |
| context 없음 | 모두 SAME | 79 | `▒▒▒▒▒▒▒▒ ⏳` · 세션 초록 · 주간 빨강 |

- 54개 렌더 모두 rc 0, `[FIX] kit` 대체 출력 0건, 토큰 줄이 없는 경우 0건.
- 상태줄은 세션 4% 를 «8칸 모두 ▒ + 초록 ANSI» 로 그린다 (반올림하면 채운 칸 0). 이 막대에는 녹색 채움 칸이 없다.
- 띠 mod 는 4개 대상과 kit 이 같은 내용이다 (줄바꿈만 다름). 같은 `usage` 값이면 같은 출력이 나온다는 것은 정적 판정이고, 엔진 밖에서는 렌더를 실행하지 못했다 [미확인 · 엔진 필요].

## 4. 처음으로 차이가 나는 단계

| 단계 | 판정 |
|---|---|
| 복사·병합 (merge-to-target) | 차이 없음 [확인]: active 대상 = kit HEAD (내용 기준) |
| 설정 | 차이 없음 [확인]: 4개 모두 같은 project wrapper · local·managed 없음 |
| 실행 (같은 입력 · 격리 렌더) | 차이 없음 [확인]: 9개 입력 × 6개 측 바이트 일치 |
| 캐시 | 이 PC 의 ICMAI state 에는 11-30 이후 렌더 흔적이 없다 → 캡처 세션의 캐시는 이 PC 에서 볼 수 없음 **UNKNOWN** |
| 터미널·엔진 | **UNKNOWN** — 아래 후보는 모두 [추정] |

캡처 차이의 후보 [추정 · 실제 캡처 PC 실측 필요]:
1. **그리는 쪽이 다름.** 한쪽은 띠 mod(hex 색 · 엔진 usage)가, 다른 쪽은 상태줄(ANSI · stdin/계정 캐시)이 토큰 줄을 그렸을 수 있다. mod 가 안 읽히는 조건: 신뢰하지 않은 작업 폴더, mod 도입 전에 연 세션, `claude -p`, 엔진 버전 등. 띠는 `rateLimits` 가 없으면 «(집계 대기)», 상태줄은 계정 캐시 값을 보여 준다. 그래서 같은 시각에도 세션 막대가 달라 보일 수 있다.
2. **값 수신 시점.** 공식 문서 (https://code.claude.com/docs/en/statusline, 12-22 확인): «rate_limits … appears only after the first API response in the session. Each window … may be independently absent». 컨텍스트 %는 세션마다 다르다 (24% vs 30% 는 서로 다른 세션 값).
3. **Windows 셸.** 공식 문서: «On Windows, Claude Code runs status line commands through Git Bash when Git Bash is installed, or through PowerShell when Git Bash is absent». Git Bash 가 없는 PC 라면 `bash "$CLAUDE_PROJECT_DIR/…"` 명령이 실패해 상태줄 토큰 줄이 없고 띠만 보인다.
4. 터미널 팔레트·글꼴: ANSI 32 의 실제 색은 터미널 테마가 정한다 (띠는 hex 고정).

## 5. 수정 여부

**수정 없음.** kit 공통 경로(merge-to-target 전파·wrapper·statusline_context·token-band)에서 결함을 재현하지 못했다. 역검증 시험 파일도 만들지 않았다 (만들 결함이 없음). 상태줄 디자인·색·폭(동결)은 손대지 않았다.

## 6. 상태 분리

| 항목 | 상태 |
|---|---|
| 정적 전파 (active 2) | **PASS** — 내용 해시가 kit HEAD 와 같음 |
| 정적 전파 (보류 목록 2) | 옛 판 — 보류 결정에 따름 · R375 종결 뒤 1회 전파 대상 |
| 같은 입력 격리 렌더 (상태줄) | **PASS** — 6개 측 × 9개 입력 바이트 일치 |
| 띠 mod 실제 렌더 | 미측정 (엔진 필요) · 코드는 같음 |
| 실제 대상 화면 (ICM AgentGo 캡처 PC) | **UNKNOWN** — 이 PC 에 해당 세션 없음 · 캡처 원본도 로컬에 없음 |

## 7. 다음에 필요한 실측 (캡처 PC 에서)

1. 그 PC 의 `<ICM 루트>/.claude/state/band-alive-*.json` 과 `statusline-stdin.json` 시각
2. `claude --version`
3. Git Bash 가 있는지 (`where bash`)
4. 위 스크립트를 kit 에서 실행한 결과

## 부수 기록

- 렌더 임시 폴더 1개(37KB · `%TEMP%\orch-sl-cmp-yrecrbo_` · 보류 대상 측 렌더 잔여)를 지우려 했으나 승인 게이트가 막았다. 대기 요청 `appr-df9046748f42` 는 취소(withdraw)했고, 폴더는 OS 임시 폴더 정리에 맡긴다.
- 대상 state 에 쓰인 파일은 없다 [확인]: 20:30 이후 수정 파일 0개.
