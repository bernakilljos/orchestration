"""R375 d117a882 — 부모 프로세스 조회를 프로세스 수만큼 반복하지 않는다 (Windows 310개에서 호출마다 약 4초 실측)."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
psutil = pytest.importorskip("psutil")
import repair_sandbox as rs  # noqa: E402
import runner  # noqa: E402

win = pytest.mark.skipif(os.name != "nt", reason="ppid 로 고아를 찾는 경로는 Windows 전용")


@pytest.fixture
def ppid_calls(monkeypatch):
    """psutil 이 프로세스별로 부모를 묻는 횟수 (횟수로 봐서 PC 속도·부하와 무관)."""
    n = [0]
    impl = psutil._psplatform.Process      # 실제로 시스템에 묻는 층 (겉 클래스는 캐시 장치가 붙어 있어 바꾸면 깨짐)
    real = impl.ppid

    def ppid(self):
        n[0] += 1
        return real(self)
    monkeypatch.setattr(impl, "ppid", ppid)
    return n


@win
def test_adopt_orphans_asks_only_about_related_processes(ppid_calls, monkeypatch):
    """부모도 생성 시각도 «내 자식 후보» 에게만 묻는다 (접근 막힌 시스템 프로세스는 생성 시각 1건에 13ms)."""
    asked = set()
    real = psutil._psplatform.Process.create_time

    def create_time(self, *a, **k):
        asked.add(self.pid)
        return real(self, *a, **k)
    total = len(psutil.pids())
    me = psutil.Process()
    kids = len(me.children(recursive=True))
    monkeypatch.setattr(psutil._psplatform.Process, "create_time", create_time)
    ppid_calls[0] = 0
    runner._adopt_orphans({os.getpid(): me}, time.time() + 3600, os.getpid())
    assert total > 60 and ppid_calls[0] <= kids + 2 and len(asked) <= 3 * kids + 5


def test_session_count_asks_only_for_claude_processes(ppid_calls):
    claude = sum((p.info["name"] or "").lower() in ("claude", "claude.exe") for p in psutil.process_iter(["name"]))
    got = rs.active_claude_sessions()
    assert got is not None and got <= claude + 1 and ppid_calls[0] <= claude + 2


def test_snapshot_matches_psutil_and_falls_back(monkeypatch):
    ch = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        want = psutil.Process(ch.pid).ppid()
        assert runner.ppid_snapshot()[ch.pid] == want
        monkeypatch.delattr(psutil, "_ppid_map", raising=False)      # 그 함수가 없는 psutil 판
        assert runner.ppid_snapshot()[ch.pid] == want
    finally:
        ch.kill()
        ch.wait()


@win
def test_late_child_is_still_adopted_and_reused_pid_is_not(monkeypatch):
    t0 = time.time()
    ch = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        own = {os.getpid(): psutil.Process()}
        assert runner._adopt_orphans(own, t0, os.getpid())["adopted"] >= 1 and ch.pid in own
        # 부모표를 찍은 뒤 그 PID 가 다른 프로세스로 바뀐 경우: 지금 부모가 다르므로 소유로 삼지 않는다
        snap = {**runner.ppid_snapshot(), ch.pid: 999999}
        monkeypatch.setattr(runner, "ppid_snapshot", lambda: snap)
        own = {}
        runner._adopt_orphans(own, t0, 999999)      # 표만 믿으면 ch 가 «999999 의 자식» 으로 보인다
        assert ch.pid not in own
    finally:
        ch.kill()
        ch.wait()


@win
def test_watcher_takes_one_snapshot_per_cycle(monkeypatch):
    """관측된 프로세스가 늘어도 한 주기의 전체 목록 조회는 1번 · 손자까지 소유로 기록."""
    code = "import subprocess,sys,time; [subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']) for _ in range(3)]; time.sleep(60)"
    top = subprocess.Popen([sys.executable, "-c", code])
    owned: dict = {}
    snaps, cycles = [0], [0]
    real = runner.ppid_snapshot

    def snap():
        snaps[0] += 1
        return real()

    deadline = time.monotonic() + 30   # 12-19 gate17: 60주기(≈6초) 상한은 전체 회귀 부하(Defender 가 새 python 검사)에서 손자 3개가 다 뜨기 전에 끝남 → 시간 상한 30초 (계약 그대로)

    class Stop:
        def is_set(self):
            return time.monotonic() >= deadline or (len(owned) >= 4 and cycles[0] >= 5)

        def wait(self, s):
            cycles[0] += 1
            time.sleep(0.1)
    monkeypatch.setattr(runner, "ppid_snapshot", snap)
    calls = [0]
    kids = psutil.Process.children
    me = threading.get_ident()   # 12-21 gate82: 같은 xdist 작업자에 앞 시험이 남긴 데몬 스레드(메모리 감시 등)의 children 호출까지 세어 1 == 0 실패 → 관측 함수를 부른 이 스레드 호출만 셈 (계약 그대로)
    monkeypatch.setattr(psutil.Process, "children", lambda self, recursive=False: calls.__setitem__(0, calls[0] + (threading.get_ident() == me)) or kids(self, recursive))
    try:
        runner._watch_descendants(top.pid, owned, Stop())
        assert len(owned) >= 4 and top.pid in owned, f"owned={len(owned)} cycles={cycles[0]}"
        assert snaps[0] == cycles[0] and calls[0] == 0
    finally:
        runner._reap_owned(owned)
        top.kill()
        top.wait()
