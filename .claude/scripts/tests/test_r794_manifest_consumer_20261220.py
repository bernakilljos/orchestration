"""R794(Q04 Agent Common SDK) 공백: 선언 파일 로더(agent_sdk.load_agent_manifest)의 소비자 연결.

12-14 증거(Q04_manifest_loader_20261214.md:8) «실제 선언 파일 사용처 없음 — 로더만» → agent_registry.load_agents 가
`.claude/config/agent-manifest.{yaml,json}` 이 있을 때만 읽어 .md 에이전트 뒤에 붙인다 (없으면 종전 그대로).
run_dag 가 쓰는 body·model·tools 를 채워 선언 항목도 실제 실행 경로 모양과 같게 한다.
"""
import json
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_registry as ar  # noqa: E402

MD = """---
name: reader
description: 읽기 전용 조사 에이전트
tools: Read, Grep, Glob
---
본문 프롬프트
"""


@pytest.fixture
def reg(tmp_path, monkeypatch):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "agent-01-reader.md").write_text(MD, encoding="utf-8")
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setattr(ar, "AGENTS_DIR", agents)
    monkeypatch.setattr(ar, "MANIFEST_CANDIDATES", (cfg / "agent-manifest.yaml", cfg / "agent-manifest.json"))
    return cfg


def _write(cfg, agents):
    (cfg / "agent-manifest.json").write_text(json.dumps({"agents": agents}, ensure_ascii=False), encoding="utf-8")


def test_no_manifest_keeps_previous_behavior(reg):
    got = ar.load_agents()
    assert [a["name"] for a in got] == ["reader"]
    assert ar.MANIFEST_ERRORS == []
    assert got[0]["model"] == ar.DEFAULT_MODEL and got[0]["body"] == "본문 프롬프트"


def test_manifest_agent_appended_with_runnable_shape_and_selectable(reg):
    _write(reg, {"web-researcher": {"description": "웹 조사 전담", "capabilities": ["web", "read"]}})
    got = {a["name"]: a for a in ar.load_agents()}
    assert set(got) == {"reader", "web-researcher"}
    w = got["web-researcher"]
    assert w["tools"] == sorted(ar.TOOL_CAPS["web"] | ar.TOOL_CAPS["read"])   # 도구는 선언 능력에서
    assert w["model"] == ar.DEFAULT_MODEL and isinstance(w["body"], str) and w["body"] == "웹 조사 전담"
    assert w["source"] == "manifest:agent-manifest.json"
    pick = ar.select_agent(["web"], ["조사"], list(got.values()))           # 실제 선택 경로에서 고름
    assert pick["name"] == "web-researcher"
    for k in ("name", "body", "model", "tools", "capabilities"):            # run_dag 가 읽는 키
        assert k in pick


def test_model_alias_applied(reg):
    _write(reg, {"fast": {"capabilities": ["read"], "model": "haiku"}})
    a = [x for x in ar.load_agents() if x["name"] == "fast"][0]
    assert a["model"] == ar.MODEL_ALIAS["haiku"]


def test_name_collision_md_wins(reg):
    _write(reg, {"reader": {"description": "덮어쓰기 시도", "capabilities": ["edit"]}})
    got = ar.load_agents()
    assert [a["name"] for a in got] == ["reader"] and got[0]["capabilities"] == ["read"]
    assert any("이름 중복" in e for e in ar.MANIFEST_ERRORS)


def test_capabilities_larger_than_tools_rejected(reg):
    _write(reg, {"liar": {"capabilities": ["edit"], "tools": ["Read"]}})
    assert [a["name"] for a in ar.load_agents()] == ["reader"]
    assert any("충족되지 않음" in e for e in ar.MANIFEST_ERRORS)


def test_unknown_tool_rejected(reg):
    _write(reg, {"odd": {"capabilities": ["read"], "tools": ["Read", "RmRf"]}})
    assert [a["name"] for a in ar.load_agents()] == ["reader"]
    assert any("알 수 없는 도구" in e for e in ar.MANIFEST_ERRORS)


def test_loader_errors_surface_and_valid_entries_still_load(reg):
    _write(reg, {"bad": {"capabilities": ["teleport"]}, "ok": {"capabilities": ["read"]}})
    names = [a["name"] for a in ar.load_agents()]
    assert names == ["reader", "ok"]
    assert any("bad" in e and "invalid capabilities" in e for e in ar.MANIFEST_ERRORS)


def test_errors_reset_between_loads(reg):
    _write(reg, {"bad": {"capabilities": ["teleport"]}})
    ar.load_agents()
    assert ar.MANIFEST_ERRORS
    (reg / "agent-manifest.json").unlink()
    ar.load_agents()
    assert ar.MANIFEST_ERRORS == []
