"""3fec6744 #14 (12-25): 웹 관제 «반복 오류» — orca.db recurrence_rules 를 읽기 전용으로만 조회.
원천 없음·표 없음·손상 = 미측정 (0건으로 채우지 않음) · 1회짜리·보관 규칙 제외 · 조회가 DB 를 바꾸지 않음."""
import hashlib
import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("wc_3fec_repeat", ROOT / ".claude" / "scripts" / "web-control.py")
wc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wc)


def _db(p: Path, rows):
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE recurrence_rules (rule_id TEXT, category TEXT, total_occurrences INT, last_seen TEXT, archived INT)")
    c.executemany("INSERT INTO recurrence_rules VALUES (?,?,?,?,?)", rows)
    c.commit()
    c.close()


def test_missing_db_is_unmeasured(tmp_path):
    assert wc._repeat_errors(tmp_path / "none.db") == {"state": wc.UNK, "rows": []}


def test_missing_table_is_unmeasured(tmp_path):
    p = tmp_path / "orca.db"
    sqlite3.connect(p).close()
    assert wc._repeat_errors(p)["state"] == wc.UNK


def test_only_single_occurrence_is_measured_empty(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("a", "dev", 1, "2026-12-25", 0)])
    assert wc._repeat_errors(p) == {"state": "측정", "rows": []}


def test_top_rows_exclude_archived_and_sorted(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("a", "dev", 5, "2026-12-20", 0), ("b", "design", 9, "2026-12-24", 0),
            ("old", "dev", 50, "2026-10-01", 1), ("c", "dev", 2, "2026-12-25", 0)])
    r = wc._repeat_errors(p)
    assert [x["rule"] for x in r["rows"]] == ["b", "a", "c"]
    assert r["rows"][0] == {"rule": "b", "category": "design", "count": 9, "last_seen": "2026-12-24"}


def test_read_does_not_change_db(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("a", "dev", 3, "2026-12-25", 0)])
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    wc._repeat_errors(p)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["orca.db"]


def test_corrupt_db_is_unmeasured(tmp_path):
    p = tmp_path / "orca.db"
    p.write_bytes(b"not a database" * 100)
    assert wc._repeat_errors(p)["state"] == wc.UNK
