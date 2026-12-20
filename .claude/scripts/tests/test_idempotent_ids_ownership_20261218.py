# -*- coding: utf-8 -*-
"""R375 2026-12-18 보완 지시 «SOURCE 검증 및 우선 반례» 3건의 표적 시험 (임시 폴더만 · 운영 DB·실제 큐 쓰기 없음).

A. request-ledger._idempotency_key — 앞 300자가 같고 꼬리만 다른 서로 다른 요청이 같은 키가 되어 24h 안에 누락되던 것
B. auto-dispatch.enqueue — 같은 초·앞 30자 같은 다른 요청 2건이 같은 파일로 덮어쓰이던 것
C. lib/task_state.update — worker1 이 claim 한 작업을 worker2 가 completed/failed 로 바꾸던 것
"""
import importlib.util
import sqlite3
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def _load(name, rel):
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(SCRIPTS / "lib"))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── A ────────────────────────────────────────────────────────────────────────
def test_a_key_differs_when_only_tail_differs():
    L = _load("idem_ledger", "request-ledger.py")
    head = "가" * 300
    k1 = L._idempotency_key(head + " 끝에 A 를 하세요", "s1")
    k2 = L._idempotency_key(head + " 끝에 B 를 하세요", "s1")
    assert k1 != k2


def test_a_key_same_for_intentional_resend_and_case_space():
    L = _load("idem_ledger2", "request-ledger.py")
    d = "x" * 500
    assert L._idempotency_key(d, "s1") == L._idempotency_key("  " + d.upper() + "\n", "s1")
    assert L._idempotency_key(d, "s1") != L._idempotency_key(d, "s2")    # 세션 구분 유지
    assert len(L._idempotency_key(d, "s1")) == 16                        # 저장 형식 유지


# ── B ────────────────────────────────────────────────────────────────────────
def _ad(tmp_path, monkeypatch):
    ad = _load("idem_ad", "auto-dispatch.py")
    monkeypatch.setattr(ad, "TASKS_DIR", tmp_path / "tasks")
    monkeypatch.setattr(ad, "GLOBAL_QUEUE", tmp_path / "orca")
    monkeypatch.setattr(ad, "STATE_DB", tmp_path / "none.db")           # 운영 DB 에 쓰지 않음
    monkeypatch.setattr(ad, "classify", lambda m: {"ai": "codex", "task_type": "impl", "reason": "t"})
    return ad


class _FixedNow:
    @staticmethod
    def now():
        import datetime
        return datetime.datetime(2026, 12, 18, 10, 0, 0)


def test_b_same_second_same_prefix_distinct_requests_not_overwritten(tmp_path, monkeypatch):
    ad = _ad(tmp_path, monkeypatch)
    monkeypatch.setattr(ad, "datetime", _FixedNow)                     # 같은 초 고정
    prefix = "같은 앞 서른 글자 이상 이어지는 공통 머리말입니다 " * 2
    r1 = ad.enqueue(prefix + " 요청 ONE")
    r2 = ad.enqueue(prefix + " 요청 TWO")
    f1, f2 = r1["task_files"][0], r2["task_files"][0]
    assert f1 != f2
    assert r1["task_ids"] == [] and r2["task_ids"] == []               # DB 없음 = 빈 목록 (기존 계약)
    assert "요청 ONE" in Path(f1).read_text(encoding="utf-8")
    assert "요청 TWO" in Path(f2).read_text(encoding="utf-8")


def test_b_same_body_resend_not_duplicated_and_not_rewritten(tmp_path, monkeypatch):
    ad = _ad(tmp_path, monkeypatch)
    r1 = ad.enqueue("동일 본문 재전송 시험")
    before = Path(r1["task_files"][0]).read_text(encoding="utf-8")
    r2 = ad.enqueue("동일 본문 재전송 시험")
    assert r2["task_files"] == r1["task_files"] and r2.get("duplicate") is True
    assert len(list((tmp_path / "tasks").glob("task-*.md"))) == 1
    assert Path(r1["task_files"][0]).read_text(encoding="utf-8") == before


def test_b_existing_file_never_overwritten(tmp_path, monkeypatch):
    ad = _ad(tmp_path, monkeypatch)
    r1 = ad.enqueue("덮어쓰기 금지 시험")
    p = Path(r1["task_files"][0])
    p.write_text("SENTINEL", encoding="utf-8")
    ad.enqueue("덮어쓰기 금지 시험")
    assert p.read_text(encoding="utf-8") == "SENTINEL"


# ── C ────────────────────────────────────────────────────────────────────────
def _ts(tmp_path, monkeypatch):
    t = _load("idem_ts", "lib/task_state.py")
    db = tmp_path / ".claude/state/orca.db"
    db.parent.mkdir(parents=True)
    monkeypatch.setattr(t, "DB", db)
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, status TEXT, worker_id TEXT, locked_at INT, completed_at INT)")
    c.executemany("INSERT INTO tasks(task_id,status) VALUES (?,'pending')", [("a",), ("b",)])
    c.commit()
    c.close()
    return t, db


def _row(db, tid):
    c = sqlite3.connect(str(db))
    try:
        return c.execute("SELECT status, worker_id FROM tasks WHERE task_id=?", (tid,)).fetchone()
    finally:
        c.close()


def test_c_other_worker_cannot_complete_or_fail(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    assert t.update("a", "locked", "worker1") is True
    assert t.update("a", "completed", "worker2") is False
    assert t.update("a", "failed", "worker2") is False
    assert _row(db, "a") == ("locked", "worker1")
    assert t.update("a", "completed", "worker1") is True
    assert _row(db, "a") == ("completed", "worker1")
    assert t.update("a", "failed", "worker1") is False                  # 이미 끝난 작업을 뒤늦게 뒤집지 못함
    assert _row(db, "a")[0] == "completed"


def test_c_owner_can_fail_and_pending_cannot_be_completed_by_worker(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    assert t.update("b", "completed", "worker1") is False               # claim 안 한 pending 은 완료 불가
    assert t.update("b", "locked", "worker1") is True
    assert t.update("b", "failed", "worker1") is True
    assert _row(db, "b") == ("failed", "worker1")


def test_c_legacy_call_without_worker_unchanged(tmp_path, monkeypatch):
    t, db = _ts(tmp_path, monkeypatch)
    assert t.update("a", "locked", "w") is True
    assert t.update("a", "completed") is False                          # 12-19 dec173d3 검토 판정: 명시 소유자 locked 무토큰 완료 거부
    assert _row(db, "a") == ("locked", "w")
    assert t.update("b", "locked") is True and t.update("b", "completed") is True   # 소유자 미지정 claim = 기존 호환 유지
    assert _row(db, "b")[0] == "completed"
