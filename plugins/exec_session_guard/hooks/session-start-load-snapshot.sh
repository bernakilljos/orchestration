#!/usr/bin/env bash
# session-start-load-snapshot.sh — 새 세션에 이전 세션 문맥을 넘긴다.
# stdout 은 Claude Code 가 systemMessage 로 주입한다.
# 2026-12-03: SessionStart 훅 28개가 함께 뜨면 10.3초로 2회 버려졌다(단독 0.4~0.7초) →
#   dirname·date·head·sed 대신 bash 내장(파라미터 확장·printf %()T·read·mapfile)만 쓰고 외부 프로세스는 stat 1개.
# Sub-project guard
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

set -uo pipefail

_self="${BASH_SOURCE[0]}"
case "$_self" in */*) _hook_dir="${_self%/*}" ;; *) _hook_dir="." ;; esac
cd "$_hook_dir/../../.." 2>/dev/null || exit 0
PROJECT_DIR="$PWD"
SNAP="$PROJECT_DIR/.claude/context-cache/session-snapshot.md"

[ -f "$SNAP" ] || exit 0

MTIME="$(stat -c %Y "$SNAP" 2>/dev/null || stat -f %m "$SNAP" 2>/dev/null || echo 0)"
printf -v NOW '%(%s)T' -1
AGE_MIN=$(( ( NOW - ${MTIME:-0} ) / 60 ))

# 본문에 적힌 저장 시각 (헤더) — mtime 만 갱신되고 본문이 낡는 사고를 잡기 위해 함께 보여준다
HEADER_TS=""
IFS= read -r HEADER_TS < "$SNAP" || true
HEADER_TS="${HEADER_TS%$'\r'}"                 # CRLF 파일: 예전 $(head|sed) 는 Git Bash 에서 \r 이 빠졌다
if [[ "$HEADER_TS" == "#"* ]]; then            # 예전 sed 's/^#\+ *//' 와 같게: # 들 다음 공백까지 벗긴다
  HEADER_TS="${HEADER_TS#"${HEADER_TS%%[!#]*}"}"
  HEADER_TS="${HEADER_TS#"${HEADER_TS%%[! ]*}"}"
fi

echo "=== 이전 세션 스냅샷 (${AGE_MIN}분 전 · ${HEADER_TS}) ==="
if [ "$AGE_MIN" -gt 1440 ]; then
  echo "[주의] 24시간 넘은 스냅샷 — 현재 상태와 다를 수 있으니 실측 후 사용."
fi
echo ""
# 컨텍스트 절약: 앞 120줄만
mapfile -n 120 _lines < "$SNAP"
printf '%s' "${_lines[@]}"
echo ""
echo "=== 스냅샷 끝 — 새로 시작하지 말고 위 상태에서 이어서 진행 ==="
exit 0
