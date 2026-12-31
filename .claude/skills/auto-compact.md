---
name: auto-compact
description: |
  세션 컨텍스트가 무거워졌는지 재서 기록하는 훅의 동작 설명.
  LV12 토큰 절약(이미지 #2 의 LEVEL 12) 자동화.
  Stop hook 마다 실제 컨텍스트 사용률을 재서 85% 이상일 때만 기록 (턴 수·guard.log 는 참고 표시 · 압축은 Claude Code 의 자동 compact 가 함).
---

# Auto-compact (LV12 토큰 절약 자동 트리거)

## 트리거 조건

컨텍스트 사용률이 `COMPACT_PCT_THRESHOLD`(기본 85%) 이상일 때만 기록한다. 사용률은 `.claude/scripts/context-usage-pct.py` 가 잰다.

| 참고 신호 | 기준 (기본) | 쓰임 |
|---|---|---|
| 턴 수 | `COMPACT_TURN_THRESHOLD` (60) | 기록에 덧붙임. 이것만으로는 기록하지 않음 |
| guard.log 라인 | `COMPACT_GUARD_LINES` (600) | 기록에 덧붙임. 단 stop-snapshot.sh 가 500줄을 넘으면 300줄로 줄여 기본값으로는 거의 표시되지 않음. 이것만으로는 기록하지 않음 |

쿨다운: `COMPACT_COOLDOWN_TURNS` (10) — 한 번 권장 후 N턴 동안 재알림 안 함.

## 동작

1. Stop hook 매번 → `auto-compact-check.sh` 실행
2. 세션별 턴 카운터 (`.claude/state/session-turns.d/<세션>.turns`) +1
3. 컨텍스트 사용률 검사 → 85% 이상이면
   - `.claude/context-cache/auto-compact-recommended` 마커 생성
   - 안내 문구도 출력하지만, 이 훅은 응답 뒤 분리 실행되어 출력이 버려진다. 대화에는 아무것도 나오지 않는다
   - 마커도 읽는 곳이 없다(CLAUDE.md § 3.1.1). 지금은 기록만 남는다
   - 쿨다운 카운터 갱신

## 환경변수 튜닝

```bash
# 컨텍스트 90% 부터 기록 (기본 85)
export COMPACT_PCT_THRESHOLD=90

# 턴 수 참고 표시를 80회부터 (기본 60)
export COMPACT_TURN_THRESHOLD=80

# guard.log 1000줄까지 허용 (기본 600)
export COMPACT_GUARD_LINES=1000

# 쿨다운 5턴 (기본 10)
export COMPACT_COOLDOWN_TURNS=5
```

## 리셋

카운터는 세션별 파일이라 새 세션은 0 부터 센다. 손으로 지울 필요가 없다.

## 왜 턴 수가 아니라 사용률인가

턴 수로 압축을 권하던 판은 컨텍스트 29.5% 인 대화를 25턴마다 요약으로 뭉갰다(2026-09-08). 턴 수와 guard.log 줄 수는 컨텍스트 양과 무관하므로 단독으로 쓰지 않는다(CLAUDE.md § 3.1.1).

## 이미지 #2 LV12 와의 매핑

LV12 권장사항 → 우리 구현:
- "Plan in chat" → 사용자 책임
- "Build in Cowork" → exec_orch + plugins
- "Batch tasks into one message" → 사용자 책임
- "Restart conversation around message 20" → 턴 수가 아니라 컨텍스트 사용률로 판단
- "Trim your context files" → guard.log 자동 tail (stop-snapshot.sh)

## 참조

- 호출 hook: `plugins/exec_session_guard/hooks/auto-compact-check.sh`
- 등록: `.claude/hooks/tool-dispatch.py` 의 `STOP_ASYNC` (settings.json 의 Stop 은 이 분배기만 부른다)
- 스냅샷 동작: `plugins/exec_session_guard/skills/guard_snapshot.md`
