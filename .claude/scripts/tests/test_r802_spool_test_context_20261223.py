"""R802 잔여 (2026-12-23): 시험 실행 중 운영 DB 쓰기는 막혔지만 기록이 «운영 스풀 폴더» 로 새어 나중에 운영 DB 에 반영되던 결함.

실측 경로: 시험(ORCH_RUN_CONTEXT=test)이 띄운 디스패처 → audit_file_write 등 → state_db.bounded_insert(운영 orca.db)
  → 감사 훅이 운영 DB 연결을 PermissionError 로 차단(12-21 9243a099) → bounded_insert 가 모든 예외를 «잠금·시간 초과» 로 보고
  운영 DB 옆 hook-db-spool.d 에 스풀 → 다음 운영 훅(시험 컨텍스트 아님)이 스풀을 비우며 pytest 경로 행을 운영 DB 에 넣음
  (12-21 이후 file_audit·ping_pong_tracker·verify_after_edit_patterns 각 8행 · test_edit_syntax_feedback 파이썬 시험 2개).
계약: 시험 컨텍스트 + 운영 DB 대상 = 스풀 파일도 만들지 않는다 (fail closed 그대로 · 종전 «잠금 = 스풀» 동작은 운영 실행에서 불변).
"""
import os
import sqlite3
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import orch_names as _orch_names  # noqa: E402  (12-23 3490ba71: DB 파일 이름은 명칭 변환기 정본 · 물리 전환 뒤에도 같은 경로)
import state_db  # noqa: E402

INS = "INSERT INTO t(x) VALUES(?)"
SETUP = ("CREATE TABLE IF NOT EXISTS t(x TEXT)",)


def _fake_operational(tmp_path, monkeypatch) -> Path:
    db = _orch_names.state_db_path(tmp_path / "op")
    db.parent.mkdir(parents=True)
    sqlite3.connect(str(db)).close()          # 보호 지정 전에 만든다 (지정 뒤엔 연결 자체가 막힘)
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
    monkeypatch.setenv("ORCH_PROTECTED_STATE_DB", str(db))
    return db


def _spool_files(db: Path) -> list:
    d = state_db.spool_dir(db)
    return [p for p in d.rglob("*") if p.is_file()] if d.exists() else []


def test_independent_insert_to_protected_db_leaves_no_spool(tmp_path, monkeypatch):
    db = _fake_operational(tmp_path, monkeypatch)
    r = state_db.bounded_insert(db, "t", [(INS, ["pytest-of-x"])], setup=SETUP)
    assert not r.startswith("ok") and r != "spooled", r
    assert _spool_files(db) == [], "시험 컨텍스트 기록이 운영 스풀로 샘 (나중에 운영 DB 반영)"


def test_ordered_insert_to_protected_db_leaves_no_spool(tmp_path, monkeypatch):
    db = _fake_operational(tmp_path, monkeypatch)
    r = state_db.bounded_insert(db, "t", [(INS, ["pytest-of-y"])], setup=SETUP, stream="file_audit")
    assert not r.startswith("ok") and r != "spooled", r
    assert _spool_files(db) == []


def test_spool_append_direct_to_protected_db_refused(tmp_path, monkeypatch):
    db = _fake_operational(tmp_path, monkeypatch)
    r = state_db.spool_append(db, "t", [[INS, ["z"]]], "direct", SETUP)
    assert r != "spooled", r
    assert _spool_files(db) == []


def test_isolated_db_in_test_context_still_writes(tmp_path, monkeypatch):
    """반례: 시험 컨텍스트라도 다른(임시) DB 는 종전대로 기록 (격리 시험 계약 불변)."""
    _fake_operational(tmp_path, monkeypatch)
    iso = tmp_path / "iso" / _orch_names.state_db_filename()
    iso.parent.mkdir()
    sqlite3.connect(str(iso)).close()
    r = state_db.bounded_insert(iso, "t", [(INS, ["ok"])], setup=SETUP)
    assert r.startswith("ok"), r
    c = sqlite3.connect(str(iso))
    assert c.execute("SELECT x FROM t").fetchall() == [("ok",)]
    c.close()


def test_non_test_context_lock_still_spools(tmp_path, monkeypatch):
    """반례: 운영 실행(시험 컨텍스트 아님)에서 기록 실패 = 종전대로 스풀 (내구 접수 계약 불변)."""
    monkeypatch.delenv("ORCH_RUN_CONTEXT", raising=False)
    db = tmp_path / "live" / _orch_names.state_db_filename()
    db.parent.mkdir()
    sqlite3.connect(str(db)).close()
    monkeypatch.setattr(state_db, "BoundedSession", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    r = state_db.bounded_insert(db, "t", [(INS, ["later"])], setup=SETUP)
    assert r == "spooled", r
    assert len(_spool_files(db)) == 1
