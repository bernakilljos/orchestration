"""R375 62차: quality-baseline 측정 결함 — M06 중복 검출(같은 hook 2회 fixture) · M05 요청 단위 중복 제거·usage 누락·잘못된 시각.
격리: 시험용 sqlite(메모리)·tmp 기록 파일만 (운영 sessions.db·로그 미접촉)."""
import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("qb_t", ROOT / ".claude" / "scripts" / "quality-baseline.py")
qb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qb)
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE turns (uuid TEXT, session_id TEXT, ts TEXT, model TEXT, request_id TEXT, input_tokens INT, "
              "output_tokens INT, cache_read INT, cache_create INT, agent_id TEXT)")
    c.execute("CREATE TABLE prompts (session_id TEXT, ts TEXT, source TEXT)")
    c.execute("CREATE TABLE hook_events (ts TEXT, hook_name TEXT, status TEXT)")
    return c


def _ts(h):
    return (NOW - timedelta(hours=h)).isoformat()


def test_m05_dedupes_request_records_and_separates_missing_and_bad_ts():
    c = _db()
    rows = [("u1", "s", _ts(1), "m", "req1", 10, 5, 100, 0, None),
            ("u2", "s", _ts(1), "m", "req1", 10, 5, 100, 0, None),      # 같은 요청 반복 기록
            ("u3", "s", _ts(2), "m", "req2", 1, 1, 1, 1, "agentX"),     # 서브에이전트
            ("u4", "s", _ts(3), "m", "req3", None, None, None, None, None),  # usage 누락
            ("u5", "s", "not-a-time", "m", "req4", 9, 9, 9, 9, None)]   # 잘못된 시각
    c.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    r = qb.m05(days=7, conn=c, now=NOW)
    assert r["raw_records"] == 4 and r["duplicate_request_records"] == 1 and r["turns"] == 3
    assert r["usage_missing"] == 1 and r["bad_ts_excluded"] == 1 and r["subagent_requests"] == 1
    assert r["totals"]["cache_read"] == 101                              # 중복·누락·잘못된 시각 제외
    assert r["turns_with_zero_usage"] == 0                               # 누락은 0 으로 세지 않음


def _res(tmp_path, rows):
    p = tmp_path / "hook-resource.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return p


def test_m06_detects_same_hook_twice_in_one_dispatch(tmp_path, monkeypatch):
    """62차: 종전 dict 키 비교는 늘 유일 → 같은 hook 2회를 못 잡음 (nodup 늘 1)."""
    monkeypatch.setenv("QUALITY_M06_MIN_CALL_ROWS", "1")
    at = NOW.timestamp() - 60
    rows = [{"at": at, "event": "pre", "total_ms": 100, "cid": "t1",
             "calls": [{"seq": 0, "name": "a", "outcome": "ok"}, {"seq": 1, "name": "a", "outcome": "ok"}]},
            {"at": at, "event": "pre", "total_ms": 100, "cid": "t2",
             "calls": [{"seq": 0, "name": "a", "outcome": "ok"}, {"seq": 1, "name": "b", "outcome": "block"},
                       {"seq": 2, "name": "b[spawn]", "outcome": "ok"}]}]
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["dispatcher_dup_events"] == 1 and r["nodup_ratio"] == 0.5        # 같은 이벤트 안 a 2회 = 중복 · [spawn] 은 제외
    assert r["dispatcher_call_outcomes"] == {"ok": 4, "block": 1}              # 정책 차단과 실행 오류 구분


def test_m06_old_format_or_small_sample_is_unknown(tmp_path, monkeypatch):
    monkeypatch.delenv("QUALITY_M06_MIN_CALL_ROWS", raising=False)
    at = NOW.timestamp() - 60
    rows = [{"at": at, "event": "pre", "total_ms": 100, "hooks": {"a": [1, 1]}}]   # 호출 단위 기록 없음
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["nodup_ratio"] is None and r["score"] == "UNKNOWN"
