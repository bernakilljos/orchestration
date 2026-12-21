"""R375 873b4541 보완 (12-21 리뷰 62edd73a): review_pending 승인 이벤트 → deferred 후속 재개.
반례: prior 없이 재실행하면 이미 성공한 선행·독립 작업이 다시 dispatch(중복 실행)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import agent_registry as ar  # noqa: E402


def _env(monkeypatch, fail=()):
    import repair_sandbox as sb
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
        return {"ok": tid not in fail, "result": tid}
    return disp, ran


def _t(tid, path, deps=(), review=False):
    t = {"id": tid, "needs": ["edit"], "allow_paths": [path], "prompt": tid, "depends_on": list(deps)}
    if review:
        t["review_required"] = True
    return t


def _tasks():
    return [_t("a", "x.py", review=True), _t("b", "y.py", deps=["a"]), _t("c", "z.py"), _t("f", "f.py")]


UP = {"upper_check": lambda: {"stop": False, "reason": ""}}


def test_approval_resumes_dependents_without_duplicates(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch, fail={"f"})
    first = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, **UP)
    assert first["review_pending"] == ["a"] and first["results"]["b"]["deferred"] is True
    assert sorted(ran) == ["a", "c", "f"]
    ran.clear()
    calls = []
    out = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, prior_results=first["results"],
                     review_check=lambda tid, r: calls.append(tid) or True, **UP)
    assert ran == ["b"]                                       # 선행 a·독립 c 재실행 0 · 실패 f 도 재실행 X
    assert calls == ["a"]                                     # 실제 review_check 호출 = 대기 작업만
    assert out["results"]["a"]["review"] == "approved" and out["results"]["b"]["status"] == "ok"
    assert out["results"]["f"]["status"] == "failed" and out["results"]["f"]["resumed"] is True
    assert sorted(out["resumed"]) == ["a", "c", "f"] and out["review_pending"] == []


def test_reject_or_exception_or_none_keeps_dependents_held(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch)
    first = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, **UP)
    for chk, a_status, a_review, b_status in (
            (lambda tid, r: False, "failed", "rejected", "skipped"),          # 반려 → 후속 skip
            (lambda tid, r: 1 / 0, "ok", "pending", "skipped"),              # 판정 예외 → 대기 유지
            (None, "ok", "pending", "skipped")):                              # 판정 없음 → 대기 유지
        ran.clear()
        out = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, prior_results=first["results"],
                         review_check=chk, **UP)
        assert ran == []                                      # 어느 경우도 새 dispatch 0
        r = out["results"]
        assert (r["a"]["status"], r["a"]["review"], r["b"]["status"]) == (a_status, a_review, b_status)


def test_user_stop_deferred_reruns_only_deferred(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch)
    stop = ar.run_dag([_t("a", "x.py"), _t("b", "y.py", deps=["a"])], str(tmp_path), dispatch=disp,
                      upper_check=lambda: {"stop": True, "reason": "사용자 멈춤"})
    assert ran == [] and stop["results"]["a"]["deferred"] is True
    out = ar.run_dag([_t("a", "x.py"), _t("b", "y.py", deps=["a"])], str(tmp_path), dispatch=disp,
                     prior_results=stop["results"], **UP)
    assert ran == ["a", "b"] and out["resumed"] == []


def test_four_states_query_on_resume(monkeypatch, tmp_path):
    disp, ran = _env(monkeypatch)
    first = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, **UP)
    out = ar.run_dag(_tasks(), str(tmp_path), dispatch=disp, prior_results=first["results"],
                     review_check=lambda tid, r: True, **UP)
    ws = out["wave_states"][0]
    assert set(ws) >= {"running", "admission_wait", "conflict_wait", "dependency_wait"}
    assert ws["running"] == ["b"] and ws["dependency_wait"] == {}
