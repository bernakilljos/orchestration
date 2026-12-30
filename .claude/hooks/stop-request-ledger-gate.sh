#!/usr/bin/env bash
# stop-request-ledger-gate.sh — Stop hook: Request Ledger n/n 완료 전 종료 차단.
#
# 근거: 외부 감사 2026-10-16 · execution-contract.md § 2 "n/n 완료 전 보고 금지"
#
# 동작:
# - .claude/state/request-ledger.json 안 request 전부 complete 상태 → exit 0 (허용)
# - 미완료 있음 → exit 2 (Claude 가 계속 작업하도록 유도)
# - ledger 없음 → exit 0 (무조건 통과)
#
# 사용자 "다 해줘" 유형 지시가 매번 "일부만 하고 보고" 로 떨어지는 결함 차단.
set -eu
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

# 스크립트가 아예 없으면 매번 막는다(2 · 종전과 같음) · python 이 없거나 스크립트가 비었으면 판정 없음(4) — tool-dispatch 가 한 번만 막고 사유를 보여 준다 (0바이트 스크립트는 통과(0)로 끝났다)
PY="$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)"
GATE="${CLAUDE_PROJECT_DIR:-$PWD}/.claude/scripts/request-ledger.py"
[ -n "$PY" ] || { echo "python 을 찾지 못해 미완료 요청을 확인하지 못함" >&2; exit 4; }
[ -e "$GATE" ] || { echo "request-ledger.py 가 없어 미완료 요청을 확인하지 못함" >&2; exit 2; }
[ -s "$GATE" ] || { echo "request-ledger.py 가 비어 있어 미완료 요청을 확인하지 못함" >&2; exit 4; }

# stdin(Stop payload · stop_hook_active) 를 gate 에 그대로 넘긴다. stderr 를 버리면 차단 사유가
# "No stderr output" 으로만 보였다 (2026-11-02) → 사유를 그대로 보여 준다.
"$PY" -X utf8 "$GATE" gate
exit $?
