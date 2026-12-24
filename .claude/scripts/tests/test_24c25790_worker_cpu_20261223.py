"""R375 24c25790 잔여 «자식 CPU 미측정» (12-23).

종전 결과 플러그인은 시간만 남기고 CPU 를 재지 않았다 (independent_verifier 에 process_time·cpu_times 0곳).
→ xdist 일꾼이 pytest_sessionfinish 에서 자기 process_time 을 workeroutput["orch_cpu_sec"] 에 넣고
  (xdist remote.py 가 그 dict 를 workerfinished 로 보냄) 컨트롤러가 pytest_testnodedown 에서 node.workeroutput 으로 받는다.
  session.json·게이트 실행 기록에 controller_cpu_sec · worker_cpu_sec{일꾼: 초} · cpu_scope 를 남긴다 (기존 키 불변).
  충돌 일꾼(보고 없음) = None (0 으로 채우지 않음) · 같은 id 재시작 = 합산 · 시험이 띄운 하위 프로세스 CPU 는 포함 안 됨(cpu_scope 에 명시).
역검증: IV_SRC=<수정 전 판 independent_verifier.py> 이면 새 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_24c25790_cpu", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)


class _Node:
    def __init__(self, gw, out=None):
        self.gateway = types.SimpleNamespace(id=gw)
        if out is not None:
            self.workeroutput = out


def _plugin(tmp_path, monkeypatch):
    status = tmp_path / "session.json"
    monkeypatch.setenv("ORCH_BATCH_STATUS", str(status))
    for k in ("ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "ORCH_GATE_FILE_ORDER"):
        monkeypatch.delenv(k, raising=False)
    for k in ("ORCH_BATCH_OWNER_OUTCOMES", "ORCH_BATCH_OWNER_PLANNED", "ORCH_BATCH_OWNER_STATUS"):
        monkeypatch.setenv(k, "-")
    mod = types.ModuleType("orch_batch_plugin_24c25790_cpu")
    exec(compile(iv._BATCH_PLUGIN, "orch_batch_plugin", "exec"), mod.__dict__)
    return mod, status


def test_worker_sends_own_cpu(tmp_path, monkeypatch):
    """일꾼 역할: sessionfinish 가 workeroutput 에 자기 CPU 를 넣는다 (기록 파일은 쓰지 않음)."""
    mod, status = _plugin(tmp_path, monkeypatch)
    wo = {}
    cfg = types.SimpleNamespace(workerinput={"workerid": "gw0"}, workeroutput=wo,
                                option=types.SimpleNamespace(maxworkerrestart=None))
    mod.pytest_configure(cfg)
    mod.pytest_sessionfinish(types.SimpleNamespace(config=cfg), 0)
    assert isinstance(wo.get("orch_cpu_sec"), float) and wo["orch_cpu_sec"] > 0, wo
    assert not status.exists()


def test_controller_records_per_worker_restart_and_crash(tmp_path, monkeypatch):
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    mod.pytest_testnodedown(_Node("gw0", {"orch_cpu_sec": 1.5}), None)
    mod.pytest_testnodedown(_Node("gw1", {"orch_cpu_sec": 2.25}), None)
    mod.pytest_testnodedown(_Node("gw0", {"orch_cpu_sec": 0.5}), None)      # 같은 id 재시작 = 합산
    mod.pytest_testnodedown(_Node("gw2"), "boom")                           # 충돌 = 보고 없음 → None
    mod.pytest_sessionfinish(None, 0)
    st = json.loads(status.read_text(encoding="utf-8"))
    assert st["worker_cpu_sec"] == {"gw0": 2.0, "gw1": 2.25, "gw2": None}
    assert isinstance(st["controller_cpu_sec"], float) and st["controller_cpu_sec"] > 0
    assert st["cpu_scope"] == "process_time_per_pytest_process_excluding_spawned_subprocesses"
    assert st["nodes_down"] == 1


def test_gate_run_event_carries_real_worker_cpu(tmp_path, monkeypatch):
    """실제 xdist 2 일꾼 자식 pytest → 게이트 실행 기록까지 일꾼별 CPU 전달 (CPU 를 쓰는 시험으로 0 이 아님을 확인)."""
    pytest.importorskip("xdist")
    proj = tmp_path / "proj"
    proj.mkdir()
    busy = "def _spin():\n    s = 0\n    for i in range(3_000_000):\n        s += i\n    return s\n"
    (proj / "test_a.py").write_text(busy + "def test_a1(): assert _spin()\ndef test_a2(): assert _spin()\n", encoding="utf-8")
    (proj / "test_b.py").write_text(busy + "def test_b1(): assert _spin()\ndef test_b2(): assert _spin()\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "_gate_file_order", lambda: None)
    monkeypatch.setattr(iv, "_gate_worker_peak_record", lambda *a, **k: None)
    failed, summary, rc = iv._pytest_run(proj, ["test_a.py", "test_b.py"], 240)
    assert rc == 0, summary
    ev = iv._GATE_RUN_EVENTS[-1]
    cpu = ev.get("worker_cpu_sec")
    assert isinstance(cpu, dict) and len(cpu) == 2, ev
    assert all(isinstance(v, (int, float)) and v > 0 for v in cpu.values()), cpu
    assert isinstance(ev.get("controller_cpu_sec"), (int, float)) and ev["controller_cpu_sec"] > 0
    assert ev.get("cpu_scope") == "process_time_per_pytest_process_excluding_spawned_subprocesses"


def test_missing_cpu_report_not_hidden_by_sum(tmp_path, monkeypatch):
    """12-24 검토 B5: id 없는 일꾼(«?») 둘 중 하나만 CPU 를 보고하면 합계만 남아 미측정이 가려졌다 → 보고 없는 일꾼 목록을 따로."""
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    n1 = _Node("x", None); n1.gateway = None
    n2 = _Node("x", {"orch_cpu_sec": 1.0}); n2.gateway = None
    mod.pytest_testnodedown(n1, "crash")
    mod.pytest_testnodedown(n2, None)
    mod.pytest_sessionfinish(None, 0)
    st = json.loads(status.read_text(encoding="utf-8"))
    assert st["worker_cpu_sec"]["?"] == 1.0
    assert st.get("worker_cpu_missing") == ["?"]
