# Q03 (R793) · monitor·designer 실제 호출 검증 (2026-12-14)

요청 원문: «monitor/designer frontmatter 실제 호출 검증». 방법: Agent 도구로 subagent_type=monitor · designer 를 실제 호출 →
읽기 전용 명령 1개(`git rev-parse --short HEAD && ls .claude/agents | wc -l`) 실행 결과와 정의 파일 frontmatter 대조.

| 에이전트 | 정의 파일 | frontmatter tools | 호출 | 명령 출력 (실제) | 자기 보고 도구 |
|---|---|---|---|---|---|
| monitor | .claude/agents/agent-05-monitor.md | Read, Grep, Glob, Bash | 성공 · 9.3초 · 도구 1회 | `5e431797` / `19` (호출 시점 HEAD·배포 19개와 일치) [확인] | Read·Grep·Glob·Bash = frontmatter 와 같음 |
| designer | .claude/agents/agent-06-designer.md | Read, Write, Edit, Bash, Glob, Grep | 성공 · 13.0초 · 도구 1회 | `5e431797` / `19` [확인] | frontmatter 6종 + MCP(claude-artifacts·Figma·Gamma·Slack) — MCP 는 자기 보고뿐 = [추정] (frontmatter 에 없음 · 실제 MCP 호출 미시험) |

- 두 에이전트 모두 이름(frontmatter name) 으로 실제 호출 가능 · 명령 실행 결과가 메인 실측과 같음 = 등록·호출 경로 동작 [확인].
- 발견: designer 가 frontmatter 밖 MCP 를 «사용 가능» 으로 자기 보고 → 도구 제한이 MCP 에도 적용되는지 [미확인] (다음: MCP 실제 호출 시도로 확인 · 유료/외부 쓰기 없는 읽기 호출만).
- 미변경: 정의 파일 수정 없음 · 46개 목록 미복원·63 후보 중복 제거는 기존 Q03_restore_dedupe_plan 재사용(이번 범위 밖).
