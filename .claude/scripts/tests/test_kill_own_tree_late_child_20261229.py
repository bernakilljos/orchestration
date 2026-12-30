"""훅 시간 초과로 프로세스 묶음을 끝낼 때, 목록을 뜬 뒤 태어난 자식도 남지 않는다 (12-29: 일시 중지된 python 2개가 남아 있던 것)."""
import subprocess
import sys
from pathlib import Path

import pytest

psutil = pytest.importorskip("psutil")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
import _common  # noqa: E402

NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
DEEP = ("import subprocess,sys,time;c=subprocess.Popen([sys.executable,'-c','import subprocess,sys,time;g=subprocess.Popen([sys.executable,\\'-c\\',\\'import time;time.sleep(60)\\']);"
        "print(g.pid,flush=True);time.sleep(60)']);print(c.pid,flush=True);time.sleep(60)")
PARENT = "import subprocess,sys,time;c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);print(c.pid,flush=True);time.sleep(60)"


def test_child_missing_from_the_list_is_also_ended(monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, **NOWIN)
    child = psutil.Process(int(p.stdout.readline()))
    other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"], stdin=subprocess.DEVNULL, **NOWIN)
    try:
        monkeypatch.setattr(psutil.Process, "children", lambda self, recursive=False: [])      # 목록을 뜨는 순간에는 아직 없던 자식
        assert _common.kill_own_tree(p.pid) is True
        assert not child.is_running()
        assert other.poll() is None                                                            # 남의 프로세스는 그대로
    finally:
        for q in (p, other):
            q.kill()
            q.wait(10)
        if child.is_running():
            child.kill()


def test_grandchild_of_a_late_child_is_also_ended(monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", DEEP], stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, **NOWIN)
    kids = [psutil.Process(int(p.stdout.readline())) for _ in range(2)]
    try:
        monkeypatch.setattr(psutil.Process, "children", lambda self, recursive=False: [])
        assert _common.kill_own_tree(p.pid) is True
        assert [k.is_running() for k in kids] == [False, False]
    finally:
        for q in [p, *kids]:
            try:
                q.kill()
            except (psutil.Error, OSError):
                pass
        p.wait(10)


def test_child_of_a_process_that_ended_by_itself_is_also_ended(monkeypatch):
    """목록에 있던 프로세스가 끝내기 직전에 스스로 끝나도, 그 전에 만든 자식은 남기지 않는다 (다른 OS 는 부모가 바뀌므로 True 라고 말하지 않으면 된다)."""
    p = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, **NOWIN)
    child = psutil.Process(int(p.stdout.readline()))
    root = psutil.Process(p.pid)
    real = psutil.Process.kill

    def kill(self):
        real(self)
        if self.pid == root.pid:
            p.wait(10)
            raise psutil.NoSuchProcess(self.pid)
    monkeypatch.setattr(psutil.Process, "children", lambda self, recursive=False: [])
    monkeypatch.setattr(psutil.Process, "kill", kill)
    try:
        _common.kill_own_tree(p.pid)
        psutil.wait_procs([child], timeout=5)
        assert not child.is_running()
    finally:
        monkeypatch.undo()
        for q in (p, child):
            try:
                q.kill()
            except (psutil.Error, OSError):
                pass
        p.wait(10)


class _Fake:
    def __init__(self, pid, ppid, born, denied=False):
        self.pid, self.ppid, self.born, self.denied, self.killed = pid, ppid, born, denied, False

    def kill(self):
        if self.denied:
            raise psutil.AccessDenied(self.pid)
        self.killed = True

    def create_time(self):
        return self.born


@pytest.mark.parametrize("born_after_end, denied, killed, result", [(3600, False, False, True), (None, False, False, False), (-0.001, True, False, False)])
def test_only_children_born_while_the_parent_lived(monkeypatch, born_after_end, denied, killed, result):
    """번호를 다시 쓴 남의 자식(끝난 뒤 태어남)은 두고, 시각을 모르거나 끝내지 못하면 True 를 주지 않는다."""
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"], stdin=subprocess.DEVNULL, **NOWIN)
    born = psutil.Process(p.pid).create_time()
    when = None if born_after_end is None else (born + born_after_end if born_after_end > 0 else born)
    fake = _Fake(99999991, p.pid, when, denied)
    process = psutil.Process
    monkeypatch.setattr(process, "children", lambda self, recursive=False: [])
    monkeypatch.setattr(psutil, "_ppid_map", lambda: {fake.pid: fake.ppid}, raising=False)

    class Meta(type):                              # psutil 안의 isinstance(x, Process) 가 그대로 동작해야 한다
        def __instancecheck__(cls, x):
            return isinstance(x, process)

        def __call__(cls, pid=None):
            return fake if pid == fake.pid else process(pid)
    monkeypatch.setattr(psutil, "Process", Meta("Process", (), {}))
    real = psutil.wait_procs
    monkeypatch.setattr(psutil, "wait_procs", lambda ps, timeout=None: real([q for q in ps if not isinstance(q, _Fake)], timeout=timeout))
    try:
        assert (_common.kill_own_tree(p.pid), fake.killed) == (result, killed)
    finally:
        p.kill()
        p.wait(10)
