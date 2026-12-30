#!/usr/bin/env bash
# session-start-recap.sh — SessionStart 시 지난 세션 요약 + 미완료 TaskList 자동 조회
# 2026-10-13 신설 · 목표 A · Agile iteration enhancement

set -o pipefail
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
# DB 이름은 lib/orch_names.py 한 곳에서만 정한다 (4a1c8d29)
_DB_NAME="$(sed -n 's/^ *"state_db": *{"current": *"\([^"]*\)".*/\1/p' "$PROJECT_DIR/.claude/scripts/lib/orch_names.py" 2>/dev/null)"
DB="${PROJECT_DIR}/.claude/state/${_DB_NAME:-orca.db}"
LOGS_DIR="${PROJECT_DIR}/.claude/logs"
STATE_DIR="${PROJECT_DIR}/.claude/state"

# mkdir -p
mkdir -p "$LOGS_DIR" "$STATE_DIR"

LOG_FILE="$LOGS_DIR/session-start-recap.log"

# 12-26 결함 점검: 이 PC 처럼 sqlite3 CLI 가 없으면 조회가 빈 값 → `[: : integer expression expected` 796줄 · 요약 빈칸.
# CLI 가 있으면 그대로, 없으면 python 표준 sqlite3 로 같은 형식(| 구분)으로 낸다.
_PY=$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)
_sql() {
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 -cmd ".timeout 2000" "$DB" "$1" 2>/dev/null
  elif [ -n "$_PY" ]; then
    "$_PY" -X utf8 -c 'import sqlite3,sys
c=sqlite3.connect(sys.argv[1], timeout=2); c.execute("PRAGMA query_only=1")
for r in c.execute(sys.argv[2]): print("|".join("" if v is None else " ".join(str(v).split()).replace("|", "/") for v in r))' "$DB" "$1" 2>/dev/null
  fi
}
# 39차 #15: 잠금 대기 기본 5초 × 쿼리 3회가 훅 제한 10초를 넘었다 → 2초 · #16: 확인 못 함을 0 으로 쓰지 않는다
PENDING_TASKS=0
PENDING_LABEL="확인 못 함"
LAST_SUMMARY=""

{
  echo "[$(date -Iseconds)] SessionStart recap starting..."

  # 1. 지난 세션 session_summary 조회 (최근 1건)
  if [ -f "$DB" ]; then
    LAST_SUMMARY=$(_sql "SELECT session_id, summary, key_decisions, turns FROM session_summary ORDER BY updated_at DESC LIMIT 1;" || echo "")
    if [ -n "$LAST_SUMMARY" ]; then
      echo "[RECAP] Last session summary:"
      echo "$LAST_SUMMARY" | awk -F'|' '{
        print "  Session: " $1
        print "  Turns: " $4
        if ($2 != "") print "  Summary: " substr($2, 1, 200) "..."
        if ($3 != "") print "  Key decisions: " substr($3, 1, 200) "..."
      }'
    fi

    # 2. 미완료 Task 목록 (status != "done")
    PENDING_TASKS=$(_sql "SELECT COUNT(*) FROM tasks WHERE status NOT IN ('done', 'archived');" || echo "")
    case "$PENDING_TASKS" in ''|*[!0-9]*) PENDING_TASKS=0 ;; *) PENDING_LABEL="$PENDING_TASKS" ;; esac
    if [ "$PENDING_TASKS" -gt 0 ]; then
      echo "[RECAP] Pending tasks: $PENDING_TASKS"
      _sql "SELECT task_id, status, created_at FROM tasks WHERE status NOT IN ('done', 'archived') ORDER BY created_at DESC LIMIT 5;" || true
    fi
  fi

  # 3. systemMessage 주입용 마크다운 생성
  RECAP_MD="${STATE_DIR}/session-recap-current.md"
  RECAP_TMP="${RECAP_MD}.$$.tmp"
  {
    echo "## Session Recap"
    echo ""
    echo "Last session:"
    if [ -n "$LAST_SUMMARY" ]; then
      echo "$LAST_SUMMARY" | awk -F'|' '{
        print "- Turns: " $4
        if ($2 != "") print "- Summary: " substr($2, 1, 300)
        if ($3 != "") print "- Key decisions: " substr($3, 1, 300)
      }'
    fi
    echo ""
    echo "Pending tasks: $PENDING_LABEL"
    if [ "$PENDING_TASKS" -gt 0 ]; then
      echo "(See task list in workflow)"
    fi
  } > "$RECAP_TMP" && mv -f "$RECAP_TMP" "$RECAP_MD"

  echo "[$(date -Iseconds)] SessionStart recap complete. Output: $RECAP_MD"

} >> "$LOG_FILE" 2>&1

exit 0
