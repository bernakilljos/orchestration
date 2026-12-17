"""R375 476974b7 (12-16 실제 훅 경로 측정에서 발견): audit_file_write 가 bounded_insert(stream="file_audit") 에 setup 없이 기록 →
file_audit 표 없는 DB 에서 «no such table» 영구 오류 → 스풀 failed/ + blocked/file_audit.json (순서 흐름 영구 정지).
정본 DDL(state_db.FILE_AUDIT_DDL)을 setup 으로 넘겨 표를 만든 뒤 기록되어야 한다 · ensure_history_tables 와 같은 DDL (중복 정의 X)."""
import importlib.util
import sqlite3
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))


def _mod():
    sp = importlib.util.spec_from_file_location("afw_476974b7", SCRIPTS / "audit_file_write.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def test_audit_creates_table_in_db_without_it(tmp_path, monkeypatch):
    m = _mod()
    db = tmp_path / ".claude" / "state" / "orca.db"
    db.parent.mkdir(parents=True)
    sqlite3.connect(db).close()                              # 표 없는 빈 DB (새 PC·스키마 누락)
    monkeypatch.setattr(m, "DB", db)
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    r = m.log_action("write", str(f), "t")
    assert r.startswith("ok"), r
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM file_audit").fetchone()[0] == 1
    c.close()
    spool = db.parent / "hook-db-spool.d"
    assert not (spool / "blocked" / "file_audit.json").exists()   # 흐름 정지 없음


def test_history_tables_use_same_ddl():
    import state_db as s
    c = sqlite3.connect(":memory:")
    s.ensure_history_tables(c)
    got = c.execute("SELECT sql FROM sqlite_master WHERE name='file_audit'").fetchone()[0]
    assert "hash TEXT, actor TEXT, reason TEXT" in got and s.FILE_AUDIT_DDL[0].split("(")[0].split()[-1] == "file_audit"
