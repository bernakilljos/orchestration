#!/usr/bin/env bash
# sec_scan Hook — PreToolUse Bash matcher (git commit)
# 시크릿 노출 차단 (complete-output.md 묻는 일 4가지 중 비밀값)
set -e

PROJECT_ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
LOG_DIR="${PROJECT_ROOT}/.claude/logs"
mkdir -p "$LOG_DIR"
LOG="${LOG_DIR}/sec-scan.log"

# Sub-project guard
[ -d "${PROJECT_ROOT}/plugins" ] || exit 0

# stdin 에서 hook input
INPUT=$(cat 2>/dev/null || echo "")
[ -z "$INPUT" ] && exit 0

# git commit 명령만 처리
# R375 c72fa645 (12-12 ChatGPT BATCH11 «검사기 3종» 반례 추가 중 실측): jq 없는 PC 에서 grep 추출이 명령 안 첫 \" 에서 잘려,
#   커밋 앞에 따옴표가 있으면(GIT_INDEX_FILE="…" · git add "a b" && git commit) 'git commit' 판정에서 빠져 gitleaks 검사 0 →
#   pre-commit-full-check.sh 와 같은 정본 순서 (jq → python JSON 파싱 → grep 최후)
CMD=""
command -v jq >/dev/null 2>&1 && CMD=$(printf '%s' "$INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null)
[ -z "$CMD" ] && CMD=$(printf '%s' "$INPUT" | python -X utf8 -c "import json,sys
try: print(json.load(sys.stdin).get('tool_input',{}).get('command',''))
except Exception: pass" 2>/dev/null)
[ -z "$CMD" ] && CMD=$(echo "$INPUT" | grep -oE '"command"[[:space:]]*:[[:space:]]*"[^"]+"' | head -1 | sed 's/.*"\([^"]*\)"$/\1/')

# git commit / git push 만 검사
case "$CMD" in
  *"git commit"*|*"git push"*) ;;
  *) exit 0 ;;
esac
# R375 641ed5fa: 보고서 전용 별도 인덱스 커밋(`GIT_INDEX_FILE=<리터럴 경로> git commit`)이면 그 인덱스를 검사 (gitleaks --staged·git diff --cached 모두 이 환경 변수를 따름)
# de635b7d P0: 검사기 3종 같은 형식 — 따옴표·공백·변수 없는 실존 경로만 · GIT_INDEX_FILE 이 있는데 형식이 다르면 차단 (기본 인덱스로 대신 검사 X)
case "$CMD" in
  *GIT_INDEX_FILE*)
    IDX=$(printf '%s' "$CMD" | grep -oE 'GIT_INDEX_FILE=[^[:space:]"'"'"'$;&|`\\]+[[:space:]]+git[[:space:]]+commit' | head -1 \
          | sed -E 's/^GIT_INDEX_FILE=//; s/[[:space:]]+git[[:space:]]+commit$//')
    # c72fa645 (12-11 재현): 첫 인덱스만 보아 한 명령의 둘째 커밋(다른 인덱스·기본 인덱스)이 검사 없이 들어갔다 → 커밋이 정확히 1개일 때만 인정
    NC=$(printf '%s' "$CMD" | grep -oE 'git(\.exe)?([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+commit([^A-Za-z0-9_-]|$)' | wc -l)
    if [ -z "$IDX" ] || [ ! -f "$IDX" ] || [ "$NC" -ne 1 ]; then
      printf '%s\n' '{"decision": "block", "reason": "sec_scan: 별도 인덱스(GIT_INDEX_FILE) 형식 확인 불가 — 따옴표·공백·변수 없는 실존 경로만 허용"}' >&2
      exit 2
    fi
    export GIT_INDEX_FILE="$IDX" ;;
esac

# 자동 설치 (한 번만, async X — 즉시 실행 필요)
INSTALL_SCRIPT="${PROJECT_ROOT}/.claude/scripts/install-sec-tools.sh"
[ -z "${SEC_TOOLS_NO_INSTALL:-}" ] && [ -x "$INSTALL_SCRIPT" ] && bash "$INSTALL_SCRIPT" >/dev/null 2>&1 || true

# gitleaks 경로 결정 (PATH > TOOLS_DIR/.exe > TOOLS_DIR/)
TOOLS_DIR="${PROJECT_ROOT}/.claude/state/tools"
GITLEAKS_BIN=""
if command -v gitleaks >/dev/null 2>&1; then
  GITLEAKS_BIN="gitleaks"
elif [ -x "$TOOLS_DIR/gitleaks.exe" ]; then
  GITLEAKS_BIN="$TOOLS_DIR/gitleaks.exe"
elif [ -x "$TOOLS_DIR/gitleaks" ]; then
  GITLEAKS_BIN="$TOOLS_DIR/gitleaks"
fi

RESULT_FILE="${PROJECT_ROOT}/.claude/state/gitleaks-staged.json"
mkdir -p "$(dirname "$RESULT_FILE")"

# ★2026-10-06 실측 수리 — 오탐으로 커밋이 막히고, 정작 스캔은 돌지 않았다.
#   증상: A.RMS 를 커밋하려는데 "secret detected" 로 차단. gitleaks 로그는 "no leaks found".
#   원인 2개가 겹쳤다:
#     ① 스캔 위치가 틀렸다 — CLAUDE_PROJECT_DIR(= 저장소 루트의 상위, git 아님)에서
#        `gitleaks protect --staged` 를 돌렸다. 실제 커밋 대상(Project1.5·A.RMS)이 아니다.
#        → 커밋하려는 저장소(git rev-parse --show-toplevel)를 스캔한다.
#     ② 종료코드 해석이 틀렸다 — gitleaks 는 「시크릿 발견」도 「실행 실패」도 non-zero 다.
#        그걸 한 덩어리로 GITLEAKS_FAIL=1 로 받아 **에러를 시크릿으로 보고**했다.
#        그래서 스캔이 한 번도 안 돌았는데 차단만 됐다(= 보안 기능 0, 차단 100%).
#        → 리포트 JSON 에 실제 발견이 있을 때만 차단. 실행 실패는 로그 + 통과(열어둔다 —
#          닫으면 모든 커밋이 멈춘다. 발견 못 한 것을 발견으로 위장하지 않는다).
SCAN_DIR="$(git rev-parse --show-toplevel 2>/dev/null || true)"
[ -n "$SCAN_DIR" ] || SCAN_DIR="$PROJECT_ROOT"

if [ -n "$GITLEAKS_BIN" ]; then
  GL_RC=0
  # 12-28 R375 USER-URGENT-1350: 협업 원장의 실제 검토 번호(본문으로 재계산해 확인된 것)만 줄 위치와 무관하게 제외 —
  #   종전 .gitleaksignore 줄 번호 예외는 원장이 늘 때마다 줄이 밀려 다시 막혔다. 원장이 스테이징됐을 때만 · 못 만들면 기본 검사 그대로.
  GL_CFG="${PROJECT_ROOT}/.claude/state/gitleaks-review-ids.$$.toml"
  GL_DONE=0
  if git -C "$SCAN_DIR" diff --cached --name-only -- .ai-collab/state.json 2>/dev/null | grep -q . \
     && python -X utf8 "${PROJECT_ROOT}/.claude/scripts/lib/gitleaks_review_ids.py" "$SCAN_DIR" "$GL_CFG" 2>>"$LOG"; then
    rm -f "$RESULT_FILE" || :
    ( cd "$SCAN_DIR" && "$GITLEAKS_BIN" protect --staged -c "$GL_CFG" --report-format json --report-path "$RESULT_FILE" ) 2>>"$LOG" || GL_RC=$?
    # 결과 파일이 없으면 설정을 못 읽은 것 → 통과로 보지 않고 아래 기본 검사를 다시 한다
    if [ -s "$RESULT_FILE" ]; then GL_DONE=1; else GL_RC=0; fi
  fi
  rm -f "$GL_CFG"
  if [ "$GL_DONE" = "0" ]; then
    rm -f "$RESULT_FILE" || :      # 실행이 실패했을 때 지난 검사의 결과를 이번 것으로 읽지 않게
    ( cd "$SCAN_DIR" && "$GITLEAKS_BIN" protect --staged --report-format json --report-path "$RESULT_FILE" ) 2>>"$LOG" || GL_RC=$?
  fi
  # 리포트에 실제 발견이 있는가 — 파일이 없거나 빈 배열이면 발견 0
  GL_FOUND=0
  if [ -s "$RESULT_FILE" ]; then
    if grep -q '"RuleID"' "$RESULT_FILE" 2>/dev/null; then GL_FOUND=1; fi
  fi
  if [ "$GL_FOUND" = "1" ]; then
    GITLEAKS_FAIL=1
    echo "[$(date +%F_%T)] BLOCK: gitleaks 발견 (scan_dir=$SCAN_DIR)" >> "$LOG"
  elif [ "$GL_RC" != "0" ]; then
    echo "[$(date +%F_%T)] WARN: gitleaks 실행 실패 rc=$GL_RC (scan_dir=$SCAN_DIR) — 발견 0 으로 통과" >> "$LOG"
    echo "gitleaks 실행 실패 rc=$GL_RC" >&2      # 커밋은 그대로 통과 · 게이트 사전 검사는 이 줄로 «검사 못 함» 을 안다
  fi
else
  # fallback: 자체 패턴 (gitleaks 미설치 환경)
  rm -f "$RESULT_FILE" || :      # 지난 검사의 자리를 이번 것으로 읽지 않게
  # 12-29: 이름을 공백으로 쪼개고 한글 이름을 8진수로 받아 그런 파일은 검사 없이 지나갔다 → NUL 로 나누고, 작업 폴더가 아니라 커밋될 내용을 본다
  #   UTF-16(PowerShell 5.1 의 > 기본값)은 글자마다 NUL 이 끼어 형식이 맞지 않는다 → NUL 과 머리표(FF FE)를 빼고 본다
  #   작업 폴더 내용도 같이 본다 — `git commit <경로>` 는 스테이징된 것이 아니라 작업 폴더 내용을 올린다
  _hit() { tr -d '\000\376\377' | grep -qE "(gh[pousr]_[a-zA-Z0-9]{36}|github_pat_[A-Za-z0-9_]{50,}|glpat-[A-Za-z0-9_-]{20,}|sk-[a-zA-Z0-9]{32,}|sk-(proj|ant)-[A-Za-z0-9_-]{40,}|(^|[^A-Za-z0-9]|[\\][nrt]|%[0-9A-Fa-f]{2}|\[[0-9;]*m)(sk-(svcacct|admin)-[A-Za-z0-9_-]{40,}|[sr]k_(live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9+/=]{32,})|GOCSPX-[A-Za-z0-9_-]{20,}|hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16,}|(aws[_-]secret[_-]access[_-]key|AWS_SECRET_ACCESS_KEY|[Ss]ecretAccessKey)[^A-Za-z0-9]{1,40}[A-Za-z0-9/+]{40}([^A-Za-z0-9/+]|$)|AKIA[A-Z0-9]{16}|(^|[^A-Z0-9]|%[0-9A-F]{2})ASIA[0-9A-Z]{16}([^0-9A-Z]|$)|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[0-9]+-[0-9]+-[A-Za-z0-9]+|xox[abeprs]-[0-9]+-[A-Za-z0-9-]{16,}|xapp-[0-9]-[A-Za-z0-9-]{20,}|npm_[A-Za-z0-9]{36}|hf_[A-Za-z0-9]{34}|-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY( BLOCK)?-----)"; }
  F=()
  while IFS= read -r -d '' f; do F+=("$f"); done < <(git -C "$SCAN_DIR" diff --cached --name-only --diff-filter=d -z 2>/dev/null)
  # 12-30: 파일마다 프로세스를 띄우면 180파일에 30초를 넘겨 훅 시간 제한에 걸린다 → 여러 파일을 한 번에 훑고, 걸리거나 훑지 못한 묶음만 파일별로 본다
  #   작업 폴더 파일은 tail 로 잇는다 — cat 은 줄바꿈 없이 끝난 파일과 다음 파일이 한 줄로 붙어 형식의 앞뒤 경계를 잃는다
  #   (tail 은 파일 사이에 줄바꿈과 이름줄을 넣는다 · /dev/null 은 파일이 하나일 때도 이름줄이 나오게)
  _clean() {
    local W=() f ST
    for f in "$@"; do [ ! -f "$SCAN_DIR/$f" ] || W+=("./$f"); done
    set +e
    ( set -o pipefail; cd "$SCAN_DIR" && printf ':./%s\0' "$@" | git cat-file --batch -z && { [ ${#W[@]} = 0 ] || printf '%s\0' "${W[@]}" | xargs -0 tail -n +1 -- /dev/null; } ) 2>/dev/null | _hit
    ST="${PIPESTATUS[*]}"
    set -e
    [ "$ST" = "0 1" ]
  }
  if [ ${#F[@]} != 0 ] && ! _clean "${F[@]}"; then
    for (( i=0; i<${#F[@]}; i+=15 )); do
      C=("${F[@]:i:15}")
      ! _clean "${C[@]}" || continue
      for f in "${C[@]}"; do
        if ( cd "$SCAN_DIR" && MSYS_NO_PATHCONV=1 git show ":./$f" 2>/dev/null; echo; [ ! -f "$SCAN_DIR/$f" ] || cat -- "$SCAN_DIR/$f" ) | _hit; then
          echo "[$(date +%F_%T)] secret detected: $f" >> "$LOG"
          GITLEAKS_FAIL=1
        fi
      done
      # 이미 막을 이유가 나왔다 — 나머지까지 하나씩 보다 시간 제한을 넘기지 않게 멈춘다
      if [ "${GITLEAKS_FAIL:-0}" = "1" ]; then echo "[$(date +%F_%T)] 뒤 파일은 보지 않음 ($((i+15))/${#F[@]})" >> "$LOG"; break; fi
    done
  fi
fi

if [ "${GITLEAKS_FAIL:-0}" = "1" ]; then
  cat >&2 <<EOF
{
  "decision": "block",
  "reason": "sec_scan: secret detected in staged files. Review .claude/state/gitleaks-staged.json or .claude/logs/sec-scan.log",
  "systemMessage": "보안 위협: 시크릿(PAT/API key/private key) 노출 가능. /sec-scan 으로 상세 확인 후 .env 분리 또는 placeholder 변환."
}
EOF
  exit 2
fi

exit 0
