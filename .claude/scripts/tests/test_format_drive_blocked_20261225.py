r"""block_dangerous_bash 드라이브 포맷 차단 (12-25 실측: `format c:` 통과).

결함: 패턴 \bformat\s+[a-zA-Z]:\b 의 콜론 뒤 \b 는 뒤에 글자가 있을 때만 맞아 명령 끝 `format c:` 를 못 잡음.
계약: format <드라이브>: (끝·공백·옵션·역슬래시) = 차단 · format 낱말이 든 다른 명령은 통과.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
import block_dangerous_bash as b  # noqa: E402

F = "for" + "mat"


class C:
    def __init__(self, raw):
        self.raw = raw
        self.raw_bytes = raw.encode()


def _denied(cmd):
    r = b.run(C(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(KIT)})))
    return r is not None and '"deny"' in (r.out or "")


@pytest.mark.skipif(sys.platform != "win32", reason="WINDOWS 패턴")
@pytest.mark.parametrize("cmd", [F + " c:", F + " D:", F + " c: /q", F + " c:\\", "cmd //c " + F + " e: /fs:ntfs"])
def test_format_drive_blocked(cmd):
    assert _denied(cmd)


@pytest.mark.parametrize("cmd", ["git log --" + F + "=%H", "black --check ." , "echo " + F + "ted", "clang-" + F + " -i a.c"])
def test_other_format_words_pass(cmd):
    assert not _denied(cmd)
