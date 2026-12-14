"""R375 02e1 ChatGPT 판정(INDEPENDENT-20261214-db3a2099-B #2) 대응: run_tree 실행 중 자손 추적 계약.

판정 지적: run_tree 는 timeout 에서만 _kill_own_tree 를 호출하고 실행 중 자손 추적이 없음 →
부모(직계 자식) 선종료 · 취소 · 예외 때 잔존 검증. 실제 프로세스로 확인 (NIC 변경 없음)."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
psutil = pytest.importorskip("psutil")
import runner  # noqa: E402
import proc_lock as pl  # noqa: E402

# 직계 자식: 손자를 띄우고 손자 pid 를 파일에 적은 뒤 곧바로 종료 (손자는 stdout 을 물려받아 통로를 쥠 = git-remote-http 모의)
_PARENT_EXITS = (
    "import subprocess,sys,time\n"
    "g=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
    "open(sys.argv[1],'w').write(str(g.pid))\n"
)
# 손자가 통로를 쥐지 않음 (DEVNULL) — 직계 자식은 정상 종료
_DETACHED_GRANDCHILD = (
    "import subprocess,sys,time\n"
    "g=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
    "open(sys.argv[1],'w').write(str(g.pid))\n"
    "time.sleep(1.0)\n"
)


def _pid(f: Path, wait=15.0) -> int:
    end = time.time() + wait
    while time.time() < end:
        if f.exists() and f.read_text().strip():
            return int(f.read_text())
        time.sleep(0.05)
    raise AssertionError("손자 pid 기록 없음")


def _dead(pid: int, wait=8.0) -> bool:
    end = time.time() + wait
    while time.time() < end:
        if pl.pid_state(pid) == pl.DEAD:
            return True
        time.sleep(0.1)
    return False


def _kill(pid):
    try:
        psutil.Process(pid).kill()
    except psutil.Error:
        pass


def test_parent_exits_first_grandchild_holding_pipe_is_reaped_on_timeout(tmp_path):
    f = tmp_path / "g.pid"
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        runner.run_tree([sys.executable, "-c", _PARENT_EXITS, str(f)], timeout=3)
    g = _pid(f)
    try:
        assert _dead(g), "직계 자식이 먼저 끝난 뒤 통로를 쥔 손자가 남음"
        assert time.monotonic() - t0 < 30
    finally:
        _kill(g)


def test_cancel_during_wait_kills_child_and_grandchild(tmp_path, monkeypatch):
    """취소(KeyboardInterrupt) 가 대기 중에 들어와도 띄운 트리를 남기지 않는다."""
    f = tmp_path / "g.pid"
    real = subprocess.Popen.communicate
    seen = {}

    def _interrupt(self, *a, **k):
        seen["child"] = self.pid
        _pid(f)
        raise KeyboardInterrupt

    script = _PARENT_EXITS + "time.sleep(60)\n"         # 직계 자식도 살아 있는 상태에서 취소
    monkeypatch.setattr(subprocess.Popen, "communicate", _interrupt)
    with pytest.raises(KeyboardInterrupt):
        runner.run_tree([sys.executable, "-c", script, str(f)], timeout=60)
    monkeypatch.setattr(subprocess.Popen, "communicate", real)
    g = _pid(f)
    try:
        assert _dead(seen["child"]) and _dead(g)
    finally:
        _kill(g)
        _kill(seen["child"])


def test_normal_exit_leaves_no_owned_descendant(tmp_path):
    """정상 종료여도 이 실행이 띄운 손자가 남으면 정리 (run() 과 같은 계약)."""
    f = tmp_path / "g.pid"
    r = runner.run_tree([sys.executable, "-c", _DETACHED_GRANDCHILD, str(f)], timeout=60)
    g = _pid(f)
    try:
        assert r.returncode == 0 and _dead(g)
    finally:
        _kill(g)


def test_unrelated_process_is_never_touched(tmp_path):
    """관측하지 않은 프로세스(같은 PC 의 다른 프로세스)는 대상 아님."""
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        runner.run_tree([sys.executable, "-c", "print(1)"], timeout=30)
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


@pytest.mark.timing
def test_reverse_pre_fix_version_leaves_grandchild(tmp_path):
    """역검증 (증거): 수정 전 판(db3a2099) run_tree 는 직계 자식이 먼저 끝난 손자를 못 찾아 남긴다."""
    old = subprocess.run(["git", "-C", str(KIT), "show", "db3a2099:.claude/scripts/lib/runner.py"],
                         capture_output=True, text=True, encoding="utf-8")
    if old.returncode != 0:
        pytest.skip("수정 전 판 조회 불가")
    p = tmp_path / "runner_old.py"
    p.write_text(old.stdout, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("runner_old_02e1", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    f = tmp_path / "g.pid"
    with pytest.raises(subprocess.TimeoutExpired):
        m.run_tree([sys.executable, "-c", _PARENT_EXITS, str(f)], timeout=3)
    g = _pid(f)
    try:
        survived = not _dead(g, wait=2.0)
        print(f"[역검증] 수정 전 판: 손자 {'남음' if survived else '종료됨'}")
        assert survived
    finally:
        _kill(g)
