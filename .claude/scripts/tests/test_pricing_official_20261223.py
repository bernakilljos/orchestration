"""12-23 R354#27 (R344#1 단가 산식 검산) — 단가 정본 lib/pricing.py 를 공식 단가표와 대조.

공식 근거: https://platform.claude.com/docs/en/about-claude/pricing (12-23 본문 확인)
  - 5분 캐시 쓰기 = 입력 1.25배 · 1시간 캐시 쓰기 = 입력 2배
  - Opus 5.5 $4/$20 · 5m $5 · 1h $8 · 읽기 $0.20 / Fable 5.2 $8/$40 · 5m $10 · 1h $16 · 읽기 $0.20
  - Sonnet 5.5 읽기 $0.10 / Haiku 5.5 $0.10/$0.50 · 5m $0.125 · 1h $0.20 · 읽기 $0.01 (프롬프트 10만 토큰 이하)
실측 근거: 이 세션 jsonl 응답 3,469개의 캐시 쓰기 6,987,180 토큰이 전부 ephemeral_1h (5m 0) — 종전 정본은 1시간 쓰기를 5분 단가로 셌다.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT))

import pricing  # noqa: E402


def test_new_models_not_swallowed_by_shorter_prefix():
    # 종전: claude-fable-5-2 → claude-fable-5 행($10/$50/읽기 $1) · claude-haiku-5-5 → 없음(0)
    f = pricing.rates_for("claude-fable-5-2")
    assert (f["input"], f["output"], f["cache_read"]) == (8.0, 40.0, 0.2)
    h = pricing.rates_for("claude-haiku-5-5")
    assert h and (h["input"], h["output"], h["cache_read"]) == (0.1, 0.5, 0.01)
    assert pricing.rates_for("claude-opus-5-6")["input"] == 4.0   # 종전 claude-opus-5($5)
    assert pricing.rates_for("claude-sonnet-5-5")["cache_read"] == 0.1


def test_cache_write_1h_rate_is_twice_input():
    for model, p in pricing.PRICING.items():
        if not model.startswith("claude-") or not p.get("input"):
            continue
        assert p["cache_write"] == p["input"] * 1.25, model
        assert p["cache_write_1h"] == p["input"] * 2, model


def test_usage_cost_splits_5m_and_1h():
    u = {"input_tokens": 1_000_000, "output_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000,
         "cache_creation_input_tokens": 3_000_000,
         "cache_creation": {"ephemeral_5m_input_tokens": 1_000_000, "ephemeral_1h_input_tokens": 2_000_000}}
    # 4 + 20 + 0.2 + 5×1 + 8×2 = 45.2
    assert pricing.usage_cost("claude-opus-5-5", u) == 45.2
    # 분리 정보가 없으면 API 기본(5분)으로
    u2 = dict(u); u2.pop("cache_creation")
    assert pricing.usage_cost("claude-opus-5-5", u2) == 4 + 20 + 0.2 + 15


def test_statusline_session_cost_uses_1h_rate(tmp_path, monkeypatch):
    import statusline_context as sc
    monkeypatch.setattr(sc, "_SCAN", {}, raising=False)
    monkeypatch.setattr(sc, "_scan_load", lambda: sc._SCAN, raising=False)
    p = tmp_path / "s.jsonl"
    rec = {"type": "assistant", "timestamp": "2026-12-23T00:00:00Z",
           "message": {"id": "m1", "model": "claude-opus-5-5",
                       "usage": {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                                 "cache_creation_input_tokens": 1_000_000,
                                 "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                                    "ephemeral_1h_input_tokens": 1_000_000}}}}
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    cost = sc._scan_jsonl(str(p), "claude-opus-5-5")[0]
    assert abs(cost - 8.0) < 1e-9   # 종전 5.0 (5분 단가)
