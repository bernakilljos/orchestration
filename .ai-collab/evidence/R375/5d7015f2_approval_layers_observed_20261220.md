# 5d7015f2 승인·차단 층 구분 — 설치 상태·이번 세션 실관측 (2026-12-20 · 읽기 전용)

## 설치·설정 [확인]
- Claude Code 2.1.348 (`claude --version`)
- 프로젝트 `.claude/settings.json`: permissions.defaultMode = **bypassPermissions** · allow 39 · deny/ask 0 · 훅 이벤트 SessionStart 27 · PreToolUse 1(matcher `Edit|Write|Bash|PowerShell|Agent|Yield…` → `tool-dispatch.py pre`) · Stop 1 · PostToolUse 2 · 그 밖
- 사용자 `~/.claude/settings.json`: defaultMode bypassPermissions · 훅 없음 · `settings.local.json`: allow 95
- 부모·자식 permission_mode: 이번 세션은 하위 에이전트 미사용 → 자식 모드 [미관측]

## 층별 구분 — 이번 세션(116ad088) 실제 차단 문구로 [확인]
| 층 | 주체 | 이번 세션 관측 | 판별 표지 |
|---|---|---|---|
| ORCH 승인(HITL) | `pre-dispatch-guard.py` → approval-gate | `cd … ; git push` → «위험 명령 감지 (irreversible) … 스크립트 확정 불가로 차단 (승인 요청 없음)» | `HITL Approval Gate` systemMessage · 승인 번호 체계 |
| ORCH 결정적 차단(승인 아님) | 같은 PreToolUse 안 보조 검사 | 별도 인덱스 형식 확인 불가(sec_scan · 문서 본문 안 낱말에도 걸림 = 오탐 1회) · `BLOCKED(창 예방): setup.bat:35`(실행하지 않는 변이 시험에도 걸림 = 오탐 1회) · `커밋 시 갱신 누락 감지(회귀 방지 게이트 stale)` | `decision: block` + 검사 이름 · 승인으로 풀 수 없음 |
| Claude Code 자체 권한 확인 | Claude Code 권한 계층 | bypassPermissions 라 권한 질문 0회 [확인: 이번 세션 질문 창 없음] · 내장 위험 명령 확인은 [미관측] | Claude Code 자체 확인 문구(훅 이름 없음) |
| OS 권한 | Windows UAC·ACL | 이번 세션 [미관측] (설치 `setup.bat:64` RunAs 경로만 정적 확인) | UAC 창·Access denied(WinError 5) |
| 계약 시험·Stop | `tool-dispatch.py stop` | «[계약 시험] 고친 파일을 쓰는 기존 시험 … 미실행» · 반복 해제 | Stop hook feedback · 실행 차단 아님(대화 계속) |
| SVN | — | 이 저장소 Git · [해당 없음] | — |

- 결론: 이번 세션의 모든 차단은 ORCH 층(승인 1종 · 결정적 차단 3종) 또는 Stop 안내였고, Claude Code 자체 권한·OS 권한 차단은 0건 [확인 · 세션 기록]
- 발견: ORCH 결정적 차단 2종이 «실행하지 않는 글자»에도 걸림(문서 본문 안 낱말 · 파일 이름 언급) → 오탐 후보로 기록 (수정은 별도 판정 뒤)
- 미확인: 공식 permission modes 문서 본문 대조(이번 회차 미조회) · 하위 에이전트 permission_mode 상속 실관측
