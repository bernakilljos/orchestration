# -*- coding: utf-8 -*-
"""R375 2026-12-18 보완 지시 «영속적 인수인계(Durable Execution)» 잔여 3건 표적 시험 (임시 폴더만 · 운영 DB·실제 큐 쓰기 없음).

1. auto-dispatch  파일 성공·DB 실패 조정 (파일만 남은 고아 · DB 만 남은 고아)
2. lib/task_state lease 만료·재claim 뒤 옛 worker 의 늦은 completed/failed 가 새 소유자 결과를 덮지 못함 (fencing)
3. session-snapshot-save  부분 쓰기·손상 파일에서도 원본 보존 · 로드 측 안전 실패
"""
import importlib.util
import sqlite3
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def _load(name, rel):
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(SCRIPTS / "lib"))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _mkdb(path):
    c = sqlite3.connect(str(path))
    c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, ai_assigned TEXT, worker_id TEXT, "
              "status TEXT NOT NULL, locked_at INTEGER, locked_until INTEGER, created_at INTEGER NOT NULL, "
              "completed_at INTEGER, retry_count INTEGER DEFAULT 0)")
    c.commit()
    c.close()


def _q(db, sql, *a):
    c = sqlite3.connect(str(db))
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


# ── 1. auto-dispatch 조정 ─────────────────────────────────────────────────────
def _ad(tmp_path, monkeypatch, db_ok=True):
    ad = _load("dur_ad", "auto-dispatch.py")
    db = tmp_path / "orca.db"
    _mkdb(db)
    monkeypatch.setattr(ad, "TASKS_DIR", tmp_path / "tasks")
    monkeypatch.setattr(ad, "GLOBAL_QUEUE", tmp_path / "orca")
    monkeypatch.setattr(ad, "STATE_DB", db)
    monkeypatch.setattr(ad, "classify", lambda m: {"ai": "codex", "task_type": "impl", "reason": "t"})
    return ad, db


def test_1_file_ok_db_fail_orphan_is_registered_on_resend(tmp_path, monkeypatch):
    ad, db = _ad(tmp_path, monkeypatch)
    real = ad._register_task
    monkeypatch.setattr(ad, "_register_task", lambda f, a: "")         # 첫 호출: DB 등록 실패 (파일은 이미 생성)
    r1 = ad.enqueue("고아 시험 본문")
    assert len(r1["task_files"]) == 1 and r1["task_ids"] == []
    assert _q(db, "SELECT COUNT(*) FROM tasks") == [(0,)]              # 파일만 남은 고아
    monkeypatch.setattr(ad, "_register_task", real)                    # DB 복구 뒤 같은 요청 재전송
    r2 = ad.enqueue("고아 시험 본문")
    assert r2["task_files"] == r1["task_files"] and r2["duplicate"] is True
    assert r2["task_ids"] == [Path(r1["task_files"][0]).stem]
    assert _q(db, "SELECT status FROM tasks") == [("pending",)]         # 한 행 · 중복 없음
    ad.enqueue("고아 시험 본문")
    assert _q(db, "SELECT COUNT(*) FROM tasks") == [(1,)]


def test_1_reconcile_registers_file_only_and_closes_db_only(tmp_path, monkeypatch):
    ad, db = _ad(tmp_path, monkeypatch)
    qd = tmp_path / "tasks"
    qd.mkdir()
    f = qd / "task-20261218-100000-codex-x-habc1234567.md"
    f.write_text("body", encoding="utf-8")                              # 파일만
    old = int(time.time()) - 3600
    ghost = qd / "task-20261218-090000-codex-ghost-h1111111111.md"      # DB 만 (파일 없음)
    c = sqlite3.connect(str(db))
    c.execute("INSERT INTO tasks(task_id,task_file,ai_assigned,status,created_at) VALUES (?,?,?,?,?)",
              (ghost.stem, str(ghost), "codex", "pending", old))
    recent = qd / "task-20261218-110000-codex-new-h2222222222.md"       # 방금 만든 행 · 파일 아직 없음 = 유예
    c.execute("INSERT INTO tasks(task_id,task_file,ai_assigned,status,created_at) VALUES (?,?,?,?,?)",
              (recent.stem, str(recent), "codex", "pending", int(time.time())))
    c.commit()
    c.close()
    out = ad.reconcile_queue(qd)
    assert out["registered"] == [f.stem] and out["closed"] == [ghost.stem]
    rows = dict(_q(db, "SELECT task_id, status FROM tasks"))
    assert rows[f.stem] == "pending" and rows[ghost.stem] == "failed" and rows[recent.stem] == "pending"
    assert ad.reconcile_queue(qd) == {"registered": [], "closed": []}   # 멱등


def test_1_reconcile_without_db_is_noop(tmp_path, monkeypatch):
    ad, _ = _ad(tmp_path, monkeypatch)
    monkeypatch.setattr(ad, "STATE_DB", tmp_path / "none.db")
    (tmp_path / "tasks").mkdir()
    assert ad.reconcile_queue(tmp_path / "tasks") == {"registered": [], "closed": []}
    assert not (tmp_path / "none.db").exists()


# ── 2. task_state fencing ─────────────────────────────────────────────────────
def _ts(tmp_path, monkeypatch):
    t = _load("dur_ts", "lib/task_state.py")
    db = tmp_path / "orca.db"
    _mkdb(db)
    c = sqlite3.connect(str(db))
    c.execute("INSERT INTO tasks(task_id,task_file,status,created_at) VALUES ('t','f','pending',1)")
    c.commit()
    c.close()
    monkeypatch.setattr(t, "DB", db)
    return t, db


def _expire(db):          # state_db.expire_stale_locks 와 같은 효과 (worker_id 비우고 pending · locked_at 은 남음)
    c = sqlite3.connect(str(db))
    c.execute("UPDATE tasks SET worker_id=NULL, status='pending' WHERE task_id='t' AND status='locked'")
    c.commit()
    c.close()


def test_2_same_worker_name_reclaim_old_late_completion_rejected(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    assert t.update("t", "locked", "codex-1")
    tok1 = _q(db, "SELECT locked_at FROM tasks")[0][0]
    _expire(db)                                                          # lease 만료 → 같은 슬롯 이름이 재claim
    assert t.update("t", "locked", "codex-1")
    tok2 = _q(db, "SELECT locked_at FROM tasks")[0][0]
    assert tok2 > tok1                                                   # 같은 초여도 엄격히 증가
    assert t.update("t", "completed", "codex-1", tok1) is False          # 옛 claim 의 늦은 완료 = 거부
    assert t.update("t", "failed", "codex-1", tok1) is False
    assert _q(db, "SELECT status FROM tasks") == [("locked",)]
    assert t.update("t", "completed", "codex-1", tok2) is True           # 현재 소유자 토큰은 성공


def test_2_other_worker_late_completion_rejected_and_state_kept(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    t.update("t", "locked", "codex-1")
    _expire(db)
    t.update("t", "locked", "codex-2")
    assert t.update("t", "completed", "codex-1") is False                # 기존 CAS (토큰 없이도)
    assert t.update("t", "completed", "codex-2") is True
    done_at = _q(db, "SELECT completed_at FROM tasks")[0][0]
    assert t.update("t", "failed", "codex-2") is False                   # 완료된 것을 되돌리지 않음
    assert _q(db, "SELECT status, completed_at FROM tasks") == [("completed", done_at)]


def test_2_legacy_calls_without_worker_still_work_but_do_not_undo_completed(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    assert t.update("t", "locked", "w") and t.update("t", "completed") is True      # 인자 없는 기존 호출 호환
    assert t.update("t", "failed") is False                                          # 늦은 legacy failed 가 완료를 덮지 않음
    assert _q(db, "SELECT status FROM tasks") == [("completed",)]


def test_2_cli_locked_prints_token_and_completed_accepts_it(tmp_path):
    """실제 CLI (CLAUDE_PROJECT_DIR 를 임시 폴더로 격리 — 운영 DB 미접촉)."""
    import os
    import subprocess
    proj = tmp_path / "proj"
    (proj / ".claude" / "state").mkdir(parents=True)
    db = proj / ".claude" / "state" / "orca.db"
    _mkdb(db)
    c = sqlite3.connect(str(db))
    c.execute("INSERT INTO tasks(task_id,task_file,status,created_at) VALUES ('t','f','pending',1)")
    c.commit()
    c.close()
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    cli = [sys.executable, str(SCRIPTS / "lib" / "task_state.py"), "update", "t"]
    tok = subprocess.run(cli + ["locked", "w1"], env=env, capture_output=True, text=True, timeout=60).stdout.strip()
    assert tok == str(_q(db, "SELECT locked_at FROM tasks")[0][0])
    subprocess.run(cli + ["completed", "w1", str(int(tok) - 1)], env=env, timeout=60)   # 틀린 토큰
    assert _q(db, "SELECT status FROM tasks") == [("locked",)]
    subprocess.run(cli + ["completed", "w1"], env=env, timeout=60)                      # 토큰 없는 기존 호출 호환
    assert _q(db, "SELECT status FROM tasks") == [("completed",)]


# ── 3. snapshot 원자 쓰기 ─────────────────────────────────────────────────────
def _snap(tmp_path, monkeypatch):
    m = _load("dur_snap", "session-snapshot-save.py")
    cache = tmp_path / "ctx"
    cache.mkdir()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "CACHE", cache)
    monkeypatch.setattr(m, "SNAPSHOT", cache / "session-snapshot.md")
    monkeypatch.setattr(m, "_run", lambda cmd: "false" if "rev-parse" in cmd else "")
    monkeypatch.setattr(m, "_other_status", lambda: "(시험)")
    return m, cache


def test_3_crash_mid_write_keeps_previous_snapshot(tmp_path, monkeypatch):
    m, cache = _snap(tmp_path, monkeypatch)
    m.main()
    snap = cache / "session-snapshot.md"
    before = snap.read_bytes()
    assert before.startswith("# 세션 스냅샷".encode("utf-8"))
    real_replace = m.os.replace if hasattr(m, "os") else None
    # 부분 쓰기 모사: Path.write_text / open 이 절반만 쓰고 죽는 상황 (원자 쓰기면 원본은 그대로)
    import builtins
    real_open = builtins.open
    real_wt = Path.write_text

    class _Half:
        def __init__(self, fh):
            self.fh = fh

        def write(self, s):
            self.fh.write(s[: len(s) // 2])
            self.fh.flush()
            raise OSError("디스크 가득 (시험)")

        def __getattr__(self, k):
            return getattr(self.fh, k)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

    def bad_open(f, mode="r", *a, **k):
        fh = real_open(f, mode, *a, **k)
        return _Half(fh) if "w" in mode and str(f).startswith(str(cache)) else fh

    def bad_write_text(self, data, *a, **k):
        if str(self).startswith(str(cache)):
            real_wt(self, data[: len(data) // 2], *a, **k)
            raise OSError("디스크 가득 (시험)")
        return real_wt(self, data, *a, **k)

    monkeypatch.setattr(builtins, "open", bad_open)
    monkeypatch.setattr(Path, "write_text", bad_write_text)
    with pytest.raises(OSError):
        m.main()
    monkeypatch.undo()
    assert snap.read_bytes() == before                                   # 원본 보존
    assert not list(cache.glob("*.tmp"))                                 # 임시 파일 잔여 없음


def test_3_corrupt_snapshot_is_overwritten_whole_and_readers_fail_safe(tmp_path, monkeypatch):
    m, cache = _snap(tmp_path, monkeypatch)
    snap = cache / "session-snapshot.md"
    snap.write_bytes(b"\xff\xfe\x00broken\xc3")                          # 손상 (잘못된 UTF-8)
    r = _load("dur_resume", "resume-last-24h.py")
    monkeypatch.setattr(r, "SNAPSHOT", snap)
    assert isinstance(r.section_snapshot(), str)                         # 읽기 측: 예외 없이 문자열 (errors=replace)
    rm = _load("dur_recall", "recall-memory.py")
    monkeypatch.setattr(rm, "PROJECT_ROOT", tmp_path)
    (tmp_path / ".claude" / "context-cache").mkdir(parents=True)
    (tmp_path / ".claude" / "context-cache" / "session-snapshot.md").write_bytes(b"\xff\xfe\x00broken\xc3")
    assert rm._recall_short_term({"broken"}) == []                       # 손상 = 빈 결과 (예외 X)
    m.main()
    assert snap.read_text(encoding="utf-8").startswith("# 세션 스냅샷")   # 다음 저장이 정상본으로 복구
