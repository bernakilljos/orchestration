"""R375 62차 M01: 모델 선택이 입력+출력 여유를 context_window 로 검증 — 레지스트리는 시험용 사본(_CACHE)만 · 운영 YAML 미변경."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import ai_registry as ar  # noqa: E402

REG = {
    "models": {
        "big-default": {"tier": "default", "context_window": 1000, "availability": "active"},
        "small-default2": {"tier": "default", "context_window": 300, "availability": "active"},
        "fb": {"tier": "fallback", "context_window": 500, "availability": "active"},
        "bal": {"tier": "balanced", "context_window": 400, "availability": "active"},
        "nocw": {"tier": "fast_verify", "availability": "active"},
        "long": {"tier": "long_context", "context_window": 5000, "availability": "active"},
        "down": {"tier": "default", "context_window": 99999, "availability": "unavailable"},
    },
    "routing_thresholds": {"small_task_tokens": 10, "recall_task_tokens": 100000, "output_reserve_tokens": 100},
}


@pytest.fixture(autouse=True)
def _reg(monkeypatch):
    import copy
    monkeypatch.setattr(ar, "_CACHE", copy.deepcopy(REG))


def test_tier_priority_preserved_when_fits():
    assert ar.preferred_for("design", 0) == "big-default"           # 크기 모름 = 종전 우선순위 그대로
    assert ar.preferred_for("design", 500) == "big-default"


def test_boundary_input_plus_reserve():
    assert ar.fits("big-default", 900) is True                       # 900 + 100 = 1000 (경계 포함)
    assert ar.fits("big-default", 901) is False


def test_skips_to_next_model_or_tier_and_long_context():
    assert ar.preferred_for("design", 950) == "long"                 # default·fallback·cost_fallback 모두 부족 → long_context
    assert ar.preferred_for("document", 250) == "bal"                # balanced 400 ≥ 350
    assert ar.preferred_for("document", 350) == "long"


def test_unregistered_context_and_unavailable_never_picked_for_big_input():
    assert ar.fits("nocw", 50) is False                              # context_window 미등록 = 판정 불가 → 안 맞음
    assert ar.fits("nocw", 0) is True
    assert ar.fits("down", 10) is False                              # 비활성


def test_all_insufficient_returns_none_not_forced():
    assert ar.preferred_for("design", 10**7) is None                 # 맞는 모델 없음 = 분할·보류 (억지 선택 X)
    assert ar.fallback_chain("big-default", 10**7) == []


def test_fallback_chain_filters_by_tokens():
    ch = ar.fallback_chain("big-default", 450)
    assert "small-default2" not in ch and "bal" not in ch and "long" in ch
    assert "fb" not in ch                                            # 500 < 450+100


@pytest.mark.parametrize("tok", [-1, "100", 1.5, True])
def test_63_invalid_tokens_never_fit(tok):
    assert ar.fits("big-default", tok) is False


@pytest.mark.parametrize("reserve", [-5, "x", 1.5])
def test_63_invalid_reserve_fails_closed(monkeypatch, reserve):
    import copy
    reg = copy.deepcopy(REG)
    reg["routing_thresholds"]["output_reserve_tokens"] = reserve
    monkeypatch.setattr(ar, "_CACHE", reg)
    assert ar.fits("big-default", 10) is False
    assert ar.fits("big-default", 0) is True                       # 크기 모름 = 활성만 (reserve 미사용)


def test_63_fallback_chain_excludes_inactive_even_without_tokens():
    assert "down" not in ar.fallback_chain("big-default", 0)


def test_63_router_holds_instead_of_forcing_default_when_nothing_fits(monkeypatch):
    """실제 소비자 router.route: registry 가 None 이면 기존 분기가 context 를 보지 않고 기본 모델을 강제 선택하던 것 → WAIT + 분할 사유."""
    import router as rt
    monkeypatch.setattr(rt, "registry_preferred", lambda *a, **k: None)
    monkeypatch.setattr(rt, "check_daily_rollover", lambda *a, **k: None)   # 운영 orca.db 접근 차단 (격리)
    monkeypatch.setattr(rt, "is_breaker_tripped", lambda *a, **k: False)
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda *a, **k: False)
    d = rt.route(rt.TaskType.DESIGN, 10 ** 7)
    assert d.ai == rt.AiChoice.WAIT and "분할" in d.reason
    d2 = rt.route(rt.TaskType.DESIGN, -3)
    assert d2.ai == rt.AiChoice.WAIT


def test_64_router_final_choice_always_fits_or_waits(monkeypatch):
    """64차: registry 선택이 None 이어도 다른 활성 모델 하나가 맞으면 하드코딩 분기(DESIGN → Opus 1M)로 내려가 맞지 않는 모델을
    고르던 것 → 최종 선택 모델 자체를 검증 (실제 운영 레지스트리 · 상태 DB 는 대역)."""
    import router as rt
    monkeypatch.setattr(ar, "_CACHE", None)                          # 실제 ai-registry.yaml
    monkeypatch.setattr(rt, "registry_preferred", lambda *a, **k: None)
    monkeypatch.setattr(rt, "check_daily_rollover", lambda *a, **k: None)
    monkeypatch.setattr(rt, "is_breaker_tripped", lambda *a, **k: False)
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda *a, **k: False)
    for kind in (rt.TaskType.DESIGN, rt.TaskType.IMPLEMENT, rt.TaskType.VERIFY, rt.TaskType.DOCUMENT, rt.TaskType.SIMPLE):
        d = rt.route(kind, 1_500_000)
        assert d.ai == rt.AiChoice.WAIT or ar.fits(d.ai.value, 1_500_000), (kind, d.ai, d.reason)
        d0 = rt.route(kind, 1000)
        assert d0.ai != rt.AiChoice.WAIT                              # 작은 입력 = 종전 우선순위 (오차단 X)


def _iso_router(monkeypatch, quota_out=()):
    import router as rt
    monkeypatch.setattr(rt, "check_daily_rollover", lambda *a, **k: None)          # 운영 orca.db 접근 차단 (격리)
    monkeypatch.setattr(rt, "is_breaker_tripped", lambda *a, **k: False)
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda name, *a, **k: name in quota_out)
    import usage_offload as _uo
    monkeypatch.setattr(_uo, "offload_target", lambda *a, **k: None)                # 사용률 위임 끔 (결정적)
    return rt


def test_65_router_rejects_bool_float_none_tokens(monkeypatch):
    rt = _iso_router(monkeypatch)
    for bad in (True, False, 5000.0, None, "5000"):
        d = rt.route(rt.TaskType.DESIGN, bad)
        assert d.ai == rt.AiChoice.WAIT and "형식 오류" in d.reason, bad


def test_65_router_returned_fallback_chain_is_safe(monkeypatch):
    """반환 fallback_chain = 선택 모델 제외 · quota 초과 제외 · 크기 안 맞는 후보 제외 (실제 운영 레지스트리)."""
    monkeypatch.setattr(ar, "_CACHE", None)
    rt = _iso_router(monkeypatch, quota_out=("gemini",))
    for kind in (rt.TaskType.DESIGN, rt.TaskType.IMPLEMENT, rt.TaskType.VERIFY, rt.TaskType.DOCUMENT, rt.TaskType.SIMPLE):
        for tok in (1000, 300_000, 900_000, 1_500_000):
            d = rt.route(kind, tok)
            if d.ai == rt.AiChoice.WAIT:
                assert d.fallback_chain == []
                continue
            assert d.ai not in d.fallback_chain
            for fb in d.fallback_chain:
                assert fb.value != "gemini" and ar.fits(fb.value, tok), (kind, tok, fb)


def test_65_router_registry_unknown_large_input_holds_small_keeps_contract(monkeypatch):
    rt = _iso_router(monkeypatch)
    monkeypatch.setattr(ar, "_CACHE", {})                                            # registry 비어 있음·손상
    small = rt.route(rt.TaskType.DESIGN, 5000)
    assert small.ai not in (rt.AiChoice.WAIT, rt.AiChoice.BREAKER) and "검증 불가" in small.reason   # 종전 계약 + UNKNOWN 표시
    big = rt.route(rt.TaskType.DESIGN, 500_000)
    assert big.ai == rt.AiChoice.WAIT and "UNKNOWN" in big.reason and "분할" in big.reason
    monkeypatch.setenv("ORCA_ROUTE_UNVERIFIED_MAX_TOKENS", "1000000")
    assert rt.route(rt.TaskType.DESIGN, 500_000).ai != rt.AiChoice.WAIT              # 이름 붙인 설정으로만 조정
