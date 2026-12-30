#!/usr/bin/env bash
# auto-save-next-actions.sh — Stop/SessionEnd hook: assistant 마지막 응답의
# "## Next Actions" / "## 다음 세션" / "## Phase N" 섹션을 .claude/state/next-actions.md 로 자동 저장.
#
# /clear·compact 후 resume-last-24h.py 가 그 파일을 systemMessage 로 주입 → 사용자 첫 메시지가 뭐든 바로 이어감.
set -eu
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PY="$(command -v python 2>/dev/null)"
[ -n "$PY" ] || exit 0

INPUT="$(cat 2>/dev/null || true)"
# 12-30 R799: /clear 는 세션 번호가 바뀐다 → 끝나는 세션이 번호와 대화 기록 위치를 남겨 새 세션이 그것만 이어받는다 (가장 먼저 · 종료 훅은 오래 기다려 주지 않는다)
case "$INPUT" in
  *'"SessionEnd"'*'"clear"'*|*'"clear"'*'"SessionEnd"'*)
    printf '%s' "$INPUT" | "$PY" -X utf8 -c '
import json, os, re, sys, time
d = json.load(sys.stdin)
if d.get("hook_event_name") == "SessionEnd" and d.get("reason") == "clear" and re.fullmatch(r"[\w-]{1,80}", str(d.get("session_id"))):
    p = os.path.join(sys.argv[1], "clear-handoff.%s.json" % d["session_id"])
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"sid": d["session_id"], "transcript_path": d.get("transcript_path"), "at": time.time()}, f)
    os.replace(p + ".tmp", p)
' "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/state" 2>/dev/null || true ;;
esac
"$PY" -X utf8 "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/auto-save-next-actions.py" </dev/null 2>/dev/null || true

# R258: 작업 종료(Stop · 비동기 등록)마다 자기 산출물 정리 + 불필요한 자기 승인 요청 취소 + 남은 승인 요청 기록.
#   SessionEnd 는 같은 훅이 동기로 등록돼 있어 실행하지 않는다 (종료를 기다리게 하지 않음 · 다음 Stop 이 처리).
case "$INPUT" in
  *'"hook_event_name"'*'"Stop"'*|*'"hook_event_name":"Stop"'*)
    # 12-29: 정리가 훅 안에서 6초를 써 부하 때 훅 제한(10초)을 넘겼다 → 훅과 떼어 백그라운드로 (겹침은 own-cleanup 의 OS 잠금이 막는다 · 훅 시간과 무관하므로 예산 60초)
    { printf '%s' "$INPUT" | OWN_CLEANUP_BUDGET_SEC="${OWN_CLEANUP_BUDGET_SEC:-60}" nohup "$PY" -X utf8 "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/own-cleanup.py" run; } >/dev/null 2>&1 &
    # 12-24: compact 로만 이어지는 세션은 SessionStart 정리(startup|resume|clear 묶음 · 12-15 compact 제외 결정)가 안 돈다
    #   → 정리 표식이 24시간 넘었을 때만 정리 1개를 백그라운드로 (표식을 먼저 써서 매 Stop 폭주·동시 세션 겹침 방지 · 쓰기 실패 = 안 띄움)
    #   시각 비교는 python (coreutils find/stat 이 PATH 에 없을 수 있음) · 설정 파일 정리 등록은 그대로 1개
    ST="${CLAUDE_PROJECT_DIR:-$PWD}/.claude/state/cleanup-pollution.stamp"
    if ! "$PY" -c 'import os,sys,time;p=sys.argv[1];sys.exit(0 if os.path.isfile(p) and time.time()-os.path.getmtime(p)<86400 else 1)' "$ST" 2>/dev/null; then
      if { : > "$ST"; } 2>/dev/null; then
        nohup bash "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/cleanup-pollution.sh" >/dev/null 2>&1 &
      fi
    fi ;;
esac
exit 0
