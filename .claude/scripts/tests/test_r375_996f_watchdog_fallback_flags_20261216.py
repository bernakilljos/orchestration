"""R375 996f622c (12-16): watchdog_helpers 의 psutil 없는 대체 경로(tasklist·taskkill)가 창 플래그 없이 자식을 띄우던 것.
watchdog-start.bat → pythonw(콘솔 없음) 에서 지정 없는 콘솔 앱 = 새 콘솔 창 → 정본 child_creationflags(cli_sentinel 래퍼) 경유."""
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import watchdog_helpers as wh  # noqa: E402


def _capture(monkeypatch, flag):
    seen = []
    monkeypatch.setattr(wh.platform, "system", lambda: "Windows")
    monkeypatch.setattr(wh, "_child_creationflags", lambda: flag)

    def fake_co(cmd, **kw):
        seen.append(("check_output", cmd[0], kw.get("creationflags")))
        return b'"python.exe","1234","Console","1","14,516 K"'

    def fake_run(cmd, **kw):
        seen.append(("run", cmd[0], kw.get("creationflags")))
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(wh.subprocess, "check_output", fake_co)
    monkeypatch.setattr(wh.subprocess, "run", fake_run)
    return seen


def test_tasklist_fallback_passes_canonical_flag(monkeypatch):
    seen = _capture(monkeypatch, 0x08000000)
    assert wh._get_rss_via_tasklist(1234) == 14
    assert seen == [("check_output", "tasklist", 0x08000000)]


def test_taskkill_fallback_passes_canonical_flag(monkeypatch):
    seen = _capture(monkeypatch, 0)
    monkeypatch.setattr(wh, "_HAS_PSUTIL", False)              # psutil 없는 PC 재현 → 대체 경로
    assert wh.kill_worker_tree(1234) is True
    assert ("run", "taskkill", 0) in seen


def test_child_flags_uses_canonical_helper(monkeypatch):
    import cli_sentinel
    monkeypatch.setattr(wh.platform, "system", lambda: "Windows")
    monkeypatch.setattr(cli_sentinel, "_child_creationflags", lambda: 0x08000000)
    assert wh._child_creationflags() == 0x08000000
    monkeypatch.setattr(wh.platform, "system", lambda: "Linux")
    assert wh._child_creationflags() == 0
