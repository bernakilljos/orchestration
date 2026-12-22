"""12-22 사용자 «mods 와 statusline 상이 2개야 1개야 쫌 맞춰»: 상태줄 서브 줄(active-agents.json)이 실제 실행 목록과 어긋남.
재현 원인 2가지:
 ① SubagentStart 를 «같은 종류 중 가장 오래 기다린 요청» 과 짝지어 이름·등급을 붙임 → 한 번에 여러 개 띄우면 뒤바뀜
    (실측: 🟢하 재측정 에이전트가 «🟣상 setup 모듈» 로 기록)
 ② SendMessage 로 다시 깨운 에이전트는 SubagentStart 가 없어 기록 0건 (mods 패널엔 보임)
기대: 훅 입력의 공식 background_tasks(Claude Code 가 주는 실행 목록 = mods 패널과 같은 정본)로 이름을 붙이고 목록을 맞춘다.
TAD_SRC 로 다른 판(HEAD 사본)을 불러 역검증."""
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "tool"
sys.path.insert(0, str(HOOKS.parent / "prompt"))
sys.path.insert(0, str(HOOKS))
SRC = Path(os.environ.get("TAD_SRC") or HOOKS / "track_agent_dispatch.py")
_sp = importlib.util.spec_from_file_location("tad_bg_under_test", SRC)
tad = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(tad)


def _call(tmp_path, monkeypatch, hook, pending=None, active=None):
    monkeypatch.setattr(tad, "project_path", lambda ctx, *p: str(tmp_path.joinpath(*p)))
    sd = tmp_path / ".claude" / "state"
    sd.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True, exist_ok=True)
    sf, pf = sd / "active-agents.json", sd / "pending.json"
    sf.write_text(json.dumps(active or []), encoding="utf-8")
    pf.write_text(json.dumps(pending or []), encoding="utf-8")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tad._run_sub(SimpleNamespace(payload=hook), "sub", hook, str(sd), str(sf), str(pf), now)
    return json.loads(sf.read_text(encoding="utf-8"))


def _bg(*rows):
    return [{"id": i, "type": "subagent", "status": s, "description": d, "agent_type": "general-purpose"} for i, d, s in rows]



def _recent():
    """12-22 gate114: 고정 시각이면 3시간(STALE_OPEN_S) 뒤 «오래된 항목» 규칙으로 닫혀, 검사하려는 로직이 아니라 시각 때문에 통과·실패했다."""
    from datetime import datetime as _d, timedelta as _td, timezone as _tz
    return (_d.now(_tz.utc) - _td(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

def test_start_uses_official_description_not_fifo_pending(tmp_path, monkeypatch):
    pend = [{"type": "general-purpose", "description": "🟣상 setup 모듈", "model": "opus"},
            {"type": "general-purpose", "description": "🟢하 재측정", "model": "haiku"}]
    hook = {"hook_event_name": "SubagentStart", "agent_id": "hhh", "agent_type": "general-purpose",
            "background_tasks": _bg(("hhh", "🟢하 재측정", "running"))}
    rows = _call(tmp_path, monkeypatch, hook, pending=pend)
    me = [r for r in rows if r["id"] == "hhh"]
    assert me and me[0]["description"] == "🟢하 재측정", rows
    assert "haiku" in me[0]["model"], me[0]


def test_resumed_agent_without_start_is_listed(tmp_path, monkeypatch):
    hook = {"hook_event_name": "SubagentStop", "agent_id": "other", "agent_type": "general-purpose",
            "background_tasks": _bg(("rrr", "🟣상 종결 신호 시험", "running"))}
    rows = _call(tmp_path, monkeypatch, hook)
    open_ = [r for r in rows if not r.get("end_ts")]
    assert [r["id"] for r in open_] == ["rrr"], rows
    assert "opus" in open_[0]["model"] and open_[0]["description"] == "🟣상 종결 신호 시험"


def test_open_entry_not_in_official_running_list_is_closed(tmp_path, monkeypatch):
    stale = [{"id": "ggg", "type": "general-purpose", "description": "🟣상 끝난 것", "model": "opus",
              "transcript": "", "start_ts": _recent(), "end_ts": None, "duration_s": 0}]
    hook = {"hook_event_name": "SubagentStop", "agent_id": "zzz", "agent_type": "general-purpose",
            "background_tasks": _bg(("kkk", "🟢하 남은 것", "running"))}
    rows = _call(tmp_path, monkeypatch, hook, active=stale)
    assert all(r["id"] != "ggg" or r.get("end_ts") for r in rows), rows
    assert [r["id"] for r in rows if not r.get("end_ts")] == ["kkk"]


def test_without_background_tasks_keeps_old_behavior(tmp_path, monkeypatch):
    pend = [{"type": "general-purpose", "description": "🟣상 A", "model": "opus"}]
    hook = {"hook_event_name": "SubagentStart", "agent_id": "aaa", "agent_type": "general-purpose"}
    rows = _call(tmp_path, monkeypatch, hook, pending=pend)
    assert rows and rows[0]["description"] == "🟣상 A" and not rows[0]["end_ts"]


def test_stopping_agent_listed_running_in_its_own_stop_payload_stays_closed(tmp_path, monkeypatch):
    """실측(12-22 subagent-last-payload): SubagentStop 입력의 background_tasks 에 끝나는 자신이 아직 running 으로 있다."""
    act = [{"id": "sss", "type": "general-purpose", "description": "🟣상 끝남", "model": "opus",
            "transcript": "", "start_ts": _recent(), "end_ts": None, "duration_s": 0}]
    hook = {"hook_event_name": "SubagentStop", "agent_id": "sss", "agent_type": "general-purpose",
            "background_tasks": _bg(("sss", "🟣상 끝남", "running"))}
    rows = _call(tmp_path, monkeypatch, hook, active=act)
    assert not [r for r in rows if not r.get("end_ts")], rows
