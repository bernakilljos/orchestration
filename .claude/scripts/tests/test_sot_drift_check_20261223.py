"""정본 대조 검사 sot-drift-check.py (12-23 · 자동 개선 보강).

배경 [확인]: HEAD 0d192174 판 lib/pricing.py 를 이 검사에 넣으면 어긋남 28건 (fable-5-2 입력 10 ≠ 8 · 1시간 캐시 쓰기 누락 등) —
기존 자동 개선 장치(self_healing·improvement_db·weekly-audit)는 «틀린 값» 을 잡지 못했다.
"""
import datetime as dt
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
sys.path.insert(0, str(SCRIPTS / "lib"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sd = _load("sot_drift_check", SCRIPTS / "sot-drift-check.py")


def _cfg(**over):
    c = {"source_url": "https://example.invalid/pricing", "checked_at": "2026-12-23", "max_age_days": 30,
         "models": {"m-a": {"input": 4.0, "output": 20.0, "cache_read": 0.2}}, "consumers": []}
    c.update(over)
    return c


def _pricing(rows):
    m = types.SimpleNamespace(PRICING=rows, rates_for=lambda k: None)
    m.estimate_cost = lambda *a: 1.0
    return m


def test_value_drift_is_found():
    r = sd.check(_cfg(), today=dt.date(2026, 12, 23),
                 pricing_mod=_pricing({"m-a": {"input": 4.0, "output": 20.0, "cache_read": 0.4}}))
    assert [(d["model"], d["field"], d["code"], d["official"]) for d in r["drifts"]] == [("m-a", "cache_read", 0.4, 0.2)]
    assert r["stale"] is None


def test_unverified_models_are_not_drift():
    r = sd.check(_cfg(), today=dt.date(2026, 12, 23),
                 pricing_mod=_pricing({"m-a": {"input": 4.0, "output": 20.0, "cache_read": 0.2},
                                       "claude-x": {"input": 1.0}}))
    assert r["drifts"] == [] and r["unverified_models"] == ["claude-x"]


def test_stale_snapshot_is_signalled():
    r = sd.check(_cfg(), today=dt.date(2027, 2, 1), pricing_mod=_pricing({"m-a": {"input": 4.0, "output": 20.0, "cache_read": 0.2}}))
    assert r["stale"]["age_days"] == 40
    sig = sd.to_signals(r)
    assert [s["kind"] for s in sig] == ["sot_drift:pricing:snapshot_stale"]
    assert all(s["env"] and s["version_sha"] for s in sig)   # register_signals 가 거부하지 않는 형태


def test_real_repo_pricing_matches_official_snapshot():
    r = sd.check(sd._load_cfg())
    assert r["drifts"] == [], r["drifts"]


def test_consumer_mismatch_detected():
    bad = types.ModuleType("fake_consumer_sotd")
    bad.cost = lambda *a: 0.015
    sys.modules["fake_consumer_sotd"] = bad
    r = sd.check(_cfg(consumers=[{"module": "x/fake_consumer_sotd.py", "func": "cost"}]), today=dt.date(2026, 12, 23),
                 pricing_mod=_pricing({"m-a": {"input": 4.0, "output": 20.0, "cache_read": 0.2}}))
    assert [d["kind"] for d in r["drifts"]] == ["consumer"]


def test_resume_injects_drift_section(monkeypatch):
    rs = _load("resume_last_24h_sotd", SCRIPTS / "resume-last-24h.py")
    real_spec = importlib.util.spec_from_file_location

    def fake_spec(name, path, *a, **k):
        spec = real_spec(name, path, *a, **k)
        if name == "sot_drift_check":
            orig = spec.loader.exec_module

            def exec_module(mod):
                orig(mod)
                mod.check = lambda cfg: {"drifts": [{"model": "m-a", "field": "cache_read", "code": 0.4, "official": 0.2}],
                                         "stale": None}
                mod.to_signals = lambda res: [{"kind": "k"}]
            spec.loader.exec_module = exec_module
        return spec
    monkeypatch.setattr(importlib.util, "spec_from_file_location", fake_spec)
    fake_td = types.ModuleType("tech_discovery")
    fake_td.register_signals = lambda sig, src: {"added": [], "known": []}
    monkeypatch.setitem(sys.modules, "tech_discovery", fake_td)
    out = rs._sot_drift_section()
    assert "정본 대조 어긋남" in out and "m-a.cache_read: 코드 0.4 ≠ 정본 0.2" in out
