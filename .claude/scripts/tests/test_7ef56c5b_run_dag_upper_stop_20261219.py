"""R375 7ef56c5b H3: 하위 실행(run_dag)이 상위 멈춤(사용량 멈춤선)을 우회하지 못한다 — wave 마다 확인 ·
멈춤이면 새 작업 0 · 남은 작업 deferred(실패 아님) · UNKNOWN·판정 실패는 멈추지 않고 사유 기록."""
import json
import sys
import time
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

import agent_registry as ar  # noqa: E402
import repair_sandbox as sb  # noqa: E402
import usage_offload as uo  # noqa: E402


def _setup(monkeypatch):
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    calls = []
    tasks = [{"id": "t0", "needs": ["read"], "prompt": "p", "allow_paths": ["f0"]},
             {"id": "t1", "needs": ["read"], "prompt": "p", "allow_paths": ["f1"], "depends_on": ["t0"]}]
    return tasks, calls, (lambda *a, **k: calls.append(1) or {"ok": True, "result": ""})


def test_stop_before_first_wave_starts_nothing(monkeypatch, tmp_path):
    tasks, calls, disp = _setup(monkeypatch)
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": True, "reason": "시험 99%"})
    assert calls == []
    assert all(v["status"] == "skipped" and v.get("deferred") for v in r["results"].values())
    assert "시험 99%" in r["results"]["t0"]["reason"]
    assert r["upper_control"][-1]["stop"] is True


def test_stop_between_waves_defers_rest(monkeypatch, tmp_path):
    tasks, calls, disp = _setup(monkeypatch)
    seq = iter([{"stop": False, "reason": ""}, {"stop": True, "reason": "중간 멈춤"}])
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=lambda: next(seq))
    assert len(calls) == 1
    assert r["results"]["t0"]["status"] == "ok"
    assert r["results"]["t1"]["status"] == "skipped" and r["results"]["t1"]["deferred"]


def test_no_stop_runs_all(monkeypatch, tmp_path):
    tasks, calls, disp = _setup(monkeypatch)
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""})
    assert len(calls) == 2 and all(v["status"] == "ok" for v in r["results"].values())


def _cache(tmp_path, pct):
    p = tmp_path / "rl.json"
    now = time.time()
    p.write_text(json.dumps({"rate_limits": {k: {"used_percentage": pct, "resets_at": now + 3600} for k in uo.LABEL},
                             "key_ts": {k: now for k in uo.LABEL}, "ts": now}), encoding="utf-8")
    return p


def test_default_check_uses_usage_trust(monkeypatch, tmp_path):
    monkeypatch.setattr(uo, "RATE_CACHE", _cache(tmp_path, 99.5))
    st = uo.usage_trust()
    up = ar._upper_stop()
    assert st["state"] == "EXHAUSTED" and up["stop"] is True and up["state"] == "EXHAUSTED", (st, up)
    monkeypatch.setattr(uo, "RATE_CACHE", tmp_path / "missing.json")
    up = ar._upper_stop()
    assert up["stop"] is False and up["state"] == "UNKNOWN"


def test_check_failure_does_not_stop(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(uo, "usage_trust", boom)
    up = ar._upper_stop()
    assert up["stop"] is False and "판정 실패" in up["reason"]


# ---- 사용자 «멈춰» 원장 신호 (report_mode=stop · 세션별 · 최근 열린 요청 기준) ----

def _ledger(tmp_path, reqs):
    p = tmp_path / "request-ledger.json"
    p.write_text(json.dumps({"requests": reqs}, ensure_ascii=False), encoding="utf-8")
    return p


def test_user_stop_latest_open_request_stops(tmp_path):
    p = _ledger(tmp_path, [{"id": "R1", "session_id": "s1", "status": "pending"},
                           {"id": "R2", "session_id": "s1", "status": "pending", "report_mode": "stop"}])
    r = ar._user_stop("s1", p)
    assert r["stop"] is True and "R2" in r["reason"]


def test_user_stop_other_session_ignored(tmp_path):
    p = _ledger(tmp_path, [{"id": "R1", "session_id": "other", "status": "pending", "report_mode": "stop"},
                           {"id": "R2", "session_id": "s1", "status": "pending"}])
    assert ar._user_stop("s1", p)["stop"] is False


def test_user_stop_superseded_by_new_instruction(tmp_path):
    p = _ledger(tmp_path, [{"id": "R1", "session_id": "s1", "status": "pending", "report_mode": "stop"},
                           {"id": "R2", "session_id": "s1", "status": "pending"}])        # «멈춰» 뒤 새 지시
    assert ar._user_stop("s1", p)["stop"] is False


def test_user_stop_completed_request_ignored(tmp_path):
    p = _ledger(tmp_path, [{"id": "R1", "session_id": "s1", "status": "completed", "report_mode": "stop"}])
    assert ar._user_stop("s1", p)["stop"] is False


def test_user_stop_unknown_session_or_broken_ledger_no_decision(tmp_path):
    assert ar._user_stop("", _ledger(tmp_path, [])) is None
    bad = tmp_path / "broken.json"
    bad.write_text("{깨짐", encoding="utf-8")
    assert ar._user_stop("s1", bad) is None


def test_run_dag_default_check_honors_user_stop(monkeypatch, tmp_path):
    """상위 판정 기본 경로(upper_check 생략)가 사용자 «멈춰» 를 따른다 — 사용량이 정상이어도 새 wave 0."""
    tasks, calls, disp = _setup(monkeypatch)
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    led.parent.mkdir(parents=True)
    led.write_text(json.dumps({"requests": [{"id": "R9", "session_id": "sx", "status": "pending", "report_mode": "stop"}]}),
                   encoding="utf-8")
    monkeypatch.setattr(ar, "ROOT", tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sx")
    monkeypatch.setattr(uo, "usage_trust", lambda *a, **k: {"state": "VALID", "reason": "정상"})
    r = ar.run_dag(tasks, str(tmp_path), dispatch=disp)
    assert calls == [] and all(v.get("deferred") for v in r["results"].values())
    assert "R9" in r["results"]["t0"]["reason"]
