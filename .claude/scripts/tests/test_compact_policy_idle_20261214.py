"""2026-12-14 유휴 시간 동적 압축 판단 (compact-policy.decide) — 고정 사용률 하나로 압축하지 않음 · 반례 포함."""
import importlib.util
import json
from pathlib import Path

_P = Path(__file__).resolve().parents[1] / "compact-policy.py"
_spec = importlib.util.spec_from_file_location("compact_policy", _P)
cp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cp)

POL = json.loads((Path(__file__).resolve().parents[2] / "config" / "sandbox-policy.json").read_text(encoding="utf-8"))["context_compaction"]
AG = [{"id": "ag1"}]


def d(**m):
    base = {"pct": 50, "tokens": 500000, "msg_share": 0.8, "growth_pct_per_turn": 1.0, "cache_left_ms": 0, "agents": AG}
    base.update(m)
    return cp.decide(base, POL, m.pop("gates", []) if False else [], 10_000_000)


def test_no_pending_work_waits_cheap():
    assert d(agents=[])["compact"] is False


def test_policy_missing_is_unknown_no_compact():
    r = cp.decide({"pct": 99, "agents": AG}, None, [], 1e7)
    assert r["compact"] is False and "UNKNOWN" in r["reasons"][0]


def test_unknown_pct_no_compact():
    assert d(pct=None)["compact"] is False


def test_low_pct_never_even_if_long_wait():
    assert d(pct=POL["min_pct"] - 1, agents=AG * 10)["compact"] is False


def test_small_message_share_skips():
    assert d(msg_share=POL["min_message_share"] - 0.1)["compact"] is False


def test_hard_pct_compacts():
    assert d(pct=POL["hard_pct"], cache_left_ms=10**6)["compact"] is True


def test_fast_growth_hits_headroom():
    assert d(pct=55, growth_pct_per_turn=20, cache_left_ms=10**6)["compact"] is True


def test_warm_cache_defers_same_state_that_cold_compacts():
    cold = d(pct=50, growth_pct_per_turn=0.1, cache_left_ms=0)
    warm = d(pct=50, growth_pct_per_turn=0.1, cache_left_ms=10**6)
    assert cold["compact"] is True and warm["compact"] is False


def test_recent_auto_compact_gap():
    assert d(pct=POL["hard_pct"] + 5, last_auto_at=10_000_000 - 10)["compact"] is False


def test_gate_counts_as_pending():
    r = cp.decide({"pct": POL["hard_pct"], "tokens": 1, "msg_share": 0.9, "agents": []}, POL, ["abc:1"], 1e7)
    assert r["compact"] is True


def test_record_preservation_ratio(tmp_path, monkeypatch):
    monkeypatch.setattr(cp, "LOG", tmp_path / "a.jsonl")
    import sys
    monkeypatch.setattr(sys, "argv", ["x", "record", "--json", json.dumps({"keep_ids": ["ag1", "R9"], "summary_text": "ag1 진행"})])
    assert cp.main() == 0
    row = json.loads((tmp_path / "a.jsonl").read_text(encoding="utf-8"))
    assert row["preserved"] == "1/2" and row["lost"] == ["R9"] and "summary_text" not in row
