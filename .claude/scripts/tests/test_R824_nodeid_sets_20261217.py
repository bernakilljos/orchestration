"""R824 nodeid 결과의 정체성, 실패, xfail/XPASS 의미를 subprocess로 확인한다."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402


def test_same_count_different_nodeids_reports_missing_and_extra():
    run = {"planned": ["test_a.py::test_old"], "planned_source": "fixture",
           "executed": {"test_a.py::test_new": "passed"}}

    summary = iv.node_sets_summary([run])

    assert summary["planned"] == summary["executed"] == 1
    assert summary["missing"] == summary["extra"] == 1
    assert summary["missing_ids"] == ["test_a.py::test_old"]
    assert summary["extra_ids"] == ["test_a.py::test_new"]


def test_selection_rootdir_aliases_cover_every_selector(tmp_path):
    selectors = [".claude/scripts/tests/test_a.py", ".claude/scripts/tests/test_b.py"]
    bases = [tmp_path, tmp_path / ".claude/scripts"]
    assert iv._in_selection("tests/test_a.py::test_a", selectors, tmp_path, bases)
    assert iv._in_selection("tests/test_b.py::test_b", selectors, tmp_path, bases)


def test_failed_execution_is_not_complete_evidence():
    run = {"planned": ["test_a.py::test_failed"], "planned_source": "fixture",
           "executed": {"test_a.py::test_failed": "failed"}}

    assert iv.node_sets_summary([run])["complete"] is False


def test_selection_maps_repository_path_to_pytest_rootdir(tmp_path, monkeypatch):
    scripts = tmp_path / ".claude" / "scripts"
    scripts.mkdir(parents=True)
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [Path(cwd), scripts])

    assert iv._in_selection(
        "tests/test_impact.py::test_target", [".claude/scripts/tests/test_impact.py"], tmp_path)


def test_stage_evidence_scopes_shared_failed_run_and_keeps_impact_nodeids(tmp_path, monkeypatch):
    scripts = tmp_path / ".claude" / "scripts"
    tests_dir = scripts / "tests"
    tests_dir.mkdir(parents=True)
    core_file = tests_dir / "test_core.py"
    extension_file = tests_dir / "test_extension.py"
    core_file.write_text("def test_core(): pass\n", encoding="utf-8")
    extension_file.write_text("def test_extension(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [Path(cwd), scripts])
    monkeypatch.setattr(
        iv, "classify_test_stage",
        lambda path, rules=None: "core" if Path(path).name == "test_core.py" else "extension")
    planned = ["tests/test_core.py::test_core", "tests/test_extension.py::test_extension"]
    outcomes = {planned[0]: "failed", planned[1]: "passed"}
    run_event = {"run_id": "shared-run", "attempt_role": "primary", "returncode": 1,
                 "planned_at": "2026-12-17T00:00:00+00:00", "workers": 1,
                 "planned_ids": planned, "executed_ids": planned,
                 "executed_report_order": planned, "outcomes": outcomes,
                 "failed_ids": [planned[0]], "coverage_complete": True,
                 "reservation_wait_sec": 0.01, "duration_sec": 0.1,
                 "session_sec": 0.1, "collection_sec": 0.01, "test_execution_sec": 0.02}
    phase = {"phase": "targeted", "state": "failed", "selected": [".claude/scripts/tests"],
             "started_at": "2026-12-17T00:00:00+00:00", "finished_at": "2026-12-17T00:00:01+00:00",
             "duration_sec": 1.0, "returncode": 1, "planned_ids": planned,
             "executed_ids": planned, "outcomes": outcomes, "failed_ids": [planned[0]],
             "runs": 1, "runs_recorded": 1, "coverage_complete": True,
             "worker_counts": [1], "run_events": [run_event]}
    node_run = {"planned": planned, "executed": outcomes, "session_exitstatus": 1}
    res = {"status": "preexisting", "summary": "1 failed, 1 passed", "full": "full",
           "tests": [".claude/scripts/tests"], "tree": "tree", "env_fp": "env",
           "env_run_fp": "deps", "new_failures": [], "baseline_failures": [],
           "node_sets": iv.node_sets_summary([node_run]),
           "targeted_first": {"scope_tests": [".claude/scripts/tests"], "phase_evidence": phase}}

    stages = {item["name"]: item for item in iv.regression_stages(tmp_path, res)}

    assert stages["Core"]["execution"]["failed_ids"] == [planned[0]]
    assert stages["Extension"]["execution"]["state"] == "completed"
    assert stages["Extension"]["status"] == "pass"
    assert stages["Extension"]["execution"]["run_ids"] == ["shared-run"]
    assert stages["Impact"]["execution"]["planned_ids"] == planned
    assert stages["Impact"]["execution"]["run_ids"] == ["shared-run"]
    assert stages["Impact"]["stage_event"]["linked_stage_keys"] == ["core", "extension", "full"]
    assert stages["Impact"]["stage_event"]["shared_run_ids"] == ["shared-run"]
    assert stages["Full"]["status"] == "unmeasured"


def test_duplicate_planned_nodeids_cannot_collapse_to_one_result():
    run = {"planned": ["test_a.py::test_same", "test_a.py::test_same"],
           "planned_source": "fixture",
           "executed": {"test_a.py::test_same": "passed"},
           "session_exitstatus": 0}

    summary = iv.node_sets_summary([run])

    assert summary["planned"] == summary["executed"] == 1
    assert summary["duplicate_planned_ids"] == ["test_a.py::test_same"]
    assert summary["collection_mismatch"] is True
    assert summary["coverage_complete"] is False
    assert summary["complete"] is False


def test_preflight_execution_is_timed_and_status_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(iv, "staging_preflight", lambda cwd: None)
    result = {}

    assert iv._staging_preflight_timed(tmp_path, result) is None
    evidence = result["preflight_execution"]
    assert evidence["state"] == "completed"
    assert evidence["started_at"] and evidence["finished_at"]
    assert evidence["duration_sec"] >= 0


def test_timeout_without_session_finish_is_not_complete_evidence(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_timeout.py").write_text(
        "import time\ndef test_timeout(): time.sleep(5)\n", encoding="utf-8")

    with pytest.raises(subprocess.TimeoutExpired):
        iv._pytest_batch(project, ["test_timeout.py"], 0.01)

    assert iv.node_sets_summary([None])["complete"] is False


def test_gate_pytest_run_records_session_exitstatus(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_gate_run.py").write_text(
        "def test_pass(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)

    failed, summary, rc = iv._pytest_run(project, ["test_gate_run.py"], 30)
    recorded = iv._LAST_GATE_WORKERS["last_nodes"]

    assert rc == 0 and not failed and "1 passed" in summary
    assert recorded["session_exitstatus"] == 0
    assert recorded["started_at"] and recorded["collection_finished_at"] and recorded["finished_at"]
    assert recorded["collection_sec"] >= 0
    assert recorded["test_execution_sec"] >= 0
    assert recorded["session_sec"] >= recorded["test_execution_sec"]
    assert iv.node_sets_summary([recorded])["complete"] is True
    event = iv._GATE_RUN_EVENTS[-1]
    assert event["session_exitstatus"] == 0
    assert event["record_errors"] == 0
    assert event["collection_mismatch"] is False
    assert event["duplicate_ids"] == event["duplicate_planned_ids"] == []
    assert event["outcomes_file_present"] is True


def test_full_gate_keeps_actual_targeted_and_rest_phase_evidence(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_core.py").write_text("def test_core(): pass\n", encoding="utf-8")
    (project / "test_other.py").write_text("def test_other(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: [])
    test_bases_calls = []
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: (test_bases_calls.append(Path(cwd)) or [Path(cwd)]))
    classify_calls = []
    classify = iv.classify_test_stage
    monkeypatch.setattr(iv, "classify_test_stage",
                        lambda path, rules=None: (classify_calls.append(Path(path)) or classify(path, rules)))

    res = {"full": "full", "tests": ["."]}
    failures, summary, rc = iv._targeted_then_full(
        project, ["test_core.py"], ["."], 60, res)

    assert rc == 0 and not failures and "나머지 전체" in summary
    targeted = res["targeted_first"]["phase_evidence"]
    rest = res["rest_phase"]["phase_evidence"]
    assert targeted["state"] == rest["state"] == "completed"
    assert targeted["planned_ids"] == ["test_core.py::test_core"]
    assert targeted["executed_ids"] == ["test_core.py::test_core"]
    assert rest["planned_ids"] == ["test_other.py::test_other"]
    assert rest["executed_ids"] == ["test_other.py::test_other"]
    assert targeted["started_at"] and targeted["finished_at"]
    assert rest["started_at"] and rest["finished_at"]
    assert targeted["collection_sec"] >= 0 and targeted["test_execution_sec"] >= 0
    assert rest["collection_sec"] >= 0 and rest["test_execution_sec"] >= 0
    stages = {item["name"]: item for item in iv.regression_stages(project, {
        **res, "status": "pass", "summary": "2 passed", "node_sets": res["node_sets"],
        "new_failures": [], "perf": {"status": "perf_unmeasured"},
    })}
    assert stages["Impact"]["execution"]["planned_ids"] == ["test_core.py::test_core"]
    assert stages["Full"]["execution"]["planned_ids"] == [
        "test_core.py::test_core", "test_other.py::test_other"]
    assert stages["Full"]["execution"]["executed_ids"] == stages["Full"]["execution"]["planned_ids"]
    assert stages["Full"]["execution"]["phases"] == ["targeted", "rest"]
    assert stages["Full"]["execution"]["phase_order"] == [1, 2]
    assert stages["Full"]["execution"]["worker_counts"] == [1, 1]
    assert stages["Full"]["execution"]["planned_count"] == 2
    assert stages["Full"]["execution"]["executed_count"] == 2
    assert stages["Full"]["execution"]["outcome_counts"]["passed"] == 2
    assert stages["Full"]["execution"]["attempt_roles"] == ["primary"]
    assert len(stages["Full"]["execution"]["run_ids"]) == 2
    assert len(set(stages["Full"]["execution"]["run_ids"])) == 2
    assert stages["Full"]["execution"]["returncodes"] == [0, 0]
    assert stages["Full"]["execution"]["subprocess_wall_sec"] > 0
    # 12-20 R375 963c66a1: 계층 시간은 그 계층이 든 실행 전체 합 → 합산 불가 표시 (계층끼리 더하면 중복)
    for st in stages.values():
        ex = st.get("execution") or {}
        if "subprocess_wall_sec" in ex:
            assert ex["time_scope"] == "runs_containing_stage" and ex["time_additive"] is False
    assert stages["Full"]["execution"]["reservation_wait_sec"] >= 0
    assert stages["Full"]["execution"]["collection_sec"] >= 0
    assert stages["Full"]["execution"]["test_execution_sec"] >= 0
    assert stages["Full"]["execution"]["coordination_sec"] >= 0
    assert stages["Full"]["execution"]["comparison_timing"] is None
    assert stages["Impact"]["stage_event"]["state"] == "completed"
    assert stages["Full"]["stage_event"]["state"] == "completed"
    assert stages["Impact"]["stage_event"]["run_ids"] == stages["Impact"]["execution"]["run_ids"]
    assert set(stages["Impact"]["stage_event"]["run_ids"]).issubset(
        stages["Full"]["stage_event"]["run_ids"])
    assert set(stages["Impact"]["stage_event"]["run_ids"]).issubset(
        stages["Full"]["stage_event"]["shared_run_ids"])
    assert stages["Full"]["execution_sets"]["actual_run_count"] == 2
    assert stages["Full"]["execution_sets"]["distinct_planned_nodes"] == 2
    assert [run["returncode"] for run in stages["Full"]["execution"]["run_events"]] == [0, 0]
    assert stages["Full"]["execution"]["executed_report_order"] == [
        "test_core.py::test_core", "test_other.py::test_other"]
    assert all("execution" in item for item in stages.values())
    assert test_bases_calls == [project]
    assert len(classify_calls) == 4


def test_pytest_failure_phases_share_outer_deadline(tmp_path, monkeypatch):
    seen = []
    deadline = time.monotonic() + 45

    def fake_run(cwd, tests, timeout, nopyc=False, **kwargs):
        seen.append(kwargs.get("deadline"))
        iv._LAST_GATE_WORKERS["last_planned"] = ["test_a.py::test_a"]
        iv._LAST_GATE_WORKERS["last_nodes"] = {"test_a.py::test_a": "passed"}
        return set(), "1 passed", 0

    monkeypatch.setattr(iv, "_timing_candidates", lambda cwd, tests: [])
    monkeypatch.setattr(iv, "_pytest_run", fake_run)
    iv._pytest_failures(tmp_path, ["test_a.py"], 60, deadline=deadline)
    assert seen == [deadline]


def test_targeted_and_rest_phases_share_outer_deadline(tmp_path, monkeypatch):
    (tmp_path / "test_core.py").write_text("def test_core(): pass\n", encoding="utf-8")
    (tmp_path / "test_other.py").write_text("def test_other(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: [])
    deadline = time.monotonic() + 45
    seen = []

    def fake_failures(cwd, tests, timeout, nopyc=False, deadline=None):
        seen.append(deadline)
        planned = ["test_core.py::test_core"] if "--ignore=test_core.py" not in tests else ["test_other.py::test_other"]
        iv._LAST_GATE_WORKERS["phase_planned"] = [planned]
        iv._LAST_GATE_WORKERS["phase_nodes"] = [{"planned": planned, "executed": {planned[0]: "passed"},
                                                  "planned_source": "serial"}]
        return set(), "1 passed", 0

    monkeypatch.setattr(iv, "_pytest_failures", fake_failures)
    iv._targeted_then_full(tmp_path, ["test_core.py"], ["."], 60, {"full": "full"}, deadline=deadline)
    assert seen == [deadline, deadline]


def test_pytest_batch_keeps_parent_planned_file_isolated(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_probe.py").write_text("def test_probe(): assert True\n", encoding="utf-8")
    parent_outcomes = tmp_path / "parent-outcomes.jsonl"
    parent_plan = tmp_path / "parent-planned.json"
    parent_plan.write_text(json.dumps({"source": "parent", "ids": ["tests/test_parent.py::test_parent"],
                                       "collection_errors": [], "collection_sources": ["parent"]}), encoding="utf-8")
    monkeypatch.setenv("ORCH_BATCH_OUTCOMES", str(parent_outcomes))
    monkeypatch.setenv("ORCH_BATCH_PLANNED", str(parent_plan))
    monkeypatch.setenv("ORCH_BATCH_STATUS", str(tmp_path / "parent-session.json"))

    _fails, _summary, rc, rows, _peak, _samples = iv._pytest_batch(project, ["test_probe.py"], 60)

    assert rc == 0
    assert json.loads(parent_plan.read_text(encoding="utf-8")) == {
        "source": "parent", "ids": ["tests/test_parent.py::test_parent"],
        "collection_errors": [], "collection_sources": ["parent"],
    }
    assert rows and rows[0]["id"] == "test_probe.py::test_probe"


@pytest.mark.parametrize("xdist", [False, True], ids=["serial", "xdist"])
def test_batch_plugin_distinguishes_skip_xfail_and_xpass(tmp_path, xdist):
    if xdist:
        pytest.importorskip("xdist")
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_outcomes.py").write_text(
        "import pytest\n"
        "@pytest.mark.skip(reason='skip')\n"
        "def test_skip(): pass\n"
        "@pytest.mark.xfail(reason='expected failure')\n"
        "def test_xfail(): assert False\n"
        "@pytest.mark.xfail(reason='unexpected success', strict=True)\n"
        "def test_xpass(): assert True\n",
        encoding="utf-8",
    )
    temp = tmp_path / "plugin"
    temp.mkdir()
    (temp / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {
        **os.environ,
        "ORCH_BATCH_OUTCOMES": str(temp / "outcomes.jsonl"),
        "ORCH_BATCH_PLANNED": str(temp / "planned.json"),
        "ORCH_BATCH_STATUS": str(temp / "session.json"),
        "PYTHONPATH": str(temp) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "-p", "orca_batch_outcomes", *( ["-n", "2"] if xdist else [] ), "test_outcomes.py"]

    subprocess.run(args, cwd=project, env=env, check=False, capture_output=True, timeout=120)
    recorded = iv._read_node_sets(temp)

    assert recorded is not None
    assert recorded["executed"] == {
        "test_outcomes.py::test_skip": "skipped",
        "test_outcomes.py::test_xfail": "xfailed",
        "test_outcomes.py::test_xpass": "xpassed",
    }
    assert recorded["session_exitstatus"] == 1
    summary = iv.node_sets_summary([recorded])
    assert summary["coverage_complete"] is True
    assert summary["complete"] is False
    assert summary["failed_ids"] == ["test_outcomes.py::test_xpass"]
    assert len(recorded["planned"]) == len(set(recorded["planned"])) == 3


def test_setup_and_teardown_reports_are_not_misclassified_as_duplicate_runs(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_teardown.py").write_text(
        "import pytest\n"
        "@pytest.fixture\n"
        "def broken_finalizer():\n"
        "    yield\n"
        "    raise RuntimeError('teardown failure')\n"
        "def test_teardown(broken_finalizer): pass\n",
        encoding="utf-8",
    )
    temp = tmp_path / "plugin"
    temp.mkdir()
    (temp / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {
        **os.environ,
        "ORCH_BATCH_OUTCOMES": str(temp / "outcomes.jsonl"),
        "ORCH_BATCH_PLANNED": str(temp / "planned.json"),
        "ORCH_BATCH_STATUS": str(temp / "session.json"),
        "PYTHONPATH": str(temp) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                    "-p", "orca_batch_outcomes", "test_teardown.py"],
                   cwd=project, env=env, check=False, capture_output=True, timeout=120)

    recorded = iv._read_node_sets(temp)
    assert recorded is not None
    assert recorded["duplicate_ids"] == []
    assert recorded["executed"] == {"test_teardown.py::test_teardown": "error"}
    summary = iv.node_sets_summary([recorded])
    assert summary["coverage_complete"] is True
    assert summary["complete"] is False
    assert summary["failed_ids"] == ["test_teardown.py::test_teardown"]


def test_malformed_outcome_row_blocks_complete_evidence(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "planned.json").write_text(
        '{"source":"fixture","ids":["test_a.py::test_a"]}', encoding="utf-8")
    (run_dir / "outcomes.jsonl").write_text(
        '{"id":"test_a.py::test_a","when":"call","outcome":"passed"}\n'
        '{not-json}\n', encoding="utf-8")
    (run_dir / "session.json").write_text('{"exitstatus":0}', encoding="utf-8")

    recorded = iv._read_node_sets(run_dir)
    assert recorded is not None
    summary = iv.node_sets_summary([recorded])
    assert summary["record_errors"] == 1
    assert summary["coverage_complete"] is False
    assert summary["complete"] is False


def test_xdist_worker_collection_mismatch_blocks_plan(tmp_path):
    pytest.importorskip("xdist")
    project = tmp_path / "project"
    project.mkdir()
    (project / "conftest.py").write_text(
        "def pytest_collection_modifyitems(session, config, items):\n"
        "    if getattr(config, 'workerinput', {}).get('workerid') == 'gw1':\n"
        "        items.reverse()\n",
        encoding="utf-8",
    )
    (project / "test_items.py").write_text(
        "def test_alpha(): pass\ndef test_beta(): pass\n", encoding="utf-8")
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {
        **os.environ,
        "ORCH_BATCH_OUTCOMES": str(plugin / "outcomes.jsonl"),
        "ORCH_BATCH_PLANNED": str(plugin / "planned.json"),
        "ORCH_BATCH_STATUS": str(plugin / "session.json"),
        "PYTHONPATH": str(plugin) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "orca_batch_outcomes", "-n", "2", "test_items.py"],
        cwd=project, env=env, check=False, capture_output=True, timeout=120)
    planned_text = (plugin / "planned.json").read_text(encoding="utf-8") if (plugin / "planned.json").exists() else "missing planned.json"
    outcomes_text = (plugin / "outcomes.jsonl").read_text(encoding="utf-8") if (plugin / "outcomes.jsonl").exists() else "missing outcomes.jsonl"
    recorded = iv._read_node_sets(plugin)

    assert proc.returncode != 0
    assert recorded is not None, (proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
                                  + planned_text + outcomes_text)
    assert recorded["collection_mismatch"] is True
    assert recorded["executed"] == {}
    assert recorded["outcomes_file_present"] is False
    assert iv.node_sets_summary([recorded])["complete"] is False


def test_xdist_duplicate_worker_nodeids_block_plan(tmp_path):
    pytest.importorskip("xdist")
    project = tmp_path / "project"
    project.mkdir()
    (project / "conftest.py").write_text(
        "def pytest_collection_modifyitems(session, config, items):\n"
        # 12-18 CI 재현: pytest 9.2.0 이 내부 변수 _nodeid 를 없애 «이름 바꾸기» 로는 중복이 생기지 않았다(9.1.1 통과 · 9.2.0 실패)
        #   → 같은 시험을 한 번 더 넣는다 (공개된 items 목록만 사용 · 두 판에서 같은 중복)
        "    items.append(items[0])\n",
        encoding="utf-8",
    )
    (project / "test_items.py").write_text(
        "def test_alpha(): pass\ndef test_beta(): pass\n", encoding="utf-8")
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {
        **os.environ,
        "ORCH_BATCH_OUTCOMES": str(plugin / "outcomes.jsonl"),
        "ORCH_BATCH_PLANNED": str(plugin / "planned.json"),
        "ORCH_BATCH_STATUS": str(plugin / "session.json"),
        "PYTHONPATH": str(plugin) + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "orca_batch_outcomes", "-n", "2", "test_items.py"],
        cwd=project, env=env, check=False, capture_output=True, timeout=120)
    planned = json.loads((plugin / "planned.json").read_text(encoding="utf-8"))
    recorded = iv._read_node_sets(plugin)

    assert planned["collection_mismatch"] is True
    assert "test_items.py::test_alpha" in planned["collection_errors"][0]["duplicate_ids"]
    assert recorded is not None
    assert recorded["collection_mismatch"] is True
    assert iv.node_sets_summary([recorded])["complete"] is False


def test_saved_gate_result_packs_repeated_nodeid_lists_once(tmp_path):
    """12-17 실측: 단계 증거를 단계마다 풀어 쓰면 결과 파일 0.58MB → 12.1MB (상태줄이 매번 읽음) → 원본은 실행별로 한 번만."""
    import base64
    import zlib
    ids = [f"tests/test_x.py::test_{i}" for i in range(2000)]
    run = {"run_id": "r1", "planned_ids": ids, "executed_ids": ids, "executed_report_order": ids[::-1],
           "outcomes": {i: "passed" for i in ids}, "failed_ids": ["tests/test_x.py::test_7"]}
    ev = {"phase": "rest", "planned_ids": ids, "executed_ids": ids, "outcomes": run["outcomes"], "run_events": [run]}
    res = {"status": "pass", "rest_phase": {"rc": 0, "phase_evidence": ev},
           "stages": [{"stage": n, "name": str(n), "status": "pass", "execution": dict(ev), "stage_event": dict(ev)}
                      for n in range(1, 8)]}
    iv._write_stamp(tmp_path, res)
    text = (tmp_path / iv.REGRESSION_STAMP).read_text(encoding="utf-8")
    saved = json.loads(text)
    assert len(text) < len(json.dumps(res)) / 20
    assert res["stages"][0]["execution"]["planned_ids"] == ids            # 메모리 값은 그대로 (판정·소비자 영향 없음)
    r = saved["rest_phase"]["phase_evidence"]["run_events"][0]
    for key, want in (("planned_ids", ids), ("executed_report_order", ids[::-1])):
        assert zlib.decompress(base64.b64decode(r[key + "_packed"]["z"])).decode("utf-8").split("\n") == want
    assert r["failed_ids"] == ["tests/test_x.py::test_7"]
    ex = saved["stages"][0]["execution"]
    assert ex["run_ids"] == ["r1"] and ex["planned_ids_packed"]["count"] == 2000
    assert ex["planned_ids_packed"]["sha"] == r["planned_ids_packed"]["sha"]


def test_first_collection_record_already_reports_duplicates(tmp_path, monkeypatch):
    """12-17 CI Windows 실패: 첫 일꾼 기록에 중복이 있어도 두 번째 기록이 올 때까지 불일치가 False 였다 (일꾼 하나만 보고하면 놓침)."""
    plan = tmp_path / "planned.json"
    monkeypatch.setenv("ORCH_BATCH_PLANNED", str(plan))
    ns = {}
    exec(compile(iv._BATCH_PLUGIN, "orca_batch_outcomes.py", "exec"), ns)
    ns["_plan"](["t.py::a", "t.py::a"], "xdist_collection(실행 전)")
    got = json.loads(plan.read_text(encoding="utf-8"))
    assert got["collection_mismatch"] is True
    assert got["collection_errors"][0]["duplicate_ids"] == ["t.py::a"]
    plan.unlink()
    ns["_plan"](["t.py::a", "t.py::b"], "xdist_collection(실행 전)")
    got = json.loads(plan.read_text(encoding="utf-8"))
    assert got["collection_mismatch"] is False and got["collection_errors"] == []


def test_selection_paths_are_computed_once_for_many_nodeids(tmp_path):
    """12-29: nodeid 마다 선택 목록의 경로를 다시 계산해, 판정이 끝난 게이트가 몇 분씩 더 돌았다."""
    bases = [tmp_path / ".claude" / "scripts", tmp_path]
    picked = [f".claude/scripts/tests/test_{i}.py" for i in range(50)] + [".claude/scripts/tests/sub/"]
    iv._selection_index.cache_clear()
    got = [iv._in_selection(n, picked, tmp_path, bases) for n in
           [f"tests/test_{i}.py::test_x" for i in range(100)] + ["tests/sub/test_y.py::test_z", "tests/subway/test_y.py::test_z"]]
    assert got == [True] * 50 + [False] * 50 + [True, False]
    assert iv._selection_index.cache_info().misses == 1
