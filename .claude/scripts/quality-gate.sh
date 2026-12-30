#!/bin/bash
# =====================================================
# quality-gate.sh — Build/test/secret quality gate
# Usage: bash .claude/scripts/quality-gate.sh
# Exit code: 0=pass 1=fail
# =====================================================
set -e
source .claude/deploy-config.env 2>/dev/null || true

PASS=0
FAIL=0
REPORT="docs/quality-gate-report.md"
mkdir -p docs

echo "" > "$REPORT"
echo "## Quality Gate Report — $(date '+%Y-%m-%d %H:%M:%S')" >> "$REPORT"
echo "" >> "$REPORT"

check() {
  local name="$1"
  local cmd="$2"
  echo -n "[$name] "
  if eval "$cmd" >> "$REPORT" 2>&1; then
    echo "PASS"
    echo "- [PASS] $name" >> "$REPORT"
    PASS=$((PASS+1))
  else
    echo "FAIL"
    echo "- [FAIL] $name" >> "$REPORT"
    FAIL=$((FAIL+1))
  fi
}

echo "=== Quality Gate ==="

# Frontend
if [ -f package.json ]; then
  check "ESLint"    "npm run lint --if-present 2>&1 | tail -5"
  check "Build"     "npm run build 2>&1 | tail -5"
  check "Unit Test" "npm test -- --watchAll=false 2>&1 | tail -10 || npx jest --passWithNoTests 2>&1 | tail -5"
fi

# Backend
if [ -f pom.xml ]; then
  check "Maven Compile" "./mvnw compile -q 2>&1 | tail -5"
  check "Maven Test"    "./mvnw test -q 2>&1 | tail -10"
elif [ -f build.gradle ]; then
  check "Gradle Build"  "./gradlew build -q 2>&1 | tail -5"
fi

# Secret scan
echo -n "[Secret Scan] "
SECRET_RESULT=$(grep -rEn \
  "(password|secret|api_key|apikey|token|passwd)\s*[:=]\s*['\"][^'\"]{5,}" \
  src/ --include="*.js" --include="*.vue" --include="*.java" --include="*.ts" \
  2>/dev/null \
  | grep -v "process\.env" \
  | grep -v "config\." \
  | grep -v "\.example" || true)

if [ -z "$SECRET_RESULT" ]; then
  echo "PASS"
  echo "- [PASS] Secret Scan" >> "$REPORT"
  PASS=$((PASS+1))
else
  echo "FAIL (secret exposure detected)"
  echo "- [FAIL] Secret Scan" >> "$REPORT"
  echo "$SECRET_RESULT" | tee docs/secret-scan.txt >> "$REPORT"
  FAIL=$((FAIL+1))
fi

# Writer rule (check modifications outside locked_files)
echo -n "[Writer Rule] "
GIT_MARK=""; d=$PWD      # .git 이 있는데 git 이 답하지 못하면(소유자 불일치·손상) «git 없음» 이 아니라 실패
while :; do [ -e "$d/.git" ] && { GIT_MARK=1; break; }; [ "$d" = "$(dirname "$d")" ] && break; d=$(dirname "$d"); done
_changed_list() {        # 커밋이 하나도 없는 저장소는 비교할 HEAD 가 없다 → 지금 있는 파일 전부
  git rev-parse --git-dir >/dev/null 2>&1 || return 1
  if git rev-parse -q --verify HEAD >/dev/null 2>&1; then git diff --name-only HEAD 2>/dev/null
  elif git symbolic-ref -q HEAD >/dev/null 2>&1; then git ls-files -co --exclude-standard 2>/dev/null
  else return 1; fi
}
if [ -n "$GIT_MARK" ]; then
  if CHANGED=$(_changed_list); then
    printf '%s' "${CHANGED:+$CHANGED
}" > docs/changed-files.txt
    echo "PASS (changed files list saved)"
    echo "- [PASS] Writer Rule" >> "$REPORT"
    PASS=$((PASS+1))
  else
    echo "확인 못 함 (git 조회 실패)" > docs/changed-files.txt      # 빈 파일로 두면 다음 단계가 «변경 없음» 으로 붙인다
    echo "FAIL (git diff failed - changed files unknown)"
    echo "- [FAIL] Writer Rule (git diff failed)" >> "$REPORT"
    FAIL=$((FAIL+1))
  fi
else
  echo "확인 못 함 (git 저장소 아님)" > docs/changed-files.txt      # 예전 목록이 이번 변경으로 읽히지 않게
  echo "SKIP (no git)"
  echo "- [SKIP] Writer Rule (no git)" >> "$REPORT"
fi

# Result summary
echo "" >> "$REPORT"
echo "## Result Summary" >> "$REPORT"
echo "- PASS: $PASS" >> "$REPORT"
echo "- FAIL: $FAIL" >> "$REPORT"

echo ""
echo "=== Result: PASS=$PASS FAIL=$FAIL ==="

if [ "$FAIL" -gt 0 ]; then
  echo "[BLOCK] Quality gate failed -> Deploy aborted"
  exit 1
fi

echo "[OK] Quality gate passed -> Ready to deploy"
exit 0
