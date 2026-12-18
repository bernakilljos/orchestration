"""R375 04046372 P0-1 (사용자 긴급 보완 12-18): 사용량 캐시 신뢰 상태 — usage_offload 와 request-ledger 가 같은 판정 근거를 쓴다.

재현된 결함 (지시서 SOURCE 절 · 임시 캐시 + 실제 함수):
  · 두 창 만료·깨진 JSON·빈 객체·NaN 포함 → ledger «normal» (유효 잔여로 추정)
  · 90분 넘은 99% 파일 → ledger «unknown» 인데 offload 는 L2·stop (소비자 불일치)
  · 파일 mtime 은 지금 + seven_day key_ts 만 오래된 99% → «exhausted» (오래된 키를 유효로 간주)
계약: VALID / UNKNOWN / STALE / EXHAUSTED · 유효한 키 하나가 멈춤선 이상이면 다른 키 UNKNOWN 이 풀지 못한다.
실제 사용량 캐시·운영 원장은 쓰지 않는다 (전부 tmp_path · 유료 호출 없음).
"""
import importlib
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))

NOW = 1_800_000_000.0          # 고정 기준 시각 (시계에 의존하지 않게 now 를 주입)
FUT = NOW + 3600               # 아직 안 지난 리셋


@pytest.fixture()
def uo(monkeypatch):
    for k in ("USAGE_OFFLOAD_CODEX_PCT", "USAGE_OFFLOAD_GEMINI_PCT", "USAGE_STOP_PCT",
              "USAGE_CACHE_MAX_AGE_SEC", "USAGE_CACHE_FUTURE_SKEW_SEC"):
        monkeypatch.delenv(k, raising=False)
    import usage_offload
    return importlib.reload(usage_offload)


def _cache(tmp_path, rate_limits, key_ts="fresh", raw=None, **top):
    p = tmp_path / "rate-limits.json"
    if raw is not None:
        p.write_text(raw, encoding="utf-8")
        return p
    d = {"rate_limits": rate_limits, **top}
    if key_ts == "fresh":
        d["key_ts"] = {k: NOW - 30 for k in (rate_limits or {})}
        d["ts"] = NOW - 30
    elif key_ts is not None:
        d["key_ts"] = key_ts
    p.write_text(json.dumps(d), encoding="utf-8")       # json.dumps 는 NaN·Infinity 를 그대로 쓴다 (캐시 손상 재현)
    return p


def _rl(five=None, seven=None, r5=FUT, r7=FUT):
    out = {}
    if five is not None:
        out["five_hour"] = {"used_percentage": five, "resets_at": r5}
    if seven is not None:
        out["seven_day"] = {"used_percentage": seven, "resets_at": r7}
    return out


# ── 대조군: 정상 값은 종전과 같다 ─────────────────────────────────────────────
@pytest.mark.parametrize("five,level,state", [
    (89.9, 0, "VALID"), (90, 1, "VALID"), (91, 1, "VALID"), (94.9, 1, "VALID"),
    (95, 2, "VALID"), (98.9, 2, "VALID"), (99, 2, "EXHAUSTED"), (100, 2, "EXHAUSTED"),
])
def test_control_thresholds_unchanged(uo, tmp_path, five, level, state):
    p = _cache(tmp_path, _rl(five, 15))
    t = uo.usage_trust(p, now=NOW)
    u = uo.read_usage(p, now=NOW)
    assert u == {"five_hour": float(five), "seven_day": 15.0}
    assert uo.level_of(u)[0] == level
    assert t["state"] == state and t["usage"] == u
    assert uo.stop_reached(u) is (state == "EXHAUSTED")


# ── 유효 잔여로 추정 금지 ─────────────────────────────────────────────────────
def test_file_absent_is_unknown(uo, tmp_path):
    t = uo.usage_trust(tmp_path / "none.json", now=NOW)
    assert t["state"] == "UNKNOWN" and t["usage"] == {} and t["reason"]


@pytest.mark.parametrize("raw", ["{not json", "", "[]", "null", "{}", '{"rate_limits": {}}', '{"rate_limits": []}',
                                 '{"rate_limits": {"other": {"used_percentage": 5}}}'])
def test_broken_or_empty_is_unknown(uo, tmp_path, raw):
    p = _cache(tmp_path, None, raw=raw)
    t = uo.usage_trust(p, now=NOW)
    assert t["state"] == "UNKNOWN" and uo.read_usage(p, now=NOW) == {}


def test_both_windows_expired_is_unknown(uo, tmp_path):
    p = _cache(tmp_path, _rl(99, 99, r5=NOW - 10, r7=NOW - 10))
    t = uo.usage_trust(p, now=NOW)
    assert t["state"] == "UNKNOWN" and t["usage"] == {}
    assert {t["keys"][k]["state"] for k in t["keys"]} == {"RESET"}


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, False, -0.1, 100.1, 1e9, "50", None, [50]])
def test_invalid_percentage_is_not_remaining(uo, tmp_path, bad):
    rate = _rl(0, 15)
    rate["five_hour"]["used_percentage"] = bad           # None 도 «키는 있는데 수치가 없음» 으로 그대로 넣는다
    p = _cache(tmp_path, rate)
    t = uo.usage_trust(p, now=NOW)
    assert t["keys"]["five_hour"]["state"] == "UNKNOWN"
    assert t["state"] == "UNKNOWN"                       # 다른 키가 15% 로 유효해도 «여유» 로 보지 않는다
    assert "five_hour" not in uo.read_usage(p, now=NOW)


@pytest.mark.parametrize("bad_ts", [float("nan"), float("inf"), True, "x", -5])
def test_invalid_key_ts_is_unknown(uo, tmp_path, bad_ts):
    p = _cache(tmp_path, _rl(50, 15), key_ts={"five_hour": bad_ts, "seven_day": NOW - 30})
    t = uo.usage_trust(p, now=NOW)
    assert t["keys"]["five_hour"]["state"] == "UNKNOWN" and t["state"] == "UNKNOWN"


def test_future_measurement_is_unknown(uo, tmp_path):
    p = _cache(tmp_path, _rl(50, 15), key_ts={"five_hour": NOW + uo.FUTURE_SKEW_SEC + 60, "seven_day": NOW - 30})
    t = uo.usage_trust(p, now=NOW)
    assert t["keys"]["five_hour"]["state"] == "UNKNOWN" and t["state"] == "UNKNOWN"
    # 허용 오차 안의 시계 차이는 유효
    p = _cache(tmp_path, _rl(50, 15), key_ts={"five_hour": NOW + 1, "seven_day": NOW - 30})
    assert uo.usage_trust(p, now=NOW)["state"] == "VALID"


def test_old_key_ts_is_stale_even_if_file_is_new(uo, tmp_path):
    """파일 mtime 은 방금(다른 키 갱신) · seven_day key_ts 만 오래된 99% → 종전 exhausted (오래된 키를 유효로 간주)."""
    old = NOW - uo.MAX_AGE_SEC - 60
    p = _cache(tmp_path, _rl(20, 99), key_ts={"five_hour": NOW - 30, "seven_day": old})
    t = uo.usage_trust(p, now=NOW)
    assert t["keys"]["seven_day"]["state"] == "STALE" and t["state"] == "STALE"
    u = uo.read_usage(p, now=NOW)
    assert u == {"five_hour": 20.0} and not uo.stop_reached(u)


def test_key_ts_zero_from_statusline_is_stale(uo, tmp_path):
    """statusline 은 측정 시각을 모르는 키에 0 을 쓴다 (float(c_ts.get(k) or 0)) → 유효 측정 아님."""
    p = _cache(tmp_path, _rl(20, 30), key_ts={"five_hour": NOW - 30, "seven_day": 0})
    assert uo.usage_trust(p, now=NOW)["keys"]["seven_day"]["state"] == "STALE"


def test_boundary_of_max_age(uo, tmp_path):
    p = _cache(tmp_path, _rl(20, 30), key_ts={"five_hour": NOW - uo.MAX_AGE_SEC, "seven_day": NOW - 30})
    assert uo.usage_trust(p, now=NOW)["state"] == "VALID"                 # 딱 상한 = 아직 유효
    p = _cache(tmp_path, _rl(20, 30), key_ts={"five_hour": NOW - uo.MAX_AGE_SEC - 1, "seven_day": NOW - 30})
    assert uo.usage_trust(p, now=NOW)["state"] == "STALE"


def test_reset_boundary(uo, tmp_path):
    p = _cache(tmp_path, _rl(99, 15, r5=NOW))                             # reset == now : 종전 계약(reset < now 만 버림) 유지
    assert uo.usage_trust(p, now=NOW)["state"] == "EXHAUSTED"
    p = _cache(tmp_path, _rl(99, 15, r5=NOW - 1))
    t = uo.usage_trust(p, now=NOW)
    assert t["keys"]["five_hour"]["state"] == "RESET" and t["state"] == "VALID" and t["partial"] is True


# ── 유효한 키 하나가 한도 초과면 다른 키 UNKNOWN 이 풀지 못한다 ─────────────────
@pytest.mark.parametrize("other", [float("nan"), True, 100.1, None, "stale", "reset", "absent", "future"])
def test_valid_exhausted_key_wins_over_unknown_other(uo, tmp_path, other):
    kt = {"five_hour": NOW - 30, "seven_day": NOW - 30}
    if other == "absent":
        rl = _rl(None, 99.5)
    elif other == "reset":
        rl = _rl(10, 99.5, r5=NOW - 5)
    else:
        rl = _rl(10 if other in ("stale", "future") else other, 99.5)
        if other == "stale":
            kt["five_hour"] = NOW - uo.MAX_AGE_SEC - 100
        if other == "future":
            kt["five_hour"] = NOW + uo.FUTURE_SKEW_SEC + 100
    p = _cache(tmp_path, rl, key_ts=kt)
    t = uo.usage_trust(p, now=NOW)
    assert t["state"] == "EXHAUSTED" and t["usage"] == {"seven_day": 99.5}
    assert uo.stop_reached(uo.read_usage(p, now=NOW))


def test_partial_valid_low_is_valid_but_marked(uo, tmp_path):
    """세션 창이 풀렸고(또는 아직 안 왔고) 주간만 15% — 방금 잰 유효 값이 있으므로 VALID · partial 로 표시 (지어낸 값 없음)."""
    for rl in (_rl(None, 15), _rl(80, 15, r5=NOW - 5)):
        t = uo.usage_trust(_cache(tmp_path, rl), now=NOW)
        assert t["state"] == "VALID" and t["partial"] is True and t["usage"] == {"seven_day": 15.0}


def test_old_format_without_key_ts(uo, tmp_path):
    """구 형식 호환: key_ts 없음 → ts · 그것도 없으면 파일 수정 시각."""
    p = _cache(tmp_path, _rl(50, 15), key_ts=None, ts=NOW - 60)
    assert uo.usage_trust(p, now=NOW)["state"] == "VALID"
    p = _cache(tmp_path, _rl(50, 99), key_ts=None, ts=NOW - uo.MAX_AGE_SEC - 60)
    assert uo.usage_trust(p, now=NOW)["state"] == "STALE"
    p = _cache(tmp_path, _rl(50, 15), key_ts=None)                        # ts 도 없음 → 파일 mtime (지금)
    assert uo.usage_trust(p)["state"] == "VALID"
    old = time.time() - uo.MAX_AGE_SEC - 600
    os.utime(p, (old, old))
    assert uo.usage_trust(p)["state"] == "STALE"


def test_status_and_notice_carry_trust(uo, tmp_path, monkeypatch):
    p = _cache(tmp_path, None, raw="{}")
    monkeypatch.setattr(uo, "RATE_CACHE", p)
    s = uo.status()
    assert s["level"] == 0 and s["trust"] == "UNKNOWN" and s["trust_reason"]
    assert uo.notice() == ""                                             # 미측정은 넘기지 않음 (종전 계약)


def test_policy_from_env_not_hardcoded(monkeypatch, tmp_path):
    monkeypatch.setenv("USAGE_CACHE_MAX_AGE_SEC", "120")
    monkeypatch.setenv("USAGE_STOP_PCT", "96")
    import usage_offload
    m = importlib.reload(usage_offload)
    try:
        assert m.MAX_AGE_SEC == 120
        p = _cache(tmp_path, _rl(50, 15), key_ts={"five_hour": NOW - 121, "seven_day": NOW - 30})
        assert m.usage_trust(p, now=NOW)["state"] == "STALE"
        p = _cache(tmp_path, _rl(97, 15))
        assert m.usage_trust(p, now=NOW)["state"] == "EXHAUSTED"
    finally:
        monkeypatch.delenv("USAGE_CACHE_MAX_AGE_SEC")
        monkeypatch.delenv("USAGE_STOP_PCT")
        importlib.reload(usage_offload)


# ── request-ledger 가 같은 판정 근거를 쓴다 (소비자 불일치 제거) ────────────────
@pytest.fixture(scope="module")
def _ledger():
    spec = importlib.util.spec_from_file_location("rl_usage_trust", SCRIPTS / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                           # 불러오기만 (원장·state 를 읽거나 쓰는 함수는 부르지 않는다)
    return m


@pytest.fixture()
def rl(_ledger, uo, monkeypatch):
    monkeypatch.setitem(sys.modules, "usage_offload", uo)
    return _ledger


def _real(tmp_path, rate_limits=None, raw=None, age=0.0, key_age=None):
    """실제 시계 기준 캐시 (ledger 는 now 를 주입받지 않는다)."""
    t = time.time()
    p = tmp_path / "rate-limits.json"
    if raw is not None:
        p.write_text(raw, encoding="utf-8")
    else:
        for v in rate_limits.values():
            v.setdefault("resets_at", t + 3600)
        kt = {k: t - (key_age or {}).get(k, age) for k in rate_limits}
        p.write_text(json.dumps({"rate_limits": rate_limits, "ts": t - age, "key_ts": kt}), encoding="utf-8")
    if age:
        os.utime(p, (t - age, t - age))
    return p


LEDGER_CASES = [
    ("valid_low", dict(rate_limits={"five_hour": {"used_percentage": 89}, "seven_day": {"used_percentage": 15}}), "normal", "VALID"),
    ("valid_95", dict(rate_limits={"five_hour": {"used_percentage": 95}, "seven_day": {"used_percentage": 15}}), "normal", "VALID"),
    ("stop_99", dict(rate_limits={"five_hour": {"used_percentage": 99}, "seven_day": {"used_percentage": 15}}), "exhausted", "EXHAUSTED"),
    ("broken_json", dict(raw="{oops"), "unknown", "UNKNOWN"),
    ("empty_object", dict(raw="{}"), "unknown", "UNKNOWN"),
    ("both_expired", dict(rate_limits={"five_hour": {"used_percentage": 50, "resets_at": 1.0},
                                       "seven_day": {"used_percentage": 50, "resets_at": 1.0}}), "unknown", "UNKNOWN"),
    ("nan", dict(rate_limits={"five_hour": {"used_percentage": float("nan")}, "seven_day": {"used_percentage": 15}}), "unknown", "UNKNOWN"),
    ("bool", dict(rate_limits={"five_hour": {"used_percentage": True}, "seven_day": {"used_percentage": 15}}), "unknown", "UNKNOWN"),
    ("stale_file_99", dict(rate_limits={"five_hour": {"used_percentage": 99}, "seven_day": {"used_percentage": 15}}, age=91 * 60),
     "unknown", "STALE"),
    ("new_file_old_key_99", dict(rate_limits={"five_hour": {"used_percentage": 20}, "seven_day": {"used_percentage": 99}},
                                 key_age={"seven_day": 91 * 60}), "unknown", "STALE"),
    ("exhausted_plus_nan", dict(rate_limits={"five_hour": {"used_percentage": float("nan")}, "seven_day": {"used_percentage": 99}}),
     "exhausted", "EXHAUSTED"),
]


@pytest.mark.parametrize("name,kw,ledger,trust", LEDGER_CASES, ids=[c[0] for c in LEDGER_CASES])
def test_ledger_and_offload_agree(rl, uo, tmp_path, monkeypatch, name, kw, ledger, trust):
    p = _real(tmp_path, **kw)
    monkeypatch.setattr(uo, "RATE_CACHE", p)
    t = uo.usage_trust()
    assert t["state"] == trust
    assert rl._usage_state() == ledger
    assert rl._usage_exhausted() is (ledger == "exhausted")
    # 두 소비자가 같은 근거: offload 의 멈춤 판정과 ledger 의 exhausted 가 항상 같다
    assert uo.stop_reached(uo.read_usage()) is (ledger == "exhausted")
    assert uo.status()["trust"] == trust


def test_ledger_absent_file_unknown(rl, uo, tmp_path, monkeypatch):
    monkeypatch.setattr(uo, "RATE_CACHE", tmp_path / "none.json")
    assert rl._usage_state() == "unknown" and rl._usage_exhausted() is False


def test_ledger_trust_error_is_unknown(rl, uo, monkeypatch):
    monkeypatch.setattr(uo, "usage_trust", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert rl._usage_state() == "unknown"
    monkeypatch.setattr(uo, "usage_trust", lambda *a, **k: {"state": "???"})
    assert rl._usage_state() == "unknown"                                 # 모르는 값 = 여유 아님


def test_ledger_legacy_module_without_trust_keeps_old_path(rl, monkeypatch, tmp_path):
    """판정 함수가 없는 판(옛 모듈·시험 대역)은 종전 경로 그대로 — test_r375_a79d 4de3-3 계약 보존."""
    import types
    cache = tmp_path / "rate.json"
    cache.write_text("{}", encoding="utf-8")
    fake = types.SimpleNamespace(RATE_CACHE=cache, read_usage=lambda: {}, level_of=lambda u: (2, ""))
    monkeypatch.setitem(sys.modules, "usage_offload", fake)
    assert rl._usage_state() == "exhausted"
