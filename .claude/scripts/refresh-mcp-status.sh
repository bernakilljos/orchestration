#!/usr/bin/env bash
# MCP 상태 카운트 -> .claude/state/mcp-status.json 갱신
# 사용: SessionStart hook - 사용자 수동 - 주기적 (예: 5분마다)
# R355 (2026-11-23): 실패가 보이면 15초 뒤 1번 재확인 (세션 시작 경합 등 일시 연결 시간 초과가 실패로 굳던 것)
#   · 시작·결과를 .claude/logs/mcp-health.log 에 남김 (백그라운드 재측정이 조용히 사라져도 보이게)
#   · 결과 파일은 임시 파일에 쓰고 옮김 (중간 상태가 읽히지 않게)
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${MCP_STATUS_OUT:-$ROOT/.claude/state/mcp-status.json}"   # 시험은 격리 경로 (운영 상태 파일 X)
LOG="$ROOT/.claude/logs/mcp-health.log"
mkdir -p "$(dirname "$OUT")" "$(dirname "$LOG")"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] refresh-mcp-status: $*" >> "$LOG" 2>/dev/null || true; }

count() {
  ok=$(printf '%s' "$1" | grep -c "Connected" || true)
  fail=$(printf '%s' "$1" | grep -c "Failed to connect" || true)
  ok=${ok:-0}
  fail=${fail:-0}
}

# check-mcp-health.sh 가 이미 돌린 결과를 넘기면 재사용 (claude mcp list 2회 방지)
if [ -n "${MCP_LIST_OUTPUT:-}" ]; then
  raw="$MCP_LIST_OUTPUT"
else
  log "start"
  raw="$(claude mcp list 2>&1 || true)"
fi
count "$raw"
if [ "$fail" -gt 0 ] && [ -z "${MCP_REFRESH_NO_RETRY:-}" ]; then
  log "실패 ${fail}건 — ${MCP_REFRESH_RETRY_SEC:-15}초 뒤 재확인"
  sleep "${MCP_REFRESH_RETRY_SEC:-15}"
  raw="$(claude mcp list 2>&1 || true)"
  count "$raw"
fi
ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
tmp="$OUT.tmp.$$"
# R375 E (2026-11-26): 개수만 적어 «어느 서버가» 실패했는지·등록됐는데 목록에 없는 서버를 알 수 없었다 →
#   서버별 상태(servers) + 실제 등록 목록 대조(registered · missing) 를 함께 기록 (connected·failed 키는 그대로 · 소비처 호환)
#   등록 목록 = ~/.claude.json 전역 mcpServers + 이 저장소 프로젝트 항목 + .mcp.json (코드에 서버 이름 고정 X)
PY="$(command -v python || command -v python3 || true)"
if [ -n "$PY" ] && MCP_RAW="$raw" MCP_TS="$ts" MCP_OK="$ok" MCP_FAIL="$fail" MCP_ROOT="$ROOT" MCP_OUTF="$OUT" \
     "$PY" -X utf8 - > "$tmp" 2>/dev/null <<'PYEOF'
import json, os, pathlib, re
raw, root = os.environ.get("MCP_RAW", ""), os.environ.get("MCP_ROOT", "")
servers = {}
for ln in raw.splitlines():
    m = re.match(r"^([A-Za-z0-9_.@-]+): .* - (.+)$", ln.strip())
    if m:
        st = m.group(2)
        servers[m.group(1)] = ("connected" if "Connected" in st else "failed" if "Failed" in st
                               else "needs_auth" if "auth" in st.lower() else "unknown:" + st[:40])
reg = {}
try:
    cj = json.loads((pathlib.Path(os.environ.get("MCP_HOME") or os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home()) / ".claude.json").read_text(encoding="utf-8"))
    for n in cj.get("mcpServers") or {}:
        reg[n] = "user"
    want = os.path.normcase(os.path.abspath(root)).replace("\\", "/")
    for k, v in (cj.get("projects") or {}).items():
        if os.path.normcase(os.path.abspath(k)).replace("\\", "/") == want:
            for n in (v or {}).get("mcpServers") or {}:
                reg[n] = "local"
except (OSError, ValueError):
    pass
try:
    for n in json.loads((pathlib.Path(root) / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers") or {}:
        reg.setdefault(n, "project")
except (OSError, ValueError):
    pass
# R375 개선 5 (2026-12-01): 장애 서버를 매번 «실패» 로만 표시했다 → 서버별 연속 실패(streak)·시작 시각 기록 ·
#   연속 3회(MCP_ISOLATE_STREAK) 이상 = 격리 후보 + 조치 안내 (서버 해제·설정 변경은 사용자 결정 — 여기서는 기록만 · 승인 우회 X)
#   회복(connected)하면 streak 0 · 등록 목록에서 사라진 서버 기록은 버림 (코드에 서버 이름 고정 X)
prev = {}
try:
    prev = json.loads(pathlib.Path(os.environ.get("MCP_OUTF") or (pathlib.Path(root) / ".claude" / "state" / "mcp-status.json"))
                      .read_text(encoding="utf-8")).get("streaks") or {}
except (OSError, ValueError, AttributeError):
    prev = {}
try:
    lim = max(1, int(os.environ.get("MCP_ISOLATE_STREAK") or 3))
except ValueError:
    lim = 3
streaks = {}
for n, st in servers.items():
    p = prev.get(n) if isinstance(prev.get(n), dict) else {}
    if st in ("failed", "needs_auth") or st.startswith("unknown"):
        streaks[n] = {"fail_streak": int(p.get("fail_streak") or 0) + 1, "since": p.get("since") or os.environ.get("MCP_TS", ""),
                      "last": st}
    else:
        streaks[n] = {"fail_streak": 0, "since": "", "last": st}
isolate = [{"server": n, "fail_streak": v["fail_streak"], "since": v["since"],
            "action": "연속 %d회 실패 — 원인 확인(mcp-logs) 후 필요하면 사용자가 `claude mcp remove %s` 또는 설정에서 비활성화 (자동 실행 X)" % (v["fail_streak"], n)}
           for n, v in sorted(streaks.items()) if v["fail_streak"] >= lim]
out = {"connected": int(os.environ.get("MCP_OK") or 0), "failed": int(os.environ.get("MCP_FAIL") or 0),
       "timestamp": os.environ.get("MCP_TS", ""), "servers": dict(sorted(servers.items())),
       "registered": dict(sorted(reg.items())),
       "missing": sorted(n for n in reg if n not in servers),        # 등록됐는데 목록에 안 나옴 (설정 손상·신뢰 전 등)
       "unregistered": sorted(n for n in servers if n not in reg),   # 목록엔 있는데 등록 위치 미확인 (플러그인 등)
       "streaks": streaks, "isolate_candidates": isolate}
print(json.dumps(out, ensure_ascii=False, indent=2))
PYEOF
then
  :
else
  cat > "$tmp" <<EOF
{
  "connected": $ok,
  "failed": $fail,
  "timestamp": "$ts"
}
EOF
fi
mv -f "$tmp" "$OUT"
log "connected=$ok failed=$fail"
echo "[mcp-status] connected=$ok failed=$fail"
