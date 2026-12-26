"""12-26 실측: 게이트(gate-isolated)를 멈추면 검증기와 그 시험 자식이 고아로 남아 계속 돌았다 (Windows 는 부모 종료가 자식에 전파 안 됨).
_kill_on_close_job 으로 넣은 자식·손자는 부모가 강제 종료되면 함께 끝난다. 환경 변수 GI_PATH 로 옛 판 지정 (역검증)."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GI = os.environ.get("GI_PATH") or str(ROOT / ".claude" / "scripts" / "gate-isolated.py")
psutil = pytest.importorskip("psutil")
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows 작업 객체")

PARENT = r'''
import importlib.util, subprocess, sys, time
spec = importlib.util.spec_from_file_location("gi_t", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
child = subprocess.Popen([sys.executable, "-c",
    "import subprocess,sys,time; time.sleep(1.5); g=subprocess.Popen([sys.executable,'-c','import time;time.sleep(90)'], creationflags=0x08000000); "
    "open(sys.argv[1],'w').write(str(g.pid)); time.sleep(90)", sys.argv[2]], creationflags=0x08000000)
getattr(m, "_kill_on_close_job", lambda pid: None)(child.pid)
open(sys.argv[3], "w").write(str(child.pid))
time.sleep(90)
'''


def test_children_die_when_gate_parent_is_killed(tmp_path):
    script = tmp_path / "parent.py"
    script.write_text(PARENT, encoding="utf-8")
    gpid, cpid = tmp_path / "g.pid", tmp_path / "c.pid"
    par = subprocess.Popen([sys.executable, str(script), GI, str(gpid), str(cpid)], creationflags=0x08000000)
    try:
        for _ in range(100):
            if gpid.exists() and cpid.exists() and gpid.read_text() and cpid.read_text():
                break
            time.sleep(0.1)
        child, grand = int(cpid.read_text()), int(gpid.read_text())
        par.kill()
        par.wait(10)
        time.sleep(2)
        alive = [p for p in (child, grand) if psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE]
        assert alive == []
    finally:
        for f in (cpid, gpid):
            try:
                psutil.Process(int(f.read_text())).kill()
            except Exception:
                pass
        par.kill()
