#!/usr/bin/env bash
# PreToolUse hook — Bash git commit / push 직전 secret 스캔
# .env / API key / PAT 검출 시 차단
#
# 성능 (2026-09-02): 매 Bash 호출마다 돈다. Windows + Privacy-i(DLP) 에서 프로세스
#   생성이 300~400ms 라, git commit/push 가 아닌 명령은 서브프로세스 0개로 즉시 빠진다.
#
# 정확성 (2026-09-02 수정): 이전 fallback sed 는
#   sed 's/.*:"\(.*\)"/\1/' 가 '"command": "git commit ..."' 에서 키 이름을 남겨
#   결과가 'command": "git commit -m test' 가 됐다. 그래서 ^git commit 매치가
#   never true — jq 없는 환경(이 PC)에서 스캔이 한 번도 돌지 않았다.

read -r -d '' INPUT

# 1차 필터: bash 내장만. git commit/push 아니면 서브프로세스 0개로 종료.
case "$INPUT" in
  *git*commit*|*git*push*) ;;
  *) exit 0 ;;
esac

# command 값 추출 — 콜론 뒤 공백 유무 무관, bash 내장 치환만 사용
CMD="${INPUT#*\"command\":}"
CMD="${CMD#\"}"          # 공백 없는 경우
CMD="${CMD# \"}"         # 공백 있는 경우
CMD="${CMD%%\"*}"

# R375 641ed5fa: 보고서 전용 별도 인덱스 커밋(`GIT_INDEX_FILE=<리터럴 경로> git commit …`)도 그 인덱스로 검사한다 —
#   종전엔 접두사 때문에 아래 'git commit'* 판정에서 빠져 검사가 0 이었다.
# de635b7d P0: 검사기 3종(이 파일 · pre-commit-full-check.sh · sec_scan pre-commit-secrets.sh)이 같은 형식만 인정 —
#   따옴표·공백·변수 없는 실존 경로를 «git commit» 바로 앞에 붙인 것 · 명령에 GIT_INDEX_FILE 이 있는데 이 형식이 아니면 차단(fail-closed ·
#   종전엔 첫 큰따옴표에서 잘린 명령이 'git commit' 판정에서 빠져 검사 0)
case "$INPUT" in
  *GIT_INDEX_FILE*)
    IDX=$(printf '%s' "$INPUT" | grep -oE 'GIT_INDEX_FILE=[^[:space:]"'"'"'$;&|`\\]+[[:space:]]+git[[:space:]]+commit' | head -1 \
          | sed -E 's/^GIT_INDEX_FILE=//; s/[[:space:]]+git[[:space:]]+commit$//')
    # c72fa645 (12-11 재현): 첫 인덱스만 보아 한 명령의 둘째 커밋(다른 인덱스·기본 인덱스)이 검사 없이 들어갔다 → 커밋이 정확히 1개일 때만 인정
    NC=$(printf '%s' "$INPUT" | grep -oE 'git(\.exe)?([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+commit([^A-Za-z0-9_-]|$)' | wc -l)
    if [ -z "$IDX" ] || [ ! -f "$IDX" ] || [ "$NC" -ne 1 ]; then
      printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"별도 인덱스(GIT_INDEX_FILE) 형식 확인 불가 — 따옴표·공백·변수 없는 실존 경로를 git commit 바로 앞에만 허용 (비밀값 검사 대상 확정 불가로 차단)"}}\n'
      exit 0
    fi
    export GIT_INDEX_FILE="$IDX"
    CMD="git commit" ;;
esac

# R375 c72fa645 (12-10): 첫 단어 판정 → 명령 어디든 git [옵션] commit|push 가 있으면 검사 (실행 위치 판정은 입구 tool/secret_scan.py)
#   종전엔 'cd … &&'·'git add … &&'·'git -C …' 이 붙으면 여기서 검사 0 으로 끝났다.
TXT="${INPUT//\\\\//}"; TXT="${TXT//\\\"/\"}"; TXT="${TXT//\\n/$'\n'}"
ARG="(\"[^\"]*\"|'[^']*'|[^[:space:];&|\"']+)"
GIT_RX="git(\.exe)?([[:space:]]+(-[cC][[:space:]]+$ARG|--[A-Za-z-]+(=$ARG)?))*[[:space:]]+"
printf '%s' "$TXT" | grep -qE "${GIT_RX}(commit|push)" || [ "$CMD" = "git commit" ] || exit 0

PROJECT_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
# 검토 f48ff9d4 (12-10): 마지막 경로 하나만 보던 것 → 명령에 나온 cd·git -C 위치의 저장소 전부 검사 · 해석 못 하는 위치 = 차단
deny() {
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
  exit 0
}
ROOTS=()
add_root() {
  local top r
  top=$(git -C "$1" rev-parse --show-toplevel 2>/dev/null || true)
  [ -n "$top" ] || return 0                       # 저장소가 아닌 폴더 = 그 위치에서는 커밋이 성립하지 않음
  for r in "${ROOTS[@]}"; do [ "$r" = "$top" ] && return 0; done
  ROOTS+=("$top")
}
BASE="$PROJECT_ROOT"
CWD_IN=$(printf '%s' "$TXT" | grep -oE '"cwd"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed -E 's/^"cwd"[[:space:]]*:[[:space:]]*"//; s/"$//')
[ -n "$CWD_IN" ] && [ -d "$CWD_IN" ] && BASE="$CWD_IN"
add_root "$BASE"
CUR="$BASE"
while IFS= read -r one; do
  [ -n "$one" ] || continue
  d=$(printf '%s' "$one" | sed -E 's/^.*(cd|-C)[[:space:]]+//')
  d="${d#[\"\']}"; d="${d%[\"\']}"
  case "$d" in '~'|'~/'*) d="$HOME${d#\~}" ;; esac
  DEST=$(cd "$CUR" 2>/dev/null && cd "$d" 2>/dev/null && pwd || true)
  [ -n "$DEST" ] || deny "커밋 위치를 확정할 수 없어 비밀값 검사 불가 — 변수·없는 폴더 대신 실제 경로로 다시 실행"
  add_root "$DEST"
  case "$one" in *git*-C*) ;; *) CUR="$DEST" ;; esac
done <<< "$(printf '%s' "$TXT" | grep -oE "((^|[;&|(\"])[[:space:]]*cd|git(\.exe)?[[:space:]]+-C)[[:space:]]+$ARG" || true)"
[ "${#ROOTS[@]}" -gt 0 ] || ROOTS=("$PROJECT_ROOT")

SECRET_PATTERNS=(
  'sk-[A-Za-z0-9]{40,}'                          # OpenAI API key
  'sk-ant-[A-Za-z0-9_-]{40,}'                    # Anthropic key
  'ghp_[A-Za-z0-9]{36,}'                          # GitHub PAT
  'AKIA[0-9A-Z]{16}'                              # AWS access key
  'AIza[0-9A-Za-z_-]{35}'                         # Google API key
  'xox[baprs]-[0-9]+-[0-9]+-[A-Za-z0-9]+'         # Slack token
  'glpat-[A-Za-z0-9_-]{20,}'                      # GitLab PAT
  'github_pat_[A-Za-z0-9_]{50,}'                  # 12-29: GitHub 세분화 토큰 · 아래도 못 잡던 꼴
  'gh[ousr]_[A-Za-z0-9]{36,}'                     # GitHub OAuth·앱·갱신 토큰
  'sk-proj-[A-Za-z0-9_-]{40,}'                    # OpenAI 프로젝트 키
  '(^|[^A-Z0-9]|%[0-9A-F]{2})ASIA[0-9A-Z]{16}([^0-9A-Z]|$)'                              # AWS 임시 키
  'xapp-[0-9]-[A-Za-z0-9-]{20,}'                  # Slack 앱 토큰
  'npm_[A-Za-z0-9]{36}'                           # npm
  'hf_[A-Za-z0-9]{34}'                            # Hugging Face
  '(^|[^A-Za-z0-9]|[\\][nrt]|%[0-9A-Fa-f]{2}|\[[0-9;]*m)sk-(svcacct|admin)-[A-Za-z0-9_-]{40,}'         # OpenAI 서비스·관리자 키
  '(^|[^A-Za-z0-9]|[\\][nrt]|%[0-9A-Fa-f]{2}|\[[0-9;]*m)([sr]k_(live|test)_[A-Za-z0-9]{16,}|whsec_[A-Za-z0-9+/=]{32,})'               # Stripe
  'xox[abeprs]-[0-9]+-[A-Za-z0-9-]{16,}'                 # Slack 숫자 묶음이 하나인 꼴
  'GOCSPX-[A-Za-z0-9_-]{20,}'                     # Google OAuth 클라이언트 비밀
  'hooks\.slack\.com/services/T[A-Za-z0-9]+/B[A-Za-z0-9]+/[A-Za-z0-9]{16,}'      # Slack 웹훅
  '(aws[_-]secret[_-]access[_-]key|AWS_SECRET_ACCESS_KEY|[Ss]ecretAccessKey)[^A-Za-z0-9]{1,40}[A-Za-z0-9/+]{40}([^A-Za-z0-9/+]|$)'      # AWS 비밀 키
  '-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY( BLOCK)?-----'   # 개인키 (PGP 는 BLOCK 이 붙는다)
)

# 같은 명령에서 add 한 뒤 커밋하면 검사 시점엔 아직 스테이징 전 → add 대상(해석 불가 = 변경 파일 전체)과 commit -a 대상은 작업 폴더 내용으로 검사
ADDS=$(printf '%s' "$TXT" | grep -oE "${GIT_RX}add[[:space:]][^;&|]*" | sed -E "s/^.*[[:space:]]add[[:space:]]+//" || true)
if [ -n "$ADDS" ]; then
  SPEC=()
  case "$ADDS" in
    *[\"\'\$\`\\]*) ;;
    *) set -f; for a in $ADDS; do case "$a" in -*|*\>*) ;; *) SPEC+=("$a") ;; esac; done; set +f ;;
  esac
  case " $ADDS " in *" -A "*|*" --all "*|*" -u "*) SPEC=() ;; esac
fi
ALL_TRACKED=0
printf '%s' "$TXT" | grep -qE "${GIT_RX}commit[^;&|]*[[:space:]](-[b-zA-Z]*a[A-Za-z]*|--all)([[:space:]\"]|$)" && ALL_TRACKED=1

# 패턴을 한 번의 grep -E 로 합쳐 파일당 프로세스 1개만 쓴다 (이전: 파일당 7개)
ALL_PAT="$(IFS='|'; echo "${SECRET_PATTERNS[*]}")"

FOUND=""
check_one() {   # $1 저장소 · $2 파일 · $3 name(파일 이름만 — 커밋될 내용은 아래 git grep) | work(곧 추가될 작업 폴더 내용)
  local f="$2"
  case "$f" in
    docs/ini/*) return 0 ;;  # 내부 ini 허용 (사용자 명시 화이트리스트)
  esac
  case "$f" in
    # 12-07 R375: 비밀값 검사기 자신(이름에 secret)이 «위험 파일명» 으로 막혀 검사기 수정 커밋이 불가 → 정확한 3경로만 이름 규칙 제외 ·
    #   내용 검사(아래 grep 패턴)는 그대로 받는다 (다른 *secret*·*credentials* 파일 이름 규칙은 유지)
    # 12-21: 같은 검사기의 Python 판(tool-dispatch 경유)과 그 시험도 같은 이유로 커밋 불가였다 → 정확한 2경로 추가 (내용 검사 유지)
    .claude/hooks/secret-scan.sh|.claude/hooks/tool/secret_scan.py|plugins/sec_scan/hooks/pre-commit-secrets.sh|.claude/hooks/tool/pre_commit_secrets.py|.claude/scripts/tests/test_pre_commit_secrets_no_idle_spawn_20261211.py) ;;
    *.env|*.env.local|.env*|*secret*|*credentials*)
      FOUND="${FOUND} / $f (위험 파일명)"; return 0 ;;
  esac
  if [ "$3" = "work" ]; then
    grep -aqE "$ALL_PAT" "$1/$f" 2>/dev/null && FOUND="${FOUND} / $f (secret 패턴 감지)"
  fi
  return 0
}
for RT in "${ROOTS[@]}"; do
  # 검토 f48ff9d4: 작업 폴더가 아니라 스테이징된 내용을 본다 (스테이징 뒤 작업 폴더에서만 지운 비밀값이 통과하던 것)
  while IFS= read -r f; do
    [ -n "$f" ] && check_one "$RT" "$f" name
  done <<< "$(git -C "$RT" -c core.quotePath=false diff --cached --name-only --diff-filter=d 2>/dev/null || true)"
  # 12-11: 파일마다 git show + grep 을 띄워 374개 묶음이 30초 제한을 넘겼고, 그 커밋은 몇 번을 다시 해도 막혔다 →
  #   같은 내용(스테이징된 것)·같은 패턴을 git grep 한 번으로 본다. 검색 자체가 실패하면 통과가 아니라 차단.
  ERRF=$(mktemp) || deny "비밀값 검사 임시 파일을 못 만들어 검사 불가"
  HITS=$(git -C "$RT" -c core.quotePath=false diff --cached --name-only --diff-filter=d -z 2>>"$ERRF"          | (cd "$RT" && xargs -0 -r git -c core.quotePath=false --literal-pathspecs grep --cached -alE -e "$ALL_PAT" --) 2>>"$ERRF" || true)
  ERR=$(head -c 1 "$ERRF"); rm -f "$ERRF"
  [ -z "$ERR" ] || deny "비밀값 내용 검사(git grep)가 실패해 커밋 차단 — git grep --cached 를 직접 실행해 원인 확인"
  while IFS= read -r f; do
    case "$f" in ''|docs/ini/*) ;; *) FOUND="${FOUND} / $f (secret 패턴 감지)" ;; esac
  done <<< "$HITS"
  if [ -n "$ADDS" ]; then
    while IFS= read -r f; do
      [ -n "$f" ] && [ -f "$RT/$f" ] && check_one "$RT" "$f" work
    done <<< "$(git -C "$RT" -c core.quotePath=false ls-files -m -o --exclude-standard -- "${SPEC[@]}" 2>/dev/null || true)"
  fi
  if [ "$ALL_TRACKED" = 1 ]; then
    while IFS= read -r f; do
      [ -n "$f" ] && [ -f "$RT/$f" ] && check_one "$RT" "$f" work
    done <<< "$(git -C "$RT" -c core.quotePath=false diff --name-only 2>/dev/null || true)"
  fi
done

if [ -n "$FOUND" ]; then
  # 개행 없이 한 줄 — permissionDecisionReason 안에 실제 개행이 들어가면 JSON 이 깨진다
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Secret 감지 — commit 차단:%s | .env / API key 제거 후 .gitignore 에 추가하고 재시도."}}\n' "$FOUND"
fi
exit 0
