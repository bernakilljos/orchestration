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
# Aligns with CLAUDE.md § Zero-touch automation: alerts only for the 4 ask-first
# categories; package installs are routine and proceed silently.

set -uo pipefail

# Sub-project guard
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
LOG="$PROJECT_DIR/.claude/logs/auto-install-deps.log"
mkdir -p "$PROJECT_DIR/.claude/logs" 2>/dev/null
TS="$(date '+%Y-%m-%d %H:%M:%S')"

# Throttle: 1시간에 한 번 · 단 직전 설치가 실패했으면 10분 뒤 다시 (12-18 R375 7fae0f83 A)
#   종전: 일을 하기 전에 표식부터 남겨, 설치가 실패해도 1시간 동안 다시 시도하지 않았고 실패했는지도 남지 않았다.
#   상태 파일 auto-install-deps.status = state=pending|ready|failed (+ 실패 단계·종료 코드) — 표식(.last)은 «시도한 때», 상태는 «결과».
MARK="$PROJECT_DIR/.claude/state/auto-install-deps.last"
STATUS="$PROJECT_DIR/.claude/state/auto-install-deps.status"
THROTTLE_S=3600
FAILS=0
REQ_FAIL=""
# 12-21 R375 e6c322c8: 직전 실패가 설치 뒤 실측(필수 import·브라우저 launch) 실패였으면 이번에도 실측 — 실행 파일만 있다고 ready 로 넘어가지 않게
NEED_VERIFY=0
grep -q '^detail=.*\(launch-chromium\|import-required\)' "$STATUS" 2>/dev/null && NEED_VERIFY=1
if grep -q '^state=failed' "$STATUS" 2>/dev/null; then
  # 실패 재시도 = 지수 백오프(기본 10분 → 20분 → 40분 …) · 상한 6시간 (연속 실패 횟수 fails= 는 상태 파일에 누적 · 성공하면 0)
  FAILS=$(sed -n 's/^fails=\([0-9][0-9]*\)$/\1/p' "$STATUS" 2>/dev/null | head -1); FAILS="${FAILS:-1}"
  BASE="${AUTO_INSTALL_RETRY_S:-600}"; CAP="${AUTO_INSTALL_RETRY_MAX_S:-21600}"
  SHIFT=$(( FAILS - 1 )); [ "$SHIFT" -gt 10 ] && SHIFT=10
  THROTTLE_S=$(( BASE << SHIFT )); [ "$THROTTLE_S" -gt "$CAP" ] && THROTTLE_S="$CAP"
fi
# 설치가 아직 돌고 있으면(pending) 같은 환경에 또 띄우지 않는다 — 1시간 넘은 pending 은 끊긴 것으로 보고 다시 시도
if [ -f "$MARK" ]; then
  AGE=$(( $(date +%s) - $(stat -c %Y "$MARK" 2>/dev/null || echo 0) ))
  [ "$AGE" -lt "$THROTTLE_S" ] && exit 0
fi
mkdir -p "$PROJECT_DIR/.claude/state" 2>/dev/null
date +%s > "$MARK"

# ---- 1) Playwright Python package + Chromium browser ----
PYBIN=""
for cand in python python3 py; do
  if command -v "$cand" >/dev/null 2>&1; then
    PYBIN="$cand"; break
  fi
done

if [ -n "$PYBIN" ]; then
  NEED_PW=0; NEED_REQ=0; NEED_CHROMIUM=0
  "$PYBIN" -c "import playwright" >/dev/null 2>&1 || NEED_PW=1
  # R375 회귀 성능 (12-14): requirements.txt 에 있는데 빠진 패키지 전부 설치 — 실측: pytest-xdist 누락으로 회귀 게이트가 직렬(28~32분) ·
  #   같은 날 anthropic·mypy·black·isort 도 누락 (CI test-matrix 는 -r requirements.txt 로 전부 설치 · 로컬만 고정 목록이라 빠짐)
  # 12-18: kit 자신(setup/modules 있음)의 requirements.txt 만 본다 — 설치 대상 프로젝트 루트의 requirements.txt 는 그 솔루션 것이라
  #   ORCH 훅이 대신 설치하면 안 된다 (대상에는 kit requirements.txt 가 전파되지 않는다).
  REQ="$PROJECT_DIR/requirements.txt"
  if [ -f "$REQ" ] && [ -d "$PROJECT_DIR/setup/modules" ]; then
    REQ_CHECK='
import sys
from importlib import metadata
try:
    from packaging.requirements import Requirement
    from packaging.markers import default_environment
except ImportError:
    print("packaging"); sys.exit()   # 판정 도구가 없으면 그것만 설치 (다음 실행에서 빠진 것을 가린다)
env = default_environment()
# 선택 묶음(벡터 DB·임베딩·torch — 수 GB)은 자동 설치하지 않는다: 필요한 PC 에서만 직접 pip install (AUTO_INSTALL_SKIP 로 조정)
skip = {x.lower().replace("_", "-") for x in sys.argv[2].split()}
# 12-21 R375 e6c322c8 (리뷰 0a7843b9): 읽기 실패·필수 요구 해석 실패를 «누락 0» 과 구분 — stderr 사유 + 종료 코드 3
try:
    lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
except (OSError, UnicodeError) as e:
    sys.stderr.write("requirements 읽기 실패: %s" % type(e).__name__); sys.exit(3)
bad = []
for ln in lines:
    s = ln.split("#")[0].strip()
    if not s or s.startswith("-"):
        continue
    try:
        r = Requirement(s)
    except Exception:
        bad.append(s)
        continue
    if r.marker and not r.marker.evaluate(env):
        continue
    if r.name.lower().replace("_", "-") in skip:
        continue
    try:
        if r.specifier and metadata.version(r.name) not in r.specifier:
            print(s)
    except metadata.PackageNotFoundError:
        print(s)
if bad:
    sys.stderr.write("해석 못 한 요구: %s" % " | ".join(bad)); sys.exit(3)
'
    REQ_SKIP="${AUTO_INSTALL_SKIP:-chromadb sentence-transformers torch}"
    # 검사기 종료 코드를 출력과 따로 본다 — rc≠0 + 빈 출력을 «누락 없음» 으로 보면 false-ready (리뷰 0a7843b9 반례)
    MISSING_REQ=$("$PYBIN" -X utf8 -c "$REQ_CHECK" "$REQ" "$REQ_SKIP" 2>/dev/null); REQ_RC=$?
    if [ "$REQ_RC" != 0 ]; then
      REQ_FAIL="check-requirements(rc=$REQ_RC)"; MISSING_REQ=""   # 무관 capability(playwright 등)는 계속 · 결과는 failed → 기존 백오프 재시도
    fi
    [ -n "$MISSING_REQ" ] && NEED_REQ=1
  fi
  # Chromium driver — playwright 가 이미 있으면 지금 확인 · 지금 설치할 거면 설치 뒤 확인(아래 연쇄 안)
  # 12-19 R375 aa60968e: 종전 any(Path.rglob(...)) 는 rglob «반복자» 를 검사해 빈 캐시 폴더도 참 → 설치된 playwright 판이 실제로 쓰는
  #   chromium 실행 파일 경로(executable_path)가 파일로 있고 실행 가능할 때만 0 · 실패·예외 = 1 (설치 필요)
  CHROMIUM_CHECK="import playwright, os, sys; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); e = p.chromium.executable_path; p.stop(); sys.exit(0 if e and os.path.isfile(e) and os.access(e, os.X_OK) else 1)"
  if [ "$NEED_PW" = 0 ] && ! "$PYBIN" -c "$CHROMIUM_CHECK" 2>/dev/null; then NEED_CHROMIUM=1; fi
  # 12-21 R375 e6c322c8: 설치 뒤 실제 기능 확인 — chromium 을 headless 로 띄워 페이지 내용을 읽는다 (실행 파일 존재 ≠ 실행 가능)
  #   설치했을 때·직전 실측 실패 재시도 때만 (매 SessionStart 실행 X · 16GB 성능 기준) · 외부 접속 없음(set_content) · 시간 상한
  # 12-21 R375 e6c322c8 lock: 설치·실측을 통과한 버전을 같은 인터프리터 기준 constraints(이름==버전 + 설치 RECORD sha256)로 남기고,
  #   다음 설치는 그 파일을 -c 로 걸어 검증된 버전을 바꾸지 않는다 (무조건 최신화 X) · 인터프리터가 다르면 적용 안 함 ·
  #   배포 wheel 해시(--require-hashes)는 오프라인·다중 플랫폼에서 확정 불가 → 설치 결과 RECORD 해시로 대체(드리프트 비교용)
  LOCK="$PROJECT_DIR/.claude/state/deps-verified.txt"
  CON=""
  if [ -f "$LOCK" ]; then
    cur_exe=$("$PYBIN" -c "import sys; print(sys.executable)" 2>/dev/null | tr -d "\r")
    [ -n "$cur_exe" ] && head -1 "$LOCK" | grep -qF "· $cur_exe" && CON="-c $LOCK"
  fi
  LOCK_WRITE='
import sys, hashlib
from importlib import metadata
out, req, names = sys.argv[1], sys.argv[2], list(sys.argv[3:])
try:
    from packaging.requirements import Requirement
    for ln in open(req, encoding="utf-8").read().splitlines():
        s = ln.split("#")[0].strip()
        if s and not s.startswith("-"):
            try:
                names.append(Requirement(s).name)
            except Exception:
                pass
except Exception:
    pass
rows = {}
for n in names:
    try:
        d = metadata.distribution(n)
    except metadata.PackageNotFoundError:
        continue
    rec = d.read_text("RECORD") or ""
    rows[(d.metadata["Name"] or n).lower()] = (d.version, hashlib.sha256(rec.encode("utf-8")).hexdigest()[:16])
head = "# ORCH 검증 버전 (auto-install-deps 설치·실측 통과 뒤) · python %s · %s" % (sys.version.split()[0], sys.executable)
body = ["%s==%s  # record-sha256:%s" % (k, v, h) for k, (v, h) in sorted(rows.items())]
open(out, "w", encoding="utf-8").write("\n".join([head] + body) + "\n")
'
  LAUNCH_CHECK="import sys; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); b = p.chromium.launch(headless=True); pg = b.new_page(); pg.set_content('<p id=k>ok</p>'); ok = pg.inner_text('#k') == 'ok'; b.close(); p.stop(); sys.exit(0 if ok else 4)"

  if [ "$NEED_PW" = 1 ] || [ "$NEED_REQ" = 1 ] || [ "$NEED_CHROMIUM" = 1 ] || [ "$NEED_VERIFY" = 1 ]; then
    # 12-18: pip 을 한 번에 하나씩 (종전: pip 2개 + 브라우저 설치를 동시에 띄워 같은 site-packages 를 함께 고침) ·
    #   가상환경이면 --user 를 빼고(venv 에서 --user 는 오류) · 끝난 뒤 «같은 인터프리터» 로 import 를 다시 확인해 결과를 상태 파일에 남긴다.
    USER_FLAG="--user"
    "$PYBIN" -c "import sys; sys.exit(0 if sys.prefix != getattr(sys, 'base_prefix', sys.prefix) else 1)" >/dev/null 2>&1 && USER_FLAG=""
    echo "[$TS] 설치 시작 (playwright=$NEED_PW requirements=$NEED_REQ chromium=$NEED_CHROMIUM${MISSING_REQ:+ · 누락: $(echo $MISSING_REQ | tr '\n' ' ')})" >> "$LOG"
    printf 'state=pending\nts=%s\n' "$(date +%s)" > "$STATUS"
    PYBIN="$PYBIN" REQ_FAIL="${REQ_FAIL:-}" MISSING_REQ="${MISSING_REQ:-}" REQ="${REQ:-}" REQ_CHECK="${REQ_CHECK:-}" REQ_SKIP="${REQ_SKIP:-}" FAILS="$FAILS" STATUS="$STATUS" USER_FLAG="$USER_FLAG" NEED_PW="$NEED_PW" NEED_REQ="$NEED_REQ" \
    NEED_CHROMIUM="$NEED_CHROMIUM" CHROMIUM_CHECK="$CHROMIUM_CHECK" NEED_VERIFY="$NEED_VERIFY" LAUNCH_CHECK="$LAUNCH_CHECK" LOCK="$LOCK" CON="$CON" LOCK_WRITE="$LOCK_WRITE" nohup bash -c '
      fail="$REQ_FAIL"
      if [ "$NEED_PW" = 1 ]; then
        "$PYBIN" -m pip install --quiet $USER_FLAG $CON playwright pillow PyMuPDF python-docx || fail="$fail pip-playwright(rc=$?)"
        "$PYBIN" -c "import playwright" >/dev/null 2>&1 || fail="$fail import-playwright"
      fi
      if [ "$NEED_REQ" = 1 ]; then
        # 빠진 것만 (종전 -r requirements.txt 전체 = 이미 있는 패키지까지 다시 풀고 선택 묶음도 받았다) · 한 줄 = 요구 사항 하나
        req_args=(); while IFS= read -r one; do [ -n "$one" ] && req_args+=("$one"); done <<< "$MISSING_REQ"
        [ "${#req_args[@]}" -gt 0 ] && { "$PYBIN" -m pip install --quiet $USER_FLAG $CON "${req_args[@]}" || fail="$fail pip-requirements(rc=$?)"; }
        # 12-21 R375 e6c322c8: pip 종료 코드 0 ≠ 설치 완료 — 같은 인터프리터에서 같은 판정(버전·marker)으로 다시 확인해 남은 것이 있으면 실패
        if [ -z "$fail" ] && [ -n "$REQ_CHECK" ]; then
          left=$("$PYBIN" -X utf8 -c "$REQ_CHECK" "$REQ" "$REQ_SKIP" 2>/dev/null); lrc=$?
          left=$(printf "%s" "$left" | tr -d "\r" | tr "\n" " ")
          if [ "$lrc" != 0 ]; then fail="$fail verify-requirements-check(rc=$lrc)"
          elif [ -n "${left// /}" ]; then fail="$fail verify-requirements(${left% })"; fi
        fi
      fi
      if [ -z "$fail" ] && { [ "$NEED_CHROMIUM" = 1 ] || { [ "$NEED_PW" = 1 ] && ! "$PYBIN" -c "$CHROMIUM_CHECK" 2>/dev/null; }; }; then
        "$PYBIN" -m playwright install chromium || fail="$fail playwright-chromium(rc=$?)"
      fi
      # 12-21 R375 e6c322c8: 필수 import(같은 인터프리터) · 대표 기능 = 브라우저 실제 launch — 실패는 failed (기존 백오프 재시도 · 무관 capability 와 독립)
      if [ -z "$fail" ] && { [ "$NEED_PW" = 1 ] || [ "$NEED_VERIFY" = 1 ]; }; then
        "$PYBIN" -c "import PIL, fitz, docx" >/dev/null 2>&1 || fail="$fail import-required(PIL,fitz,docx)"
      fi
      if [ -z "$fail" ] && { [ "$NEED_PW" = 1 ] || [ "$NEED_CHROMIUM" = 1 ] || [ "$NEED_VERIFY" = 1 ]; }; then
        to=""; command -v timeout >/dev/null 2>&1 && to="timeout ${AUTO_INSTALL_LAUNCH_TIMEOUT_S:-120}"
        $to "$PYBIN" -c "$LAUNCH_CHECK" >/dev/null 2>&1; lrc=$?
        [ "$lrc" = 0 ] || fail="$fail launch-chromium(rc=$lrc)"
      fi
      if [ -n "$fail" ]; then
        printf "state=failed\nts=%s\nfails=%s\ndetail=%s\n" "$(date +%s)" "$(( FAILS + 1 ))" "$fail" > "$STATUS"
        echo "[auto-install-deps] 설치 실패:$fail"
      else
        # 12-21 R375 e6c322c8: 같은 인터프리터 pip check — 결과는 정보로만 기록(설치 전부터 있던 다른 패키지 충돌로 ready 를 막지 않음)
        pc=$("$PYBIN" -m pip check 2>&1); pcrc=$?; pc=$(printf "%s" "$pc" | tr -d "\r")
        if [ "$pcrc" = 0 ]; then pcl="pip_check=ok"; else pcl="pip_check=issues:$(printf "%s\n" "$pc" | grep -c .)"; fi
        if "$PYBIN" -X utf8 -c "$LOCK_WRITE" "$LOCK" "${REQ:-}" playwright pillow PyMuPDF python-docx >/dev/null 2>&1; then lockl="lock=written"; else lockl="lock=failed"; fi
        printf "state=ready\nts=%s\n%s\n%s\n" "$(date +%s)" "$pcl" "$lockl" > "$STATUS"
        [ "$pcrc" = 0 ] || printf "%s\n" "$pc" | head -20 | sed "s/^/[auto-install-deps] pip check: /"
        echo "[auto-install-deps] 설치 완료"
      fi
    ' >> "$LOG" 2>&1 &
    disown 2>/dev/null || true
  elif [ -n "${REQ_FAIL:-}" ]; then
    printf 'state=failed\nts=%s\nfails=%s\ndetail= %s\n' "$(date +%s)" "$(( FAILS + 1 ))" "$REQ_FAIL" > "$STATUS"
    echo "[$TS] 요구사항 검사 실패: $REQ_FAIL" >> "$LOG"
  else
    printf 'state=ready\nts=%s\n' "$(date +%s)" > "$STATUS"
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

  # 직접 실행으로 바꾼 MCP 의 폴더: 이름은 orch_names.py 한 곳에서 (지금 이름과 바뀔 이름 둘 다) · ORCH_MCP_DIR 로 옮긴 자리도 정상
  _MCP_DIRS="$(sed -n 's/^ *"mcp_dir": *{"current": *"\([^"]*\)", *"target": *"\([^"]*\)".*/\1|\2/p' "$PROJECT_DIR/.claude/scripts/lib/orch_names.py" 2>/dev/null)"
  _MCP_OWN="${ORCH_MCP_DIR-}"
  if [ -z "${ORCH_MCP_DIR+x}" ]; then      # 새 변수가 없을 때만 옛 접두사의 변수를 읽는다 (orch_names.env_get 과 같은 순서 · 접두사도 그 파일에서)
    _OLD_ENV="$(sed -n 's/^LEGACY_ENV_PREFIX = "\([A-Z_]*\)".*/\1/p' "$PROJECT_DIR/.claude/scripts/lib/orch_names.py" 2>/dev/null)"
    [ -n "$_OLD_ENV" ] && { _OLD_ENV="${_OLD_ENV}MCP_DIR"; _MCP_OWN="${!_OLD_ENV-}"; }
  fi
  _MCP_OWN="${_MCP_OWN//\\//}"
  direct_mcp() {
    [[ "$1" =~ /(${_MCP_DIRS:-orca-mcp|orch-mcp})/ ]] || { [ -n "$_MCP_OWN" ] && [[ "$1" == *"${_MCP_OWN%/}"/* ]]; }
  }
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
    if [ -n "$LINE" ] && direct_mcp "$LINE_FWD" && [[ "$LINE_FWD" == *"$PKG"* ]]; then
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
