---
name: skill-19-skill-creator
description: "설명을 받아 .claude 구조에 맞는 스킬·에이전트·훅 파일을 만드는 메타 스킬"
---

# Skill 19: Skill Creator (메타 스킬)

## 목적
새로운 스킬/에이전트/훅을 자동으로 생성하는 메타 스킬.
사용자가 원하는 기능을 설명하면 .claude/ 구조에 맞는 파일을 자동 생성.

## 트리거
- "스킬 만들어", "skill creator", "새 스킬", "커스텀 스킬 추가"
- "에이전트 추가", "훅 추가"

## 실행 흐름

### 1. 요구사항 수집
```
사용자에게 질문:
  1. 스킬 이름 (영문)
  2. 목적 (한 줄 설명)
  3. 트리거 조건 (언제 실행?)
  4. 입력 → 출력
  5. MCP 연동 필요? (Figma, playwright 등)
```

### 2. 타입 결정
```
스킬 → plugins/{플러그인}/skills/{이름}/SKILL.md   (폴더 이름 = name · 소문자·숫자·하이픈 · sync-plugins.sh 가 .claude/skills/ 로 복사)
       평면 파일(.claude/skills/{이름}.md)은 Claude Code 가 스킬로 인식하지 않는다 — 다른 문서가 읽는 참고 글로만 쓴다
에이전트 → .claude/agents/agent-{번호}-{이름}.md
훅 → .claude/hooks/hook-{번호}-{이름}.md
커맨드 → .claude/commands/{이름}.md
스크립트 → .claude/scripts/{이름}.bat
```

### 3. 파일 생성
```markdown
---
name: {이름}
description: {무엇을 하는지}. {언제 쓰는지 — 사용자가 실제로 쓰는 말}. {쓰지 않는 때}.
---

# {이름}

## 목적
{사용자 설명}

## 트리거
- {트리거 조건}

## 실행 흐름
### 1. {단계1}
### 2. {단계2}
### 3. {단계3}

## 출력
- {출력 파일/결과}

## MCP 연동
- {필요한 MCP}
```

### 4. 자동 등록
```
1. 스킬은 등록할 곳이 없다 — SKILL.md 의 description 을 보고 Claude 가 고른다 (CLAUDE.md 에 경로를 더하지 않는다)
2. 에이전트·훅 번호는 기존 최대 번호 + 1
3. `bash .claude/scripts/sync-plugins.sh` 로 .claude/ 에 반영
4. 필요시 .claude/commands/{이름}.md 생성 (slash command)
```

### 5. 검증
```
- 폴더 이름과 name 이 같은지, description 이 비어 있지 않고 1024자 이하인지
- 기존 스킬·명령(.claude/commands)·내장 스킬과 이름이 겹치지 않는지
- 새 세션의 스킬 목록에 보이는지 (파일이 있는 것만으로 인식된 것이 아니다)
- 켜져야 할 말과 켜지면 안 되는 말로 각각 확인
```

## 출력
- `plugins/{플러그인}/skills/{name}/SKILL.md` 와 동기화된 `.claude/skills/{name}/SKILL.md` (또는 agents/hooks/commands)
