#!/usr/bin/env bash
# session-stop-snapshot.sh — Stop 시 이번 세션 commit·결정·파일변경 자동 캡처
# 2026-10-13 신설 · 목표 A · Agile iteration enhancement

set -o pipefail
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
STATE_DIR="${PROJECT_DIR}/.claude/state"
LOGS_DIR="${PROJECT_DIR}/.claude/logs"
# DB 이름은 lib/orch_names.py 한 곳에서만 정한다 (4a1c8d29)
_DB_NAME="$(sed -n 's/^ *"state_db": *{"current": *"\([^"]*\)".*/\1/p' "$PROJECT_DIR/.claude/scripts/lib/orch_names.py" 2>/dev/null)"
DB="${PROJECT_DIR}/.claude/state/${_DB_NAME:-orca.db}"

mkdir -p "$STATE_DIR" "$LOGS_DIR"

LOG_FILE="$LOGS_DIR/session-stop-snapshot.log"
SNAPSHOT_FILE="${STATE_DIR}/session-snapshot-$(date +%Y%m%d-%H%M%S).md"

{
  echo "[$(date -Iseconds)] SessionStop snapshot starting..."

  {
    echo "# Session Stop Snapshot"
    echo ""
    echo "**Date**: $(date -Iseconds)"
    echo ""
    echo "## Git Changes"
    cd "$PROJECT_DIR" || exit 1
    if git rev-parse --git-dir >/dev/null 2>&1; then
      echo "\`\`\`"
      git diff --stat 2>/dev/null || echo "(no changes)"
      echo "\`\`\`"
      echo ""
      echo "### Recent Commits"
      echo "\`\`\`"
      git log --oneline -5 2>/dev/null || echo "(no commits)"
      echo "\`\`\`"
    fi

    echo ""
    echo "## Files Modified This Session"
    # .claude/state/session-files.log 에 기록되어 있다면 조회
    if [ -f "${STATE_DIR}/session-files.log" ]; then
      echo "\`\`\`"
      tail -20 "${STATE_DIR}/session-files.log" 2>/dev/null | awk -F'|' '{print $2, "(" $1 ")"}'
      echo "\`\`\`"
    fi

    echo ""
    echo "## Decisions Logged"
    if [ -f "$DB" ]; then
      sqlite3 "$DB" 2>/dev/null <<EOF || echo "(none)"
SELECT ts, decision_type, summary
FROM decisions
WHERE ts > datetime('now', '-1 hour')
ORDER BY ts DESC
LIMIT 10;
EOF
    fi

    echo ""
    echo "## Tasks Status"
    if [ -f "$DB" ]; then
      sqlite3 "$DB" 2>/dev/null <<EOF || echo "(no tasks)"
SELECT status, COUNT(*) FROM tasks GROUP BY status;
EOF
    fi

  # 64차 S-2: 강제 종료 때 반쪽 파일 방지 · 68차 D4·D5: 임시 이름에 프로세스 번호(동시 실행 공유 방지) · 실패면 «saved» 기록 안 함
  } > "$SNAPSHOT_FILE.part.$$" && mv -f "$SNAPSHOT_FILE.part.$$" "$SNAPSHOT_FILE" \
    && echo "[$(date -Iseconds)] Snapshot saved: $SNAPSHOT_FILE" \
    || { rm -f "$SNAPSHOT_FILE.part.$$"; echo "[$(date -Iseconds)] 스냅샷 쓰기 실패 (버림)"; }
  # 68차 D3: 강제 종료로 남은 임시 파일은 시각 이름이라 덮어쓰이지 않고 회전 대상도 아님 → 60분 지난 것만 정리
  find "${STATE_DIR}" -maxdepth 1 -name 'session-snapshot-*.md.part*' -mmin +60 -exec rm -f {} + 2>/dev/null
  # 2026-11-18 (R288): Stop 마다 새 파일이 쌓여 761개(0.77MB)가 됐다 — 읽는 쪽이 없는 자기 산출물이라 최신 20개만 남긴다
  ls -1t "${STATE_DIR}"/session-snapshot-????????-??????.md 2>/dev/null | tail -n +21 | while IFS= read -r _old; do rm -f -- "$_old"; done

} >> "$LOG_FILE" 2>&1

exit 0
