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
