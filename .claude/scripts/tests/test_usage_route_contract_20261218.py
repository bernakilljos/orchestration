"""R375 04046372 P0-2 (사용자 긴급 보완 12-18): 사용량 위임 대상을 고른 뒤 registry 가 Claude 로 되돌리지 않는다 · 멈춤선에서 Claude 신규 선택 금지.

재현된 반례 (지시서 SOURCE 절 · 실제 router·usage_offload·ai_registry·ai-registry.yaml + 임시 캐시 + CLI 존재/quota 허용 모의):
  implement 90/91/95/99 → offload=codex 인데 selected=claude-sonnet-4-6 · verify 95/99 → offload=gemini 인데 selected=claude-haiku-4-5
  (reason 에는 위임 표시가 남음) · 99% 에서도 router 가 Claude 를 선택.
유료 호출·실제 사용량 캐시·운영 DB 없음 (캐시 = tmp_path · quota/예산 함수는 대역).
"""
import importlib
import json
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
TOK = 1000


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for k in ("USAGE_OFFLOAD_CODEX_PCT", "USAGE_OFFLOAD_GEMINI_PCT", "USAGE_STOP_PCT", "USAGE_CACHE_MAX_AGE_SEC"):
        monkeypatch.delenv(k, raising=False)
    import usage_offload
    uo = importlib.reload(usage_offload)
    import ai_registry as ar
    import router as rt
    monkeypatch.setattr(ar, "_CACHE", None)
    monkeypatch.setattr(rt, "check_daily_rollover", lambda *a, **k: None)          # 운영 orca.db 접근 차단 (격리)
    monkeypatch.setattr(rt, "is_breaker_tripped", lambda *a, **k: False)
    out = set()
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda name, *a, **k: name in out)
    monkeypatch.setattr(rt, "estimate_cost", lambda *a, **k: 0.0)                  # 비용 0 모의 (유료 호출 없음)
    cli = {"codex": True, "gemini": True}
    monkeypatch.setattr(uo, "cli_available", lambda ai: cli.get(ai, False))
    cache = tmp_path / "rate-limits.json"
    monkeypatch.setattr(uo, "RATE_CACHE", cache)

    def set_usage(five=None, seven=15, raw=None):
        if raw is not None:
            cache.write_text(raw, encoding="utf-8")
            return
        if five is None:
            cache.unlink(missing_ok=True)
            return
        t = time.time()
        cache.write_text(json.dumps({"rate_limits": {
            "five_hour": {"used_percentage": five, "resets_at": t + 3600},
            "seven_day": {"used_percentage": seven, "resets_at": t + 86400}}, "ts": t, "key_ts": {"five_hour": t, "seven_day": t}}),
            encoding="utf-8")
    return type("E", (), {"rt": rt, "uo": uo, "set": staticmethod(set_usage), "quota_out": out, "cli": cli})


def _is_claude(ai) -> bool:
    return ai.value.startswith("claude")


EXPECT = [  # (세션 %, 작업, 기대 선택)  — claude = 평소 라우팅(대조)
    (89, "implement", "claude"), (89, "verify", "claude"),
    (90, "implement", "codex"), (90, "verify", "claude"),
    (91, "implement", "codex"), (91, "verify", "claude"),
    (95, "implement", "codex"), (95, "verify", "gemini"),
    (99, "implement", "codex"), (99, "verify", "gemini"),
]


@pytest.mark.parametrize("pct,kind,want", EXPECT, ids=[f"{p}-{k}" for p, k, _ in EXPECT])
def test_offload_target_is_not_repromoted_to_claude(env, pct, kind, want):
    rt = env.rt
    # codex 는 registry context_window(128000) ≤ 출력 여유라 크기를 아는 입력(>0)에선 64차 M01 크기 검증에서 떨어진다 (아래 별도 시험)
    #   → registry 재승격 결함만 분리해 보려고 codex 조건은 크기 모름(0 · 활성 여부만) 으로 돌린다
    tok = 0 if want == "codex" else TOK
    env.set(None)
    base = rt.route(rt.TaskType(kind), tok)                 # 캐시 없음 = 평소 라우팅
    env.set(pct)
    d = rt.route(rt.TaskType(kind), tok)
    tgt = env.uo.offload_target(kind)
    if want == "claude":
        assert tgt is None
        assert (d.ai, d.fallback_chain, d.reason) == (base.ai, base.fallback_chain, base.reason)   # 대조군 동등
        assert _is_claude(d.ai)
    else:
        assert tgt == want
        assert _is_claude(base.ai)                          # 같은 입력이 평소엔 Claude
        assert d.ai.value == want, d.reason                 # 위임 표시와 실제 선택이 일치
        assert f"usage-offload L{1 if pct < 95 else 2}" in d.reason


@pytest.mark.parametrize("pct", [90, 95, 99])
def test_offload_target_rejected_by_size_is_reported_not_disguised(env, pct):
    """위임 대상이 크기 검증에서 떨어지면: 멈춤선 아래 = Claude 유지 + 사유 명시(«위임함» 표시 X) · 멈춤선 = 보류."""
    rt = env.rt
    env.set(pct)
    assert env.uo.offload_target("implement") == "codex"
    d = rt.route(rt.TaskType.IMPLEMENT, TOK)
    if pct < 99:
        assert _is_claude(d.ai) and "선택 불가(입력+출력 여유 부족)" in d.reason and "usage-offload L" not in d.reason
    else:
        assert d.ai == rt.AiChoice.WAIT and "멈춤선" in d.reason and "codex" in d.reason


def test_stop_line_never_selects_claude(env):
    """99%(유효 측정) — 어떤 작업·fallback 으로도 Claude 신규 선택 없음 · 위임 대상이 없으면 명시적 보류."""
    rt = env.rt
    env.set(99)
    for kind in ("design", "implement", "refactor", "verify", "document", "simple"):
        for amb in (False, True):
            d = rt.route(rt.TaskType(kind), TOK, is_ambiguous=amb)
            assert not _is_claude(d.ai), (kind, amb, d.ai, d.reason)
            assert not any(_is_claude(a) for a in d.fallback_chain), (kind, d.fallback_chain)
            if kind == "design" or amb:                     # 설계·애매한 작업은 Gemini 자동 채택 X (D10) → 보류
                assert d.ai == rt.AiChoice.WAIT and "멈춤선" in d.reason
    # 위임 대상 CLI 없음·quota 초과 → Claude 로 되돌아가지 않고 보류
    env.cli["codex"] = False
    d = rt.route(rt.TaskType.IMPLEMENT, TOK)
    assert d.ai == rt.AiChoice.WAIT and "멈춤선" in d.reason
    env.cli["codex"] = True
    env.quota_out.add("codex")
    for tok in (0, TOK):
        d = rt.route(rt.TaskType.IMPLEMENT, tok)
        assert d.ai == rt.AiChoice.WAIT and "멈춤선" in d.reason
    # 재시도 승격(작은 모델 실패 → Opus) 경로도 우회 불가
    env.quota_out.clear()
    d = rt.route(rt.TaskType.SIMPLE, TOK, retry_count=1, prior_ai=rt.AiChoice.CLAUDE_HAIKU_4_5)
    assert not _is_claude(d.ai)


def test_below_stop_line_keeps_claude_when_target_unavailable(env):
    """95%(위임 단계) — 대상 CLI 없음·quota 초과면 종전대로 Claude 유지 (90/95 는 정지 기준이 아니다)."""
    rt = env.rt
    env.set(95)
    env.quota_out.add("codex")
    d = rt.route(rt.TaskType.IMPLEMENT, TOK)
    assert _is_claude(d.ai) and "usage-offload" not in d.reason
    env.quota_out.clear()
    env.cli["gemini"] = False
    d = rt.route(rt.TaskType.VERIFY, TOK)
    assert _is_claude(d.ai) and "usage-offload" not in d.reason
    d = rt.route(rt.TaskType.DESIGN, TOK)                   # 설계는 어느 위임 단계든 Claude
    assert _is_claude(d.ai)


@pytest.mark.parametrize("raw", ["{}", "{oops", '{"rate_limits": {"five_hour": {"used_percentage": NaN}}}'])
def test_untrusted_cache_routes_as_before(env, raw):
    """손상·빈 캐시(UNKNOWN) — 위임·멈춤을 지어내지 않는다 (평소 라우팅 · 종전 계약 «미측정은 넘기지 않음»)."""
    rt = env.rt
    env.set(None)
    base = [(rt.route(rt.TaskType(k), TOK).ai) for k in ("implement", "verify", "design")]
    env.set(raw=raw)
    assert [(rt.route(rt.TaskType(k), TOK).ai) for k in ("implement", "verify", "design")] == base


def test_exhausted_key_with_unknown_other_still_blocks(env):
    rt = env.rt
    t = time.time()
    env.set(raw=json.dumps({"rate_limits": {"five_hour": {"used_percentage": float("nan"), "resets_at": t + 60},
                                            "seven_day": {"used_percentage": 99.5, "resets_at": t + 60}},
                            "ts": t, "key_ts": {"five_hour": t, "seven_day": t}}))
    d = rt.route(rt.TaskType.DESIGN, TOK)
    assert d.ai == rt.AiChoice.WAIT and "멈춤선" in d.reason
