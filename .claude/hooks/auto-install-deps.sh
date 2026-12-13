#!/usr/bin/env bash
# [차단] 킬스위치 - 파일 있으면 아무것도 안 하고 종료
if [ -f "$HOME/.claude/NO-SCHTASKS" ]; then exit 0; fi
# auto-install-deps.sh — Zero-touch dependency installation.
# Runs at SessionStart. Detects missing tools (playwright python, core MCP servers)
# and installs them in the background. NEVER prompts the user.
#
# Idempotent: each item checked individually; only installs what's missing.
# All work logged to .claude/logs/auto-install-deps.log
#
# Aligns with CLAUDE.md § Zero-touch automation: alerts only for the 5 critical
# categories; package installs are routine and proceed silently.

set -uo pipefail

# Sub-project guard
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
LOG="$PROJECT_DIR/.claude/logs/auto-install-deps.log"
mkdir -p "$PROJECT_DIR/.claude/logs" 2>/dev/null
TS="$(date '+%Y-%m-%d %H:%M:%S')"

# Throttle: don't re-run within 1 hour
MARK="$PROJECT_DIR/.claude/state/auto-install-deps.last"
if [ -f "$MARK" ]; then
  AGE=$(( $(date +%s) - $(stat -c %Y "$MARK" 2>/dev/null || echo 0) ))
  [ "$AGE" -lt 3600 ] && exit 0
fi
mkdir -p "$PROJECT_DIR/.claude/state" 2>/dev/null
date +%s > "$MARK"

# ---- 1) Playwright Python package + Chromium browser ----
PYBIN=""
for cand in python python py; do
  if command -v "$cand" >/dev/null 2>&1; then
    PYBIN="$cand"; break
  fi
done

if [ -n "$PYBIN" ]; then
  if ! "$PYBIN" -c "import playwright" >/dev/null 2>&1; then
    echo "[$TS] pip install playwright pillow PyMuPDF python-docx" >> "$LOG"
    nohup "$PYBIN" -m pip install --quiet --user playwright pillow PyMuPDF python-docx \
      >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
  fi
  # R375 회귀 성능 (12-14): requirements.txt 에 있는데 빠진 패키지 전부 설치 — 실측: pytest-xdist 누락으로 회귀 게이트가 직렬(28~32분) ·
  #   같은 날 anthropic·mypy·black·isort 도 누락 (CI test-matrix 는 -r requirements.txt 로 전부 설치 · 로컬만 고정 목록이라 빠짐)
  REQ="$PROJECT_DIR/requirements.txt"
  if [ -f "$REQ" ]; then
    MISSING_REQ=$("$PYBIN" -X utf8 -c '
import sys
from importlib import metadata
try:
    from packaging.requirements import Requirement
    from packaging.markers import default_environment
except ImportError:
    print("?"); sys.exit()
env = default_environment()
for ln in open(sys.argv[1], encoding="utf-8"):
    s = ln.split("#")[0].strip()
    if not s or s.startswith("-"):
        continue
    try:
        r = Requirement(s)
    except Exception:
        continue
    if r.marker and not r.marker.evaluate(env):
        continue
    try:
        if r.specifier and metadata.version(r.name) not in r.specifier:
            print(r.name)
    except metadata.PackageNotFoundError:
        print(r.name)
' "$REQ" 2>/dev/null)
    if [ -n "$MISSING_REQ" ]; then
      echo "[$TS] requirements 누락: $(echo $MISSING_REQ | tr '\n' ' ') → pip install -r requirements.txt" >> "$LOG"
      nohup "$PYBIN" -m pip install --quiet --user -r "$REQ" >> "$LOG" 2>&1 &
      disown 2>/dev/null || true
    fi
  fi
  # Chromium driver — only if playwright imports successfully
  if "$PYBIN" -c "import playwright" >/dev/null 2>&1; then
    if ! "$PYBIN" -c "import playwright; from pathlib import Path; import sys; sys.exit(0 if any(Path(p).rglob('chrome.exe') or Path(p).rglob('chrome') for p in [str(Path.home() / 'AppData/Local/ms-playwright'), '/opt/ms-playwright', str(Path.home() / '.cache/ms-playwright')] if Path(p).exists()) else 1)" 2>/dev/null; then
      echo "[$TS] playwright install chromium" >> "$LOG"
      nohup "$PYBIN" -m playwright install chromium >> "$LOG" 2>&1 &
      disown 2>/dev/null || true
    fi
  fi
fi

# ---- 2) Core MCP servers (claude CLI required) ----
if command -v claude >/dev/null 2>&1; then
  # R357 (2026-11-23): 등록 명령 문자열만 필요한데 `claude mcp list` 는 MCP 서버 전부를 한 번씩 띄워 연결을 확인하고
  #   그 CLI 가 프로젝트 SessionEnd 훅까지 띄웠다 (세션 시작마다 · 60초 뒤 check-mcp-health 가 같은 일을 또 함)
  #   → ~/.claude.json 의 사용자 범위 등록을 «이름: 명령 인자» 줄로 읽는다 (아래 비교 형식 그대로) · 읽기 실패 시 종전 방식
  MCP_LIST="$(python -X utf8 -c "
import json, os, sys
try:
    d = json.load(open(os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~'), '.claude.json'), encoding='utf-8'))
except Exception:
    sys.exit(3)
for n, e in (d.get('mcpServers') or {}).items():
    if isinstance(e, dict):
        print(n + ': ' + ' '.join([str(e.get('command') or e.get('url') or '')] + [str(a) for a in (e.get('args') or [])]))
" 2>/dev/null)" || MCP_LIST="$(claude mcp list 2>&1 || echo '')"

  # name : install command (cmd /c npx for Windows shell-cross-compat)
  CORE_MCP=(
    "playwright|claude mcp add playwright -s user -- cmd /c npx -y @playwright/mcp"
    "fetch|claude mcp add fetch -s user -- uvx mcp-server-fetch"  # npm @modelcontextprotocol/server-fetch 는 404 (2026-10-02 npm view) · 정본은 PyPI mcp-server-fetch
  )
  # 2026-12-04 사용자 «대체 수단 있으면 꺼» — 30일 사용 0회(sessions.db tool_calls 20,162건 중) · 세션마다 서버 1개씩 떠 메모리 차지:
  #   sequential-thinking(→ 모델 자체 사고) · context7(→ WebSearch·web-fetch) · mermaid(→ arch-* 스킬) · canva-dev(→ claude.ai Canva 연결)
  #   · filesystem(→ 내장 Read/Write/Edit). 다른 PC 에도 같게: 등록돼 있으면 해제 (사용자 범위 · filesystem 은 이 프로젝트 local 범위도).
  #   다시 쓰려면 claude mcp add … 로 등록하고 아래 목록에서 이름을 빼면 된다.
  RETIRED_MCP="sequential-thinking mermaid canva-dev filesystem"
  for NAME in $RETIRED_MCP; do
    if echo "$MCP_LIST" | grep -qE "^${NAME}:"; then
      echo "[$TS] retiring MCP (user): $NAME" >> "$LOG"
      claude mcp remove "$NAME" -s user >> "$LOG" 2>&1 || true
    fi
  done
  # context7(라이브러리 최신 문서 · 개발용) = 운영사 원격 서버로 (PC 프로세스 0개 · 세션 수와 무관) — 로컬 stdio 등록이면 원격으로 바꿈.
  #   로컬 공유 게이트웨이(mcp-proxy 0.15.2)는 HTTP·SSE·stateless 모두 세션마다 서버를 따로 띄워 공유가 안 됨 (2026-12-04 실측 3회)
  C7_URL="https://mcp.context7.com/mcp"
  if ! echo "$MCP_LIST" | grep -qE "^context7: ${C7_URL}"; then
    echo "[$TS] context7 → 원격 ($C7_URL)" >> "$LOG"
    echo "$MCP_LIST" | grep -qE "^context7:" && claude mcp remove context7 -s user >> "$LOG" 2>&1
    claude mcp add --transport http -s user context7 "$C7_URL" >> "$LOG" 2>&1 || true
  fi
  if python -X utf8 -c "
import json, os, sys
d = json.load(open(os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~'), '.claude.json'), encoding='utf-8'))
p = os.path.abspath(sys.argv[1]).replace(chr(92), '/')
sys.exit(0 if any(os.path.abspath(k).replace(chr(92), '/').lower() == p.lower() and 'filesystem' in (v.get('mcpServers') or {}) for k, v in (d.get('projects') or {}).items()) else 1)
" "$PROJECT_DIR" 2>/dev/null; then
    echo "[$TS] retiring MCP (local): filesystem" >> "$LOG"
    (cd "$PROJECT_DIR" && claude mcp remove filesystem -s local >> "$LOG" 2>&1) || true
  fi

  for entry in "${CORE_MCP[@]}"; do
    NAME="${entry%%|*}"
    CMD="${entry#*|}"
    # 출력 형식 = "name: <command> - ✓ Connected" (콜론). 예전 패턴 "^name[공백]" 은 한 번도 안 맞았다.
    LINE="$(echo "$MCP_LIST" | grep -E "^${NAME}:" | head -1)"
    # Git Bash 가 "cmd /c" 의 /c 를 "C:/" 로 바꿔 등록한 깨진 항목 → 지우고 재등록 (2026-10-02 실측 4개 전부)
    WANT="${CMD#*-- }"   # 등록돼야 할 실행 명령 (예: uvx mcp-server-fetch)
    if [ -n "$LINE" ] && echo "$LINE" | grep -qF "$WANT"; then
      continue   # 이미 kit 정의대로 등록됨
    fi
    # R357: mcp-direct-launch.py 가 같은 패키지를 고정 위치(orca-mcp) 의 node 직접 실행으로 바꾼 등록도 정상 (npx 로 되돌리지 않음)
    #   경로 구분자는 / 로 맞춰 비교 (Windows 경로 @playwright\mcp ↔ 패키지 이름 @playwright/mcp)
    PKG="$(echo "$WANT" | sed -E 's/.*npx (-y )?//; s/ .*//; s/(.)@[^/]*$/\1/')"
    LINE_FWD="${LINE//\\//}"
    if [ -n "$LINE" ] && [[ "$LINE_FWD" == *orca-mcp* && "$LINE_FWD" == *"$PKG"* ]]; then
      continue
    fi
    echo "[$TS] installing MCP: $NAME ${LINE:+(정의와 다름 → 재등록)}" >> "$LOG"
    [ -n "$LINE" ] && claude mcp remove "$NAME" -s user >> "$LOG" 2>&1
    # MSYS_NO_PATHCONV: /c 경로 변환 차단 (이게 없으면 cmd /c → cmd C:/)
    MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*" nohup bash -c "$CMD" >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
  done
  # R357: cmd /c npx 로 등록된 MCP → 고정 위치 node 직접 실행 (서버당 약 100MB·프로세스 3개 절약 · 하루 1번 · 응답 확인된 것만)
  if [ -f "$PROJECT_DIR/.claude/scripts/mcp-direct-launch.py" ]; then
    nohup python -X utf8 "$PROJECT_DIR/.claude/scripts/mcp-direct-launch.py" --auto >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
  fi
  # R363: git pull 로 받은 kit 의 status 전송 서비스가 설치본(%USERPROFILE%\.claude)과 다르면 교체·재시작 (서비스 설치 PC 만 · Windows 만)
  if [ -f "$PROJECT_DIR/.claude/scripts/sync-status-service.ps1" ] && command -v powershell >/dev/null 2>&1; then
    nohup powershell -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$PROJECT_DIR/.claude/scripts/sync-status-service.ps1" >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
  fi
fi

exit 0
