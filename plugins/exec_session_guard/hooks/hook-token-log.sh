#!/bin/bash
# hook-token-log.sh — 세션 종료 시 토큰 사용 로그 append
#
# 트리거: SessionEnd 훅
# 입력: stdin JSON (session_id 포함)
# 출력: .claude/state/token-usage.jsonl append
#
# 주의: Claude Code 가 토큰 수치를 stdin 으로 제공하지 않으므로 이 훅은
#       **세션 단위 메타데이터** 만 기록. 실제 token 수치는 플랫폼별 수집 필요.
#       (Claude Code /cost 명령 결과 또는 SDK 사용 시 API 응답에서 추출)

set -uo pipefail

# 파이썬 없이 bash 만 쓴다 (12-03) — 전엔 find-python + python 2번(빈 기계 0.6~0.9초)이라
# 회차 끝 SessionEnd 훅들과 겹치면 10초 제한에 걸려 취소됐다(loop-dev.log 'Hook cancelled' 10회 · 11-30~12-03).
# session_id 는 영문·숫자·- 만 남겨 JSON 을 깨지 않게 한다.
REPO_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"
STATE_DIR="$REPO_ROOT/.claude/state"
LOG="$STATE_DIR/token-usage.jsonl"

[ -d "$STATE_DIR" ] || mkdir -p "$STATE_DIR"

# stdin 파싱 (없어도 OK) — 외부 프로세스 없이 bash 내장만 (정규식 [[ =~ ]] · printf 시각)
INPUT=$(cat 2>/dev/null || true)
re='"session_id"[[:space:]]*:[[:space:]]*"([A-Za-z0-9_-]*)"'
session_id="unknown"
if [[ $INPUT =~ $re ]] && [ -n "${BASH_REMATCH[1]}" ]; then session_id="${BASH_REMATCH[1]}"; fi

TZ=UTC0 printf -v ts '%(%Y-%m-%dT%H:%M:%SZ)T' -1

# JSON Lines append — 토큰 수치는 N/A (Claude Code 네이티브 export 없음) · 형식은 종전 json.dumps 와 같다
printf '{"ts": "%s", "session": "%s", "event": "session_end", "tokens": {"input": null, "output": null, "cache_read": null, "cache_write": null, "note": "Claude Code does not export via hook; fill via /cost or SDK"}, "est_cost_usd": null}\n' \
  "$ts" "$session_id" >> "$LOG" 2>/dev/null || true

echo '{"continue": true}'
