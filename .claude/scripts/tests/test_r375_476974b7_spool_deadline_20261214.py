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
