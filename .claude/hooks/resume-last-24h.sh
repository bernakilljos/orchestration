#!/usr/bin/env bash
# resume-last-24h.sh — SessionStart hook: 최근 24h 자동 복구
# Python 안에서 JSON 직접 반환 (bash pipe cp949 → surrogate 오염 회피)
set -eu
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0
PY=$(cat "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/state/python-path.txt" 2>/dev/null | tr -d '\r\n') || PY=python
# 시작 종류(compact·clear)와 세션 번호는 훅 입력으로만 온다
ORCH_SESSION_START="$(cat 2>/dev/null || true)" "${PY:-python}" -X utf8 "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/resume-last-24h.py" --json 2>/dev/null
exit 0
