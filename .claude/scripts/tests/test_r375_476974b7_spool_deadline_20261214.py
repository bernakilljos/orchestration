"""476974b7 (12-14): 순서 흐름 스풀 기록의 상한 확인 스캔이 마감 뒤 고정 0.2초를 더 쓰던 것 → 남은 마감만 사용.
내구성(fsync)·보존 우선(못 세면 기록)·마감 없는 종전 경로는 그대로인지 확인 (격리 임시 폴더 · 운영 DB 무관)."""
import importlib.util
import json
import sqlite3
import time
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"


@pytest.fixture
def sdb(tmp_path):
    spec = importlib.util.spec_from_file_location("sdb_476974b7", LIB / "state_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    db = tmp_path / "x.db"
    sqlite3.connect(db).close()
    return m, db


def _scan_args(m, monkeypatch):
    seen = []
    real = m._count_at_least

    def rec(d, n, scan_sec=None):
        seen.append(scan_sec)
        return real(d, n, scan_sec)
    monkeypatch.setattr(m, "_count_at_least", rec)
    return seen


def test_expired_deadline_scans_zero_and_still_preserves(sdb, monkeypatch):
    m, db = sdb
    seen = _scan_args(m, monkeypatch)
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    for i in range(250):                                     # 100 건마다 시간 확인 → 0초면 None(미확인)
        (d / f"pad{i:04d}.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(m, "SPOOL_MAX_EVENTS", 200)          # 다 셌다면 «가득» 으로 버렸을 상황
    st, eid = m._spool_write(db, "k", [["INSERT INTO t VALUES (?)", [1]]], "why", (), "s1", 7,
                             deadline=time.monotonic() - 1)
    assert seen == [0.0]
    assert st == "spooled" and eid                           # 보존 우선 (유실 X)
    files = list(d.glob("o~s1~*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["seq"] == 7   # 순번 유지


def test_remaining_deadline_caps_scan(sdb, monkeypatch):
    m, db = sdb
    seen = _scan_args(m, monkeypatch)
    m._spool_write(db, "k", [["INSERT INTO t VALUES (?)", [1]]], "why", (), "s1", 1,
                   deadline=time.monotonic() + 0.05)
    assert seen and 0.0 < seen[0] <= 0.05


def test_no_deadline_keeps_old_behaviour(sdb, monkeypatch):
    m, db = sdb
    seen = _scan_args(m, monkeypatch)
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    for i in range(3):
        (d / f"pad{i}.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(m, "SPOOL_MAX_EVENTS", 3)
    st, _ = m._spool_write(db, "k", [["INSERT INTO t VALUES (?)", [1]]], "why")
    assert seen == [None] and st == "spool-full"             # 마감 없는 독립 흐름 = 종전 상한 그대로


def test_ordered_path_passes_deadline(sdb, monkeypatch):
    """bounded_insert(stream=...) 가 실제로 마감을 넘기는지 (호출부 연결) — DB 를 막아 스풀 경로로 보냄."""
    m, db = sdb
    seen = _scan_args(m, monkeypatch)

    class Boom:
        def __init__(self, *a, **k):
            raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(m, "BoundedSession", Boom)
    r = m.bounded_insert(db, "k", [("INSERT INTO t VALUES (?)", (1,))], budget=0.3, stream="s2")
    assert r in ("spooled", "spool-fail:OperationalError") or r.startswith("spool")
    assert seen and seen[0] is not None and seen[0] <= 0.3


def _session_budgets(m, monkeypatch):
    seen = []
    real = m.BoundedSession

    class Rec(real):
        def __init__(self, db_path, budget=None):
            seen.append(budget)
            super().__init__(db_path, budget)
    monkeypatch.setattr(m, "BoundedSession", Rec)
    return seen


@pytest.mark.parametrize("stream", [None, "s1"])
def test_direct_write_leaves_spool_tail_reserve_inside_budget(sdb, monkeypatch, stream):
    """12-15 원인 실측: DB 대기가 예산을 다 쓴 뒤 스풀 fsync 2회가 붙어 max 533ms(예산 0.5) → 직접 기록은 예산 − 꼬리 예비만 쓴다."""
    m, db = sdb
    monkeypatch.setenv("ORCH_SPOOL_TAIL_RESERVE_SEC", "0.07")
    seen = _session_budgets(m, monkeypatch)
    r = m.bounded_insert(db, "t", [("INSERT INTO t VALUES (?)", [1])], budget=0.4,
                         setup=("CREATE TABLE IF NOT EXISTS t (a INTEGER)",), stream=stream)
    assert r.startswith("ok")
    assert seen and seen[0] <= 0.4 - 0.07 + 1e-6 and seen[0] > 0.2


def test_spool_tail_reserve_bounds(monkeypatch, sdb):
    m, _ = sdb
    for raw, want in (("x", 0.05), ("-1", 0.0), ("9", 0.25), ("0.1", 0.1)):
        monkeypatch.setenv("ORCH_SPOOL_TAIL_RESERVE_SEC", raw)
        assert m.spool_tail_reserve() == pytest.approx(want)
    monkeypatch.delenv("ORCH_SPOOL_TAIL_RESERVE_SEC")
    assert m.spool_tail_reserve() == pytest.approx(0.05)


def test_ordered_replay_session_keeps_spool_tail_reserve(sdb, monkeypatch):
    """12-16 048dbfeb: 잠금 뒤 재생 세션도 스풀 꼬리 예약을 남긴다 (종전 = 남은 시간 전부 → ordered 9/1200 초과)."""
    m, db = sdb
    monkeypatch.setenv("ORCH_SPOOL_TAIL_RESERVE_SEC", "0.1")
    budgets = []
    real = m.BoundedSession

    class Rec(real):
        def __init__(self, path, budget=None):
            budgets.append(budget)
            super().__init__(path, budget)
    monkeypatch.setattr(m, "BoundedSession", Rec)
    r = m.bounded_insert(db, "t", [("CREATE TABLE IF NOT EXISTS t(a)", ())], budget=1.0, stream="s1")
    assert r.startswith("ok")
    assert len(budgets) >= 2                       # 직접 기록 세션 + 잠금 뒤 재생 세션
    assert all(b <= 1.0 - 0.1 + 1e-6 for b in budgets), budgets   # 두 세션 모두 예약 0.1초를 남김
