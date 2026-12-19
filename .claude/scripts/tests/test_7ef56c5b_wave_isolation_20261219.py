"""R375 7ef56c5b 보완: wave 안 실패 격리 · 의존 작업 건너뜀(사유) · 독립 작업 지속 · 상위 중단 시 미시작 작업 취소.
가짜 dispatch 사용 · 실행 중 스레드를 강제 종료하지 않는다 (시작 전 취소 + 결과 표기만)."""
import sys
import threading
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

import agent_registry as ar  # noqa: E402
import repair_sandbox as sb  # noqa: E402


def _setup(monkeypatch):
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])


def _t(tid, deps=None):
    return {"id": tid, "needs": ["read"], "prompt": tid, "allow_paths": [f"f_{tid}"], "depends_on": deps or []}


def _id(role):
    return (role or "").split(":", 1)[-1]


def _go():
    return {"stop": False, "reason": ""}


def test_same_wave_exception_isolated_and_dependents_skipped(monkeypatch, tmp_path):
    _setup(monkeypatch)
    ran = []

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        ran.append(_id(role))
        if _id(role) == "bad":
            raise RuntimeError("boom")
        return {"ok": True, "result": "x"}

    tasks = [_t("bad"), _t("good"), _t("child", ["bad"]), _t("indep", ["good"])]
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=_go)["results"]
    assert r["bad"]["status"] == "failed" and "RuntimeError" in r["bad"]["reason"]
    assert r["good"]["status"] == "ok"
    assert r["child"]["status"] == "skipped" and "dependency failed" in r["child"]["reason"] and "bad" in r["child"]["reason"]
    assert r["indep"]["status"] == "ok"               # 실패 작업과 무관한 다음 wave 작업은 계속
    assert "child" not in ran and "indep" in ran       # 의존 작업은 dispatch 자체를 하지 않음


def test_failed_status_dependency_skipped_with_reason(monkeypatch, tmp_path):
    _setup(monkeypatch)
    disp = lambda prompt, *a, **k: {"ok": _id(k.get("role")) != "bad", "result": "", "error": "e"}  # noqa: E731
    r = ar.run_dag([_t("bad"), _t("child", ["bad"]), _t("grand", ["child"])], str(tmp_path),
                   dispatch=disp, upper_check=_go)["results"]
    assert r["bad"]["status"] == "failed"
    assert r["child"]["status"] == "skipped" and "bad" in r["child"]["reason"]
    assert r["grand"]["status"] == "skipped" and "child" in r["grand"]["reason"]


def test_stop_arriving_after_wave_check_cancels_unstarted_tasks(monkeypatch, tmp_path):
    """wave 판정(허용) 뒤 작업 시작 직전에 상위 멈춤이 오면 아직 시작 안 한 작업은 dispatch 하지 않고 취소(deferred)로 남는다."""
    _setup(monkeypatch)
    ran = []
    def disp(prompt, *a, **k):
        ran.append(_id(k.get("role")))
        return {"ok": True, "result": ""}

    r = ar.run_dag([_t("a"), _t("b"), _t("c")], str(tmp_path), dispatch=disp, upper_check=_go,
                   task_check=lambda: {"stop": True, "reason": "중간 멈춤"})["results"]
    assert ran == []
    for k in "abc":
        assert r[k]["status"] == "skipped" and r[k]["deferred"] is True and "시작 전 취소" in r[k]["reason"]
        assert "중간 멈춤" in r[k]["reason"]


def test_running_task_not_killed_and_marked_ran_through_stop(monkeypatch, tmp_path):
    """이미 실행 중인 작업은 끝까지 두고 결과를 정직하게 구분한다 — 멈춤 뒤 시작하려던 작업만 취소."""
    _setup(monkeypatch)
    started, release = threading.Event(), threading.Event()
    ran = []
    flag = {"stop": False}

    def upper():
        return {"stop": True, "reason": "사용자 멈춤"} if flag["stop"] else _go()

    def disp(prompt, *a, **k):
        ran.append(_id(k.get("role")))
        if _id(k.get("role")) == "a_slow":
            started.set()
            release.wait(5)
        return {"ok": True, "result": ""}

    def late_task_start():              # slow 가 도는 동안 멈춤 발생 → 뒤늦게 시작하려는 작업
        started.wait(5)
        flag["stop"] = True
        release.set()

    th = threading.Thread(target=late_task_start)
    th.start()
    # slow 한 개만 wave 1 · 나머지는 같은 wave 라도 slow 보다 늦게 시작하도록 조정 (순서 고정을 위해 쓰기 범위 충돌 = 순차 wave)
    tasks = [dict(_t("a_slow"), needs=["edit"], allow_paths=["shared"]), dict(_t("b_late"), needs=["edit"], allow_paths=["shared"])]
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=upper, task_check=upper)["results"]
    th.join()
    assert r["a_slow"]["status"] == "ok"                       # 실행 중 작업은 강제 종료되지 않음
    assert r["a_slow"].get("upper_stop_during_run") is True    # 멈춤이 실행 중 도착했음을 표기
    assert r["b_late"]["status"] == "skipped" and r["b_late"]["deferred"] is True
    assert ran == ["a_slow"]


def test_no_stop_no_marker(monkeypatch, tmp_path):
    _setup(monkeypatch)
    r = ar.run_dag([_t("a"), _t("b", ["a"])], str(tmp_path),
                   dispatch=lambda *a, **k: {"ok": True, "result": ""}, upper_check=_go)["results"]
    assert all(v["status"] == "ok" and "upper_stop_during_run" not in v for v in r.values())
