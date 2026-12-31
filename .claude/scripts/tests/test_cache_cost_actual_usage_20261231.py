"""12-31 캐시 비용 기록 결함 — 공식 근거: platform.claude.com 의 prompt-caching · pricing 문서 (12-31 본문 확인).

- total_input = cache_read + cache_creation + input_tokens (input_tokens 에는 캐시 토큰이 없다)
  종전: API 의 input_tokens 를 «캐시 포함 합계» 를 받는 estimate_cost 에 그대로 넘겨 캐시만큼 또 뺐다 → 비용이 적게 기록
- Haiku 5.5 는 프롬프트(캐시 포함) 10만 토큰 초과 요청의 단가가 5배
- 캐시 최소 길이와 읽기 배율은 모델마다 다르다
"""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[3]
S = ROOT / ".claude" / "scripts"
sys.path.insert(0, str(S / "lib"))

import pricing  # noqa: E402
import prompt_cache as pc  # noqa: E402

M = "claude-haiku-5-5"
WANT_READ = (3000 * 0.1 + 500 * 0.5 + 20000 * 0.01) / 1e6
WANT_WRITE = (3000 * 0.1 + 500 * 0.5 + 20000 * 0.125) / 1e6


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fake_sdk(monkeypatch, text, read, write):
    usage = NS(input_tokens=3000, output_tokens=500, cache_read_input_tokens=read, cache_creation_input_tokens=write)
    resp = NS(content=[NS(type="text", text=text)], stop_reason="end_turn", usage=usage)
    a = ModuleType("anthropic")
    a.RateLimitError = type("RateLimitError", (Exception,), {})
    a.APIError = type("APIError", (Exception,), {})
    a.Anthropic = lambda **k: NS(messages=NS(create=lambda **kw: resp))
    monkeypatch.setitem(sys.modules, "anthropic", a)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")


@pytest.mark.parametrize("read,write,want", [(20000, 0, WANT_READ), (0, 20000, WANT_WRITE)])
def test_score_task_cost_does_not_subtract_cache_twice(monkeypatch, read, write, want):
    m = _module(ROOT / "plugins" / "eval_quality" / "scripts" / "score_task.py", "st1231")
    monkeypatch.setattr(m, "HAIKU_MODEL", M)
    _fake_sdk(monkeypatch, '{"correctness": 9}', read, write)
    assert m.call_haiku("t", "r")["_meta"]["cost_usd"] == pytest.approx(want, abs=1e-6)


@pytest.mark.parametrize("text,code", [("PASS 근거", 0), ("", 1)])
def test_haiku_validate_records_full_cost(monkeypatch, tmp_path, text, code):
    m, rec = _module(S / "haiku-validate.py", "hv1231"), []
    monkeypatch.setattr(m, "HAIKU_MODEL", M)
    _fake_sdk(monkeypatch, text, 20000, 0)
    task = tmp_path / "t.md"
    task.write_text("# 작업", encoding="utf-8")
    monkeypatch.setattr(m, "record_metric", lambda **k: rec.append(k))
    monkeypatch.setattr(m, "init_schema", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["x", str(task), "--worker-id", "w", "--project-root", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        m.main()
    assert e.value.code == code
    assert rec[0]["cost_usd"] == pytest.approx(WANT_READ, abs=1e-6)


@pytest.mark.parametrize("read,want", [(97_000, (3000 * 0.1 + 500 * 0.5 + 97_000 * 0.01) / 1e6),
                                       (97_001, (3000 * 0.5 + 500 * 2.5 + 97_001 * 0.05) / 1e6)])
def test_haiku_55_long_prompt_rate(read, want):
    u = {"input_tokens": 3000, "output_tokens": 500, "cache_read_input_tokens": read}
    assert pricing.usage_cost(M, u) == pytest.approx(want, abs=1e-6)
    assert pricing.estimate_cost(M, 3000 + read, 500, cache_hit_tokens=read) == pytest.approx(want, abs=1e-6)


def test_long_rate_only_where_official():
    u = {"input_tokens": 1_000_000, "output_tokens": 0}
    assert pricing.usage_cost("claude-opus-5-6", u) == 4.0 and pricing.usage_cost("claude-haiku-4-5", u) == 1.0


@pytest.mark.parametrize("model,least", [("claude-opus-5-6", 512), (M, 512), ("claude-sonnet-5", 1024), ("claude-sonnet-5-6", 512),
                                         ("claude-opus-4-7", 2048), ("claude-haiku-4-5", 4096), ("claude-haiku-4-5-20251001", 4096)])
def test_cache_minimum_follows_model(model, least):
    assert not pc.estimate_cached_tokens(["x" * 4 * least], model=model)["warnings"]
    assert pc.estimate_cached_tokens(["x" * 4 * (least - 1)], model=model)["warnings"]


@pytest.mark.parametrize("model,ratio", [("claude-opus-5-6", 0.05), ("claude-fable-5-2", 0.025), (M, 0.1)])
def test_savings_use_model_read_ratio(model, ratio):
    assert pc.estimate_caching_savings(100, 1000, 1000, model=model)["cache_hit_cost"] == pytest.approx(1000 * ratio)
