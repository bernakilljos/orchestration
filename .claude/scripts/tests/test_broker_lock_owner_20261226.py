"""12-26 결함 점검 영역3 #5: Broker 잠금을 주인 확인 없이 지워, 1시간 넘게 돈 실행이 끝날 때 다른 Broker 의 새 잠금을 지웠다.
옛 판 지정: BROKER_SRC."""
import importlib.util
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
SRC = Path(os.environ.get("BROKER_SRC") or LIB / "broker.py")
sys.path.insert(0, str(LIB))


def _m():
    spec = importlib.util.spec_from_file_location("broker_lock_owner", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _old(p: Path):
    t = time.time() - 7200
    os.utime(p, (t, t))


def test_stale_but_alive_owner_is_not_stolen(tmp_path):
    m = _m()
    p = tmp_path / "process.lock"
    p.write_text(str(os.getpid()))          # 살아 있는 주인 (긴 실행)
    _old(p)
    assert m._lock(tmp_path) is None and p.exists()


def test_stale_dead_owner_is_taken(tmp_path):
    m = _m()
    p = tmp_path / "process.lock"
    p.write_text("999999999")
    _old(p)
    assert m._lock(tmp_path) == p and p.read_text() == str(os.getpid())


def test_release_does_not_remove_other_owner_lock(tmp_path):
    m = _m()
    got = m._lock(tmp_path)
    got.write_text("999999998")              # 그 사이 다른 Broker 가 새로 잡음
    if hasattr(m, "_unlock"):
        m._unlock(got)
    else:                                    # 옛 판: finally 가 그대로 지움
        got.unlink()
    assert got.exists()


def test_release_removes_own_lock(tmp_path):
    m = _m()
    got = m._lock(tmp_path)
    m._unlock(got)
    assert not got.exists()
