#!/usr/bin/env bash
# suggest-command-from-context.sh — UserPromptSubmit hook
# 5중 자동 발동 (2중 패턴·3중 임계·5중 외부신호 · 4중 재사용은 544b050e 제거 = inject_experience 가 관련도로 주입)
set -eu
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0
cat >/dev/null 2>&1 || true
PY=$(cat "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/state/python-path.txt" 2>/dev/null | tr -d '\r\n') || PY=python
"${PY:-python}" -X utf8 "${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/suggest-command-from-context.py" 2>/dev/null
exit 0
