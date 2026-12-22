"""12-22 사용자 «서브 실행 3 · 아래 목록은 4개 · 누가 맞아 · 아래줄에 맞춰».

실측: 상 에이전트(4b7ec129)가 자기 턴을 끝냈지만 자기가 띄운 백그라운드 시험(shell)이 아직 돈다.
  Claude Code 아래 목록은 이 에이전트를 계속 보여 주고(4개), 상태줄은 SubagentStop 에서 닫아 3개로 셌다.
  공식 SubagentStop 입력의 background_tasks 에는 그 shell 이 running 으로 있고, 에이전트 기록(agent_transcript_path)에
  «background with ID: <id>» 로 그 shell 을 띄운 흔적이 있다 → 그 shell 이 도는 동안은 열린 항목(대기)으로 센다.
함께 (결함 찾기 12-22 훅 #3·#4):
  #3 SubagentStart 입력엔 background_tasks 가 없어 이름이 FIFO 짝으로 뒤바뀐 채 남음 → 이후 공식 목록이 오면 설명·등급을 공식으로 고친다.
  #4 임시 파일 이름 고정(path + '.tmp') → 동시 호출 때 쓰기 오류 → 호출마다 다른 임시 파일.
TAD_SRC 로 다른 판(수정 전 사본)을 불러 역검증."""
import importlib.util
import json
import os
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "tool"
sys.path.insert(0, str(HOOKS.parent / "prompt"))
sys.path.insert(0, str(HOOKS))
SRC = Path(os.environ.get("TAD_SRC") or HOOKS / "track_agent_dispatch.py")
_sp = importlib.util.spec_from_file_location("tad_wait_under_test", SRC)
tad = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(tad)


def _call(tmp_path, monkeypatch, hook, active=None):
    monkeypatch.setattr(tad, "project_path", lambda ctx, *p: str(tmp_path.joinpath(*p)))
    sd = tmp_path / ".claude" / "state"
    sd.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True, exist_ok=True)
    sf, pf = sd / "active-agents.json", sd / "pending.json"
    sf.write_text(json.dumps(active or []), encoding="utf-8")
    pf.write_text("[]", encoding="utf-8")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tad._run_sub(SimpleNamespace(payload=hook), "sub", hook, str(sd), str(sf), str(pf), now)
    return json.loads(sf.read_text(encoding="utf-8"))


def _open(rows):
    return [r for r in rows if not r.get("end_ts")]


def _agent(aid, desc="🟣상 설치 진입점"):
    return {"id": aid, "type": "general-purpose", "description": desc, "model": "opus", "transcript": "",
            # 12-22 gate114: 고정 시각(07:00Z)이면 STALE_OPEN_S(3시간)가 지난 뒤 «강제 종료 항목» 으로 버려져 시험이 시각에 따라 실패했다
            "start_ts": (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_ts": None, "duration_s": 0}


def _transcript(tmp_path, bg_id):
    p = tmp_path / "agent.jsonl"
    p.write_text(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content":
                 f"Command running in background with ID: {bg_id}. Output is being written to: x"}]}}) + "\n",
                 encoding="utf-8")
    return str(p)


def _bg(agents=(), shells=()):
    return ([{"id": i, "type": "subagent", "status": "running", "description": d} for i, d in agents]
            + [{"id": s, "type": "shell", "status": "running", "description": "pytest"} for s in shells])


def test_stop_with_own_running_shell_stays_open(tmp_path, monkeypatch):
    hook = {"hook_event_name": "SubagentStop", "agent_id": "a679", "agent_type": "general-purpose",
            "agent_transcript_path": _transcript(tmp_path, "btwr6jq11"),
            "background_tasks": _bg(agents=[("a679", "🟣상 설치 진입점")], shells=["btwr6jq11"])}
    rows = _call(tmp_path, monkeypatch, hook, active=[_agent("a679")])
    assert [r["id"] for r in _open(rows)] == ["a679"], rows


def test_waiting_agent_closes_when_its_shell_ends(tmp_path, monkeypatch):
    act = [_agent("a679") | {"bg_ids": ["btwr6jq11"]}, _agent("other", "🟣상 다른 일")]
    hook = {"hook_event_name": "SubagentStop", "agent_id": "other", "agent_type": "general-purpose",
            "background_tasks": _bg(agents=[("other", "🟣상 다른 일")], shells=[])}
    rows = _call(tmp_path, monkeypatch, hook, active=act)
    assert not _open(rows), rows


def test_waiting_agent_kept_while_shell_runs_on_other_event(tmp_path, monkeypatch):
    act = [_agent("a679") | {"bg_ids": ["btwr6jq11"]}, _agent("other", "🟣상 다른 일")]
    hook = {"hook_event_name": "SubagentStop", "agent_id": "other", "agent_type": "general-purpose",
            "background_tasks": _bg(agents=[("other", "🟣상 다른 일")], shells=["btwr6jq11"])}
    rows = _call(tmp_path, monkeypatch, hook, active=act)
    assert [r["id"] for r in _open(rows)] == ["a679"], rows


def test_stop_without_own_shell_closes(tmp_path, monkeypatch):
    hook = {"hook_event_name": "SubagentStop", "agent_id": "a679", "agent_type": "general-purpose",
            "agent_transcript_path": _transcript(tmp_path, "zzz"),
            "background_tasks": _bg(agents=[("a679", "🟣상 설치 진입점")], shells=["other_shell"])}
    rows = _call(tmp_path, monkeypatch, hook, active=[_agent("a679")])
    assert not _open(rows), rows


def test_open_entry_description_corrected_from_official(tmp_path, monkeypatch):
    """#3: Start 때 FIFO 짝으로 뒤바뀐 이름 → 뒤에 오는 공식 목록으로 고친다."""
    act = [_agent("idA", "🟣상 설계 검토"), _agent("idB", "🟢하 재측정")]
    hook = {"hook_event_name": "SubagentStop", "agent_id": "zzz", "agent_type": "general-purpose",
            "background_tasks": _bg(agents=[("idA", "🟢하 재측정"), ("idB", "🟣상 설계 검토")])}
    rows = {r["id"]: r for r in _call(tmp_path, monkeypatch, hook, active=act)}
    assert rows["idA"]["description"] == "🟢하 재측정" and "haiku" in rows["idA"]["model"]
    assert rows["idB"]["description"] == "🟣상 설계 검토" and "opus" in rows["idB"]["model"]


def test_save_concurrent_no_error(tmp_path):
    """#4: 같은 파일에 동시에 저장해도 쓰기 오류가 없어야 한다 (임시 파일 이름이 겹치지 않게)."""
    path = str(tmp_path / "x.json")
    errs = []

    def w(i):
        for _ in range(30):
            try:
                tad._save(path, [{"i": i}] * 200)
            except Exception as e:  # noqa: BLE001
                errs.append(repr(e))

    ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs, errs[:3]
    assert isinstance(json.loads(Path(path).read_text(encoding="utf-8")), list)


def test_restart_of_waiting_agent_does_not_duplicate(tmp_path, monkeypatch):
    """실측 12-22 17:19: 대기 중이던 a679 가 다시 깨어나 SubagentStart → 같은 id 줄이 2개로 늘어 «실행 5» 로 셈."""
    act = [_agent("a679") | {"bg_ids": ["btwr6jq11"]}]
    hook = {"hook_event_name": "SubagentStart", "agent_id": "a679", "agent_type": "general-purpose"}
    rows = _call(tmp_path, monkeypatch, hook, active=act)
    op = _open(rows)
    assert [r["id"] for r in op] == ["a679"] and "bg_ids" not in op[0], rows
