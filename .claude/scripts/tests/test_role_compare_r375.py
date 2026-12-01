"""R375 개선 11 (2026-12-01): 역할·모델별 성공률·재시도·토큰 비교 → 조정 후보(자동 적용 X) · 표본 부족·역할 미상 = UNKNOWN."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import ops_metrics as om  # noqa: E402


def _db(rows):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, task_id TEXT, ai TEXT, model_id TEXT, tokens_in INT, tokens_out INT,"
              " cost_usd REAL, latency_ms REAL, success INT, cache_hit INT, retry INT, recorded_at REAL, error_class TEXT)")
    c.executemany("INSERT INTO metrics(ai, model_id, tokens_in, tokens_out, latency_ms, success, retry, recorded_at)"
                  " VALUES(?,?,?,?,?,?,?,?)", rows)
    return c


def test_candidate_picks_cheaper_role_with_similar_success():
    rows = [("claude", "subagent-Explore", 100, 0, 10, 1, 0, 100)] * 6 + [("claude", "subagent-general", 400, 0, 20, 1, 0, 100)] * 6
    r = om.role_model_comparison(_db(rows), 0, min_n=5)
    assert r["candidates"] == [{"ai": "claude", "suggest": "subagent-Explore", "basis": r["candidates"][0]["basis"], "auto_apply": False}]


def test_low_success_role_is_not_suggested_even_if_cheap():
    rows = ([("claude", "cheap", 10, 0, 1, 0, 1, 100)] * 4 + [("claude", "cheap", 10, 0, 1, 1, 0, 100)] * 2
            + [("claude", "good", 500, 0, 1, 1, 0, 100)] * 6)
    r = om.role_model_comparison(_db(rows), 0, min_n=5)
    assert r["candidates"][0]["suggest"] == "good"


def test_unknown_role_and_small_sample_are_unknown():
    rows = [("claude", "subagent-?", 10, 0, 1, 1, 0, 100)] * 20 + [("claude", "rare", 10, 0, 1, 1, 0, 100)] * 2
    r = om.role_model_comparison(_db(rows), 0, min_n=5)
    st = {x["role"]: (x["status"], x["why"], x["success_rate"]) for x in r["roles"]}
    assert st["subagent-?"] == ("UNKNOWN", "역할 미상", None) and st["rare"][0] == "UNKNOWN" and "표본 부족" in st["rare"][1]
    assert r["status"] == "UNKNOWN" and r["candidates"] == []
