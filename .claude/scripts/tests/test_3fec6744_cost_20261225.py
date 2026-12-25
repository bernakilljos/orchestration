"""3fec6744 #17 (12-25): 웹 관제 «비용» — orca.db metrics 최근 7일을 읽기 전용으로만 합산.
비용 빈칸은 0달러로 세지 않고 미측정 건수로 따로 보인다 · 기록 0건·원천 없음·손상 = 미측정."""
import hashlib
import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("wc_3fec_cost", ROOT / ".claude" / "scripts" / "web-control.py")
wc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wc)
NOW = 1_800_000_000


def _db(p: Path, rows):
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, ai TEXT, cost_usd REAL, recorded_at INTEGER)")
    c.executemany("INSERT INTO metrics (ai, cost_usd, recorded_at) VALUES (?,?,?)", rows)
    c.commit()
    c.close()


def test_missing_db_is_unmeasured(tmp_path):
    assert wc._cost(NOW, tmp_path / "none.db")["state"] == wc.UNK


def test_only_old_rows_is_unmeasured(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("claude", 1.0, NOW - 8 * 86400)])
    assert wc._cost(NOW, p)["state"] == wc.UNK


def test_null_cost_not_counted_as_zero(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("claude", 1.25, NOW - 60), ("codex", None, NOW - 60), ("claude", 0.5, NOW - 3600)])
    assert wc._cost(NOW, p) == {"state": "측정", "usd": 1.75, "with_cost": 2, "total": 3, "days": 7}


def test_all_null_is_unmeasured(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("codex", None, NOW - 60)])
    r = wc._cost(NOW, p)
    assert r["state"] == wc.UNK and r["total"] == 1 and r["with_cost"] == 0


def test_read_does_not_change_db(tmp_path):
    p = tmp_path / "orca.db"
    _db(p, [("claude", 1.0, NOW - 60)])
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    wc._cost(NOW, p)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["orca.db"]


def test_corrupt_db_is_unmeasured(tmp_path):
    p = tmp_path / "orca.db"
    p.write_bytes(b"not a database" * 100)
    assert wc._cost(NOW, p)["state"] == wc.UNK
