"""12-26 51차 후속: hook-09(산출물 빌드 뒤 OCR·fit 검증)가 PostToolUse 등록에서 Bash 만 받아
PowerShell 도구로 돌린 빌드(python build-*-ppt.py)는 검증이 한 번도 안 돌았다 → Bash|PowerShell.
옛 판 지정: TD_SRC (tool-dispatch.py 경로)."""
import ast
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TD = Path(os.environ.get("TD_SRC") or ROOT / ".claude" / "hooks" / "tool-dispatch.py")
sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "hooks" / "tool")]


def _post_matcher(name):
    tree = ast.parse(TD.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "POST" for t in node.targets):
            for el in node.value.elts:
                v = ast.literal_eval(el)
                if v[0] == name:
                    return v[2]
    raise AssertionError("등록 없음")


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_hook09_receives_tool(tool):
    assert re.fullmatch(_post_matcher("hook-09-ocr-verify"), tool)


@pytest.mark.parametrize("cmd", [r"& python .\scripts\build-a-ppt.py", r"python .\scripts\build-a-ppt.py; Write-Host done"])
def test_powershell_build_detected(cmd):
    import hook_09_ocr_verify as h
    assert h._executes_build(cmd)


@pytest.mark.parametrize("cmd", [r"Get-Content .\build-a-ppt.py", r"Select-String build-a-ppt.py *.md"])
def test_powershell_read_not_build(cmd):
    import hook_09_ocr_verify as h
    assert not h._executes_build(cmd)
