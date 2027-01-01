"""12-30 «키트 결함 50건» 21~25번 — 호출 코드에 모델 버전을 박지 않고 ai-registry.yaml 한 곳에서 읽는다 · Haiku 5.5 규격.
근거: https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide (2026-12-30 확인 — 생각하는 분량이 max_tokens 에 들어감 · refusal 처리)."""
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[3]
S = ROOT / ".claude" / "scripts"
sys.path.insert(0, str(S / "lib"))
import ai_registry as reg  # noqa: E402

CALLERS = [".claude/scripts/haiku-validate.py", ".claude/scripts/route.py", ".claude/scripts/claude-auto.bat", ".claude/scripts/haiku-auto.bat",
           ".claude/hooks/track-agent-dispatch.sh", "plugins/eval_quality/scripts/score_task.py", "plugins/exec_graph/runtime/build_graph.py",
           "plugins/exec_graph/specs/multi-angle-verify.yaml", "install.bat"]
# 역할·스킬 설명 글 — 실제 모델은 정본이 정하므로 글에도 버전을 적지 않는다 («Haiku 4.5» 같은 표기 포함 · 제목 줄도 본다)
DESCRIBERS = ["plugins/eval_quality/agents/agent-01-judge.md", "plugins/eval_quality/skills/llm-as-judge.md",
              "plugins/review_qa/skills/haiku-validator.md",
              "plugins/eval_quality/commands/score-task.md", "plugins/eval_quality/README.md"]      # 같은 채점 기능의 명령·안내


@pytest.mark.parametrize("rel", CALLERS + DESCRIBERS)
def test_callers_do_not_pin_old_versions(rel):
    p = ROOT / rel
    if not p.is_file():
        pytest.skip("전파 대상에는 이 파일이 없음")
    text = p.read_text(encoding="utf-8")
    code = text if rel in DESCRIBERS else "\n".join(x for x in text.splitlines() if not x.lstrip().startswith(("#", "rem ")))
    pinned = re.findall(r"claude-(?:opus|sonnet|haiku)-[0-9][\w-]*", code)
    allowed = {"claude-opus-4-8"} if rel.endswith("route.py") else {"claude-haiku-5-5"} if rel.endswith("score_task.py") else set()
    assert set(pinned) <= allowed      # route.py = 수출 통제 안내 문구 · score_task = 정본을 못 읽을 때의 예비 이름
    if rel in DESCRIBERS:
        assert re.findall(r"(?i)\b(?:opus|sonnet|haiku)\s?[0-9]+(?:\.[0-9]+)?", code) == []


# 안내 글·도움말에 남아 있던 «Haiku 4.5» — 다른 계열의 옛 이름(호환·과거 기록 포함)은 이 시험이 보지 않는다
OLD_HAIKU_TEXT = [".claude/scripts/haiku-validate.py", "plugins/exec_orch/skills/route_dispatch.md",
                  "plugins/exec_orch/skills/prompt-techniques.md", "plugins/exec_orch/commands/effort-mythos.md"]


@pytest.mark.parametrize("rel", OLD_HAIKU_TEXT)
def test_guides_do_not_name_the_old_haiku(rel):
    p = ROOT / rel
    if not p.is_file():
        pytest.skip("전파 대상에는 이 파일이 없음")
    assert re.findall(r"(?i)haiku[ -]?4[.-]5", p.read_text(encoding="utf-8")) == []


def test_current_model_follows_registry(monkeypatch):
    assert reg.current_model("haiku") == reg.select_by_tier("fast_verify")[0]
    monkeypatch.setattr(reg, "_load", lambda: {"models": {"m-new": {"tier": "fast_verify"}, "m-off": {"tier": "balanced", "availability": "unavailable"}}})
    assert reg.current_model("haiku") == "m-new" and reg.current_model("sonnet") == "claude-sonnet-5-5"


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fake_sdk(monkeypatch, resp, seen):
    a = ModuleType("anthropic")
    a.RateLimitError = type("RateLimitError", (Exception,), {})
    a.APIError = type("APIError", (Exception,), {})
    a.Anthropic = lambda **k: NS(messages=NS(create=lambda **kw: seen.append(kw) or resp))
    monkeypatch.setitem(sys.modules, "anthropic", a)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")


def _resp(text, stop="end_turn"):
    blocks = [NS(type="thinking", thinking="", signature="s")] + ([NS(type="text", text=text)] if text else [])
    return NS(content=blocks, stop_reason=stop, usage=NS(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=None, cache_read_input_tokens=None))


@pytest.mark.parametrize("text,stop,ok", [("PASS 근거", "end_turn", True), ("", "max_tokens", False), ("앞부분만", "max_tokens", False),
                                          ("", "refusal", False), ("", "end_turn", False)])
def test_haiku_validate_rejects_incomplete_answer(monkeypatch, tmp_path, text, stop, ok):
    m, seen = _module(S / "haiku-validate.py", "hv50"), []
    _fake_sdk(monkeypatch, _resp(text, stop), seen)
    r = m.call_haiku([], [{"role": "user", "content": "x"}], tmp_path)
    assert r["success"] is ok and (ok or r["error_class"] == "incomplete")
    assert seen[0]["model"] == reg.current_model("haiku") and seen[0]["max_tokens"] >= 4096
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(seen[0])


def test_score_task_uses_registry_model_and_price_table(monkeypatch):
    from pricing import estimate_cost
    m, seen = _module(ROOT / "plugins" / "eval_quality" / "scripts" / "score_task.py", "st50"), []
    _fake_sdk(monkeypatch, _resp('{"correctness": 9}'), seen)
    r = m.call_haiku("t", "r")
    assert r["correctness"] == 9 and r["_meta"]["model"] == seen[0]["model"] == reg.current_model("haiku")
    assert r["_meta"]["cost_usd"] == round(estimate_cost(m.HAIKU_MODEL, 1000, 100), 6) and seen[0]["max_tokens"] >= 4096


def test_worker_alias_is_recorded_with_full_name():
    import record_call as rc
    assert rc._full_name("sonnet") == reg.current_model("sonnet") and rc._full_name("codex") == "codex"
    assert rc.estimate_cost(rc._full_name("haiku"), 1000, 100) is not None


def test_graph_nodes_resolve_alias():
    pytest.importorskip("yaml")
    src = (ROOT / "plugins" / "exec_graph" / "runtime" / "build_graph.py").read_text(encoding="utf-8")
    ns = {"__file__": str(ROOT / "plugins" / "exec_graph" / "runtime" / "build_graph.py")}
    exec(src[src.index("def _model_name"):src.index("def make_node_fn")], ns)
    assert ns["_model_name"]("opus") == reg.current_model("opus") and ns["_model_name"]("gemini") == "gemini"


def test_incomplete_answer_is_recorded_with_real_usage(monkeypatch, tmp_path):
    """잘린 답도 청구된다 — 실패 기록의 토큰·비용이 0 이면 안 된다."""
    m, seen, rec = _module(S / "haiku-validate.py", "hv50m"), [], []
    _fake_sdk(monkeypatch, _resp("앞부분만", "max_tokens"), seen)
    task = tmp_path / "t.md"
    task.write_text("# 작업", encoding="utf-8")
    monkeypatch.setattr(m, "record_metric", lambda **k: rec.append(k))
    monkeypatch.setattr(m, "init_schema", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["haiku-validate.py", str(task), "--worker-id", "w", "--project-root", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        m.main()
    assert e.value.code == 1 and len(rec) == 1 and not (tmp_path / "docs").exists()
    assert (rec[0]["tokens_in"], rec[0]["tokens_out"], rec[0]["error_class"], rec[0]["success"]) == (1000, 100, "incomplete", False)
    assert rec[0]["cost_usd"] > 0


def _skill(rel):
    p = ROOT / "plugins" / rel
    if not p.is_file():
        pytest.skip("전파 대상에는 원본 스킬이 없음")
    return p.read_text(encoding="utf-8")


def test_auto_compact_guide_matches_the_hook_defaults():
    """12-31 결함 점검 영역 3: 스킬은 «턴 25회면 발동» 이라 적고 훅은 사용률 85% 일 때만 알렸다."""
    guide, hook = _skill("exec_session_guard/skills/auto-compact.md"), _skill("exec_session_guard/hooks/auto-compact-check.sh")
    for name in ("COMPACT_PCT_THRESHOLD", "COMPACT_TURN_THRESHOLD", "COMPACT_GUARD_LINES", "COMPACT_COOLDOWN_TURNS"):
        value = re.search(name + r":-(\d+)", hook).group(1)
        assert re.search(rf"`{name}`\s*\((?:기본 )?{value}%?\)", guide), (name, value)


# 12-31: «/effort mythos» 가 옛 Fable 이름과 단가를 안내해, 그대로 따르면 더 비싼 옛 모델을 불렀다 — 이름은 정본의 mythos_class 첫 모델에서 읽는다
@pytest.mark.parametrize("rel", ["exec_orch/commands/effort-mythos.md", "exec_orch/skills/auto-planner.md"])
def test_mythos_guides_take_the_model_from_registry(rel):
    text = (ROOT / "plugins" / rel).read_text(encoding="utf-8")
    assert re.findall(r"(?:Opus|Sonnet|Haiku|Fable|Mythos) ?[0-9]|claude-(?:opus|sonnet|haiku|fable|mythos)-[0-9]|[$][0-9]+/[$][0-9]+", text) == []
    assert "select_by_tier('mythos_class')[0]" in text


@pytest.mark.parametrize("rel", ["exec_orch/skills/route_dispatch.md", "exec_orch/skills/prompt-techniques.md", "review_qa/skills/haiku-validator.md"])
def test_routing_guides_do_not_copy_prices_or_versions(rel):
    """가격·모델 판 번호는 pricing.py·ai-registry.yaml 이 정본 · 없는 상태 파일을 안내하지 않는다."""
    text = _skill(rel)
    assert re.findall(r"\$\d|(?:Opus|Sonnet|Haiku|Fable|Mythos|Gemini) ?\d(?!M)|CLAUDE_\w+_\d|metrics\.db|workers\.db|budget_tokens: \d+|budget-guard\.sh|state/quota-check\.sh|200k tokens|claude-(?:opus|sonnet|haiku|fable)-\d|자정 UTC에 자동 reset|state_db\.py -c", text) == []


def test_external_context_windows_match_official_limits():
    """2027-01-01: gemini·gpt-5.2 를 2M 으로 적어 120만·180만 토큰 입력에 gemini 를 고르던 것 (공식 입력 한도 1,048,576 · 400,000)."""
    assert (reg.get_context_window("gemini"), reg.get_context_window("gpt-5.2")) == (1_048_576, 400_000)
    assert [reg.preferred_for(k, 1_200_000) for k in ("design", "implement", "verify")] == [None] * 3


def test_shut_down_gemini_models_are_not_recommended():
    """2.0 Flash(2026-06-01)와 1.5 Pro 는 공식 종료 — 실행 명령·기본값·설치 안내가 다시 가리키지 않게 한다 (종료됐다는 설명은 허용)."""
    files = [*ROOT.glob("plugins/**/*.md"), *ROOT.glob(".claude/rules/*.md"), *ROOT.glob("templates/standalone/*"), ROOT / "GEMINI.md",
             ROOT / "install_gemini.ps1", ROOT / ".claude/config/ai-registry.yaml"]
    bad = [f"{p.name}: {m}" for p in files if p.is_file()
           for m in re.findall(r"gemini-(?:2[.-]0|1[.-]5)-[\w-]+", p.read_text(encoding="utf-8", errors="replace"))]
    assert bad == []
