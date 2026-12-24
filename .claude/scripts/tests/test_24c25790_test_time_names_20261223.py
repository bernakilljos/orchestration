"""R375 24c25790 잔여 «sessionfinish 후 구간 포함 별도 wall 과 명칭 구분» + 사용자 제보 (12-23):
«test_execution_sec 는 실제 걸린 시간이 아니라 일꾼별 보고 시간(report.duration)을 모두 더한 값 — 일꾼 4개면 실제의 최대 4배».

확인: 결과 플러그인 pytest_runtest_logreport 가 컨트롤러에서 모든 일꾼의 setup·call·teardown 보고 duration 을 더한다 (CPU 시간도 아님).
→ 기존 키는 그대로 두고(소비자 불변) 뜻이 드러나는 키를 함께 남긴다:
   test_duration_sum_sec(= test_execution_sec · 일꾼 합) · test_duration_by_when_sec · test_wall_sec(수집 완료→세션 끝 실제 경과) ·
   post_sessionfinish_sec(세션 끝→pytest 마지막 단계) · 단계표에는 stage_test_duration_sum_sec(그 단계 시험 파일만) 과 같은 실행 공유 표시.
역검증: IV_SRC=<수정 전 판 independent_verifier.py> 이면 새 키 시험이 실패해야 한다.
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
_spec = importlib.util.spec_from_file_location("iv_24c25790", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)


def _plugin(tmp_path, monkeypatch):
    status = tmp_path / "session.json"
    monkeypatch.setenv("ORCH_BATCH_STATUS", str(status))
    monkeypatch.delenv("ORCH_BATCH_OUTCOMES", raising=False)
    monkeypatch.delenv("ORCH_BATCH_PLANNED", raising=False)
    monkeypatch.delenv("ORCH_GATE_FILE_ORDER", raising=False)
    for k in ("ORCH_BATCH_OWNER_OUTCOMES", "ORCH_BATCH_OWNER_PLANNED", "ORCH_BATCH_OWNER_STATUS"):
        monkeypatch.setenv(k, "-")
    mod = types.ModuleType("orch_batch_plugin_24c25790")
    exec(compile(iv._BATCH_PLUGIN, "orch_batch_plugin", "exec"), mod.__dict__)
    return mod, status


def _report(when, duration, nodeid="t.py::t"):
    return types.SimpleNamespace(when=when, duration=duration, outcome="passed", nodeid=nodeid, longrepr=None)


def _session(mod, status):
    """일꾼 4개가 각 10초짜리 시험을 동시에 돌린 것과 같은 보고 (컨트롤러가 받는 보고 12건 · 실제 경과는 거의 0초)."""
    mod.pytest_sessionstart(None)
    mod.pytest_xdist_node_collection_finished(types.SimpleNamespace(gateway=types.SimpleNamespace(id="gw0")), ["t.py::t"])
    for i in range(4):
        mod.pytest_runtest_logreport(_report("setup", 1.0, "t.py::t%d" % i))
        mod.pytest_runtest_logreport(_report("call", 10.0, "t.py::t%d" % i))
        mod.pytest_runtest_logreport(_report("teardown", 0.5, "t.py::t%d" % i))
    mod.pytest_sessionfinish(None, 0)
    mod.pytest_unconfigure(None)
    return json.loads(status.read_text(encoding="utf-8"))


def test_existing_key_is_sum_of_report_durations(tmp_path, monkeypatch):
    """정상 입력 (옛 판에서도 통과) — 제보 내용 확인: 기존 값은 보고 시간 합이라 실제 경과(session_sec)보다 크다."""
    mod, status = _plugin(tmp_path, monkeypatch)
    st = _session(mod, status)
    assert st["test_execution_sec"] == pytest.approx(46.0)
    assert st["session_sec"] < 5.0 < st["test_execution_sec"]
    assert st["unconfigure_sec"] >= st["session_sec"]


def test_named_sum_and_wall_keys(tmp_path, monkeypatch):
    mod, status = _plugin(tmp_path, monkeypatch)
    st = _session(mod, status)
    assert st["test_duration_sum_sec"] == st["test_execution_sec"] == pytest.approx(46.0)     # 같은 값 · 뜻이 드러나는 이름
    assert st["test_duration_by_when_sec"] == {"setup": pytest.approx(4.0), "call": pytest.approx(40.0),
                                               "teardown": pytest.approx(2.0)}
    assert st["test_execution_scope"] == "sum_of_report_durations_across_workers"
    assert isinstance(st["test_wall_sec"], (int, float)) and 0 <= st["test_wall_sec"] <= st["session_sec"]   # 실제 경과
    assert st["test_wall_sec"] < st["test_duration_sum_sec"]
    assert st["post_sessionfinish_sec"] == pytest.approx(st["unconfigure_sec"] - st["session_sec"], abs=1e-5)
    assert st["post_sessionfinish_sec"] >= 0


def test_wall_unmeasured_without_collection_mark(tmp_path, monkeypatch):
    """수집 완료 시각이 없으면 test_wall_sec 는 미측정(None) — 0 이나 세션 시간으로 채우지 않는다."""
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    mod.pytest_sessionfinish(None, 5)
    st = json.loads(status.read_text(encoding="utf-8"))
    assert st["collection_sec"] is None
    assert "test_wall_sec" in st and st["test_wall_sec"] is None
    assert st["test_duration_sum_sec"] == 0.0


def _stage_res(tmp_path, monkeypatch):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_core.py").write_text("def test_core(): pass\n", encoding="utf-8")
    (tests_dir / "test_integ.py").write_text("def test_integ(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [Path(cwd)])
    monkeypatch.setattr(iv, "classify_test_stage",
                        lambda path, rules=None: "core" if Path(path).name == "test_core.py" else "integration")
    planned = ["tests/test_core.py::test_core", "tests/test_integ.py::test_integ"]
    outcomes = {n: "passed" for n in planned}
    run_event = {"run_id": "shared-run", "attempt_role": "primary", "returncode": 0, "workers": 4,
                 "planned_ids": planned, "executed_ids": planned, "executed_report_order": planned, "outcomes": outcomes,
                 "failed_ids": [], "coverage_complete": True, "reservation_wait_sec": 0.0, "duration_sec": 30.0,
                 "session_sec": 25.0, "collection_sec": 5.0, "test_execution_sec": 72.0,
                 "test_duration_sum_sec": 72.0, "test_wall_sec": 20.0, "unconfigure_sec": 27.0, "post_sessionfinish_sec": 2.0,
                 "file_sec": {"test_core.py": 12.0, "test_integ.py": 60.0}}
    phase = {"phase": "rest", "state": "completed", "selected": ["tests"], "started_at": "2026-12-23T00:00:00+00:00",
             "finished_at": "2026-12-23T00:00:30+00:00", "duration_sec": 30.0, "returncode": 0, "planned_ids": planned,
             "executed_ids": planned, "outcomes": outcomes, "failed_ids": [], "runs": 1, "runs_recorded": 1,
             "coverage_complete": True, "worker_counts": [4], "run_events": [run_event], "reservation_wait_sec": 0.0,
             "subprocess_wall_sec": 25.0, "collection_sec": 5.0, "test_execution_sec": 72.0, "coordination_sec": 5.0,
             "test_duration_sum_sec": 72.0, "test_wall_sec": 20.0, "post_sessionfinish_sec": 2.0}
    return {"status": "pass", "summary": "2 passed", "full": "전체", "tests": ["tests"], "tree": "cd" * 20, "new_failures": [],
            "perf": {}, "rest_phase": {"phase_evidence": phase, "sec": 30.0},
            "node_sets": {"runs": 1, "runs_recorded": 1, "planned_z": "x", "complete": True, "planned": 2, "executed": 2}}


def test_stage_copy_is_marked_and_stage_value_separate(tmp_path, monkeypatch):
    """963c66a1 «기록 한계»: 한 실행에 Core·Integration·Full 이 함께 돌면 세 단계에 같은 수집·조정 시간이 복사된다 →
    어느 단계와 같은 실행을 공유하는지 표시 + 그 단계 시험 파일만의 보고 시간 합을 따로."""
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, _stage_res(tmp_path, monkeypatch))}
    core, integ, full = st["Core"]["execution"], st["Integration"]["execution"], st["Full"]["execution"]
    assert core["collection_sec"] == integ["collection_sec"] == full["collection_sec"] == 5.0      # 기존 값(복사) 불변
    assert core["test_execution_sec"] == integ["test_execution_sec"] == 72.0
    assert core["time_scope"] == "runs_containing_stage" and core["time_additive"] is False        # 기존 표시 유지
    assert core["time_shared_run_ids"] == ["shared-run"]
    assert set(core["time_shared_stages"]) >= {"integration", "full"}
    assert set(integ["time_shared_stages"]) >= {"core", "full"}
    assert core["stage_test_duration_sum_sec"] == 12.0 and integ["stage_test_duration_sum_sec"] == 60.0
    assert full["stage_test_duration_sum_sec"] == 72.0
    assert core["stage_test_duration_sum_sec"] + integ["stage_test_duration_sum_sec"] == full["stage_test_duration_sum_sec"]
    for ex in (core, integ, full):
        assert ex["test_duration_sum_sec"] == 72.0 and ex["test_wall_sec"] == 20.0
        assert ex["post_sessionfinish_sec"] == 2.0
        assert ex["test_execution_scope"] == "sum_of_report_durations_across_workers"
    assert st["Extension"]["execution"]["stage_test_duration_sum_sec"] is None       # 실행 없음 = 미측정 (0 아님)
    assert st["Extension"]["execution"]["time_shared_run_ids"] == []


def test_stage_value_unmeasured_without_file_sec(tmp_path, monkeypatch):
    res = _stage_res(tmp_path, monkeypatch)
    res["rest_phase"]["phase_evidence"]["run_events"][0].pop("file_sec")
    for k in ("test_wall_sec", "test_duration_sum_sec", "post_sessionfinish_sec"):      # 옛 기록 (새 키 없음)
        res["rest_phase"]["phase_evidence"].pop(k)
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, res)}
    ex = st["Core"]["execution"]
    assert ex["stage_test_duration_sum_sec"] is None
    assert ex["test_wall_sec"] is None and ex["post_sessionfinish_sec"] is None      # 옛 기록 = 미측정
    assert ex["test_duration_sum_sec"] == ex["test_execution_sec"] == 72.0           # 같은 뜻의 옛 키에서 읽음


def test_phase_evidence_carries_named_keys(tmp_path, monkeypatch):
    """실제 직렬 실행 → 단계 증거(phase_evidence)까지 새 키 전달 · 직렬은 합 ≤ 실제 경과."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_core.py").write_text("def test_core(): pass\n", encoding="utf-8")
    (project / "test_other.py").write_text("def test_other(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: [])
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [Path(cwd)])
    res = {"full": "full", "tests": ["."]}
    failures, summary, rc = iv._targeted_then_full(project, ["test_core.py"], ["."], 120, res)
    assert rc == 0 and not failures
    for key in ("targeted_first", "rest_phase"):
        pe = res[key]["phase_evidence"]
        assert pe["test_duration_sum_sec"] == pe["test_execution_sec"]
        assert 0 <= pe["test_wall_sec"] <= pe["subprocess_wall_sec"]
        assert pe["post_sessionfinish_sec"] >= 0
        ev = pe["run_events"][0]
        assert ev["unconfigure_sec"] == pytest.approx(ev["session_sec"] + ev["post_sessionfinish_sec"], abs=1e-5)
