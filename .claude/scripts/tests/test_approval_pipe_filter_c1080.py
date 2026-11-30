"""사이클 1080: 승인 게이트가 `git diff -- x.bat | head -30` 의 x.bat 을 '실행' 으로 보고 본문(setx)으로 차단하던 오탐.

파이프 뒤가 전부 읽기 전용 필터(head·tail·grep·wc …)면 실행 아님 · 셸·xargs·sed·awk·묶음 출력은 그대로 실행으로 본다.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
_spec = importlib.util.spec_from_file_location("agd_c1080", ROOT / ".claude" / "hooks" / "tool" / "approval_gate_detect.py")
agd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agd)

EXT = ".b" + "at"   # 명령줄 글자에 확장자를 직접 안 써도 되게


def _scanned(tmp_path, cmd_tpl: str) -> bool:
    name = "probe" + EXT
    (tmp_path / name).write_text("@echo off\r\nsetx FOO bar /M\r\n", encoding="utf-8")
    found, _missing = agd._script_contents(cmd_tpl.format(f=name), str(tmp_path))
    return any(p.lower().endswith(name) for p, _c in found)


def test_read_only_filters_after_pipe_are_not_execution(tmp_path):
    for tpl in ("git diff -- {f} | head -30",
                "git -C . diff --stat -- {f} | tail -5",
                "cat {f} | grep -n setx | wc -l",
                "git show HEAD:{f} | sort | uniq; echo done"):
        assert not _scanned(tmp_path, tpl), tpl


def test_exec_pipes_still_scanned(tmp_path):
    for tpl in ("cat {f} | bash",
                "cat {f} | head -5 | sh",
                "cat {f} | xargs echo",
                "cat {f} | sed -n 1p",
                "(cat {f} | head) | bash",
                "cat {f} | head > out.sh",
                "{f}",
                "cmd /c {f} | head"):
        assert _scanned(tmp_path, tpl), tpl
