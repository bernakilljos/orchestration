"""9e99f0da: guide.txt 가 옛 이름 ORCA_* 로 환경 변수를 안내 (25건) — 코드 정본은 ORCH_* (orch_names.env_get · ORCA_ 는 이행용 예비).

계약 ① guide.txt 의 옛 접두사 표기는 옛 이름을 일부러 설명하는 줄(«레거시»·이름 패턴 <옛 접두사>GATE_*)에만
     ② guide.txt 가 안내하는 ORCH_ 환경 변수 이름은 코드(.py·.sh·.ps1)에 실제로 있다 (없는 이름 안내 X)
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
GUIDE = KIT / "guide.txt"
_NAME = re.compile(r"\bORCH_[A-Z][A-Z0-9_]*[A-Z0-9]\b")


import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import orch_names as _names  # noqa: E402
_LEG = _names.LEGACY_ENV_PREFIX   # 레거시 접두사 글자는 정본 모듈에서만 (test_orch_names 와 같은 관례)

def _lines():
    return GUIDE.read_text(encoding="utf-8").splitlines()


def test_legacy_prefix_only_in_explaining_lines():
    bad = [(i, l[:120]) for i, l in enumerate(_lines(), 1)
           if re.search(r"\b" + re.escape(_LEG) + r"[A-Z]", l) and not ("레거시" in l or f"{_LEG}GATE_*" in l)]
    assert bad == [], bad


def test_guide_env_names_exist_in_code():
    names = sorted({m for l in _lines() for m in _NAME.findall(l)})
    assert names
    out = subprocess.run(["git", "grep", "-hoE", r"ORCH_[A-Z][A-Z0-9_]*", "--", "*.py", "*.sh", "*.ps1", "*.bat",
                          ":!.claude/scripts/tests/*", ":!.ai-collab/*"],
                         cwd=str(KIT), capture_output=True, text=True, encoding="utf-8").stdout
    code = set(out.split())
    # env_get(suffix) 로 접두를 붙여 읽는 곳: 접미만 코드에 있어도 인정
    missing = [n for n in names if n not in code and not _suffix_read(n[len("ORCH_"):])]
    assert missing == [], missing


def _suffix_read(suf: str) -> bool:
    r = subprocess.run(["git", "grep", "-lE", r"['\"]%s['\"]" % re.escape(suf), "--", "*.py", ":!.claude/scripts/tests/*"],
                       cwd=str(KIT), capture_output=True, text=True, encoding="utf-8")
    return bool(r.stdout.strip())
