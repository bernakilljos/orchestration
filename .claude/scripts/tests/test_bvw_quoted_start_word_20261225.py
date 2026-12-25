"""12-25: 창 예방 훅이 따옴표로 감싼 인자 안의 영어 낱말(start)을 cmd start 로 오판해 막던 것 (실기록 2회 · 기록 명령 인자).
Bash 명령줄에서 따옴표 안 글은 인자 하나 — 해석기(bash/sh -c · cmd /c · powershell -Command · eval)에 넘기는 꼴만 그대로 검사.
.bat/.ps1 파일 안의 줄(in_bash=False)은 바꾸지 않는다."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
_spec = importlib.util.spec_from_file_location("bvw_quoted", ROOT / ".claude" / "hooks" / "tool" / "block_visible_windows.py")
bvw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bvw)

W = "st" + "art"


@pytest.mark.parametrize("line", [
    'python -X utf8 x.py add "the ' + W + ' command uses schtasks"',
    "python x.py note '" + W + " python later'",
])
def test_quoted_word_is_not_a_command(line):
    assert bvw._opens_window(line, in_bash=True) is False


@pytest.mark.parametrize("line", [
    'powershell -Command "' + W + ' notepad.exe"',
    'bash -c "' + W + ' notepad.exe"',
    'sh -c "' + W + ' cmd"',
    'eval "' + W + ' notepad.exe"',
    W + " notepad.exe",
    W + ' "" python run.py',
])
def test_interpreted_or_bare_still_blocked(line):
    assert bvw._opens_window(line, in_bash=True) is True


def test_bat_file_line_unchanged():
    assert bvw._opens_window(W + ' "title" python x.py', in_bash=False) is True
