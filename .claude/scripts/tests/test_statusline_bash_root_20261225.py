"""12-25 영역0 실측: C:\\c\\pjt\\orchestration_v1\\.claude\\state\\{context-limit.json(11-20) · orca.db 0바이트(12-01)}.
원인 = statusline_context._project_root 가 Claude Code 가 준 Git Bash 꼴 cwd(/c/pjt/…)를 그대로 abspath → C:\\c\\pjt\\… 로 풀려
루트 표식을 못 찾고 그 자리에 .claude/state 를 만들었다. 정본 lib/paths.from_bash 로 먼저 바꾼다.
역검증: SC_PATH 에 옛 판을 주면 실패해야 한다."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SC = Path(os.environ.get("SC_PATH") or (KIT / ".claude" / "scripts" / "statusline_context.py"))


def _mod(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    sys.path.insert(0, str(KIT / ".claude" / "scripts" / "lib"))
    spec = importlib.util.spec_from_file_location("sc_bash_root", SC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.skipif(os.name != "nt", reason="Git Bash 드라이브 꼴은 Windows 만")
def test_bash_style_cwd_resolves_to_real_root(monkeypatch):
    m = _mod(monkeypatch)
    drive = KIT.drive[0].lower()
    bash = "/" + drive + KIT.as_posix()[2:] + "/.claude/scripts"
    assert os.path.normcase(m._project_root(bash)) == os.path.normcase(str(KIT))


def test_windows_style_cwd_unchanged(monkeypatch):
    m = _mod(monkeypatch)
    assert os.path.normcase(m._project_root(str(KIT / ".claude" / "scripts"))) == os.path.normcase(str(KIT))
