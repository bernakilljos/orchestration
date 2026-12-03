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
# R375 79차: 종전 정규식은 중첩 객체 안의 session_id·깨진 JSON 도 정본으로 봤다 → 최상위(깊이 1) 키만 · 문자열 안 따옴표·역슬래시 인식 ·
#   괄호 짝이 안 맞거나 최상위가 객체가 아니면 unknown (종전 python json.loads 와 같은 결과 · 값은 영문·숫자·_- 만 허용)
session_id="unknown"
_sid_top() {
  local s="$1" n=${#1} i=0 d=0 q=0 esc=0 c key="" tok="" want=0 found=""
  local t="${s#"${s%%[![:space:]]*}"}"
  [ "${t:0:1}" = "{" ] || return 1
  for ((i = 0; i < n; i++)); do
    c="${s:i:1}"
    if [ $q -eq 1 ]; then
      if [ $esc -eq 1 ]; then esc=0; tok+="\\$c"; continue; fi
      if [ "$c" = "\\" ]; then esc=1; continue; fi
      if [ "$c" = '"' ]; then
        q=0
        if [ $d -eq 1 ] && [ $want -eq 1 ]; then [ -z "$found" ] && found="$tok"; want=0
        elif [ $d -eq 1 ]; then key="$tok"; fi
        continue
      fi
      tok+="$c"; continue
    fi
    case "$c" in
      '"') q=1; tok="" ;;
      '{'|'[') d=$((d + 1)) ;;
      '}'|']') d=$((d - 1)); [ $d -lt 0 ] && return 1 ;;
      ':') [ $d -eq 1 ] && [ "$key" = "session_id" ] && want=1 ;;
      ',') [ $d -eq 1 ] && { key=""; want=0; } ;;
    esac
  done
  [ $d -eq 0 ] && [ $q -eq 0 ] || return 1
  [[ $found =~ ^[A-Za-z0-9_-]+$ ]] || return 1
  printf '%s' "$found"
}
if _v=$(_sid_top "$INPUT"); then session_id="$_v"; fi

TZ=UTC0 printf -v ts '%(%Y-%m-%dT%H:%M:%SZ)T' -1

# JSON Lines append — 토큰 수치는 N/A (Claude Code 네이티브 export 없음) · 형식은 종전 json.dumps 와 같다
printf '{"ts": "%s", "session": "%s", "event": "session_end", "tokens": {"input": null, "output": null, "cache_read": null, "cache_write": null, "note": "Claude Code does not export via hook; fill via /cost or SDK"}, "est_cost_usd": null}\n' \
  "$ts" "$session_id" >> "$LOG" 2>/dev/null || true

echo '{"continue": true}'
