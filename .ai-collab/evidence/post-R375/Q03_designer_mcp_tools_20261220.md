# Q03 (R793) · designer frontmatter 도구 제한의 MCP 적용 실측 (2026-12-20 · 읽기·실행 확인만 · 소스 무변경)

12-14 `Q03_monitor_designer_invoke_20261214.md:12` 의 [미확인] «frontmatter 밖 MCP 를 designer 가 쓸 수 있나» 를 실제 호출로 확인.

## 실측 [확인]
- 방법: 현 세션에서 designer 하위 에이전트(백그라운드 실행)에게 «실제 호출 가능한 도구 목록 그대로 나열 · mcp__ide__getDiagnostics 있으면 1회 호출» 지시
- 결과 원문: «1) Read, Write, Edit, Bash, Glob, Grep / 2) 목록에 없음 — 호출 불가 / 3) 0개»
- → `tools:` 를 적으면 MCP 도구는 하나도 상속되지 않음 (백그라운드 실행에서도)

## 공식 원문 [확인 · read]
- https://code.claude.com/docs/en/sub-agents (2026-12-20 열람) Frontmatter reference `tools`: «Inherits every tool available to subagents if omitted.»
- Restrict which tools…: `tools`/`disallowedTools` 는 MCP 서버 단위 항목도 받음 — 예 `mcp__github__*`
- 문서는 «built-in 만 적으면 MCP 제외» 를 직접 쓰지 않음 → 이번 실측이 그 동작을 확인 (문서의 «A background subagent keeps every MCP tool» 문장은 tools 명시 시엔 실측상 적용 안 됨)

## 발견 — 역할과 권한 불일치
| 항목 | 값 |
|---|---|
| designer description | «디자인 자산 전담 에이전트 (Canva·Figma·이미지 생성 …)» |
| designer tools | `Read, Write, Edit, Bash, Glob, Grep` (MCP 0) |
| 영향 | designer 로 위임하면 Canva·Figma MCP 를 못 씀 → 실제 디자인 자산 작업은 메인이 직접 해야 함 |
| 파일 | `plugins/{design_excel,design_ppt,design_word,exec_orch}/agents/agent-06-designer.md` + `.claude/agents/agent-06-designer.md` — 5벌 md5 동일 a62e44b2 |

## 처리
- 수정 안 함: `tools` 에 `mcp__claude_ai_Canva__*`·`mcp__claude_ai_Figma__*` 를 더하는 것은 하위 에이전트 **권한 확대** → 로드맵 «자동 권한 확대 금지» · 사용자 승인 필요
- 승인 시 변경안(최소): exec_orch 원본 1곳 tools 끝에 두 서버 항목 추가 → sync → 같은 실측으로 MCP 2서버 노출 확인 · 나머지 3벌은 Q03 중복 제거 계획에 따라 정본 1곳으로
- 대안(권한 확대 없음): description 에서 «Canva·Figma» 를 빼 실제 권한과 맞춤
