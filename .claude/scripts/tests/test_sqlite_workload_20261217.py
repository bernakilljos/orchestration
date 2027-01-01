"""R375 d117a882 — SQLite 부하: 읽기 함수의 쓰기 잠금 제거 · 바뀐 세션만 재집계 · 백업 없는 VACUUM 금지."""
import importlib.util
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

S = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(S / "lib"))
import state_db  # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_t", S / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── 읽기 함수 ────────────────────────────────────────────────
@pytest.fixture
def orca(tmp_path, monkeypatch):
    db = tmp_path / "orca.db"
    monkeypatch.setattr(state_db, "get_db_path", lambda: db)
    with sqlite3.connect(str(db)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE workers(worker_id TEXT, ai_type TEXT, pid INT, status TEXT, last_heartbeat INT, quota_backoff_until INT, quota_retry_count INT, started_at INT)")
        c.execute("CREATE TABLE budget(id INT, breaker_tripped INT, daily_limit_usd REAL)")
        c.execute("CREATE TABLE session(id INT, claude_heartbeat INT)")
        c.execute("CREATE TABLE metrics(task_id TEXT, ai TEXT, success INT, error_class TEXT, tokens_in INT, tokens_out INT, cost_usd REAL, latency_ms INT, cache_hit INT, recorded_at INT)")
        now = int(time.time())
        c.execute("INSERT INTO workers VALUES('w1','codex',1,'idle',?,0,0,0)", (now,))
        c.execute("INSERT INTO budget VALUES(1,1,5)")
        c.execute("INSERT INTO session VALUES(1,?)", (now,))
        c.execute("INSERT INTO metrics VALUES('t','claude',1,NULL,10,20,0.5,100,1,?)", (now,))
    c.close()
    return db


READS = [("get_live_workers", (), lambda r: r[0]["worker_id"] == "w1"),
         ("get_metrics_summary", (), lambda r: r["claude"]["tokens_out"] == 20),
         ("is_breaker_tripped", (), lambda r: r is True),
         ("is_claude_alive", (), lambda r: r is True),
         ("get_all_registered_workers_raw", (), lambda r: len(r) == 1),
         ("get_workers_by_status", ("idle",), lambda r: len(r) == 1)]


@pytest.mark.parametrize("name,args,ok", READS, ids=[r[0] for r in READS])
def test_reads_do_not_need_the_write_lock(orca, name, args, ok):
    """다른 쪽이 쓰는 중이어도 읽기는 된다 (종전: BEGIN IMMEDIATE → 5초 뒤 database is locked)."""
    w = sqlite3.connect(str(orca), isolation_level=None)
    w.execute("BEGIN IMMEDIATE")
    try:
        assert ok(getattr(state_db, name)(*args))
    finally:
        w.execute("ROLLBACK")
        w.close()


def test_read_tx_is_one_snapshot_and_refuses_writes(orca):
    with state_db.read_tx() as c:
        assert c.execute("SELECT COUNT(*) FROM workers").fetchone()[0] == 1
        with state_db.tx() as w:      # 읽는 동안 다른 연결의 쓰기가 막히지 않는다
            w.execute("INSERT INTO workers(worker_id) VALUES('w2')")
        assert c.execute("SELECT COUNT(*) FROM workers").fetchone()[0] == 1   # 같은 시점
        with pytest.raises(sqlite3.OperationalError):
            c.execute("DELETE FROM workers")
    with state_db.read_tx() as c:
        assert c.execute("SELECT COUNT(*) FROM workers").fetchone()[0] == 2


# ── 세션 이력 재집계 ─────────────────────────────────────────
@pytest.fixture
def hist(tmp_path, monkeypatch):
    m = _load("session-history-db")
    root = tmp_path / "projects"
    (root / "p").mkdir(parents=True)
    monkeypatch.setattr(m, "DB_PATH", tmp_path / "sessions.db")
    monkeypatch.setattr(m, "PROJECTS_DIRS", [root])
    return m, root / "p"


def _asst(sid, u, ts, tool=None, out=5):
    c = [{"type": "tool_use", "id": tool, "name": "Bash", "input": {}}] if tool else [{"type": "text", "text": "a"}]
    return {"type": "assistant", "sessionId": sid, "uuid": u, "timestamp": f"2026-12-17T00:{ts:02d}:00Z", "cwd": "x",
            "message": {"model": "m", "usage": {"input_tokens": 1, "output_tokens": out}, "content": c}}


def _result(sid, tool, err=False):
    return {"type": "user", "sessionId": sid, "uuid": "r" + tool, "timestamp": "2026-12-17T00:30:00Z", "cwd": "x",
            "message": {"content": [{"type": "tool_result", "tool_use_id": tool, "is_error": err, "content": "z"}]}}


def _add(p, *recs):
    with p.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in recs)


def _ingest(m, root, full=False):
    c = m.connect()
    for f in sorted(root.rglob("*.jsonl")):
        m.ingest_file(c, f)
    n = m.rollup(c, full=full) if full else m.rollup(c)
    rows = {r["session_id"]: {k: r[k] for k in r.keys() if k != "updated_at"} for r in c.execute("SELECT * FROM sessions")}
    c.close()
    return n, rows


def _same_as_full(m, root, rows):
    assert _ingest(m, root, full=True)[1] == rows


def test_only_changed_sessions_are_recounted(hist):
    m, p = hist
    for i in range(5):
        _add(p / f"s{i}.jsonl", _asst(f"s{i}", f"u{i}", 1))
    assert _ingest(m, p)[0] == 5                      # 처음 = 전체
    assert _ingest(m, p)[0] == 0                      # 바뀐 것 없음 = 0 (종전 5)
    _add(p / "s2.jsonl", _asst("s2", "u2b", 2, out=7))
    n, rows = _ingest(m, p)
    assert n == 1 and rows["s2"]["n_turns"] == 2 and rows["s2"]["out_tokens"] == 12
    _same_as_full(m, p, rows)


def test_late_result_and_moved_rows_recount_the_owner_session(hist):
    """도구 결과가 다른 세션 기록에 나타나거나 같은 uuid 가 다른 세션으로 옮겨가면 원래 세션도 다시 센다."""
    m, p = hist
    _add(p / "a.jsonl", _asst("a", "u1", 1, tool="t1"), _asst("a", "u2", 2, tool="t2"))
    _add(p / "b.jsonl", _asst("b", "u9", 1))
    _, rows = _ingest(m, p)
    assert rows["a"]["end_reason"] == "도구응답없음"
    _add(p / "b.jsonl", _result("b", "t1", err=True), _result("b", "t2"), _asst("b", "u1", 1))
    n, rows = _ingest(m, p)
    assert n == 2 and rows["a"]["n_tool_err"] == 1 and rows["a"]["n_turns"] == 1 and rows["a"]["end_reason"] == "정상종료추정"
    _same_as_full(m, p, rows)


def test_exit_marker_without_session_id_and_deleted_file_are_noticed(hist):
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _asst("a", "u1", 1, tool="t1"))
    assert _ingest(m, p)[1]["a"]["end_reason"] == "도구응답없음"
    _add(f, {"type": "cost-state"})
    _, rows = _ingest(m, p)
    assert rows["a"]["end_reason"] == "사용자종료(도구중)"
    _same_as_full(m, p, rows)
    f.unlink()
    _, rows = _ingest(m, p)
    assert rows["a"]["end_reason"] == "도구응답없음"
    _same_as_full(m, p, rows)


def test_crash_between_ingest_and_rollup_is_resumed(hist):
    m, p = hist
    _add(p / "a.jsonl", _asst("a", "u1", 1))
    _ingest(m, p)
    _add(p / "a.jsonl", _asst("a", "u2", 2))
    c = m.connect()
    m.ingest_file(c, p / "a.jsonl")
    c.close()                                         # 집계 전에 끝남
    n, rows = _ingest(m, p)                           # 새 줄은 없지만 표시가 남아 있다
    assert n == 1 and rows["a"]["n_turns"] == 2


@pytest.mark.parametrize("cut", ["half", "inside_korean", "no_newline"])
def test_line_read_while_being_written_is_kept(hist, cut):
    """12-30: 쓰는 도중인 마지막 줄을 읽은 것으로 쳐서, 줄이 완성돼도 그 기록이 영영 빠졌다."""
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _asst("a", "u1", 1))
    rec = _asst("a", "u2", 2)
    rec["message"]["content"][0]["text"] = "한글 답"
    line = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
    at = {"half": len(line) // 2, "inside_korean": line.index("글".encode("utf-8")) + 1, "no_newline": len(line) - 1}[cut]
    with f.open("ab") as w:
        w.write(line[:at])
    _ingest(m, p)
    with f.open("ab") as w:
        w.write(line[at:])
    _add(f, _asst("a", "u3", 3))
    _, rows = _ingest(m, p)
    assert rows["a"]["n_turns"] == 3
    _same_as_full(m, p, rows)


def test_broken_finished_line_does_not_stop_reading(hist):
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _asst("a", "u1", 1))
    with f.open("ab") as w:
        w.write(b'{"type": "assist\n\n')
    _add(f, _asst("a", "u2", 2))
    _, rows = _ingest(m, p)
    assert rows["a"]["n_turns"] == 2


def _hook(sid, i, name="Stop"):
    return {"type": "attachment", "sessionId": sid, "timestamp": f"2026-12-17T01:00:{i:02d}Z", "cwd": "x",
            "attachment": {"type": "hook_success", "hookName": name}}


def _hooks(m):
    c = m.connect()
    try:
        return c.execute("SELECT COUNT(*) FROM hook_events").fetchone()[0]
    finally:
        c.close()


def test_position_left_inside_a_line_by_old_version_is_recovered(hist):
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _asst("a", "u1", 1), _hook("a", 1))
    line = json.dumps(_asst("a", "u2", 2)) + "\n"
    with f.open("a", encoding="utf-8") as w:
        w.write(line[:40])
    _ingest(m, p)
    c = m.connect()
    c.execute("UPDATE ingest_state SET offset=size")      # 옛 판이 남기던 값
    c.commit()
    c.close()
    with f.open("a", encoding="utf-8") as w:
        w.write(line[40:])
    _, rows = _ingest(m, p)
    assert rows["a"]["n_turns"] == 2 and _hooks(m) == 1


def test_new_hook_equal_to_an_earlier_one_is_kept_after_an_old_position(hist):
    """줄 가운데 위치에서 다시 읽을 때, 앞에 값이 같은 훅 기록이 있으면 아직 저장하지 않은 줄을 이미 있는 것으로 봤다."""
    m, root = hist
    f = root / "s.jsonl"
    same = _hook("s", 1)
    _add(f, same)
    _ingest(m, root)
    before = _hooks(m)
    c = m.connect()
    c.execute("UPDATE ingest_state SET offset=offset+20, size=size+20")      # 옛 판: 다음 줄의 앞부분까지 읽은 것으로 침
    c.commit()
    c.close()
    _add(f, same)
    _ingest(m, root)
    assert before == 1 and _hooks(m) == 2


def test_reading_from_the_start_again_does_not_double_hooks(hist):
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _asst("a", "u1", 1), _hook("a", 1), _hook("a", 1), _hook("a", 2), _hook("a", 3))      # 같은 값 2번은 실제로 2번 돈 것
    _ingest(m, p)
    c = m.connect()
    m.ingest_file(c, f, force=True)
    c.close()
    assert _hooks(m) == 4
    f.write_text("", encoding="utf-8")
    _add(f, _asst("a", "u1", 1), _hook("a", 1), _hook("a", 1))      # 줄어든 파일
    _ingest(m, p)
    assert _hooks(m) == 4


def test_non_object_line_does_not_skip_the_file(hist):
    m, p = hist
    f = p / "a.jsonl"
    f.write_text('5\n[1]\n"x"\n', encoding="utf-8")
    _add(f, _asst("a", "u1", 1))
    assert _ingest(m, p)[1]["a"]["n_turns"] == 1


def test_failure_in_the_middle_leaves_nothing(hist, monkeypatch):
    m, p = hist
    f = p / "a.jsonl"
    _add(f, _hook("a", 1), {"type": "queue-operation", "sessionId": "a", "timestamp": "t", "content": "말"})
    c = m.connect()
    with monkeypatch.context() as mp:
        mp.setattr(m, "brief", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            m.ingest_file(c, f)
    c.commit()                                        # 다음 파일의 확정
    c.close()
    assert _hooks(m) == 0
    _ingest(m, p)
    assert _hooks(m) == 1


def test_two_readers_at_once_store_hooks_once(hist):
    import threading
    m, p = hist
    f = p / "a.jsonl"
    _add(f, *[_hook("a", i % 60, f"h{i}") for i in range(1500)])
    m.connect().close()
    go, errs = threading.Barrier(2), []

    def work():
        c = m.connect()
        try:
            go.wait()
            m.ingest_file(c, f)
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            c.close()
    ts = [threading.Thread(target=work) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and _hooks(m) == 1500


def test_rule_version_change_recounts_everything(hist, monkeypatch):
    m, p = hist
    for i in range(3):
        _add(p / f"s{i}.jsonl", _asst(f"s{i}", f"u{i}", 1))
    _ingest(m, p)
    monkeypatch.setattr(m, "ROLLUP_VERSION", m.ROLLUP_VERSION + 1)
    assert _ingest(m, p)[0] == 3


def test_rollup_failure_keeps_the_marks(hist, monkeypatch):
    m, p = hist
    _add(p / "a.jsonl", _asst("a", "u1", 1))
    _ingest(m, p)
    _add(p / "a.jsonl", _asst("a", "u2", 2))
    with monkeypatch.context() as mp:
        mp.setattr(m, "parse_ts", lambda s: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            _ingest(m, p)
    assert _ingest(m, p)[1]["a"]["n_turns"] == 2


# ── 유지보수 ─────────────────────────────────────────────────
def test_nightly_does_not_vacuum_without_todays_backup(tmp_path, monkeypatch):
    m = _load("nightly-optimize")
    db = tmp_path / "state" / "orca.db"
    db.parent.mkdir()
    with sqlite3.connect(str(db)) as c:
        c.execute("CREATE TABLE a(x)")
        c.executemany("INSERT INTO a VALUES(?)", [("y" * 500,)] * 500)
        c.execute("DELETE FROM a")
    c.close()
    logs = []
    monkeypatch.setattr(m, "DB", db)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "log", logs.append)
    size = db.stat().st_size
    with monkeypatch.context() as mp:
        mp.setattr(m, "backup_one", lambda s, d: False)
        assert m.main() == 1
    assert db.stat().st_size == size and any("VACUUM 안 함" in x for x in logs)
    assert m.main() == 0 and db.stat().st_size < size


def test_ten_minute_loop_vacuums_only_when_space_can_be_reclaimed(tmp_path, monkeypatch):
    m = _load("orca-10min-loop")
    db = tmp_path / "o.db"
    with sqlite3.connect(str(db)) as c:
        c.execute("CREATE TABLE a(x)")
        c.executemany("INSERT INTO a VALUES(?)", [("y" * 500,)] * 500)
    c.close()
    logs = []
    monkeypatch.setattr(m, "DB_PATH", db)
    monkeypatch.setattr(m, "log_msg", lambda x, *a: logs.append(x))
    before = db.read_bytes()
    assert m.optimize_orca_db() is True and db.read_bytes() == before and "건너뜀" in logs[-1]
    with sqlite3.connect(str(db)) as c:
        c.execute("DELETE FROM a")
    c.close()
    assert m.optimize_orca_db() is True and db.stat().st_size < len(before) and logs[-1] == "DB VACUUM: OK"


def test_one_time_backup_folder_is_not_backed_up_again(tmp_path, monkeypatch):
    """2027-01-01: 작업 전에 떠 둔 backup-<작업>-<날짜> 폴더의 DB(69MB)를 야간 백업이 매일 다시 복사했다 · 다른 하위 폴더 DB 는 그대로 백업한다."""
    m = _load("nightly-optimize")
    monkeypatch.setattr(m, "DB", tmp_path / "orca.db")
    for rel in ("orca.db", "improvement/improvement.db", "backup-75d0096b-20261230/orca-before.db", "backup-note.db"):
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_bytes(b"x")
    assert sorted(p.relative_to(tmp_path).as_posix() for p in m._state_dbs()) == ["backup-note.db", "improvement/improvement.db", "orca.db"]


def test_old_backup_sidecar_shm_wal_removed_with_backup(tmp_path, monkeypatch):
    """12-26 결함 점검 #14: 백업 검사로 생긴 <날짜>-shm·-wal 짝 파일은 날짜가 8자리가 아니라 영구히 남았다(14개 실물).
    NO_SRC 로 옛 판 역검증."""
    import os
    src_path = os.environ.get("NO_SRC")
    if src_path:
        spec = importlib.util.spec_from_file_location("no_old_t", src_path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    else:
        m = _load("nightly-optimize")
    monkeypatch.setattr(m, "log", lambda *_a: None)
    db = tmp_path / "orca.db"
    with sqlite3.connect(str(db)) as c:
        c.execute("CREATE TABLE a(x)")
    c.close()
    for suf in ("", "-shm", "-wal"):
        (tmp_path / f"orca.db.bak.20000101{suf}").write_bytes(b"x")
    keep = tmp_path / "orca.db.bak.20000101-note"
    keep.write_bytes(b"x")
    assert m.backup_one(db, "20990101")
    left = sorted(p.name for p in tmp_path.glob("orca.db.bak.2000*"))
    assert left == [keep.name]
