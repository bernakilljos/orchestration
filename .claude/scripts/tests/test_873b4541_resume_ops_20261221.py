"""R375 873b4541 잔여 (12-21 리뷰 e0902ade): prior_results 운영 호출자 0곳 → 기록(tasks 표) 기반 재개 경로 연결.
운영 경로 = run_dag(goal_id) 기록 → platform_api.decide('dag_review') 사람 결정 → resume_dag(load_prior_results + db_review_check)
→ platform_api.evidence(goal).dag 4상태 조회. 반례: 기록에서 재개 못 하면 끝난 작업 재실행 · 결정 없이 후속 진행."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import agent_registry as ar  # noqa: E402
import platform_api as pa  # noqa: E402

UP = {"upper_check": lambda: {"stop": False, "reason": ""}}


def _env(monkeypatch, tmp_path, fail=()):
    import repair_sandbox as sb
    db = tmp_path / "orca.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, ai_assigned TEXT, worker_id TEXT,"
                  " status TEXT NOT NULL, created_at INTEGER NOT NULL, retry_count INTEGER)")
        c.execute("CREATE TABLE goal_tasks (goal_id INTEGER, task_id TEXT, sequence INTEGER, PRIMARY KEY(goal_id, task_id))")
        c.execute("CREATE TABLE executions (exec_id INTEGER, task_id TEXT, exit_code INT, verified INT, duration_ms INT, cwd TEXT)")
        c.execute("CREATE TABLE self_heal_events (event_id INT, status TEXT, repair_goal_id INT, result TEXT, goal_id INT)")
    monkeypatch.setattr(ar, "DB", db)
    monkeypatch.setattr(pa, "DB", db)
    monkeypatch.setattr(pa, "ROOT", tmp_path)
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read", "Edit"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    ran = []

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        tid = role.split(":", 1)[-1]
        ran.append(tid)
        return {"ok": tid not in fail, "result": f"out-{tid}"}
    return disp, ran


def _tasks():
    def t(tid, path, deps=(), review=False):
        d = {"id": tid, "needs": ["edit"], "allow_paths": [path], "prompt": tid, "depends_on": list(deps)}
        if review:
            d["review_required"] = True
        return d
    return [t("a", "x.py", review=True), t("b", "y.py", deps=["a"]), t("c", "z.py"), t("f", "f.py")]


def test_record_then_human_approve_then_resume(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch, tmp_path, fail={"f"})
    ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, goal_id=7, **UP)
    assert sorted(ran) == ["a", "c", "f"]
    st = pa.evidence(7)["dag"]                                       # 4상태 조회 (운영 API)
    assert st["review_pending"] == ["a"] and st["deferred"] == ["b"] and st["done"] == ["c"] and st["failed"] == ["f"]
    ran.clear()
    still = ar.resume_dag(7, _tasks(), str(tmp_path), dispatch=disp, **UP)   # 결정 없음 = 대기 유지
    assert ran == [] and still["review_pending"] == ["a"]
    assert pa.decide("dag_review", "7:a", "approve", by="sjseo")["ok"] is True
    out = ar.resume_dag(7, _tasks(), str(tmp_path), dispatch=disp, **UP)
    assert ran == ["b"]                                              # a·c·f 재실행 0 · 후속 b 만
    assert sorted(out["resumed"]) == ["a", "c", "f"]
    assert ar.dag_status(7) == {"goal_id": 7, "done": ["a", "b", "c"], "failed": ["f"], "review_pending": [], "deferred": []}
    assert ar._dag_rows(7)["a"]["review_decision"]["by"] == "sjseo"  # 재기록에도 결정 보존


def test_reject_keeps_dependent_skipped(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch, tmp_path)
    ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, goal_id=8, **UP)
    assert pa.decide("dag_review", "8:a", "reject", by="sjseo", reason="no")["ok"] is True
    ran.clear()
    out = ar.resume_dag(8, _tasks(), str(tmp_path), dispatch=disp, **UP)
    assert ran == [] and out["results"]["a"]["review"] == "rejected"
    assert out["results"]["b"]["status"] == "skipped" and not out["results"]["b"].get("deferred")
    assert ar.dag_status(8)["failed"] == ["a", "b"]


def test_decide_refuses_automation_and_non_pending(monkeypatch, tmp_path):
    disp, _ = _env(monkeypatch, tmp_path)
    ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, goal_id=9, **UP)
    for by in ("claude", "agent:x", "supervisor", ""):
        assert pa.decide("dag_review", "9:a", "approve", by=by)["ok"] is False
    assert ar.decide_review(9, "c", "approve", "sjseo")["ok"] is False      # 검토 대기 아님
    assert ar.decide_review(9, "zz", "approve", "sjseo")["ok"] is False     # 없는 노드
    assert pa.decide("dag_review", "x:a", "approve", by="sjseo")["ok"] is False
    assert ar._dag_rows(9)["a"].get("review_decision") is None


def test_missing_or_corrupt_records_are_safe(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    assert ar.load_prior_results(99) == {} and ar.dag_status(99)["done"] == []
    with sqlite3.connect(ar.DB) as c:
        c.execute("INSERT INTO tasks VALUES ('g5-dag-a', '{broken', NULL, NULL, 'completed', 0, 0)")
    assert ar.load_prior_results(5) == {}
    monkeypatch.setattr(ar, "DB", tmp_path / "nope" / "x.db")
    assert ar.db_review_check(5)("a", {}) is None
