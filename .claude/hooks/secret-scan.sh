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
    if [ -z "$IDX" ] || [ ! -f "$IDX" ]; then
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
# 커밋하는 저장소 = git -C <폴더> · 없으면 마지막 cd <폴더> (저장소로 확인될 때만 · 아니면 종전대로 프로젝트)
DIR=$(printf '%s' "$TXT" | grep -oE "git(\.exe)?[[:space:]]+-C[[:space:]]+$ARG" | tail -1 | sed -E 's/^git(\.exe)?[[:space:]]+-C[[:space:]]+//')
[ -n "$DIR" ] || DIR=$(printf '%s' "$TXT" | grep -oE "(^|[;&|(\"])[[:space:]]*cd[[:space:]]+$ARG" | tail -1 | sed -E 's/^.*cd[[:space:]]+//')
DIR="${DIR#[\"\']}"; DIR="${DIR%[\"\']}"
if [ -n "$DIR" ]; then
  TOP=$(cd "$PROJECT_ROOT" 2>/dev/null && cd "$DIR" 2>/dev/null && git rev-parse --show-toplevel 2>/dev/null || true)
  [ -n "$TOP" ] && PROJECT_ROOT="$TOP"
fi

SECRET_PATTERNS=(
  'sk-[A-Za-z0-9]{40,}'                          # OpenAI API key
  'sk-ant-[A-Za-z0-9_-]{40,}'                    # Anthropic key
  'ghp_[A-Za-z0-9]{36,}'                          # GitHub PAT
  'AKIA[0-9A-Z]{16}'                              # AWS access key
  'AIza[0-9A-Za-z_-]{35}'                         # Google API key
  'xox[baprs]-[0-9]+-[0-9]+-[A-Za-z0-9]+'         # Slack token
  'glpat-[A-Za-z0-9_-]{20,}'                      # GitLab PAT
)

STAGED="$(cd "$PROJECT_ROOT" && git diff --cached --name-only 2>/dev/null || true)"
# 같은 명령에서 add 한 뒤 커밋하면 검사 시점엔 아직 스테이징 전 → add 대상(해석 불가 = 변경 파일 전체)과 commit -a 대상도 검사
ADDS=$(printf '%s' "$TXT" | grep -oE "${GIT_RX}add[[:space:]][^;&|]*" | sed -E "s/^.*[[:space:]]add[[:space:]]+//" || true)
if [ -n "$ADDS" ]; then
  SPEC=()
  case "$ADDS" in
    *[\"\'\$\`\\]*) ;;
    *) set -f; for a in $ADDS; do case "$a" in -*|*\>*) ;; *) SPEC+=("$a") ;; esac; done; set +f ;;
  esac
  case " $ADDS " in *" -A "*|*" --all "*|*" -u "*) SPEC=() ;; esac
  STAGED="$STAGED
$(cd "$PROJECT_ROOT" && git ls-files -m -o --exclude-standard -- "${SPEC[@]}" 2>/dev/null || true)"
fi
if printf '%s' "$TXT" | grep -qE "${GIT_RX}commit[^;&|]*[[:space:]](-[b-zA-Z]*a[A-Za-z]*|--all)([[:space:]\"]|$)"; then
  STAGED="$STAGED
$(cd "$PROJECT_ROOT" && git diff --name-only 2>/dev/null || true)"
fi
[ -n "${STAGED//[[:space:]]/}" ] || exit 0

# 패턴을 한 번의 grep -E 로 합쳐 파일당 프로세스 1개만 쓴다 (이전: 파일당 7개)
ALL_PAT="$(IFS='|'; echo "${SECRET_PATTERNS[*]}")"

FOUND=""
while IFS= read -r f; do
  [ -n "$f" ] || continue
  [ -f "$PROJECT_ROOT/$f" ] || continue
  case "$f" in
    docs/ini/*) continue ;;  # 내부 ini 허용 (사용자 명시 화이트리스트)
  esac
  case "$f" in
    # 12-07 R375: 비밀값 검사기 자신(이름에 secret)이 «위험 파일명» 으로 막혀 검사기 수정 커밋이 불가 → 정확한 3경로만 이름 규칙 제외 ·
    #   내용 검사(아래 grep 패턴)는 그대로 받는다 (다른 *secret*·*credentials* 파일 이름 규칙은 유지)
    .claude/hooks/secret-scan.sh|.claude/hooks/tool/secret_scan.py|plugins/sec_scan/hooks/pre-commit-secrets.sh) ;;
    *.env|*.env.local|.env*|*secret*|*credentials*)
      FOUND="${FOUND} / $f (위험 파일명)"; continue ;;
  esac
  if grep -qE "$ALL_PAT" "$PROJECT_ROOT/$f" 2>/dev/null; then
    FOUND="${FOUND} / $f (secret 패턴 감지)"
  fi
done <<< "$STAGED"

if [ -n "$FOUND" ]; then
  # 개행 없이 한 줄 — permissionDecisionReason 안에 실제 개행이 들어가면 JSON 이 깨진다
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"Secret 감지 — commit 차단:%s | .env / API key 제거 후 .gitignore 에 추가하고 재시도."}}\n' "$FOUND"
fi
exit 0
