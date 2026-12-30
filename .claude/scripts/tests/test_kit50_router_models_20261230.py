"""12-30 «키트 결함 50건» 21번 — 라우터가 옛 모델 이름을 고르지 않고 ai-registry.yaml 의 현재 활성 모델을 고른다."""
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import ai_registry as reg  # noqa: E402
import router as rt  # noqa: E402


@pytest.fixture(autouse=True)
def _free(monkeypatch):
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda n: False)
    monkeypatch.setattr(rt, "is_breaker_tripped", lambda: False)
    monkeypatch.setattr(rt, "check_daily_rollover", lambda: None)


@pytest.mark.parametrize("task", ["design", "implement", "verify", "document", "simple", "refactor"])
def test_choice_is_registry_preferred(task):
    assert rt.route(rt.TaskType(task), 5000).ai.value == reg.preferred_for(task, 5000)


def test_ambiguous_uses_first_active_default_model():
    assert rt.route(rt.TaskType.IMPLEMENT, 5000, is_ambiguous=True).ai.value == reg.select_by_tier("default")[0]


def test_quota_of_the_chosen_model_is_checked(monkeypatch):
    """고른 모델 자신의 한도를 본다 — 종전엔 옛 이름의 한도를 봐서 한도에 닿은 모델을 계속 골랐다."""
    top = reg.preferred_for("design", 5000)
    monkeypatch.setattr(rt, "is_quota_exceeded", lambda n: n == top)
    d = rt.route(rt.TaskType.DESIGN, 5000)
    assert d.ai.value != top and d.ai.value.startswith("claude")


def test_old_names_map_to_same_tier_and_unknown_is_rejected():
    assert rt.AiChoice("claude-opus-4-7") is rt.AiChoice.CLAUDE_OPUS_4_7
    assert rt.AiChoice("claude-haiku-4-5") is rt.AiChoice.CLAUDE_HAIKU_4_5
    with pytest.raises(ValueError):
        rt.AiChoice("claude-없는-모델")


def test_without_yaml_every_reader_agrees():
    """PyYAML 이 없으면 간이 파서가 등급을 못 읽는다 — 라우터와 역할 별칭이 서로 다른(더 옛) 이름으로 내려가면 안 된다."""
    code = ("import sys; sys.modules['yaml'] = None; sys.path.insert(0, %r); import router as t, agent_registry as a, ai_registry as r; "
            "print(t.AiChoice.CLAUDE_OPUS_4_7.value, a.MODEL_ALIAS['opus'], r.current_model('opus'))" % str(LIB))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.stdout.split() == ["claude-opus-5-5"] * 3, r.stderr[-400:]


def test_registry_without_models_uses_last_resort_names():
    code = ("import sys; sys.path.insert(0, %r); import ai_registry as r; r._load = lambda: {}; import router as t; "
            "print(t.AiChoice.CLAUDE_OPUS_4_7.value, t.AiChoice.CLAUDE_SONNET_4_6.value, t.AiChoice.CLAUDE_HAIKU_4_5.value)" % str(LIB))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.stdout.split() == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"], r.stderr[-400:]
