"""12-15 사용자 «(하) general-purpose 🟣상 — 상이 아니라 하자나»: 지정 없는(inherit) 서브에이전트의 실제 모델 =
CLAUDE_CODE_SUBAGENT_MODEL. 엔진 줄(AgentRow · 실제 모델)은 하인데 설명 접두·기록은 inherit=상 이었다 (상태줄 _grade 와 판정 불일치)."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "tool"
sys.path.insert(0, str(HOOKS.parent / "prompt"))
sys.path.insert(0, str(HOOKS))
_sp = importlib.util.spec_from_file_location("tad", HOOKS / "track_agent_dispatch.py")
tad = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(tad)


def _tag(monkeypatch, tmp_path, ti):
    monkeypatch.setattr(tad, "project_path", lambda ctx, *p: str(tmp_path.joinpath(*p)))
    r = tad._tag_description(SimpleNamespace(payload={}), ti, ti.get("subagent_type", "general-purpose"))
    return json.loads(r.out)["hookSpecificOutput"]["updatedInput"]["description"]


def test_inherit_uses_subagent_model_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "claude-haiku-4-5-20251001")
    assert _tag(monkeypatch, tmp_path, {"description": "조사", "subagent_type": "general-purpose"}).startswith("🟢하 ")


def test_no_env_keeps_inherit_as_main_grade(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_SUBAGENT_MODEL", raising=False)
    assert _tag(monkeypatch, tmp_path, {"description": "조사", "subagent_type": "general-purpose"}).startswith("🟣상 ")


def test_explicit_model_not_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "claude-haiku-4-5-20251001")
    assert _tag(monkeypatch, tmp_path, {"description": "조사", "model": "sonnet"}).startswith("🔵중 ")
    assert tad._effective("opus") == "opus" and tad._effective("") == "claude-haiku-4-5-20251001"


def test_inherit_builtin_ignores_env_explore_is_main_grade(monkeypatch, tmp_path):
    """12-15 사용자 «(상) Explore 🟢하 — 상인데 왜 하»: Explore 정의 = inherit(메인 모델) · 환경변수 미적용 (실제 응답 opus)."""
    monkeypatch.setenv("CLAUDE_CODE_SUBAGENT_MODEL", "claude-haiku-4-5-20251001")
    for t in ("Explore", "Plan", "claude-code-guide"):
        assert _tag(monkeypatch, tmp_path, {"description": "조사", "subagent_type": t}).startswith("🟣상 "), t
    assert tad._effective("inherit") == "inherit"
