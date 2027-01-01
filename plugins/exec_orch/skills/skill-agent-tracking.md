---
name: skill-agent-tracking
description: Agent tool 호출 실시간 추적 · subagent dispatch 시 PreToolUse 가 설명·모델을 대기열에, SubagentStart·SubagentStop 이 시작·종료를 active-agents.json 에 기록. statusline 색 = 모델 등급 (🟢하 🔵중 🟣상 🔴특), 시간 경고는 «주의 10분+»·«긴급 멈춤의심 N» 글자로 표시.
---

# Agent Tracking Skill

## 목적
Subagent (Explore·Plan·general-purpose·code-reviewer 등) dispatch 상태를 statusline 에 실시간 노출.

## 발동
- **PreToolUse Agent** → `tool-dispatch.py` → `.claude/hooks/tool/track_agent_dispatch.py` → agent-pending.json 에 설명·모델 대기 (시작 신호 아님)
- **SubagentStart** → 같은 모듈 → active-agents.json 에 시작 기록
- **SubagentStop** → 같은 모듈 → end_ts + duration_s 기록 (자기가 띄운 백그라운드 명령이 아직 돌면 열린 채로 둠 · 백그라운드 Agent 의 PostToolUse 는 실행 직후에 와서 종료 신호로 쓰지 않음)

## 색표시 매트릭스 (statusline_context.py)

색은 경과 시간이 아니라 모델 등급이다.

| 모델 | 아이콘 | 등급 |
|---|---|---|
| haiku | 🟢 | 하 |
| sonnet | 🔵 | 중 |
| opus · 메인 모델 상속 · 모르는 값 | 🟣 | 상 |
| fable · mythos | 🔴 | 특 |

상태줄은 1줄 요약이다: 실행 수 · 등급별 수 · 가장 오래 돈 1개와 경과 시간 · 긴급도. 긴급도는 10분 넘으면 «주의 10분+», 3분 넘게 돌았고 기록이 3분 넘게 늘지 않으면 «긴급 멈춤의심 N» (자기 백그라운드 명령을 기다리는 중이면 제외), 그 밖은 «정상».

## 입력 JSON 포맷 (hook stdin)

```json
{
  "tool_name": "Agent",
  "tool_input": {
    "subagent_type": "general-purpose",
    "description": "test dispatch"
  }
}
```

## 저장 포맷 (active-agents.json)

```json
[
  {
    "id": "<agent_id>",
    "type": "general-purpose",
    "description": "test dispatch",
    "model": "<모델>",
    "transcript": "<서브에이전트 기록 파일 경로>",
    "start_ts": "2026-10-13T06:26:11Z",
    "end_ts": null,
    "duration_s": 0
  }
]
```

끝난 지 30초가 넘은 항목은 다음 SubagentStart·SubagentStop 때, 종료 신호를 못 받은 항목은 3시간 뒤 정리.

## 관련
- `.claude/hooks/tool/track_agent_dispatch.py` (hook · stdin JSON 파싱 + 상태 저장)
- `.claude/scripts/statusline_context.py` (`active_agents_file` 을 읽는 곳 · 색표시 로직)
- `.claude/state/active-agents.json` (SoT)
- `.claude/rules/subagent-delegation.md` (dispatch 룰)
