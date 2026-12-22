"""2026-12-22 R375 4b7ec129 — 훅이 부르는 .claude/scripts/*.py 의 최상위 외부 import 는 requirements.txt 에 선언돼야 한다.
실측: hook-09-ocr-verify.sh → verify-docx-visual.py 가 `import win32com.client` (pywin32) 를 최상위에서 하는데 명세에 없어,
새 PC·설치 대상(auto-install-deps 가 requirements.txt 로 설치)에서는 docx 시각 검증이 매번 ImportError 였다.
새 훅·새 스크립트가 미선언 패키지를 쓰면 이 시험이 잡는다 (try 안 import = 선택 기능이라 제외)."""
import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant
ROOT = Path(__file__).resolve().parents[3]
# import 이름 → 배포 패키지 이름 (requirements.txt 이름과 다른 것만)
DIST = {"docx": "python-docx", "pptx": "python-pptx", "PIL": "pillow", "fitz": "pymupdf", "yaml": "pyyaml",
        "win32com": "pywin32", "sentence_transformers": "sentence-transformers", "xdist": "pytest-xdist"}


def _declared():
    names = set()
    for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        ln = ln.split("#", 1)[0].strip()
        if ln:
            names.add(re.split(r"[<>=!~;\s\[]", ln, 1)[0].strip().lower())
    return names


def _hook_reached_scripts():
    files = subprocess.run(["git", "ls-files", ".claude/hooks", "plugins"], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8").stdout.split("\n")
    refs = set()
    for f in files:
        if "/hooks/" in f and f.endswith((".sh", ".py")) and "/tests/" not in f:
            refs |= set(re.findall(r"\.claude/scripts/([A-Za-z0-9_./-]+\.py)",
                                   (ROOT / f).read_text(encoding="utf-8", errors="replace")))
    return sorted(refs)


def test_hook_reached_top_level_imports_are_declared():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.split("\n")
    local = {Path(f).stem for f in tracked if f.endswith(".py")} | {"lib", "prompt", "tool"}
    decl = _declared()
    missing = {}
    for rel in _hook_reached_scripts():
        p = ROOT / ".claude" / "scripts" / rel
        if not p.exists():
            continue
        for n in ast.parse(p.read_text(encoding="utf-8", errors="replace")).body:   # 최상위만 (try·함수 안 = 선택)
            mods = ([a.name for a in n.names] if isinstance(n, ast.Import)
                    else [n.module] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
            for m in mods:
                top = m.split(".")[0]
                if top in sys.stdlib_module_names or top in local:
                    continue
                if DIST.get(top, top).lower() not in decl:
                    missing.setdefault(rel, []).append(top)
    assert not missing, missing


def test_scanner_sees_hook09_visual_chain():
    """검사기가 실제로 그 호출 사슬을 보는지 (검사 0건 = 통과 X)."""
    assert "verify-docx-visual.py" in _hook_reached_scripts()
