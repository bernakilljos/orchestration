#!/bin/bash
# outbox-write.sh — Stop/SessionEnd hook
#
# 세션 종료 시 요약을 outbox 큐에 저장. 두 가지 채널:
#   .claude/state/notion-outbox/  -> 다음 세션에 Notion MCP 로 push
# Sub-project guard: plugins/ 없는 sub-project 에선 silent exit (no-op)
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0
#   .claude/state/slack-outbox/   -> SLACK_WEBHOOK_URL 있으면 즉시 curl, 없으면 큐
#
# 5핵심 #4 Memory 의 장기 기억 + #5 Observability 의 외부 알림 보완.
# zero-touch — webhook 없으면 큐만 쌓고 다음 세션의 process-outbox 가 처리.

set -uo pipefail

PROJECT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$PROJECT" 2>/dev/null || exit 0

EVENT="${1:-Stop}"
NOTION_DIR="$PROJECT/.claude/state/notion-outbox"
SLACK_DIR="$PROJECT/.claude/state/slack-outbox"
mkdir -p "$NOTION_DIR" "$SLACK_DIR"

NOW=$(date '+%Y-%m-%dT%H:%M:%S')
# 12-26 R375 B14: 같은 초 두 기록이 서로 덮어쓰던 것 → 프로세스 번호를 붙이고 그래도 있으면 번호를 더 붙인다
TS_BASE="$(date '+%Y%m%d-%H%M%S')-$$"
TS="$TS_BASE"
n=0
while [ -e "$NOTION_DIR/$TS.md" ] || [ -e "$SLACK_DIR/$TS.json" ]; do
  n=$((n + 1))
  TS="$TS_BASE-$n"
done

# .env 로드 (선택 — SLACK_WEBHOOK_URL 있으면 즉시 발송)
[ -f "$PROJECT/.env" ] && set -a && . "$PROJECT/.env" 2>/dev/null && set +a

# --- 1. 세션 요약 수집 ---
if ! LAST_COMMITS=$(git -C "$PROJECT" log --oneline -5 2>/dev/null); then
  LAST_COMMITS="확인 못 함"      # 커밋이 하나도 없는 저장소도 log 가 실패로 끝난다
  if git -C "$PROJECT" symbolic-ref -q HEAD >/dev/null 2>&1 && ! git -C "$PROJECT" rev-parse -q --verify HEAD >/dev/null 2>&1 && [ -z "$(git -C "$PROJECT" for-each-ref --count=1 2>&1)" ]; then LAST_COMMITS="(커밋 없음)"; fi
fi
if GIT_ST=$(git -C "$PROJECT" status --porcelain 2>/dev/null); then GIT_STATUS_COUNT=$(printf '%s' "$GIT_ST" | grep -c '' || true)개
else GIT_STATUS_COUNT="확인 못 함"; fi
# 세션별 카운터(session-turns.d/<세션>.turns)를 읽는다 — 옛 폴더 이름을 봐서 늘 0 으로 적혔다
SESSION_TURNS="확인 못 함"
SID=""
[ -t 0 ] || SID=$({ if command -v timeout >/dev/null 2>&1; then timeout 2 cat; else IFS= read -r -t 2 L || true; printf '%s' "${L:-}"; fi; } 2>/dev/null | sed -n 's/.*"session_id"[[:space:]]*:[[:space:]]*"\([A-Za-z0-9_-]*\)".*/\1/p' | head -1)
if [ -n "$SID" ] && [ -f "$PROJECT/.claude/state/session-turns.d/$SID.turns" ]; then
  SESSION_TURNS=$(tr -cd '0-9' < "$PROJECT/.claude/state/session-turns.d/$SID.turns" 2>/dev/null) || SESSION_TURNS=""
  [ -n "$SESSION_TURNS" ] || SESSION_TURNS="확인 못 함"      # 다른 훅이 쓰는 순간이면 비어 있다
fi
# 63차 B1·B3: 쓰기(cat) 결과를 보지 않고 이름을 바꿔 반쪽 파일이 처리 대상이 됐고, 이름 바꾸기 실패는 기록 없이 사라졌다 →
#   쓰기 성공일 때만 이름을 바꾸고 · 쓰기 실패 = .part 를 지움 · 이름 바꾸기 실패 = .part 를 남기고 로그·오류 출력에 남김
_commit_part() {  # $1 = 최종 경로 · $2 = 쓰기 종료 코드
  if [ "$2" = "0" ] && mv -f "$1.part" "$1" 2>/dev/null; then return 0; fi
  local why="이름 바꾸기 실패 (.part 남김)"
  if [ "$2" != "0" ]; then rm -f "$1.part" 2>/dev/null; why="쓰기 실패 (rc=$2 · 버림)"; fi
  mkdir -p "$PROJECT/.claude/logs" 2>/dev/null
  echo "[$(date '+%Y-%m-%dT%H:%M:%S')] outbox-write $why: $1" >> "$PROJECT/.claude/logs/outbox-write.log" 2>/dev/null
  echo "[outbox-write] $why: $1" >&2
  return 1
}

# --- 2. Notion outbox (장기 기억) — 매 세션 무조건 기록 ---
NOTION_FILE="$NOTION_DIR/$TS.md"
# 12-26 결함 점검 #5: 10초 한도에 강제 종료되면 바로 쓰던 파일이 반쯤 남아 다음 세션이 그대로 올렸다 →
#   다른 이름(.part · 처리기가 찾는 *.md 아님)으로 다 쓴 뒤 이름을 바꾼다
cat > "$NOTION_FILE.part" <<EOF
# 세션 종료 요약 ($EVENT)

- 시각: $NOW
- 프로젝트: $(basename "$PROJECT")
- 이벤트: $EVENT
- 미커밋 변경 파일: $GIT_STATUS_COUNT
- 세션 turn 수: $SESSION_TURNS

## 최근 commit (5건)
\`\`\`
$LAST_COMMITS
\`\`\`

## 다음 세션 처리 방법
이 파일은 SessionStart 시 process-outbox.sh 가 감지.
Claude 가 자동으로 Notion MCP (notion-create-pages) 로 push 후 이 파일 삭제.
EOF
_commit_part "$NOTION_FILE" $?

# --- 3. Slack outbox (크리티컬만) ---
# 크리티컬 조건: 미커밋 파일 0 (clean stop) 이 아니거나 PostToolUseFailure
SLACK_NEEDED=0
SLACK_LEVEL="good"
SLACK_TITLE=""

if [ "$EVENT" = "PostToolUseFailure" ]; then
  SLACK_NEEDED=1
  SLACK_LEVEL="danger"
  SLACK_TITLE="작업 실패 — $(basename "$PROJECT")"
fi

# (필요 시 추가 조건: 비용 임계-시크릿 노출 등 — orca.db 에서 조회)

if [ "$SLACK_NEEDED" = "1" ]; then
  SLACK_FILE="$SLACK_DIR/$TS.json"
  cat > "$SLACK_FILE.part" <<EOF
{
  "ts": "$NOW",
  "level": "$SLACK_LEVEL",
  "title": "$SLACK_TITLE",
  "project": "$(basename "$PROJECT")",
  "event": "$EVENT"
}
EOF
  _commit_part "$SLACK_FILE" $?

  # webhook URL 있으면 즉시 발송 (curl), 없으면 큐로 남김
  if [ -n "${SLACK_WEBHOOK_URL:-}" ] && command -v curl >/dev/null 2>&1; then
    PAYLOAD=$(printf '{"attachments":[{"color":"%s","title":"%s","text":"event=%s project=%s ts=%s"}]}' \
              "$SLACK_LEVEL" "$SLACK_TITLE" "$EVENT" "$(basename "$PROJECT")" "$NOW")
    # 12-17 a3137f0e: -f = 서버가 400·500 으로 답하면 실패 (종전에는 성공으로 보고 대기 파일을 지워 알림이 사라졌다)
    # 본문은 표준 입력으로: Windows 에서 명령 인자로 넘기면 한글이 UTF-8 이 아닌 바이트로 바뀐다 (실측)
    printf '%s' "$PAYLOAD" | curl -sf -X POST -H 'Content-type: application/json' \
         --data-binary @- "$SLACK_WEBHOOK_URL" >/dev/null 2>&1 \
      && rm -f "$SLACK_FILE"  # 발송 성공 시 큐에서 제거
  fi
fi

# 12-26 결함 점검 N3: 3일 지난 대기 파일 보관 이동은 SessionStart(process-outbox)에서만 돌아, 며칠 이어지는 세션에선
#   PostToolUseFailure 마다 쌓기만 했다(대기 5,274개·48MB 실측) → 여기서도 1시간에 한 번 같은 규칙(-mtime +3 → archive/)으로 옮긴다
MARK="$NOTION_DIR/.archive-mark"
if [ -z "$(find "$MARK" -maxdepth 0 -mmin -60 2>/dev/null)" ]; then
  : > "$MARK" 2>/dev/null
  for d in "$NOTION_DIR" "$SLACK_DIR"; do
    mkdir -p "$d/archive" 2>/dev/null
    find "$d" -maxdepth 1 -type f \( -name '*.md' -o -name '*.json' \) -mtime +3 -exec mv -n -t "$d/archive/" {} + 2>/dev/null
    find "$d" -maxdepth 1 -type f -name '*.part' -mmin +60 -exec rm -f {} + 2>/dev/null  # 강제 종료로 남은 반쪽 파일
  done
fi

exit 0
