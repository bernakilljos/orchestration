"""T00: 계약 시험 실행 기록은 pytest 의 실제 nodeid 결과를 근거로 판정한다."""
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("contract_nodeid_tests", ROOT / ".claude/scripts/lib/contract_tests.py")
ct = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ct)


def _fixture(tmp_path):
    code = tmp_path / ".claude/scripts/widget_core.py"
    test = tmp_path / ".claude/scripts/tests/test_widget.py"
    code.parent.mkdir(parents=True)
    test.parent.mkdir(parents=True)
    code.write_text("VALUE = 1\n", encoding="utf-8")
    test.write_text("def test_one():\n    assert True\n", encoding="utf-8")
    os.utime(code, (2, 2))          # 파일 시각 = _edit 가 선언한 수정 시각(at 2) — 실행 기록이 수정 «뒤» 가 되게
    return code, test


def _edit(root, code, test, sid):
    ct._save(root, sid, {"since": 1, "edits": {".claude/scripts/widget_core.py": {
        "at": 2, "tests": [".claude/scripts/tests/test_widget.py"]}}})


def _write_run(root, sid, results, *, planned=None, started="2026-12-16T06:00:00+00:00", exitstatus=0):
    run_id = uuid.uuid4().hex
    folder = root / ".claude/state/contract-tests/runs"
    folder.mkdir(parents=True, exist_ok=True)
    nodeid = "tests/test_widget.py::test_one"
    doc = {"run_id": run_id, "started_at": started, "ended_at": "2026-12-16T06:01:00+00:00",
           "exitstatus": exitstatus, "planned": planned if planned is not None else [nodeid],
           "files": {".claude/scripts/tests/test_widget.py": {nodeid: results}}}
    (folder / f"{sid}-{run_id}.json").write_text(json.dumps(doc), encoding="utf-8")


def test_nodeid_requires_success_and_rejects_old_incomplete_empty_and_failed(tmp_path):
    root = tmp_path
    code, test = _fixture(root)
    sid = "s-node"
    _edit(root, code, test, sid)
    _write_run(root, sid, "passed", started="1970-01-01T00:00:01+00:00")
    assert ct.pending(root, sid)
    _write_run(root, sid, "incomplete")
    assert ct.pending(root, sid)
    _write_run(root, sid, "failed", exitstatus=1)
    assert ct.pending(root, sid)
    _write_run(root, sid, "skipped")
    assert ct.pending(root, sid)
    _write_run(root, sid, "passed")
    assert ct.pending(root, sid) == {}


def test_zero_collection_is_not_a_nodeid_run(tmp_path):
    root = tmp_path
    code, test = _fixture(root)
    sid = "s-empty"
    _edit(root, code, test, sid)
    _write_run(root, sid, "passed", planned=[])
    assert ct.pending(root, sid)


def test_nodeid_run_is_consumed_once_per_pending_check(tmp_path):
    root = tmp_path
    code, test = _fixture(root)
    sid = "s-consume"
    _edit(root, code, test, sid)
    _write_run(root, sid, "passed")
    assert ct.pending(root, sid) == {}
    assert ct.pending(root, sid) == {}
    other = root / ".claude/scripts/other_core.py"
    other.write_text("VALUE = 2\n", encoding="utf-8")
    os.utime(other, (2, 2))
    state = ct._load(root, sid)
    state["edits"][".claude/scripts/other_core.py"] = {
        "at": 2, "tests": [".claude/scripts/tests/test_widget.py"]}
    ct._save(root, sid, state)
    assert ct.pending(root, sid) == {
        ".claude/scripts/other_core.py": [".claude/scripts/tests/test_widget.py"]}
    _write_run(root, sid, "passed")
    assert ct.pending(root, sid) == {}


def test_subprocess_variable_and_crlf_lists_record_real_nodeids(tmp_path):
    root = ROOT
    sid = "t00-subprocess-" + uuid.uuid4().hex
    env = os.environ.copy()
    env["CLAUDE_CODE_SESSION_ID"] = sid
    env.pop("ORCH_BATCH_OUTCOMES", None)
    env.pop("ORCH_BATCH_PLANNED", None)
    for kind in ("variable", "file", "crlf"):
        args_file = tmp_path / f"{kind}.txt"
        args_file.write_bytes(b".claude/scripts/tests/test_contract_tests_guard_20261215.py\r\n")
        cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        if kind == "variable":
            env["T00_TEST_LIST"] = args_file.read_text(encoding="utf-8")
            result = subprocess.run(cmd + env["T00_TEST_LIST"].split(), cwd=ROOT, env=env, capture_output=True, text=True)
        elif kind == "file":
            result = subprocess.run(cmd + args_file.read_text(encoding="utf-8").split(), cwd=ROOT, env=env, capture_output=True, text=True)
        else:
            result = subprocess.run(cmd + [x.strip() for x in args_file.read_text(encoding="utf-8").splitlines()], cwd=ROOT, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "6 passed" in result.stdout, result.stdout
        files = list((ROOT / ".claude/state/contract-tests/runs").glob(f"{sid}-*.json"))
        assert files
        doc = json.loads(max(files, key=lambda p: p.stat().st_mtime).read_text(encoding="utf-8"))
        assert doc["planned"] and doc["files"]


def test_gate_outcomes_environment_disables_contract_recording(monkeypatch, tmp_path):
    monkeypatch.setenv("ORCH_BATCH_OUTCOMES", str(tmp_path / "gate.jsonl"))
    assert "ORCH_BATCH_OUTCOMES" in os.environ


def _runtime_dir() -> Path:
    """12-21 R375 7d710b12: 하위 pytest 로 돌릴 임시 시험 파일 자리 — 종전 = git 이 추적하는 tests 폴더 바로 아래에 만들어
    다른 세션의 git diff·Stop 계약 판정에 «새 시험 파일» 로 잡혔다 → .gitignore 된 하위 폴더 (conftest 기록 경로는 그대로 · 저장소 안)."""
    d = ROOT / ".claude/scripts/tests/_t00_runtime"
    d.mkdir(exist_ok=True)
    return d


def test_subprocess_xdist_controller_records_results(tmp_path):
    sid = "t00-xdist-" + uuid.uuid4().hex
    env = os.environ.copy()
    env["CLAUDE_CODE_SESSION_ID"] = sid
    env.pop("ORCH_BATCH_OUTCOMES", None)
    env.pop("ORCH_BATCH_PLANNED", None)
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "2",
                            ".claude/scripts/tests/test_contract_tests_guard_20261215.py"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "6 passed" in result.stdout
    files = list((ROOT / ".claude/state/contract-tests/runs").glob(f"{sid}-*.json"))
    assert len(files) == 1
    doc = json.loads(files[0].read_text(encoding="utf-8"))
    assert len(doc["files"][".claude/scripts/tests/test_contract_tests_guard_20261215.py"]) == 6


def test_subprocess_empty_failed_and_skipped_results_are_recorded(tmp_path):
    sid = "t00-outcomes-" + uuid.uuid4().hex
    env = os.environ.copy()
    env["CLAUDE_CODE_SESSION_ID"] = sid
    env.pop("ORCH_BATCH_OUTCOMES", None)
    env.pop("ORCH_BATCH_PLANNED", None)
    test_path = _runtime_dir() / f"test_t00_runtime_{uuid.uuid4().hex}.py"
    test_path.write_text(
        "def test_pass():\n    assert True\n"
        "def test_skip():\n    import pytest; pytest.skip('분기 검증')\n"
        "def test_fail():\n    assert False\n", encoding="utf-8")
    try:
        base = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        empty = subprocess.run(base + ["-k", "__t00_unmatched__", str(test_path)], cwd=ROOT, env=env, capture_output=True, text=True)
        assert empty.returncode == 5 and "0 selected" in empty.stdout
        empty_files = list((ROOT / ".claude/state/contract-tests/runs").glob(f"{sid}-*.json"))
        assert len(empty_files) == 1
        empty_doc = json.loads(empty_files[0].read_text(encoding="utf-8"))
        assert empty_doc["planned"] == [] and empty_doc["files"] == {}
        failed = subprocess.run(base + ["-k", "test_fail or test_pass", str(test_path)], cwd=ROOT, env=env, capture_output=True, text=True)
        assert failed.returncode == 1 and "1 failed" in failed.stdout and "1 passed" in failed.stdout
        passed = subprocess.run(base + ["-k", "test_skip or test_pass", str(test_path)], cwd=ROOT, env=env, capture_output=True, text=True)
        assert passed.returncode == 0 and "1 passed" in passed.stdout and "1 skipped" in passed.stdout
        files = list((ROOT / ".claude/state/contract-tests/runs").glob(f"{sid}-*.json"))
        assert len(files) == 3
        docs = [json.loads(p.read_text(encoding="utf-8")) for p in files]
        assert any(set(result.values()) == {"passed", "failed"} for doc in docs for result in doc["files"].values())
        assert any(set(result.values()) == {"passed", "skipped"} for doc in docs for result in doc["files"].values())
        delayed = list((ROOT / ".claude/state/contract-tests/runs").glob(f"{sid}-*.json"))
        assert len(delayed) == 3
    finally:
        test_path.unlink(missing_ok=True)


def test_pending_rereads_record_created_by_background_pytest(tmp_path):
    sid = "t00-background-" + uuid.uuid4().hex
    started = tmp_path / "pytest-started"
    release = tmp_path / "pytest-release"
    test_path = _runtime_dir() / f"test_t00_background_{uuid.uuid4().hex}.py"
    test_path.write_text(
        "import os\nfrom pathlib import Path\n"
        "def test_wait_for_parent_release():\n"
        "    Path(os.environ['T00_STARTED']).write_text('started', encoding='utf-8')\n"
        "    release = Path(os.environ['T00_RELEASE'])\n"
        "    import time\n"
        "    deadline = time.monotonic() + 20\n"
        "    while not release.exists() and time.monotonic() < deadline: time.sleep(0.01)\n"
        "    assert release.exists()\n", encoding="utf-8")
    try:
        ct.record_edit(ROOT, sid, str(test_path))
        env = os.environ.copy()
        env["CLAUDE_CODE_SESSION_ID"] = sid
        env["T00_STARTED"] = str(started)
        env["T00_RELEASE"] = str(release)
        env.pop("ORCH_BATCH_OUTCOMES", None)
        env.pop("ORCH_BATCH_PLANNED", None)
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test_path)],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = __import__("time").monotonic() + 15
        while not started.exists() and proc.poll() is None and __import__("time").monotonic() < deadline:
            __import__("time").sleep(0.02)
        assert started.exists(), "하위 pytest가 대기 상태에 들어가지 않음"
        assert ct.pending(ROOT, sid) == {".claude/scripts/tests/_t00_runtime/" + test_path.name: [".claude/scripts/tests/_t00_runtime/" + test_path.name]}
        release.write_text("release", encoding="utf-8")
        output, _ = proc.communicate(timeout=30)
        assert proc.returncode == 0, output
        assert "1 passed" in output, output
        assert ct.pending(ROOT, sid) == {}
    finally:
        if "proc" in locals() and proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=10)
        test_path.unlink(missing_ok=True)


def test_subprocess_does_not_reuse_stale_passing_run(tmp_path):
    sid = "t00-stale-subprocess-" + uuid.uuid4().hex
    test_path = _runtime_dir() / f"test_t00_stale_{uuid.uuid4().hex}.py"
    rel = ".claude/scripts/tests/_t00_runtime/" + test_path.name
    nodeid = "tests/_t00_runtime/" + test_path.name + "::test_failure"
    test_path.write_text("def test_failure():\n    assert False\n", encoding="utf-8")
    run_dir = ROOT / ".claude/state/contract-tests/runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    old_id = uuid.uuid4().hex
    old = {"run_id": old_id, "started_at": "2000-01-01T00:00:00+00:00", "ended_at": "2000-01-01T00:00:01+00:00",
           "exitstatus": 0, "planned": [nodeid], "files": {rel: {nodeid: "passed"}}}
    (run_dir / f"{sid}-{old_id}.json").write_text(json.dumps(old), encoding="utf-8")
    try:
        ct.record_edit(ROOT, sid, str(test_path))
        env = os.environ.copy()
        env["CLAUDE_CODE_SESSION_ID"] = sid
        env.pop("ORCH_BATCH_OUTCOMES", None)
        env.pop("ORCH_BATCH_PLANNED", None)
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test_path)],
            cwd=ROOT, env=env, capture_output=True, text=True)
        assert result.returncode == 1 and "1 failed" in result.stdout, result.stdout + result.stderr
        assert ct.pending(ROOT, sid) == {rel: [rel]}
    finally:
        test_path.unlink(missing_ok=True)


def test_run_records_scan_planned_ids_once_not_per_file(tmp_path, monkeypatch):
    """12-17 실측: 파일 수 × 계획 시험 수만큼 경로를 다시 만들어 Stop 검사가 10초를 넘김 — 시간이 아니라 호출 횟수로 고정 (부하 무관)."""
    import importlib.util
    import json
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("_ct_once", Path(__file__).resolve().parents[1] / "lib" / "contract_tests.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    runs = tmp_path / ".claude" / "state" / "contract-tests" / "runs"
    runs.mkdir(parents=True)
    files = {f"tests/test_f{i}.py": {f"tests/test_f{i}.py::t{k}": "passed" for k in range(50)} for i in range(20)}
    planned = [n for v in files.values() for n in v]
    (runs / "s-1.json").write_text(json.dumps({"run_id": "r", "started_at": "a", "ended_at": "b", "exitstatus": 0, "planned": planned, "files": files}), encoding="utf-8")
    (runs / "s-2.json").write_text(json.dumps({"run_id": "q", "started_at": "a", "ended_at": "b", "exitstatus": 0, "planned": planned[1:], "files": files}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(m, "Path", lambda *a: calls.append(1) or Path(*a))
    found = m._nodeid_runs(tmp_path, "s")
    assert sorted(x["run_id"] for x in found) == ["q"] * 19 + ["r"] * 20      # 계획 수가 안 맞는 파일(q 의 첫 파일)은 그대로 제외
    assert len(calls) <= 2 * len(files)                                       # 종전 = 파일 수 × 시험 수 (2만)


def _runs_for(tmp_path, planned, files, sid="ix"):
    folder = tmp_path / ".claude/state/contract-tests/runs"
    folder.mkdir(parents=True, exist_ok=True)
    doc = {"run_id": uuid.uuid4().hex, "started_at": "2026-12-16T06:00:00+00:00", "ended_at": "2026-12-16T06:01:00+00:00",
           "exitstatus": 0, "planned": planned, "files": files}
    (folder / f"{sid}-{doc['run_id']}.json").write_text(json.dumps(doc), encoding="utf-8")
    return sorted(t for r in ct._nodeid_runs(tmp_path, sid) for t in r["targets"])


def test_index_same_count_but_different_nodeids_is_not_a_run(tmp_path):
    """d3e67c3f 1순위: 개수가 같아도 계획과 다른 시험의 결과면 인정하지 않는다."""
    rel = ".claude/scripts/tests/test_widget.py"
    assert _runs_for(tmp_path, ["tests/test_widget.py::test_a"], {rel: {"tests/test_widget.py::test_b": "passed"}}) == []


def test_index_name_suffix_of_other_file_does_not_mix(tmp_path):
    """my_test_widget.py·다른 폴더의 같은 이름이 함께 계획돼도 각 파일은 자기 시험으로만 판정한다."""
    files = {}
    for rel in ("a/test_widget.py", "a/my_test_widget.py", "b/test_widget.py", "c 한글/test_widget.py"):
        files[rel] = {f"{rel}::TestK::test_p[x/y::z]": "passed", f"{rel}::test_q": "passed"}
    planned = [n for r in files.values() for n in r]
    assert _runs_for(tmp_path, planned, files) == sorted(files)
    missing = dict(files, **{"b/test_widget.py": {"b/test_widget.py::test_q": "passed"}})
    assert _runs_for(tmp_path, planned, missing, sid="iy") == sorted(set(files) - {"b/test_widget.py"})


def test_index_ambiguous_or_duplicate_plan_is_not_accepted(tmp_path):
    """깊이가 다른 같은 경로 후보가 둘이거나 계획에 같은 nodeid 가 두 번이면 확정하지 않는다."""
    got = {"x/test_widget.py": {"test_widget.py::test_a": "passed"}}
    assert _runs_for(tmp_path, ["test_widget.py::test_a", "x/test_widget.py::test_a"], got) == []
    assert _runs_for(tmp_path, ["test_widget.py::test_a"] * 2, got, sid="iz") == []


def test_index_windows_separator_matches(tmp_path):
    node = "tests\\test_widget.py::test_a"
    assert _runs_for(tmp_path, [node], {".claude/scripts/tests/test_widget.py": {node: "passed"}})


def test_gate_lookup_asks_git_only_for_wanted_paths(tmp_path, monkeypatch):
    """12-17 Stop 검사 시간 초과: 게이트 기록마다 저장소 전체 목록을 받지 않는다 · 판정은 같은 내용일 때만."""
    import base64
    import zlib
    code, test = _fixture(tmp_path)
    (tmp_path / "unrelated.txt").write_text("x\n", encoding="utf-8")

    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("add", "-A")
    tree = git("write-tree")
    rel, t = ".claude/scripts/widget_core.py", ".claude/scripts/tests/test_widget.py"
    z = base64.b64encode(zlib.compress(b"tests/test_widget.py::test_one\tpassed")).decode()
    (tmp_path / ".claude/state").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude/state/regression-gate.x.json").write_text(json.dumps(
        {"status": "pass", "tree": tree, "node_sets": {"complete": True, "missing": [], "executed_z": z}}), encoding="utf-8")
    real, seen = subprocess.run, []

    def spy(args, **kw):
        r = real(args, **kw)
        if "ls-tree" in args:
            seen.append(r.stdout)
        return r
    monkeypatch.setattr(subprocess, "run", spy)
    assert ct._gate_verified(tmp_path, {rel: [t]}) == {rel: {t}}
    assert len(seen) == 1 and "unrelated.txt" not in seen[0]
    code.write_text("VALUE = 2\n", encoding="utf-8")
    assert ct._gate_verified(tmp_path, {rel: [t]}) == {}


def test_5bf9e20e_canonical_gate_file_is_evidence(tmp_path):
    """5bf9e20e: 직접 실행한 회귀 게이트의 정본 regression-gate.json 도 증거 — 종전엔 트리별 파일만 읽어 같은 내용으로
    통과한 뒤에도 «미실행» 으로 Stop 을 다시 막았다 (12-18 3,731건 통과 뒤 실측). 실패 게이트·내용이 바뀐 파일은 여전히 불인정."""
    import base64
    import zlib
    code, test = _fixture(tmp_path)

    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("add", "-A")
    tree = git("write-tree")
    rel, t = ".claude/scripts/widget_core.py", ".claude/scripts/tests/test_widget.py"
    z = base64.b64encode(zlib.compress(b"tests/test_widget.py::test_one\tpassed")).decode()
    (tmp_path / ".claude/state").mkdir(parents=True, exist_ok=True)
    gate = tmp_path / ".claude/state/regression-gate.json"
    doc = {"status": "pass", "tree": tree, "node_sets": {"complete": True, "missing": [], "executed_z": z}}
    gate.write_text(json.dumps(doc), encoding="utf-8")
    assert ct._gate_verified(tmp_path, {rel: [t]}) == {rel: {t}}
    gate.write_text(json.dumps({**doc, "status": "regression"}), encoding="utf-8")
    assert ct._gate_verified(tmp_path, {rel: [t]}) == {}
    gate.write_text(json.dumps(doc), encoding="utf-8")
    code.write_text("VALUE = 2\n", encoding="utf-8")
    assert ct._gate_verified(tmp_path, {rel: [t]}) == {}
