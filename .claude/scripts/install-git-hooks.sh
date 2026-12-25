#!/usr/bin/env bash
# install-git-hooks.sh — .git/hooks/pre-commit 자동 설치
# setup 또는 SessionStart에서 호출
PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
# R375 68f8924b: 훅 폴더는 git 에게 묻는다 — worktree(.git 이 파일)·core.hooksPath 도 실제로 git 이 읽는 곳에 설치
HOOKS_DIR="$(git -C "$PROJECT_DIR" rev-parse --git-path hooks 2>/dev/null)" || exit 0
[ -n "$HOOKS_DIR" ] || exit 0
case "$HOOKS_DIR" in /*|[A-Za-z]:*) ;; *) HOOKS_DIR="$PROJECT_DIR/$HOOKS_DIR" ;; esac
mkdir -p "$HOOKS_DIR" 2>/dev/null || exit 0
HOOK="$HOOKS_DIR/pre-commit"

# 사용자·다른 도구(Git LFS 등)의 기존 훅은 덮어쓰지 않고 <이름>.user 로 옮겨 kit 훅이 먼저 그대로 불러 준다 (인자·표준 입력 전달).
#   kit 훅 판별 = kit 표식 문자열 · 이미 .user 가 있으면 옮기지 않고 kit 훅 설치를 건너뜀 (덮어쓰기 0)
_keep_user_hook() {   # $1 = 훅 파일 · $2 = kit 표식(정규식) → 0 이면 kit 훅을 써도 됨
  [ -f "$1" ] || return 0
  grep -qE "$2" "$1" 2>/dev/null && return 0
  if [ -e "$1.user" ]; then
    echo "[install-git-hooks] $(basename "$1") 사용자 훅과 $(basename "$1").user 가 둘 다 있어 kit 훅 설치 안 함 (덮어쓰기 X · 수동 확인)"
    return 1
  fi
  # 8397fe4c: 옮기기 실패(잠김·권한) 뒤 return 0 이면 kit 훅이 원본을 덮어썼다 → 보존 확인 못 하면 설치 안 함
  if ! mv "$1" "$1.user" 2>/dev/null || [ -e "$1" ] || [ ! -f "$1.user" ]; then
    echo "[install-git-hooks] $(basename "$1") 사용자 훅 보존 실패 — kit 훅 설치 안 함 (원본 유지 · 수동 확인)"
    return 1
  fi
  chmod +x "$1.user" 2>/dev/null
  echo "[install-git-hooks] 기존 $(basename "$1") 보존 → $(basename "$1").user (kit 훅이 먼저 호출)"
  return 0
}

# 최신본이면 pre-commit 만 건너뛴다. 예전엔 "guide.txt" 만 보고 exit 0 해서
# 고친 판(|| true)이 기존 설치에 영영 안 들어갔고, 아래 post-merge·post-rewrite 도
# 설치되지 않았다 (2026-10-02 실측: pull 후에도 'integer expression expected' 재현).
# 2026-10-13: 인코딩 검사(precommit-encoding-check) 가 없는 옛 판도 다시 설치한다.
# 2026-12-14: 용량 검사(vcs_size_limits) 가 없는 옛 판도 다시 설치한다.
if ! _keep_user_hook "$HOOK" 'guide.txt|vcs_size_limits|precommit-encoding-check'; then
  : # 사용자 훅 충돌 — 건너뜀
elif [ -f "$HOOK" ] && grep -q "guide.txt" "$HOOK" 2>/dev/null && grep -q "pre-commit.user" "$HOOK" 2>/dev/null && ! grep -q '|| echo "0"' "$HOOK" 2>/dev/null && grep -q "precommit-encoding-check" "$HOOK" 2>/dev/null && grep -q "vcs_size_limits" "$HOOK" 2>/dev/null; then
  : # 최신 pre-commit
else
cat > "$HOOK" <<'HOOK_EOF'
#!/usr/bin/env bash
# 기존 사용자 훅 먼저 (설치기가 보존한 pre-commit.user)
U="$(dirname "$0")/pre-commit.user"
if [ -x "$U" ]; then "$U" "$@" || exit $?; fi
STAGED=$(git diff --cached --name-only 2>/dev/null)
INFRA=$(echo "$STAGED" | grep -cE '^(plugins/|\.claude/hooks/|\.claude/scripts/|setup/)' || true)
if [ "$INFRA" -gt 0 ]; then
  GUIDE=$(echo "$STAGED" | grep -c "^guide.txt" || true)
  if [ "$GUIDE" -eq 0 ]; then
    echo "[X] [git pre-commit] guide.txt 미포함! git add guide.txt"
    exit 1
  fi
fi
# 한글 깨짐·python 문법 오류 파일 커밋 차단 (2026-10-13 11c622f 사고)
ROOT="$(git rev-parse --show-toplevel)"
PY="$(command -v python || command -v python3)"
if [ -n "$PY" ] && [ -f "$ROOT/.claude/scripts/precommit-encoding-check.py" ]; then
  "$PY" -X utf8 "$ROOT/.claude/scripts/precommit-encoding-check.py" || exit 1
fi
# 원격 호스트별 파일 크기 한도 (2026-12-14 · 한도 정본 .claude/config/vcs-limits.json · 1=차단 · 2=확인 불가는 경고만)
if [ -n "$PY" ] && [ -f "$ROOT/.claude/scripts/lib/vcs_size_limits.py" ]; then
  "$PY" -X utf8 "$ROOT/.claude/scripts/lib/vcs_size_limits.py" staged --root "$ROOT"
  [ $? -eq 1 ] && exit 1
fi
exit 0
HOOK_EOF

chmod +x "$HOOK" 2>/dev/null
echo "[install-git-hooks] pre-commit hook 설치 완료"
fi

# pre-push: 원격에 없는 커밋이 담은 파일 전체의 크기 한도 (2026-12-14 · 커밋 훅을 건너뛴 커밋·다른 도구 커밋도 원격 반영 전에 잡는다)
PP="$HOOKS_DIR/pre-push"
# 12-24 P3: «push-check-kit» 표식이 없는 옛 훅(용량 검사만)은 새 내용으로 다시 설치 (이미 설치된 PC 도 main 보호가 켜지게)
# 12-25 B12 D2b: 판정 방식이 바뀐 판(표식 kit-judge-v2)도 다시 설치 — 표식 하나만 보면 이미 설치된 PC 가 옛 판정을 계속 씀
if ! grep -q "kit-judge-v2" "$PP" 2>/dev/null && _keep_user_hook "$PP" 'vcs_size_limits'; then
  cat > "$PP" <<'PP_EOF'
#!/usr/bin/env bash
# 원격 호스트별 파일 크기 한도 — 1=차단 · 2=확인 불가·미측정은 경고만 (한도 정본 .claude/config/vcs-limits.json)
# 표준 입력(갱신 ref 목록)을 한 번 읽어 기존 사용자 훅(pre-push.user · 예: Git LFS)과 용량 검사에 똑같이 넘긴다
IN="$(cat)"
U="$(dirname "$0")/pre-push.user"
if [ -x "$U" ]; then printf '%s\n' "$IN" | "$U" "$@" || exit $?; fi
ROOT="$(git rev-parse --show-toplevel)"
PY="$(command -v python || command -v python3)"
# 12-24 P3 (두 차선 검토 #3): 원격 main 갱신 = 끝 트리 전체 게이트 통과 기록 필요 (문서만은 허용) · 판정 도구가 없으면 main 갱신 거부 (fail-closed)
#   push-check-kit: kit 저장소에서만 — 이 설치기로 훅을 받은 다른 저장소의 main push 를 막지 않는다 (B3 게이트 실측: 시험 저장소 main push 2건 거부)
#   kit 판정 = setup/modules(kit 에만 있음) 있고 kit-merge-manifest.json(전파 대상에만 생김) 없음 — plugins/exec_orch·.claude-plugin 은 전파 대상(IFRS·ICMAI 등)에도 복사돼 구분 못 함 (12-24 설계 검증 반례)
#   12-25 B12: 판정 정본 = lib/paths.is_kit_repo (python paths.py is-kit · 같은 기준을 python 쪽과 공유) · python 이 없으면 같은 기준을 셸로
#   kit-judge-v2 (12-25 B12 D2): python 판정이 0(키트)·1(아님) 외의 값(예외·스토어 python 껍데기 9009)이면 셸 기준으로 다시 판정 (fail-open 방지)
_KIT=1
_RC=2
if [ -n "$PY" ] && [ -f "$ROOT/.claude/scripts/lib/paths.py" ]; then "$PY" -X utf8 "$ROOT/.claude/scripts/lib/paths.py" is-kit "$ROOT"; _RC=$?; fi
if [ "$_RC" = 0 ]; then _KIT=0
elif [ "$_RC" != 1 ] && [ -d "$ROOT/setup/modules" ] && [ ! -f "$ROOT/.claude/state/kit-merge-manifest.json" ]; then _KIT=0; fi
if [ "$_KIT" = 0 ] && printf '%s\n' "$IN" | grep -q ' refs/heads/main '; then
  if [ -z "$PY" ] || [ ! -f "$ROOT/.claude/scripts/gate-isolated.py" ]; then
    echo "[pre-push] main 갱신 거부 — 게이트 판정 도구(python·gate-isolated.py) 없음" >&2; exit 1
  fi
  printf '%s\n' "$IN" | "$PY" -X utf8 "$ROOT/.claude/scripts/gate-isolated.py" --push-check || exit 1
fi
[ -n "$PY" ] && [ -f "$ROOT/.claude/scripts/lib/vcs_size_limits.py" ] || exit 0
printf '%s\n' "$IN" | "$PY" -X utf8 "$ROOT/.claude/scripts/lib/vcs_size_limits.py" outgoing "$1" "$2" --root "$ROOT"
[ $? -eq 1 ] && exit 1
exit 0
PP_EOF
  chmod +x "$PP" 2>/dev/null
  echo "[install-git-hooks] pre-push hook 설치 완료"
fi

# post-merge: git pull 후 등록된 대상 프로젝트(.claude/state/merge-targets.txt)에 kit 자동 병합
# R389 (2026-11-24): pull 받으면 kit 자체 VS Code 설정 병합도 무조건 — 대상 목록이 없는 PC 는 종전 훅이 바로 끝나 아무것도 안 했다.
#   표식(deploy-vscode-settings)이 없는 옛 훅은 새 내용으로 다시 설치 (이미 설치된 PC 도 갱신되게)
PM="$HOOKS_DIR/post-merge"
if ! grep -q "deploy-vscode-settings" "$PM" 2>/dev/null; then
  cat > "$PM" <<'PM_EOF'
#!/usr/bin/env bash
# kit git pull → ① kit VS Code 설정 병합(템플릿에만 있는 키만 · 그 PC 값 보존) ② 대상 프로젝트 자동 병합(덮어쓰기 X · 백업 · 대상별 VS Code 설정 병합 포함)
ROOT="$(git rev-parse --show-toplevel)"
[ -f "$ROOT/plugins/exec_orch/hooks/deploy-vscode-settings.sh" ] && bash "$ROOT/plugins/exec_orch/hooks/deploy-vscode-settings.sh" || true
PY="$(command -v python || command -v python3)"
[ -n "$PY" ] && [ -f "$ROOT/.claude/state/merge-targets.txt" ] || exit 0
mkdir -p "$ROOT/.claude/logs"
"$PY" -X utf8 "$ROOT/.claude/scripts/merge-to-target.py" --all --apply >> "$ROOT/.claude/logs/merge-to-target.log" 2>&1 &
echo "[post-merge] 대상 프로젝트 자동 병합 시작 (로그: .claude/logs/merge-to-target.log)"
exit 0
PM_EOF
  chmod +x "$PM" 2>/dev/null
  echo "[install-git-hooks] post-merge hook 설치 완료"
fi

# post-rewrite: pull --rebase 는 post-merge 를 안 부른다 → 같은 동작을 rebase 후에도
PR="$HOOKS_DIR/post-rewrite"
if ! grep -q 'dirname "$0")/post-merge' "$PR" 2>/dev/null; then
  cat > "$PR" <<'PR_EOF'
#!/usr/bin/env bash
[ "$1" = "rebase" ] || exit 0
exec "$(dirname "$0")/post-merge"
PR_EOF
  chmod +x "$PR" 2>/dev/null
  echo "[install-git-hooks] post-rewrite hook 설치 완료"
fi
