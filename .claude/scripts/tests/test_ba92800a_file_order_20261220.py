"""R824 긴급 보완(ba92800a): 병렬 게이트 파일 배정 순서 = 이력 중앙값 긴 순(LPT) · 시험 집합·파일 안 순서 불변."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402


def _gate(path: Path, name: str, file_sec: dict, mtime: int):
    g = {"rest_phase": {"phase_evidence": {"run_events": [
        {"file_sec": file_sec, "test_execution_sec": sum(v for v in file_sec.values() if isinstance(v, (int, float))),
         "executed_ids": [f"{k}::t" for k in file_sec]}]}}}
    p = path / f"regression-gate.{name}.json"
    p.write_text(json.dumps(g), encoding="utf-8")
    os.utime(p, (mtime, mtime))


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(iv, "_gate_resv_file", lambda: tmp_path / "gate-reservations.json")
    monkeypatch.delenv("ORCH_GATE_ORDER", raising=False)
    return tmp_path


def test_order_uses_median_of_recent_gates_and_skips_bad_values(state):
    _gate(state, "a", {"test_x.py": 10.0, "test_y.py": 1.0}, 1000)
    _gate(state, "b", {"test_x.py": 100.0, "test_y.py": "bad"}, 2000)
    _gate(state, "c", {"test_x.py": 20.0, "test_y.py": float("nan")}, 3000)
    est = iv._gate_file_order()
    assert est == {"test_x.py": 20.0, "test_y.py": 1.0}


def test_order_off_switch_and_no_history_keep_count_order(state, monkeypatch):
    assert iv._gate_file_order() is None                      # 이력 없음 = 종전 순서
    _gate(state, "a", {"test_x.py": 3.0}, 1000)
    monkeypatch.setenv("ORCH_GATE_ORDER", "count")
    assert iv._gate_file_order() is None                      # 끄기 스위치


def test_estimate_test_sec_still_uses_latest_value(state, tmp_path):
    _gate(state, "old", {"test_x.py": 50.0}, 1000)
    _gate(state, "new", {"test_x.py": 5.0}, 2000)
    t = tmp_path / "w"
    t.mkdir()
    (t / "test_x.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    sec, why = iv._estimate_test_sec(t, ["test_x.py"])
    assert sec == 5.0 and "이력 실측 1" in why                  # 종전 계약(가장 최근 값) 그대로


def _suite(tmp_path: Path) -> Path:
    d = tmp_path / "suite"
    d.mkdir()
    (d / "test_a.py").write_text("def test_a1():\n    pass\ndef test_a2():\n    pass\ndef test_a3():\n    pass\n", encoding="utf-8")
    (d / "test_b.py").write_text("def test_b1():\n    pass\n", encoding="utf-8")
    (d / "test_c.py").write_text("def test_c1():\n    pass\ndef test_c2():\n    pass\n", encoding="utf-8")
    (d / "test_d.py").write_text("def test_d1():\n    pass\n", encoding="utf-8")
    plug = tmp_path / "plug"
    plug.mkdir()
    (plug / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    return d


_N = {"i": 0}


def _run(d: Path, tmp_path: Path, order: dict = None, extra=()):
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "plug"), "PYTHONUTF8": "1"}
    for k in ("ORCA_BATCH_OUTCOMES", "ORCA_BATCH_PLANNED", "ORCA_BATCH_STATUS", "ORCH_GATE_FILE_ORDER", "PYTEST_ADDOPTS"):
        env.pop(k, None)
    if order is not None:
        f = tmp_path / "order.json"
        f.write_text(json.dumps(order), encoding="utf-8")
        env["ORCH_GATE_FILE_ORDER"] = str(f)
    _N["i"] += 1
    plan = tmp_path / f"plan{_N['i']}.json"
    env["ORCA_BATCH_PLANNED"] = str(plan)                    # 플러그인이 수집 확정 순서를 기록 (직렬 collection_finish)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes",
                        "--rootdir", str(d), "-c", os.devnull, "--confcutdir", str(d), *extra, str(d)],
                       # gate42 실측: -c os.devnull 만 주면 pytest 가 %TEMP% 형제 항목 약 1.6만 개를 lstat →
                       #   동시 시험이 지운 임시 폴더에서 FileNotFoundError (수집 경쟁) · confcutdir 로 탐색을 suite 안에 가둔다 (0건)
                       cwd=str(d), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    try:
        r.ids = [x.replace("\\", "/").rsplit("/", 1)[-1] for x in json.loads(plan.read_text(encoding="utf-8"))["ids"]]
    except (OSError, ValueError, KeyError):
        r.ids = []
    return r


def _diag(r) -> str:
    return f"rc={r.returncode}\nstdout={r.stdout[-1500:]}\nstderr={r.stderr[-1500:]}"


def _ids(out: str):
    return [ln.strip().replace("\\", "/").rsplit("/", 1)[-1] for ln in out.splitlines() if "::" in ln]


def test_plugin_orders_unknown_first_then_longest_history(tmp_path):
    d = _suite(tmp_path)
    r0 = _run(d, tmp_path, None, ["--collect-only"])
    before = r0.ids
    assert len(before) == 7, _diag(r0)
    r = _run(d, tmp_path, {"test_b.py": 9.0, "test_c.py": 1.0}, ["--collect-only"])
    after = r.ids
    assert sorted(after) == sorted(before) and len(after) == 7, _diag(r)   # 시험 집합 불변
    files = [x.split("::")[0] for x in after]
    assert list(dict.fromkeys(files)) == ["test_a.py", "test_d.py", "test_b.py", "test_c.py"], r.stdout
    assert [x for x in after if x.startswith("test_a.py")] == ["test_a.py::test_a1", "test_a.py::test_a2", "test_a.py::test_a3"]


def test_plugin_ignores_damaged_order_file(tmp_path):
    d = _suite(tmp_path)
    r0 = _run(d, tmp_path, None, ["--collect-only"])
    before = r0.ids
    assert len(before) == 7, _diag(r0)
    count_order = sorted(before, key=lambda x: (-{"test_a.py": 3, "test_c.py": 2}.get(x.split("::")[0], 1), before.index(x)))
    # 1) 깨진 JSON = 순서 바꾸지 않음 (수집 순서 그대로)
    env = {**os.environ, "PYTHONPATH": str(tmp_path / "plug"), "PYTHONUTF8": "1"}
    for k in ("ORCA_BATCH_OUTCOMES", "ORCA_BATCH_PLANNED", "ORCA_BATCH_STATUS", "PYTEST_ADDOPTS"):
        env.pop(k, None)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    env["ORCH_GATE_FILE_ORDER"] = str(bad)
    plan = tmp_path / "plan_bad.json"
    env["ORCA_BATCH_PLANNED"] = str(plan)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes",
                        "--rootdir", str(d), "-c", os.devnull, "--confcutdir", str(d), "--collect-only", str(d)],
                       cwd=str(d), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    got = [x.rsplit("/", 1)[-1] for x in json.loads(plan.read_text(encoding="utf-8"))["ids"]]
    assert got == before, _diag(r)
    # 2) 숫자가 아닌 값·NaN·음수·bool = 모두 «이력 없음» → 시험 수 많은 순 (xdist 기본과 같은 기준)
    r2 = _run(d, tmp_path, {"test_b.py": "x", "test_c.py": -1, "test_d.py": True}, ["--collect-only"])
    assert r2.ids == count_order, _diag(r2)


def test_xdist_run_with_order_keeps_same_results(tmp_path):
    pytest.importorskip("xdist")
    d = _suite(tmp_path)
    base = _run(d, tmp_path, None, ["-n", "2", "--dist", "loadfile"])
    new = _run(d, tmp_path, {"test_b.py": 9.0, "test_c.py": 1.0}, ["-n", "2", "--dist", "loadfile", "--no-loadscope-reorder"])
    assert base.returncode == new.returncode == 0, new.stdout + new.stderr
    assert "7 passed" in base.stdout and "7 passed" in new.stdout


def test_pytest_run_passes_reorder_flag_only_in_parallel(state, monkeypatch, tmp_path):
    _gate(state, "a", {"test_x.py": 3.0}, 1000)
    seen = []

    class R:
        returncode = 0
        stdout = "1 passed"
        stderr = ""

    def fake(cmd, **kw):
        seen.append((list(cmd), dict(kw.get("env") or {})))
        return R()

    monkeypatch.setattr(iv, "_run_with_peak", fake)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)
    iv._pytest_run(tmp_path, ["test_x.py"], 60)
    cmd, env = seen[-1]
    assert "--no-loadscope-reorder" in cmd and env.get("ORCH_GATE_FILE_ORDER")
    assert iv._LAST_GATE_WORKERS["file_order"] == "history_median(1)"
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    monkeypatch.setenv("ORCH_GATE_FILE_ORDER", str(tmp_path / "outer.json"))   # gate41 실측: 바깥 게이트 값이 직렬 실행에 샘
    iv._pytest_run(tmp_path, ["test_x.py"], 60)
    cmd, env = seen[-1]
    assert "--no-loadscope-reorder" not in cmd and "ORCH_GATE_FILE_ORDER" not in env   # 직렬 = 종전 그대로
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)
    monkeypatch.setenv("ORCH_GATE_ORDER", "count")
    iv._pytest_run(tmp_path, ["test_x.py"], 60)
    cmd, env = seen[-1]
    assert "--no-loadscope-reorder" not in cmd and iv._LAST_GATE_WORKERS["file_order"] == "count"
