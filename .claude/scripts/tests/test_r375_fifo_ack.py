"""R375 12-05 사용자 합의 P0-4 — 기존 영속 스풀 재사용 FIFO + 논리적 단일 writer + ACK 계약 시험.

운영 기본 예산(ORCA_HOOK_DB_TIMEOUT 미설정 = 0.5초)으로 동시 다중 프로세스·잠금 경합·커밋 직후 종료·독성 이벤트·
디스크 일시 실패·느린 fsync·카운터 손실·기아를 확인하고 접수·보류·커밋·ACK·격리 수를 대조한다 (유실 0 · 중복 0 · 순서 위반 0).
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
NOWIN = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW (보이는 창 금지)


def _m():
    spec = importlib.util.spec_from_file_location("sdb_fifo", LIB / "state_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SETUP = ("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY AUTOINCREMENT, w INTEGER, i INTEGER, ts INTEGER)",)


def _op(w, i):
    return [("INSERT INTO t (w, i, ts) VALUES (?, ?, ?)", [w, i, time.time_ns()])]


def _db(tmp_path):
    db = tmp_path / "state" / "orca.db"
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(str(db))
    c.execute("PRAGMA journal_mode=WAL")
    c.execute(SETUP[0])
    c.commit()
    c.close()
    return db


def _rows(db):
    c = sqlite3.connect(str(db))
    try:
        return c.execute("SELECT w, i FROM t ORDER BY id").fetchall()
    finally:
        c.close()


def _hold(db):
    c = sqlite3.connect(str(db), timeout=0, isolation_level=None)
    c.execute("BEGIN IMMEDIATE")
    return c


def test_ordered_direct_commit_is_ack(tmp_path, monkeypatch):
    monkeypatch.delenv("ORCA_HOOK_DB_TIMEOUT", raising=False)
    m, db = _m(), _db(tmp_path)
    assert m.bounded_insert(db, "t", _op(1, 1), setup=SETUP, stream="s1").startswith("ok")
    assert _rows(db) == [(1, 1)]
    assert m.spool_stats(db)["counters"] == {}          # 바로 commit = 순번·카운터 fsync 없음 (스풀에 남길 때만 할당)


def test_pending_head_forces_followers_behind_it(tmp_path):
    """앞 이벤트가 스풀에 남아 있으면 뒤 이벤트는 바로 commit 하지 않고 줄 선다 (종전: 바로 commit → 순서 뒤집힘)."""
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    assert m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    h.rollback()
    h.close()
    # 잠금 풀림 · 독립 흐름이면 바로 commit 됐을 상황 — 순서 흐름은 재생으로 1 → 2 순
    r = m.bounded_insert(db, "t", _op(1, 2), budget=2.0, setup=SETUP, stream="s1")
    assert r.startswith("ok+replay"), r                 # 이 이벤트까지 반영 확인 = ACK
    assert _rows(db) == [(1, 1), (1, 2)]


def test_old_unordered_behaviour_can_invert_order_documented(tmp_path):
    """대조군: stream 없는 독립 흐름은 순서를 보장하지 않는다 (계약 문서화 · 종전 동작 유지)."""
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    assert m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP) == "spooled"
    h.rollback()
    h.close()
    m.spool_replay = lambda *a, **k: 0                  # 재생 생략 상황 (느린 기계에서 예산 소진)
    assert m.bounded_insert(db, "t", _op(1, 2), budget=2.0, setup=SETUP) == "ok"
    assert _rows(db) == [(1, 2)]                         # 2 가 1 보다 먼저 = 독립 흐름엔 순서 계약 없음


def test_crash_after_commit_before_ack_no_duplicate(tmp_path):
    """소비자가 commit 한 직후(파일 정리·ACK 전) 죽음 → 남은 .inflight 는 증거로 정리만 · SQL 재실행 0."""
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    assert m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    h.rollback()
    h.close()
    d = m.spool_dir(db)
    (f,) = [p for p in d.iterdir() if p.name.startswith("o~s1~")]
    rec = json.loads(f.read_text(encoding="utf-8"))
    inf = f.with_name(f.name[:-5] + ".inflight")
    os.replace(f, inf)
    c = sqlite3.connect(str(db))                         # 죽기 전 commit 된 상태 재현 (증거 + SQL 한 트랜잭션)
    c.execute(m.SPOOL_APPLIED_DDL)
    c.execute("INSERT INTO hook_spool_applied VALUES (?, 't', 'x')", (rec["id"],))
    c.execute("INSERT INTO t (w, i, ts) VALUES (1, 1, 0)")
    c.commit()
    c.close()
    assert m.spool_drain(db, budget=5)["status"] in ("drained", "empty")
    assert _rows(db) == [(1, 1)]
    assert not inf.exists()


def test_poison_quarantines_blocks_stream_others_continue(tmp_path):
    """영구 실패 = 원본·오류 보존 격리 + 같은 흐름 뒤 이벤트 대기 · 다른 흐름·독립 이벤트는 계속."""
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    bad = [("INSERT INTO no_such_table (x) VALUES (?)", [1])]
    assert m.bounded_insert(db, "t", bad, budget=0.2, stream="s1") == "spooled"
    assert m.bounded_insert(db, "t", _op(1, 2), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    assert m.bounded_insert(db, "t", _op(2, 1), budget=0.2, setup=SETUP, stream="s2") == "spooled"
    assert m.bounded_insert(db, "t", _op(3, 1), budget=0.2, setup=SETUP) == "spooled"
    h.rollback()
    h.close()
    m.spool_drain(db, budget=5)
    assert sorted(_rows(db)) == [(2, 1), (3, 1)]         # s1 후속(1,2) 은 대기
    st = m.spool_stats(db)
    assert st["blocked"] == ["s1"] and st["failed"] == 1 and st["ordered"] == 1
    d = m.spool_dir(db)
    errs = list((d / "failed").glob("*.error.json"))
    assert errs and "no such table" in json.loads(errs[0].read_text(encoding="utf-8"))["error"]
    # 막힌 동안 새 접수도 바로 commit 하지 않고 뒤에 줄 선다
    assert m.bounded_insert(db, "t", _op(1, 3), budget=2.0, setup=SETUP, stream="s1") == "spooled"
    assert sorted(_rows(db)) == [(2, 1), (3, 1)]
    assert m.spool_unblock(db, "s1") is True             # 운영자가 원인 확인 후 해제 → 재개 (격리 원본은 보존)
    m.spool_drain(db, budget=5)
    assert [r for r in _rows(db) if r[0] == 1] == [(1, 2), (1, 3)]
    assert m.spool_stats(db)["failed"] == 1


def test_transient_io_limited_retry_then_quarantine(tmp_path, monkeypatch):
    """디스크 I/O 류 일시 실패 = 제한 재시도(횟수 셈) → 상한 넘으면 격리 · 잠금 경합은 횟수에 안 셈."""
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    assert m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    h.rollback()
    h.close()
    real = m.BoundedSession.sql

    def flaky(self, stmt, params=()):
        if stmt.startswith("INSERT INTO t "):
            raise sqlite3.OperationalError("disk I/O error")
        return real(self, stmt, params)
    monkeypatch.setattr(m.BoundedSession, "sql", flaky)
    for k in range(1, m.SPOOL_RETRY_MAX):
        s = m.BoundedSession(db, 2.0)
        m.spool_replay(s, db)
        s.close()
        assert (m.spool_dir(db) / "attempts").is_dir()
        assert m.spool_stats(db)["ordered"] == 1, k      # 아직 대기 (재시도)
    s = m.BoundedSession(db, 2.0)
    m.spool_replay(s, db)
    s.close()
    st = m.spool_stats(db)
    assert st["failed"] == 1 and st["ordered"] == 0 and st["blocked"] == ["s1"]
    assert _rows(db) == []


def test_lock_timeout_intake_sequenced_later_in_order(tmp_path):
    """흐름 잠금을 예산 안에 못 잡으면 순번 없이 접수(i~) · 소비자가 잠금 아래 접수 시각 순으로 순번 부여 · 유실 X."""
    m, db = _m(), _db(tmp_path)
    pl = m._pl_mod()
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    fd = pl.try_lock(str(m._stream_lock(d, "s1")))
    try:
        assert m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP, stream="s1") == "spooled"
        assert m.bounded_insert(db, "t", _op(1, 2), budget=0.2, setup=SETUP, stream="s1") == "spooled"
        assert m.spool_stats(db)["intake"] == 2
        s = m.BoundedSession(db, 2.0)
        assert m.spool_replay(s, db) == 0                # 잠금 보유 중 = writer 진행 중 → 소비 보류
        s.close()
    finally:
        pl.release(fd)
    assert m.spool_drain(db, budget=5)["status"] == "drained"
    assert _rows(db) == [(1, 1), (1, 2)]


def test_counter_loss_does_not_regress_sequence(tmp_path):
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    for i in (1, 2):
        assert m.bounded_insert(db, "t", _op(1, i), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    d = m.spool_dir(db)
    os.unlink(m._stream_counter(d, "s1"))                # 카운터 손실
    assert m.bounded_insert(db, "t", _op(1, 3), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    h.rollback()
    h.close()
    seqs = sorted(m._seq_of(p.name) for p in d.iterdir() if p.name.startswith("o~s1~"))
    assert seqs == [1, 2, 3]                             # 폴더 최대 순번에서 이어감 (1 재사용 X)
    m.spool_drain(db, budget=5)
    assert _rows(db) == [(1, 1), (1, 2), (1, 3)]


def test_slow_fsync_still_durable_and_ordered(tmp_path, monkeypatch):
    m, db = _m(), _db(tmp_path)
    real = os.fsync
    monkeypatch.setattr(m.os, "fsync", lambda fd: (time.sleep(0.15), real(fd))[1])
    h = _hold(db)
    out = [m.bounded_insert(db, "t", _op(1, i), budget=0.5, setup=SETUP, stream="s1") for i in (1, 2, 3)]
    h.rollback()
    h.close()
    assert all(r in ("spooled",) for r in out), out
    monkeypatch.setattr(m.os, "fsync", real)
    m.spool_drain(db, budget=5)
    assert _rows(db) == [(1, 1), (1, 2), (1, 3)]


def test_no_starvation_between_ordered_and_unordered(tmp_path):
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    for i in range(30):
        m.bounded_insert(db, "t", _op(9, i), budget=0.2, setup=SETUP)                 # 독립 30
        m.bounded_insert(db, "t", _op(1, i), budget=0.2, setup=SETUP, stream="s1")    # 순서 30
    h.rollback()
    h.close()
    s = m.BoundedSession(db, 5.0)
    m.spool_replay(s, db, max_events=20)                 # 한 회차
    s.close()
    rows = _rows(db)
    assert 0 < sum(1 for r in rows if r[0] == 9) and 0 < sum(1 for r in rows if r[0] == 1)
    assert [r[1] for r in rows if r[0] == 1] == sorted(r[1] for r in rows if r[0] == 1)


def test_spool_write_failure_is_reported_not_silent(tmp_path, monkeypatch):
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    monkeypatch.setattr(m.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left")))
    r = m.bounded_insert(db, "t", _op(1, 1), budget=0.2, setup=SETUP, stream="s1")
    h.rollback()
    h.close()
    assert r.startswith("spool-fail:"), r                # 디스크 실패 = 호출자가 아는 결과 (조용한 성공 X)


def test_bad_stream_name_rejected(tmp_path):
    m, db = _m(), _db(tmp_path)
    with pytest.raises(ValueError):
        m.bounded_insert(db, "t", _op(1, 1), stream="../x")


WRITER = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import state_db as m
db, w, n, out = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
ready = sys.argv[6] if len(sys.argv) > 6 else ""
while ready and not os.path.exists(ready):
    time.sleep(0.01)
SETUP = ("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY AUTOINCREMENT, w INTEGER, i INTEGER, ts INTEGER)",)
res = []
for i in range(n):
    t0 = time.time_ns(); p0 = time.perf_counter()
    r = m.bounded_insert(db, "t", [("INSERT INTO t (w, i, ts) VALUES (?, ?, ?)", [w, i, t0])], setup=SETUP, stream="fifo")
    res.append([i, t0, time.time_ns(), r, time.perf_counter() - p0])
json.dump(res, open(out, "w"))
"""

HOLDER = r"""
import random, sqlite3, sys, time
db, stop = sys.argv[1], sys.argv[2]
ready = sys.argv[3] if len(sys.argv) > 3 else ""
import os
random.seed(7)
if ready:                                   # 첫 잠금을 잡은 뒤 준비 표시 → writer 들은 반드시 경합에서 시작
    c = sqlite3.connect(db, timeout=0, isolation_level=None)
    c.execute("BEGIN IMMEDIATE")
    open(ready, "w").close()
    time.sleep(1.0)
    c.rollback(); c.close()
while not os.path.exists(stop):
    try:
        c = sqlite3.connect(db, timeout=0, isolation_level=None)
        c.execute("BEGIN IMMEDIATE")
        time.sleep(random.uniform(0.05, 0.9))
        c.rollback(); c.close()
    except sqlite3.OperationalError:
        pass
    time.sleep(random.uniform(0.02, 0.4))
"""


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_multiprocess_fifo_exactly_once_operational_budget(tmp_path, monkeypatch):
    """운영 기본 예산(0.5초) · 6 프로세스 동시 접수 · 잠금 보유 프로세스가 무작위로 DB 를 막음 →
    유실 0 · 중복 0 · 프로세스 안 순서 0 위반 · 선후 관계(A 반환 뒤 B 시작) 순서 0 위반 · 접수=커밋 대조."""
    monkeypatch.delenv("ORCA_HOOK_DB_TIMEOUT", raising=False)
    m, db = _m(), _db(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "ORCA_HOOK_DB_TIMEOUT"}
    stop = tmp_path / "stop"
    ready = tmp_path / "ready"
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(db), str(stop), str(ready)], creationflags=NOWIN, env=env)
    W, N = 6, 25
    outs = [tmp_path / f"w{w}.json" for w in range(W)]
    t_start = time.perf_counter()
    procs = [subprocess.Popen([sys.executable, "-c", WRITER, str(LIB), str(db), str(w), str(N), str(outs[w]), str(ready)],
                              creationflags=NOWIN, env=env) for w in range(W)]
    depth = 0
    while any(p.poll() is None for p in procs):
        st = m.spool_stats(db)
        depth = max(depth, st["ordered"] + st["intake"] + st["inflight"])
        time.sleep(0.05)
    stop.write_text("1")
    holder.wait(timeout=30)
    assert all(p.returncode == 0 for p in procs)
    res = {w: json.loads(outs[w].read_text()) for w in range(W)}
    flat = [(w, *r) for w in res for r in res[w]]
    acc = [x for x in flat if x[4].startswith("ok") or x[4] == "spooled"]
    assert len(acc) == W * N, [x[4] for x in flat if x not in acc]
    acked_at_call = sum(1 for x in flat if x[4].startswith("ok"))
    dr = m.spool_drain(db, budget=30)
    assert dr["status"] in ("drained", "empty"), dr
    rows = _rows(db)
    assert len(rows) == W * N and len(set(rows)) == W * N                       # 유실 0 · 중복 0
    pos = {r: k for k, r in enumerate(rows)}
    for w in range(W):                                                           # 프로세스 안 FIFO
        assert [i for (ww, i) in rows if ww == w] == list(range(N))
    viol = 0
    for a in flat:                                                               # 선후 관계 순서
        for b in flat:
            if a[3] < b[2] and pos[(a[0], a[1])] > pos[(b[0], b[1])]:
                viol += 1
    assert viol == 0
    st = m.spool_stats(db)
    assert st["failed"] == st["held"] == st["ordered"] == st["intake"] == st["inflight"] == 0
    lat = sorted(x[5] for x in flat)
    metrics = {"writers": W, "per_writer": N, "accepted": len(acc), "acked_at_call": acked_at_call,
               "spooled_at_call": len(acc) - acked_at_call, "committed": len(rows), "dup": 0, "order_violations": viol,
               "lat_p50_ms": round(lat[len(lat) // 2] * 1000, 1), "lat_p95_ms": round(lat[int(len(lat) * 0.95)] * 1000, 1),
               "lat_max_ms": round(lat[-1] * 1000, 1), "max_queue_depth": depth, "drain": dr["status"],
               "drain_applied": dr["applied"], "wall_sec": round(time.perf_counter() - t_start, 1)}
    out = os.environ.get("ORCH_FIFO_METRICS")
    if out:
        Path(out).write_text(json.dumps(metrics, ensure_ascii=False), encoding="utf-8")
    assert metrics["spooled_at_call"] > 0                                      # 경합 경로를 실제로 거쳤는지 (거치지 않은 통과 X)
    assert metrics["lat_max_ms"] < 1500                                          # 응답 예산(0.5초)+fsync 여유 안


def test_writer_killed_midway_prefix_no_dup_lock_released(tmp_path, monkeypatch):
    """writer 강제 종료 → 남은 기록 = 0..k 연속 앞부분 (빈칸·중복 0) · 커널 잠금 자동 해제로 다음 writer 진행."""
    monkeypatch.delenv("ORCA_HOOK_DB_TIMEOUT", raising=False)
    m, db = _m(), _db(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "ORCA_HOOK_DB_TIMEOUT"}
    stop = tmp_path / "stop"
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(db), str(stop)], creationflags=NOWIN, env=env)
    p = subprocess.Popen([sys.executable, "-c", WRITER, str(LIB), str(db), "0", "400", str(tmp_path / "w0.json")],
                         creationflags=NOWIN, env=env)
    time.sleep(2.5)
    p.kill()
    p.wait(timeout=30)
    stop.write_text("1")
    holder.wait(timeout=30)
    assert m.bounded_insert(db, "t", _op(1, 0), budget=2.0, setup=SETUP, stream="fifo").startswith(("ok", "spooled"))
    assert m.spool_drain(db, budget=30)["status"] in ("drained", "empty")
    got = [i for (w, i) in _rows(db) if w == 0]
    assert got and got == list(range(len(got)))
    assert _rows(db)[-1] == (1, 0)                       # 죽은 writer 뒤 접수는 그 뒤 순서


DRAINER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import state_db as m
m.spool_drain(sys.argv[2], budget=60)
"""


def test_consumer_killed_midway_replay_exactly_once_in_order(tmp_path):
    m, db = _m(), _db(tmp_path)
    h = _hold(db)
    for i in range(300):
        assert m.bounded_insert(db, "t", _op(1, i), budget=0.05, setup=SETUP, stream="fifo") == "spooled"
    h.rollback()
    h.close()
    p = subprocess.Popen([sys.executable, "-c", DRAINER, str(LIB), str(db)], creationflags=NOWIN)
    for _ in range(200):                                 # 일부 반영된 뒤 죽임
        time.sleep(0.02)
        if len(_rows(db)) >= 30:
            break
    p.kill()
    p.wait(timeout=30)
    mid = len(_rows(db))
    assert m.spool_drain(db, budget=60)["status"] in ("drained", "empty")
    assert _rows(db) == [(1, i) for i in range(300)], mid


def _poison_head_and_follower(m, db):
    h = _hold(db)
    assert m.bounded_insert(db, "t", [("INSERT INTO no_such_table (x) VALUES (?)", [1])], budget=0.2, stream="s1") == "spooled"
    assert m.bounded_insert(db, "t", _op(1, 2), budget=0.2, setup=SETUP, stream="s1") == "spooled"
    h.rollback()
    h.close()


def test_block_marker_failure_keeps_head_in_place_fail_closed(tmp_path, monkeypatch):
    """0bf5acf1 검토: 막힘 표시 쓰기 실패(ENOSPC 등) → 머리를 격리하지 않고 제자리 · 후속 선반영 0 · 표시가 되면 그때 격리·막힘."""
    m, db = _m(), _db(tmp_path)
    _poison_head_and_follower(m, db)
    real = m._block_stream
    monkeypatch.setattr(m, "_block_stream", lambda *a, **k: False)
    for _ in range(3):
        m.spool_drain(db, budget=3)
    st = m.spool_stats(db)
    assert _rows(db) == [] and st["failed"] == 0 and st["ordered"] == 2 and st["blocked"] == []
    monkeypatch.setattr(m, "_block_stream", real)
    m.spool_drain(db, budget=3)
    st = m.spool_stats(db)
    assert _rows(db) == [] and st["failed"] == 1 and st["blocked"] == ["s1"] and st["ordered"] == 1


def test_kill_after_marker_before_park_follower_waits(tmp_path):
    """표시를 쓴 직후(격리 전) 종료 재현: 표시만 있고 머리는 제자리 → 재시작 소비에서도 후속 반영 0."""
    m, db = _m(), _db(tmp_path)
    _poison_head_and_follower(m, db)
    d = m.spool_dir(db)
    head = sorted(p.name for p in d.iterdir() if p.name.startswith("o~s1~"))[0]
    assert m._block_stream(db, d, "s1", head, "시험: 표시 뒤 종료")
    m.spool_drain(db, budget=3)
    assert _rows(db) == [] and m.spool_stats(db)["ordered"] == 2


def test_stream_prep_failure_keeps_stream_contract(tmp_path, monkeypatch):
    """0bf5acf1 검토: 준비 예외가 일반 스풀(순서 없음)로 떨어지던 경로 → 흐름 유지한 순번 없는 접수 · 다음 소비에서 순서대로."""
    m, db = _m(), _db(tmp_path)
    real = m._pl_mod
    monkeypatch.setattr(m, "_pl_mod", lambda: (_ for _ in ()).throw(ImportError("x")))
    assert m.bounded_insert(db, "t", _op(1, 1), budget=0.5, setup=SETUP, stream="s1") == "spooled"
    assert m.spool_stats(db)["intake"] == 1 and m.spool_stats(db)["json"] == 0
    monkeypatch.setattr(m, "_pl_mod", real)
    assert m.bounded_insert(db, "t", _op(1, 2), budget=2.0, setup=SETUP, stream="s1").startswith("ok")
    assert _rows(db) == [(1, 1), (1, 2)]


def test_large_intake_backlog_writer_stays_in_budget_and_order(tmp_path, monkeypatch):
    """0bf5acf1 검토: 대량 순번 전 접수 + 느린 순번 기록(fsync)에서도 writer 는 예산 안 · 다 못 매기면 자기도 접수(앞지르기 X) · 최종 순서 보존."""
    m, db = _m(), _db(tmp_path)
    pl = m._pl_mod()
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    fd = pl.try_lock(str(m._stream_lock(d, "s1")))
    try:
        for i in range(300):
            assert m.bounded_insert(db, "t", _op(1, i), budget=0.05, setup=SETUP, stream="s1") == "spooled"
    finally:
        pl.release(fd)
    real = m._next_seq
    monkeypatch.setattr(m, "_next_seq", lambda *a, **k: (time.sleep(0.004), real(*a, **k))[1])
    lat = []
    for i in range(300, 305):
        t0 = time.perf_counter()
        r = m.bounded_insert(db, "t", _op(1, i), budget=0.5, setup=SETUP, stream="s1")
        lat.append(time.perf_counter() - t0)
        assert r in ("spooled",) or r.startswith("ok"), r
    assert max(lat) < 0.9, lat                                  # 예산 0.5초 + 마지막 fsync·이름 교체 여유
    monkeypatch.setattr(m, "_next_seq", real)
    assert m.spool_drain(db, budget=60)["status"] in ("drained", "empty")
    assert _rows(db) == [(1, i) for i in range(305)]
