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
    f.write_text(ad._seal("body"), encoding="utf-8")                    # 파일만 (완성본 · 30af1dd2: 미완성은 아래 별도 시험)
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
    # 12-19 dec173d3 검토 판정(6118651d): 무인자 호환은 소유자 없는 locked 만 — 명시적 소유자 "w" 의 locked 는 거부
    assert t.update("t", "locked", "w") and t.update("t", "completed") is False
    assert _q(db, "SELECT status FROM tasks") == [("locked",)]
    with sqlite3.connect(str(db)) as c:                                            # 다시 pending 으로 (commit)
        c.execute("UPDATE tasks SET status='pending', worker_id=NULL")
    assert t.update("t", "locked") and t.update("t", "completed") is True         # 소유자 미지정 claim('unknown') = 호환 유지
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


# ── 30af1dd2 (12-19) Durable 게시 경계: 완성 전 노출·부분 파일을 이름만 보고 성공/등록하던 반례 ─────────────────────────────
def test_30af_publish_never_exposes_partial_to_consumer_glob(tmp_path, monkeypatch):
    """쓰는 도중(쓰기 전·flush 중)에는 소비자 패턴 task-*.md 에 아무것도 없다 → 게시 뒤 완성본 1개 · 임시 파일 잔류 0."""
    ad, _ = _ad(tmp_path, monkeypatch)
    qd = tmp_path / "q"
    qd.mkdir()
    seen = []
    real_fsync = ad.os.fsync

    def spy(fd):
        seen.append(sorted(p.name for p in qd.glob("task-*.md")))      # 본문을 다 쓴 직후·게시 직전 = 워커가 보는 목록
        return real_fsync(fd)
    monkeypatch.setattr(ad.os, "fsync", spy)
    final = qd / "task-20261219-000000-codex-x-h0123456789.md"
    assert ad._publish(final, ad._seal("본문")) is True
    assert seen == [[]]                                                  # 게시 전 노출 0
    assert [p.name for p in qd.glob("task-*.md")] == [final.name] and ad._task_complete(final)
    assert [p.name for p in qd.iterdir()] == [final.name]                # 임시 파일 정리


def test_30af_publish_crash_mid_write_leaves_no_consumer_file(tmp_path, monkeypatch):
    """부분 쓰기 중 중단 = 최종 이름 없음 · 자기 임시 파일 정리 · 다음 재전송은 정상 게시."""
    ad, _ = _ad(tmp_path, monkeypatch)
    qd = tmp_path / "q"
    qd.mkdir()
    monkeypatch.setattr(ad.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("중단 주입")))
    with pytest.raises(OSError):
        ad._publish(qd / "task-20261219-000000-codex-x-h0123456789.md", ad._seal("본문"))
    assert list(qd.iterdir()) == []


def test_30af_partial_file_is_not_duplicate_success_nor_overwritten(tmp_path, monkeypatch):
    """같은 요청 이름의 빈·부분 파일(중단 잔류)은 재전송 중복 성공으로 세지 않고 원본 그대로 보존 · 새 완성본은 다른 이름으로 게시·등록."""
    ad, db = _ad(tmp_path, monkeypatch)
    r1 = ad.enqueue("부분 파일 경계 본문")
    good = Path(r1["task_files"][0])
    qd = good.parent
    partial = good.with_name(good.name.replace("-h", "_old-h", 1))
    partial.write_text("쓰다 만", encoding="utf-8")                      # 같은 요청 해시 · 봉인 없음
    good.unlink()
    sqlite3.connect(str(db)).execute("DELETE FROM tasks").connection.commit()
    r2 = ad.enqueue("부분 파일 경계 본문")
    new = Path(r2["task_files"][0])
    assert r2["duplicate"] is False and new != partial and ad._task_complete(new)
    assert partial.read_text(encoding="utf-8") == "쓰다 만"              # 원본 보존 (덮어쓰기·삭제 X)
    assert _q(db, "SELECT task_id FROM tasks") == [(new.stem,)]          # 부분 파일은 pending 등록 X
    assert ad.reconcile_queue(qd).get("incomplete") == [partial.stem]   # 고아 조정도 등록 X · 이름 보고


def test_30af_same_name_partial_collision_uses_alternate_name(tmp_path, monkeypatch):
    """같은 초·같은 이름에 부분 파일이 이미 있으면(생성 직후 중단) 덮어쓰지 않고 _r1 이름으로 게시."""
    ad, _ = _ad(tmp_path, monkeypatch)
    qd = tmp_path / "q"
    qd.mkdir()
    name = "task-20261219-000000-codex-x-h0123456789.md"
    (qd / name).write_text("", encoding="utf-8")
    assert ad._publish(qd / name, ad._seal("본문")) is False and (qd / name).read_text(encoding="utf-8") == ""


def test_30af_concurrent_same_request_publishes_once(tmp_path, monkeypatch):
    """동일 요청 동시 발행(같은 초): 한쪽만 게시 · 다른 쪽은 그 완성본을 중복으로 받음 · 파일 1개."""
    ad, db = _ad(tmp_path, monkeypatch)
    import threading
    monkeypatch.setattr(ad, "datetime", type("D", (), {"now": staticmethod(lambda: __import__("datetime").datetime(2026, 12, 19, 0, 0, 0))}))
    outs, barrier = [], threading.Barrier(2)

    def go():
        barrier.wait()
        outs.append(ad.enqueue("동시 발행 본문"))
    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    files = {f for o in outs for f in o["task_files"]}
    assert len(files) == 1 and sorted(o["duplicate"] for o in outs) == [False, True]
    assert _q(db, "SELECT COUNT(*) FROM tasks") == [(1,)]


def test_30af_complete_orphan_after_db_failure_recovers_on_restart(tmp_path, monkeypatch):
    """파일 게시 성공·DB 등록 실패 → 재시작(reconcile) 때 완성본 고아는 정상 등록 (기존 file-only fallback 유지)."""
    ad, db = _ad(tmp_path, monkeypatch)
    real = ad._register_task
    monkeypatch.setattr(ad, "_register_task", lambda f, a: "")
    r = ad.enqueue("재시작 복구 본문")
    assert _q(db, "SELECT COUNT(*) FROM tasks") == [(0,)]
    ad2 = _load("dur_ad_restart", "auto-dispatch.py")                   # 재시작 = 새 프로세스(모듈 새로 적재) · 같은 DB
    monkeypatch.setattr(ad2, "STATE_DB", db)
    assert ad2._register_task is not real
    out = ad2.reconcile_queue(Path(r["task_files"][0]).parent)
    assert out["registered"] == [Path(r["task_files"][0]).stem] and "incomplete" not in out
    assert _q(db, "SELECT status FROM tasks") == [("pending",)]

