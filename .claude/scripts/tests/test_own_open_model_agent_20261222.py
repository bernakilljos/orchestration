"""12-22 R375 실측: 하위 에이전트에 맡긴 개발 배정이 «이 세션이 시작한 개발 배정이 끝나지 않음 (계속 개발)» 로 다시 안내됨.

실기록: dispatch-log start cid=R375@c5b529f1de05c125 agent="opus-gate-rechunk" (Opus 하위 에이전트 실행 중)
→ Stop 훅이 같은 안내로 4회 연속 막음. 원인: request-ledger.independent_next 의 own_open 이
«위임» 을 실행자 이름 앞머리 (subagent|agent|codex|gemini|haiku|...) 로만 판정 → 모델명(opus·sonnet·fable)
이나 Agent 도구 원시 id(a + 16 hex) 로 기록한 배정을 메인 몫으로 셈.
계약 유지: 메인이 직접 맡은 배정(main·claude·이름 없음)은 그대로 «계속 개발» 안내.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py")
SID = "sess-test-ownopen"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_ownopen", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text(json.dumps({"starvation_hold_max": 2}), encoding="utf-8")
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": []}), encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    return m


def _msg(rl, agent):
    cid = "R375@c5b529f1de05c125"
    rl.cmd_dispatch("start", cid, agent=agent)
    payload = {"session_id": SID, "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "type": "subagent", "description": "하위 에이전트"}]}
    return cid, rl.independent_next(payload, data={"requests": []})


@pytest.mark.parametrize("agent", ["opus-gate-rechunk", "sonnet-impl", "fable-04046372", "Opus 5.5 설계",
                                   "a8d4a4152221d2a6e", "mythos-long"])
def test_delegated_model_agent_not_reannounced(rl, agent):
    cid, msg = _msg(rl, agent)
    assert "이 세션이 시작한 개발 배정이 끝나지 않음" not in msg, (agent, msg)


@pytest.mark.parametrize("agent", ["main", "claude"])
def test_main_owned_still_reannounced(rl, agent):
    cid, msg = _msg(rl, agent)
    assert f"{cid} — 이 세션이 시작한 개발 배정이 끝나지 않음" in msg, (agent, msg)


@pytest.mark.parametrize("agent", ["opusx", "fabled", "a8d4"])
def test_lookalike_not_treated_as_delegated(rl, agent):
    """단어 경계 — 모델명으로 시작하는 다른 낱말·짧은 hex 는 위임으로 보지 않는다 (메인 몫 유지)."""
    cid, msg = _msg(rl, agent)
    assert f"{cid} — 이 세션이 시작한 개발 배정이 끝나지 않음" in msg, (agent, msg)
