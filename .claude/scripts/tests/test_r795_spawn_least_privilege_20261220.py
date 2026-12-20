"""R795 Q05: 동적 후속 작업(followups) 최소권한 — 모델 출력이 부모 작업보다 큰 능력을 요구하면 거부.

기존 계약 유지: 부모가 spawn_allow_paths 로 미리 허락한 경로 안의 edit 후속은 허용 (test_phase12_self_heal_ops).
새 계약: execute·web 은 부모 needs 또는 부모 spawn_needs 에 있을 때만 · 알 수 없는 능력은 거부(DAG 전체가 죽지 않음).
가짜 dispatch 사용 · 실제 Agent 호출 0."""
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

import agent_registry as ar  # noqa: E402
import repair_sandbox as sb  # noqa: E402

AGENTS = [
    {"name": "reader", "tools": ["Glob", "Grep", "Read"], "model": "m", "body": "", "capabilities": ["read"],
     "description": "read"},
    {"name": "all", "tools": sorted(ar.ALL_TOOLS), "model": "m", "body": "",
     "capabilities": sorted(ar.TOOL_CAPS), "description": "all"},
]


def _setup(monkeypatch):
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(ar, "load_agents", lambda: [dict(a) for a in AGENTS])
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    monkeypatch.setattr(ar, "_upper_stop", lambda: {"stop": False, "reason": ""})


def _run(monkeypatch, tmp_path, parent, followups):
    _setup(monkeypatch)
    seen = {}
    payload = '{"followups":%s}' % followups

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        tid = role.split(":", 1)[-1]
        seen[tid] = tools
        return {"ok": True, "invocation": "fake", "result": payload if tid == parent["id"] else "{}"}

    r = ar.run_dag([parent], str(tmp_path), max_parallel=1, dispatch=disp)
    return r, seen


def test_read_parent_cannot_spawn_execute_or_web(monkeypatch, tmp_path):
    p = {"id": "p", "needs": ["read"], "prompt": "r", "may_spawn": True}
    r, seen = _run(monkeypatch, tmp_path, p,
                   '[{"id":"sh","needs":["execute"],"prompt":"x"},{"id":"w","needs":["read","web"],"prompt":"y"}]')
    res = r["results"]
    assert "p.sh" not in res and "p.w" not in res
    assert not any("Bash" in t or "PowerShell" in t or "WebFetch" in t for t in seen.values())
    rej = " ".join(res["p"].get("spawn_rejected") or [])
    assert "p.sh" in rej and "p.w" in rej and "부모 권한 초과" in rej


def test_parent_spawn_needs_allows_declared_capability(monkeypatch, tmp_path):
    p = {"id": "p", "needs": ["read"], "prompt": "r", "may_spawn": True, "spawn_needs": ["execute"]}
    r, seen = _run(monkeypatch, tmp_path, p, '[{"id":"sh","needs":["read","execute"],"prompt":"x"}]')
    assert r["results"]["p"].get("spawned") == ["p.sh"] and r["results"]["p.sh"]["status"] == "ok"
    assert "Bash" in seen["p.sh"]


def test_parent_own_needs_inherited(monkeypatch, tmp_path):
    p = {"id": "p", "needs": ["read", "web"], "prompt": "r", "may_spawn": True}
    r, seen = _run(monkeypatch, tmp_path, p, '[{"id":"w","needs":["web"],"prompt":"x"}]')
    assert r["results"]["p.w"]["status"] == "ok" and "WebFetch" in seen["p.w"]


def test_unknown_need_rejected_without_crashing_dag(monkeypatch, tmp_path):
    p = {"id": "p", "needs": ["read"], "prompt": "r", "may_spawn": True}
    r, _ = _run(monkeypatch, tmp_path, p,
                '[{"id":"bad","needs":["root"],"prompt":"x"},{"id":"ok","needs":["read"],"prompt":"y"}]')
    res = r["results"]
    assert "p.bad" not in res and res["p.ok"]["status"] == "ok"
    assert any("p.bad" in x for x in res["p"]["spawn_rejected"])


def test_existing_contract_edit_with_spawn_allow_paths_still_allowed(monkeypatch, tmp_path):
    p = {"id": "p", "needs": ["read"], "prompt": "r", "may_spawn": True, "spawn_allow_paths": ["b.py"]}
    r, seen = _run(monkeypatch, tmp_path, p,
                   '[{"id":"fix","needs":["read","edit"],"allow_paths":["b.py"],"prompt":"x"},'
                   '{"id":"evil","needs":["read","edit"],"allow_paths":["s.py"],"prompt":"y"}]')
    res = r["results"]
    assert res["p.fix"]["status"] == "ok" and "Edit" in seen["p.fix"]
    assert any("edit without permitted paths" in x for x in res["p"]["spawn_rejected"])


def test_sdk_task_spawn_needs_validated_and_passed_to_dag():
    import agent_sdk
    t = agent_sdk.TaskInput(id="p", needs=["read"], may_spawn=True, spawn_needs=["execute"])
    assert t.validate() == [] and t.to_dict()["spawn_needs"] == ["execute"]
    bad = agent_sdk.TaskInput(id="p", needs=["read"], spawn_needs=["root"])
    assert any("spawn_needs" in e for e in bad.validate())
