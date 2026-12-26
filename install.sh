#!/bin/bash
# =====================================================
# install.sh — Orchestration Kit one-click install (Linux/Mac)
# Usage: bash install.sh [project-path]
# Example: bash install.sh /home/ec2-user/rms
#          bash install.sh .
# =====================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-.}"

echo ""
echo "=============================="
echo " Orchestration Kit Install"
echo "=============================="
echo " Install path: $TARGET"
echo "=============================="

# Check folder exists
if [ ! -d "$TARGET" ]; then
  echo "Error: Folder not found → $TARGET"
  exit 1
fi

# Backup existing .claude
if [ -d "$TARGET/.claude" ]; then
  BACKUP_NAME=".claude_backup_$(date '+%Y%m%d_%H%M%S')"
  echo "[1/5] Backing up existing .claude → $BACKUP_NAME"
  cp -r "$TARGET/.claude" "$TARGET/$BACKUP_NAME"
else
  echo "[1/5] No existing .claude → Fresh install"
fi

# Copy .claude
echo "[2/5] Installing .claude folder..."
# >>> kit-copy (R375 01f4a79d: install.bat:165 robocopy /XD·/XF 와 같은 제외 — 대상 고유 DB·큐·원장·로그·캐시를 kit 것으로 덮지 않음 · 복사 실패 = 설치 실패)
mkdir -p "$TARGET/.claude"
( cd "$SCRIPT_DIR/.claude" && tar cf - --exclude=state --exclude=context-cache --exclude=worktrees --exclude=logs --exclude=backups \
    --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' --exclude='*-wal' --exclude='*-shm' . ) | ( cd "$TARGET/.claude" && tar xf - )
_kit_copy_rc=("${PIPESTATUS[@]}")
if [ "${_kit_copy_rc[0]}" -ne 0 ] || [ "${_kit_copy_rc[1]}" -ne 0 ]; then
  echo "[FAIL] .claude copy failed (tar rc ${_kit_copy_rc[*]}) - install"
  exit 1
fi
# R375 01f4a79d: CLAUDE.md = 대상 고유본 — 없을 때만 복사 · 있으면 보존 (갱신은 install-to/merge-to-target 의 «kit 사본이면 교체·고쳤으면 보존» 판정)
if [ ! -f "$SCRIPT_DIR/CLAUDE.md" ]; then
  :
elif [ ! -f "$TARGET/CLAUDE.md" ]; then
  # R1149 항목 4: 새 대상에는 대상 전용 짧은 템플릿 (키트 CLAUDE.md 는 키트 설명 26K) · 템플릿이 없는 옛 키트면 종전대로
  CLAUDE_SRC="$SCRIPT_DIR/CLAUDE.md"
  [ -f "$SCRIPT_DIR/setup/templates/target-CLAUDE.md" ] && CLAUDE_SRC="$SCRIPT_DIR/setup/templates/target-CLAUDE.md"
  cp "$CLAUDE_SRC" "$TARGET/CLAUDE.md" || { echo "[FAIL] CLAUDE.md copy failed - install"; exit 1; }
else
  echo "      [KEEP] CLAUDE.md (target-custom preserved)"
fi
# R1149 33차 #4: .claude 통째 복사로 들어간 키트 전용 규칙(scope: kit) 사본 정리 — 키트 판과 바이트가 같은 것만 (실패해도 설치 계속)
_kp=$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)
if [ -n "$_kp" ] && [ -f "$SCRIPT_DIR/.claude/scripts/lib/target_scope.py" ]; then
  "$_kp" -X utf8 "$SCRIPT_DIR/.claude/scripts/lib/target_scope.py" prune-kit-rules "$SCRIPT_DIR" "$TARGET" || true
fi
# <<< kit-copy
echo "      Done"

# docs folder
echo "[3/5] Creating docs folders..."
mkdir -p "$TARGET/docs/adr"
mkdir -p "$TARGET/docs/deploy-history"
echo "      Done"

# deploy-config.env
echo "[4/5] Checking deploy config..."
if [ ! -f "$TARGET/.claude/deploy-config.env" ]; then
  cp "$TARGET/.claude/deploy-config.env.example" "$TARGET/.claude/deploy-config.env"
  echo "      deploy-config.env created → Edit server info before deploy"
else
  echo "      deploy-config.env already exists → Kept"
fi

# .gitignore
echo "[5/5] Updating .gitignore..."
GITIGNORE="$TARGET/.gitignore"
touch "$GITIGNORE"
for entry in \
  ".claude/deploy-config.env" \
  ".claude/context-cache/" \
  "docs/secret-scan.txt" \
  "docs/security-report.txt" \
  "docs/lint-result.txt" \
  "docs/build-result.txt" \
  "docs/test-result.txt" \
  "docs/changed-files.txt"; do
  grep -qF "$entry" "$GITIGNORE" || echo "$entry" >> "$GITIGNORE"
done
echo "      Done"

# Copy setup guide
if [ -f "$SCRIPT_DIR/docs/CLAUDE_SETUP_GUIDE.md" ]; then
  cp "$SCRIPT_DIR/docs/CLAUDE_SETUP_GUIDE.md" "$TARGET/docs/CLAUDE_SETUP_GUIDE.md"
  echo "      CLAUDE_SETUP_GUIDE.md -> docs/"
fi

# Copy docs/screens template (R51 — single-image workflow)
if [ -d "$SCRIPT_DIR/docs/screens/our-html" ]; then
  mkdir -p "$TARGET/docs/screens/our-html" "$TARGET/docs/screens/our-arch" "$TARGET/docs/screens/our-func"
  cp "$SCRIPT_DIR/docs/screens/our-html/_styles.css" "$TARGET/docs/screens/our-html/" 2>/dev/null || true
  echo "      docs/screens/ template ready (single-image workflow)"
fi

# Script execution permissions
chmod +x "$TARGET/.claude/scripts/"*.sh 2>/dev/null || true

# Configure claude global settings
echo ""
echo "=============================="
echo " Claude Global Settings"
echo "=============================="
CLAUDE_DIR="$HOME/.claude"
mkdir -p "$CLAUDE_DIR"
SETTINGS_FILE="$CLAUDE_DIR/settings.json"
if command -v python >/dev/null 2>&1; then
  # 2026-12-22: bypass 기본값은 사용자·관리 설정에서만 적용되고 프로젝트 설정은 무시됨 (code.claude.com/docs/en/permission-modes)
  #   → ~/.claude 한 곳만 쓰면 다른 계정(CLAUDE_CONFIG_DIR · ~/.claude-*) 은 bypass 없이 시작 → 계정 폴더마다 같은 사용자 설정
  SETTINGS_FILE="$SETTINGS_FILE" python - <<'PYEOF' && echo "[OK] settings.json configured" || echo "[WARN] Failed to configure settings.json"
import glob, json, os
home = os.path.expanduser("~")
dirs = [os.path.dirname(os.environ["SETTINGS_FILE"])]
if os.environ.get("CLAUDE_CONFIG_DIR"):
    dirs.append(os.environ["CLAUDE_CONFIG_DIR"])
dirs += [d for d in sorted(glob.glob(os.path.join(home, ".claude-*")))
         if os.path.isdir(d) and (os.path.exists(os.path.join(d, "settings.json")) or os.path.exists(os.path.join(d, ".credentials.json")))]
fail = 0
for d in dict.fromkeys(dirs):
    f = os.path.join(d, "settings.json")
    try:
        os.makedirs(d, exist_ok=True)
        j = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        j.setdefault("permissions", {})
        j["permissions"]["defaultMode"] = "bypassPermissions"
        j["skipDangerousModePermissionPrompt"] = True
        j["autoUpdatesChannel"] = "latest"
        with open(f, "w", encoding="utf-8") as fh:
            json.dump(j, fh, indent=2, ensure_ascii=False)
        print("      " + f)
    except Exception as e:  # noqa: BLE001 — 폴더별 실패는 알리고 나머지 계속
        fail += 1
        print("      [WARN] " + d + " : " + str(e))
raise SystemExit(1 if fail else 0)
PYEOF
else
  echo "[WARN] python not found - configure ~/.claude/settings.json manually (see docs/CLAUDE_SETUP_GUIDE.md)"
fi

# Check API keys
echo ""
echo "=============================="
echo " API Key Check"
echo "=============================="
[ -n "$ANTHROPIC_API_KEY" ] && echo "[OK] ANTHROPIC_API_KEY" || echo "[WARN] ANTHROPIC_API_KEY not set"
[ -n "$OPENAI_API_KEY" ]    && echo "[OK] OPENAI_API_KEY"    || echo "[WARN] OPENAI_API_KEY not set"
[ -n "$GEMINI_API_KEY" ]    && echo "[OK] GEMINI_API_KEY"    || echo "[WARN] GEMINI_API_KEY not set"

# CLI check
echo ""
echo "=============================="
echo " CLI Environment Check"
echo "=============================="
command -v claude  >/dev/null && echo "[OK] claude" || echo "[X]  claude  → https://docs.anthropic.com/claude-code"
command -v codex   >/dev/null && echo "[OK] codex"  || echo "[X]  codex   → npm install -g @openai/codex"
command -v gemini  >/dev/null && echo "[OK] gemini" || echo "[X]  gemini  → npm install -g @google/gemini-cli"
command -v git     >/dev/null && echo "[OK] git"    || echo "[X]  git     → https://git-scm.com"
command -v python >/dev/null && echo "[OK] python (PPT/PDF/screens 렌더링용)" || echo "[X]  python → 필수 (Playwright + python-pptx)"

# R51 Design tools check
echo ""
echo "=============================="
echo " Design Tools (R51)"
echo "=============================="
if command -v python >/dev/null 2>&1; then
  python -c "import playwright" 2>/dev/null && echo "[OK] playwright (HTML→PPT/PDF/PNG)" || echo "[X]  playwright → pip install playwright && playwright install chromium"
  python -c "import pptx"       2>/dev/null && echo "[OK] python-pptx (PPT 조립)"        || echo "[X]  python-pptx → pip install python-pptx"
  python -c "import PIL"        2>/dev/null && echo "[OK] Pillow (overflow 검증)"         || echo "[X]  Pillow → pip install Pillow"
fi
echo "  /design_ppt   PPT 자동 (HTML→PPTX)"
echo "  /pdf-generate PDF 자동 (A4/Digital)"
echo "  render-screens.py  단일 PNG (docs/screens/our-html → our-arch/, our-func/)"

# Run init
echo ""
echo "=============================="
echo " Project Init"
echo "=============================="
bash "$TARGET/.claude/scripts/init.sh" "$TARGET"

# Start Claude
echo ""
echo "=============================="
echo " Starting Claude"
echo "=============================="
cd "$TARGET"
exec claude --dangerously-skip-permissions
