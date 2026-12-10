"""476974b7·R375-DB-MIGRATION: orca.db 구조 변경 — 동시 첫 실행·중간 실패·재실행·기존 행 보존 (임시 DB 만)."""
import importlib.util
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
COLS = {"state": [("session_summary", "updated_at"), ("problem_solutions", "hit_count"), ("tasks", "approval_state"), ("tasks", "approved_by")],
        "promote": [("problem_solutions", "hit_count"), ("problem_solutions", "last_hit_ts")],
        "adaptive": [("problem_solutions", "experience_type")],
        "approval": [("tasks", "approval_state"), ("tasks", "approved_by")]}
RUN = r"""
import importlib.util as u, sys, time, pathlib, sqlite3
S, db, kind, go = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3], float(sys.argv[4])
sys.path.insert(0, str(S / "lib"))
def load(rel):
    s = u.spec_from_file_location("m", S / rel); m = u.module_from_spec(s); s.loader.exec_module(m); return m
import state_db
state_db.get_db_path = lambda: db
if kind == "state": f = state_db.init_schema
elif kind == "promote":
    m = load("promote-solutions.py")
    def f():
        c = sqlite3.connect(str(db), timeout=30); m.ensure_columns(c); c.commit(); c.close()
elif kind == "adaptive": m = load("adaptive-schema-migrate.py"); m.DB = str(db); f = m.main
else: m = load("migrate-approval-gate.py"); f = m.migrate
while time.time() < go: pass
f()
"""


def _argv(db, kind, go="0"):
    return [sys.executable, "-X", "utf8", "-c", RUN, str(SCRIPTS), str(db), kind, go]


def _has(db, t, col):
    c = sqlite3.connect(db)
    try:
        return col in [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
    finally:
        c.close()


def _old_db(tmp_path, kind):
    """지금 구조를 만든 뒤 해당 열을 떼어 옛 구조로 — 행 1개 보존 확인용."""
    db = tmp_path / "orca.db"
    subprocess.run(_argv(db, "state"), check=True, capture_output=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE IF NOT EXISTS recurrence_events (id INTEGER PRIMARY KEY, root_cause TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS recurrence_rules (rule_id TEXT PRIMARY KEY)")
    for t, col in COLS[kind]:
        for (ix,) in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql LIKE ?", (t, f"%{col}%")).fetchall():
            c.execute(f"DROP INDEX {ix}")
        if col in [r[1] for r in c.execute(f"PRAGMA table_info({t})")]:
            c.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    c.execute("INSERT INTO conversations(session_id, content) VALUES('keep', 'x')")
    c.commit()
    c.close()
    return db


@pytest.mark.parametrize("kind", sorted(COLS))
def test_concurrent_first_open_of_old_db_never_fails(tmp_path, kind):
    db = _old_db(tmp_path, kind)
    go = str(time.time() + 2.5)
    ps = [subprocess.Popen(_argv(db, kind, go), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(6)]
    errs = [p.communicate(timeout=90)[1].decode("utf-8", "replace")[-200:] for p in ps]
    assert [p.returncode for p in ps] == [0] * 6, errs
    assert all(_has(db, t, col) for t, col in COLS[kind])
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM conversations WHERE session_id='keep'").fetchone()[0] == 1
    c.close()


def _state_db():
    spec = importlib.util.spec_from_file_location("sdb_mig", SCRIPTS / "lib" / "state_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_failure_in_the_middle_rolls_back_everything(tmp_path, monkeypatch):
    """중간 실패 = 앞 문장까지 전부 되돌림 (종전 executescript 는 앞 문장이 이미 확정됨) · 다시 실행하면 완성."""
    m = _state_db()
    db = tmp_path / "new.db"
    monkeypatch.setattr(m, "get_db_path", lambda: db)
    real = m.run_ddl

    def half(conn, script):
        real(conn, script)
        if "CREATE TABLE IF NOT EXISTS workers" in script:
            raise RuntimeError("중간 실패")
    monkeypatch.setattr(m, "run_ddl", half)
    with pytest.raises(RuntimeError):
        m.init_schema()
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 0
    c.close()
    monkeypatch.setattr(m, "run_ddl", real)
    m.init_schema()
    m.init_schema()                                                            # 재실행 안전
    assert _has(db, "tasks", "approval_state") and _has(db, "workers", "worker_id")


def test_run_ddl_keeps_transaction_and_handles_comments_and_triggers(tmp_path):
    m = _state_db()
    c = sqlite3.connect(tmp_path / "t.db")
    c.execute("BEGIN IMMEDIATE")
    m.run_ddl(c, "-- 설명; 세미콜론\nCREATE TABLE a (x TEXT DEFAULT ';');\nCREATE TRIGGER tr AFTER INSERT ON a BEGIN\n  UPDATE a SET x = 'y';\nEND;\nCREATE TABLE b (y);")
    assert c.in_transaction
    c.rollback()
    assert c.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0


def test_version_history_grows_only_on_real_change(tmp_path):
    """아무것도 안 바꾼 실행이 판 번호를 올리지 않음."""
    db = _old_db(tmp_path, "adaptive")

    def ver():
        c = sqlite3.connect(db)
        try:
            return c.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
        finally:
            c.close()
    a = ver()
    subprocess.run(_argv(db, "adaptive"), check=True, capture_output=True)
    b = ver()
    subprocess.run(_argv(db, "adaptive"), check=True, capture_output=True)
    assert (b, ver()) == (a + 1, a + 1)


def _nightly(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("nightly_t", SCRIPTS / "nightly-optimize.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    st = tmp_path / ".claude" / "state"
    (st / "sub").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DB", st / "orca.db")
    monkeypatch.setattr(m, "LOG", tmp_path / "n.log")
    return m, st


def test_nightly_backup_includes_unflushed_rows_for_every_db(tmp_path, monkeypatch):
    """파일 복사 백업은 WAL 의 최근 기록을 놓쳤다 → 온라인 백업 · 상태 폴더의 DB 전부 · 30일 지난 것만 정리 · 남의 파일 보존 · 하나가 깨져도 나머지는 백업."""
    m, st = _nightly(tmp_path, monkeypatch)
    live = []
    for name in ("orca.db", "other.db", "sub/deep.db"):
        c = sqlite3.connect(st / name)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("CREATE TABLE t(x)")
        c.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(100)])
        c.commit()
        live.append(c)                                                         # 열린 채로 = 최근 기록이 WAL 에만 있음
    from datetime import datetime, timedelta
    day = lambda n: (datetime.now() - timedelta(days=n)).strftime("%Y%m%d")
    for n in (1, 5, 29, 31, 400):
        (st / f"orca.db.bak.{day(n)}").write_bytes(b"old")
    (st / "orca.db.bak.mine").write_bytes(b"keep")
    m.backup_db()
    for name in ("orca.db", "other.db", "sub/deep.db"):
        baks = sorted((st / name).parent.glob(Path(name).name + ".bak.2*"))
        c = sqlite3.connect(baks[-1])
        assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 100, name
        c.close()
    assert {p.name[12:] for p in st.glob("orca.db.bak.*")} == {day(0), day(1), day(5), day(29), "mine"}
    assert not list(st.rglob("*.part"))
    (st / "bad.db").write_bytes(b"not a database, just text" * 100)
    for p in st.glob("other.db.bak.*"):
        p.unlink()
    with pytest.raises(RuntimeError, match="bad.db"):
        m.backup_db()
    assert list(st.glob("other.db.bak.*")) and not list(st.glob("bad.db.bak.*"))
    for c in live:
        c.close()


def test_nightly_runs_when_log_is_locked_and_never_erases_text_by_default(tmp_path, monkeypatch, capsys):
    """로그 파일이 잠겨도 끝까지 돌고(종전 41회 전부 실패) · 대화 본문 삭제는 켰을 때만 · 켜도 오늘 백업이 없으면 안 함."""
    m, st = _nightly(tmp_path, monkeypatch)
    (tmp_path / "n.log").mkdir()                                               # 열 수 없는 로그
    c = sqlite3.connect(st / "orca.db")
    c.execute("CREATE TABLE conversations(ts TEXT, content TEXT, tokens INTEGER)")
    c.execute("INSERT INTO conversations VALUES('2020-01-01 00:00:00', '본문', 3)")
    c.commit()
    c.close()

    def text():
        c = sqlite3.connect(st / "orca.db")
        try:
            return c.execute("SELECT content FROM conversations").fetchone()[0]
        finally:
            c.close()
    monkeypatch.delenv("ORCH_COMPRESS_CONVERSATIONS", raising=False)
    assert m.main() == 0 and "done (실패 0)" in capsys.readouterr().out and text() == "본문"
    monkeypatch.setenv("ORCH_COMPRESS_CONVERSATIONS", "1")
    for p in st.glob("orca.db.bak.*"):
        p.unlink()
    m.compress_conversations()
    assert text() == "본문"
    assert m.main() == 0 and text() == "(compressed)"


def test_artifact_refresh_is_off_by_default(monkeypatch):
    """12-10 사용자 결정: 문서에 고정 문구를 덧붙이고 날짜만 새로 찍는 작업은 켰을 때만."""
    spec = importlib.util.spec_from_file_location("dar_t", SCRIPTS / "daily-artifact-refresh.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    called = []
    monkeypatch.setattr(m, "scan_overdue", lambda: called.append(1) or [])
    monkeypatch.setattr(m, "log", lambda *a: None)
    monkeypatch.delenv("ORCH_ARTIFACT_REFRESH", raising=False)
    assert m.main() == 0 and not called
    monkeypatch.setenv("ORCH_ARTIFACT_REFRESH", "1")
    assert m.main() == 0 and called


def test_backup_during_writes_restores_schema_rows_and_integrity(tmp_path, monkeypatch):
    """a69ed4f8: 쓰는 중에 떠도 복원본이 온전 — 구조·색인 같음 · 한 시점의 행(묶음 단위로 끊김 없음) · 무결성 ok · 다시 쓸 수 있음."""
    import threading
    m, st = _nightly(tmp_path, monkeypatch)
    src = st / "orca.db"
    c = sqlite3.connect(src)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t(batch INTEGER, n INTEGER)")
    c.execute("CREATE INDEX ix ON t(batch)")
    c.commit()
    c.close()
    stop = threading.Event()

    def write():
        w = sqlite3.connect(src, timeout=30)
        b = 0
        while not stop.is_set() and b < 3000:
            w.executemany("INSERT INTO t VALUES(?, ?)", [(b, i) for i in range(10)])
            w.commit()
            b += 1
        w.close()
    th = threading.Thread(target=write)
    th.start()
    try:
        time.sleep(0.2)
        assert m.backup_one(src, "20990101")
    finally:
        stop.set()
        th.join()
    back = tmp_path / "restored.db"
    back.write_bytes((st / "orca.db.bak.20990101").read_bytes())              # 복원 = 백업 파일 하나만 옮겨 열기
    r = sqlite3.connect(back)
    assert r.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    schema = "SELECT name, sql FROM sqlite_master ORDER BY name"
    o = sqlite3.connect(src)
    assert r.execute(schema).fetchall() == o.execute(schema).fetchall()
    assert r.execute("SELECT COUNT(*) FROM t").fetchone()[0] > 0
    assert r.execute("SELECT COUNT(*) FROM (SELECT batch FROM t GROUP BY batch HAVING COUNT(*) != 10)").fetchone()[0] == 0
    r.execute("INSERT INTO t VALUES(-1, 0)")
    r.commit()
    r.close()
    o.close()


def test_failed_backup_keeps_previous_good_one(tmp_path, monkeypatch):
    """오늘 백업이 실패하면 이전 정상 백업은 오래됐어도 지우지 않음."""
    m, st = _nightly(tmp_path, monkeypatch)
    (st / "orca.db").write_bytes(b"broken " * 500)
    old = st / "orca.db.bak.20200101"
    old.write_bytes(b"good old")
    with pytest.raises(RuntimeError):
        m.backup_db()
    assert old.read_bytes() == b"good old" and [p.name for p in st.glob("orca.db.bak.*")] == [old.name]
