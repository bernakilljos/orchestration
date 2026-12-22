"""12-22 R375 gate115 과소 예약 — 시작 때 일시 사유(CPU 고부하)로 직렬이 정해지면 본 실행이 끝까지 pytest 1개였다.
ORCH_GATE_RECHUNK=1 이면 파일 묶음마다 다시 판정해 여유가 생긴 뒤의 묶음은 일꾼 N 으로 시작해야 한다.

실제 xdist 는 쓰지 않는다 (게이트 실행 중 · 무거운 실행 금지): _run_with_peak 를 감싸 «-n N» 을 기록하고 그 인자만 빼서
진짜 pytest 를 직렬(-p no:xdist)로 돌린다 → 결과 플러그인 P/E 집합·nodeid 대조는 실제 실행 기록으로 확인.
대상 모듈 경로 = 환경 변수 RECHUNK_IV (역검증: 고치기 전 판 independent_verifier.base.py 를 넣으면 실패해야 함)."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
LIB = Path(os.environ.get("RECHUNK_LIB") or (HERE.parent / "lib"))
sys.path.insert(0, str(LIB))                       # 나머지 lib 모듈(repair_sandbox·orch_names·gate_env_inputs)은 이 저장소 lib 에서
_spec = importlib.util.spec_from_file_location(
    "independent_verifier", os.environ.get("RECHUNK_IV") or str(LIB / "independent_verifier.py"))
iv = importlib.util.module_from_spec(_spec)
sys.modules["independent_verifier"] = iv
_spec.loader.exec_module(iv)
import repair_sandbox as sb  # noqa: E402

N_FILES = 48
FAIL_EARLY, FAIL_LATE = 3, 40                       # 첫 묶음 안 실패 · 재판정 뒤 묶음 안 실패


@pytest.fixture
def repo(tmp_path, monkeypatch):
    t = tmp_path / "tests"
    t.mkdir()
    for i in range(N_FILES):
        bad = i in (FAIL_EARLY, FAIL_LATE)
        (t / f"test_f{i:02d}.py").write_text(
            f"def test_a():\n    assert {'False' if bad else 'True'}\n\n\ndef test_b():\n    pass\n", encoding="utf-8")
    for k in ("ORCH_GATE_WORKERS", "ORCH_GATE_RECHUNK", "ORCH_GATE_RECHUNK_BATCHES", "ORCH_GATE_HISTORY_DIR"):
        monkeypatch.delenv(k, raising=False)
    base = dict(sb._policy(), gate_worker_threads=1, gate_worker_memory_floor_gb=0, gate_worker_commit_floor_gb=0,
                gate_dev_reserve_threads_per_lane=0, gate_parallel_min_tests=0)
    monkeypatch.setattr(sb, "_policy", lambda: base)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "free_gb": 30, "phys_free_gb": 30,
                                                       "limit_gb": 64, "used_gb": 10})
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (0.1, "시험 고정"))
    monkeypatch.setattr(iv, "_gate_worker_commit_est_gb", lambda: (None, ""))
    monkeypatch.setattr(iv, "_gate_file_order", lambda: {})
    real_find = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: object() if n == "xdist" else real_find(n, *a))
    calls = {"budget": 0, "runs": []}

    def budget():                                   # 처음엔 고부하(예산 1) · 그다음 판정부터 여유(예산 4)
        calls["budget"] += 1
        return (1, "시험 고정 부하 높음 → 1") if calls["budget"] == 1 else (4, "시험 고정 부하 낮음 → 4")
    monkeypatch.setattr(iv, "_gate_cpu_budget", budget)

    def fake_run(cmd, cwd, timeout, env):           # «-n N» 기록 후 xdist 인자만 빼고 진짜 pytest 직렬 실행
        cmd = list(cmd)
        n = 0
        if "-n" in cmd:
            i = cmd.index("-n")
            n = int(cmd[i + 1])
            del cmd[i:i + 4]                        # -n N --dist loadfile
            cmd = [c for c in cmd if not c.startswith("--max-worker-restart") and c != "--no-loadscope-reorder"]
        calls["runs"].append({"workers": n, "files": len([c for c in cmd if c.endswith(".py") or "::" in c])})
        k = cmd.index("pytest") + 1
        cmd[k:k] = ["-p", "no:xdist"]
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env)
    monkeypatch.setattr(iv, "_run_with_peak", fake_run)
    return tmp_path, calls


def test_rechunk_on_later_batch_starts_with_workers(repo, monkeypatch):
    root, calls = repo
    monkeypatch.setenv("ORCH_GATE_RECHUNK", "1")
    monkeypatch.setenv("ORCH_GATE_RECHUNK_BATCHES", "4")
    fails, summary, rc = iv._pytest_failures(root, ["tests"], 300)
    # 핵심: 첫 판정(예산 1)은 직렬이지만 다음 판정부터 일꾼 > 1 로 시작
    assert calls["runs"][0]["workers"] == 0, calls
    assert any(r["workers"] > 1 for r in calls["runs"][1:]), calls
    # 계약: 실패 그대로 · rc 1 · 요약 pytest 형식 합계
    assert fails == {f"tests/test_f{FAIL_EARLY:02d}.py::test_a", f"tests/test_f{FAIL_LATE:02d}.py::test_a"}, fails
    assert rc == 1
    assert summary.startswith(f"2 failed, {N_FILES * 2 - 2} passed"), summary
    # 계약: 실행별 P/E 집합의 합 = 전체 수집 (누락·초과·중복 0)
    ns = iv.node_sets_summary(iv._LAST_GATE_WORKERS["phase_nodes"])
    assert ns["coverage_complete"] and ns["missing"] == 0 and ns["extra"] == 0 and ns["planned"] == N_FILES * 2, ns
    rk = iv._LAST_GATE_WORKERS.get("rechunk") or {}
    assert rk.get("workers_seq") and rk["workers_seq"][0] == 0 and max(rk["workers_seq"]) == 4, rk


def test_rechunk_off_by_default_is_single_serial_run(repo):
    root, calls = repo
    fails, summary, rc = iv._pytest_failures(root, ["tests"], 300)
    assert [r["workers"] for r in calls["runs"]] == [0], calls      # 종전: 시작 판정 1회 · pytest 1개
    assert rc == 1 and len(fails) == 2
    assert "rechunk" not in iv._LAST_GATE_WORKERS


def test_rechunk_non_transient_serial_is_not_split(repo, monkeypatch):
    root, calls = repo
    monkeypatch.setenv("ORCH_GATE_RECHUNK", "1")
    monkeypatch.setenv("ORCH_GATE_WORKERS", "0")                    # 명시 직렬 = 일시 사유 아님 → 나누지 않음
    fails, summary, rc = iv._pytest_failures(root, ["tests"], 300)
    assert [r["workers"] for r in calls["runs"]] == [0], calls
    assert rc == 1 and len(fails) == 2


def test_rechunk_timing_phase_stays_serial_after_chunks(repo, monkeypatch):
    root, calls = repo
    (root / "tests" / "test_timing_z.py").write_text(
        "import pytest\n\n\n@pytest.mark.timing\ndef test_t():\n    pass\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_GATE_RECHUNK", "1")
    monkeypatch.setenv("ORCH_GATE_RECHUNK_BATCHES", "4")
    fails, summary, rc = iv._pytest_failures(root, ["tests"], 300)
    assert calls["runs"][-1]["workers"] == 0 and calls["runs"][-1]["files"] == 1, calls   # 마지막 = 시간 민감 단독 직렬
    assert any(r["workers"] > 1 for r in calls["runs"][:-1]), calls
    assert "시간 민감 직렬 격리" in summary and rc == 1
    ns = iv.node_sets_summary(iv._LAST_GATE_WORKERS["phase_nodes"])
    assert ns["coverage_complete"] and ns["planned"] == N_FILES * 2 + 1, ns


def test_rechunk_env_names_are_operator_env():
    assert "ORCH_GATE_RECHUNK" in iv.GATE_OPERATOR_ENV and "ORCH_GATE_RECHUNK_BATCHES" in iv.GATE_OPERATOR_ENV


def test_rechunk_env_in_gate_fingerprint_as_policy():
    """R375 0489578f (12-22): 묶음 재판정 켬/묶음 수는 실행 방식을 바꾸는 게이트 정책 — 정본·레거시 이름 모두 재사용 지문에 들어가야 한다
    (빠지면 켬/끔이 다른 실행의 결과를 서로 재사용)."""
    import gate_env_inputs as gei
    import orch_names as on
    names = [on.env_name(s) for s in ("GATE_RECHUNK", "GATE_RECHUNK_BATCHES")] + \
            [on.legacy_env_name(s) for s in ("GATE_RECHUNK", "GATE_RECHUNK_BATCHES")]
    env = {n: "1" for n in names}
    got = dict(gei.gate_env_items(env))
    assert all(n in got for n in names), (names, got)
    assert all(gei.env_class(n) == "gate_policy" for n in names), [(n, gei.env_class(n)) for n in names]


@pytest.mark.skipif(os.environ.get("RECHUNK_REAL_XDIST") != "1", reason="실제 xdist 실행 — 게이트 종료 뒤 RECHUNK_REAL_XDIST=1 로만")
def test_rechunk_real_xdist_end_to_end(repo, monkeypatch):
    """가짜 실행기 없이 진짜 _run_with_peak · 진짜 xdist 일꾼 — 재판정 뒤 묶음이 실제 -n 4 로 돌고 P/E 집합·실패가 같은지."""
    root, calls = repo
    monkeypatch.undo()                              # fixture 의 가짜 실행기·find_spec 등을 걷고 필요한 것만 다시
    base = dict(sb._policy(), gate_worker_threads=1, gate_worker_memory_floor_gb=0, gate_worker_commit_floor_gb=0,
                gate_dev_reserve_threads_per_lane=0, gate_parallel_min_tests=0)
    monkeypatch.setattr(sb, "_policy", lambda: base)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "free_gb": 30, "phys_free_gb": 30, "limit_gb": 64, "used_gb": 10})
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (0.1, "시험 고정"))
    monkeypatch.setattr(iv, "_gate_worker_commit_est_gb", lambda: (None, ""))
    monkeypatch.setattr(iv, "_gate_file_order", lambda: {})
    for k in ("ORCH_GATE_WORKERS", "ORCH_GATE_HISTORY_DIR"):
        monkeypatch.delenv(k, raising=False)
    n = {"c": 0}

    def budget():
        n["c"] += 1
        return (1, "시험 고정 부하 높음 → 1") if n["c"] == 1 else (4, "시험 고정 부하 낮음 → 4")
    monkeypatch.setattr(iv, "_gate_cpu_budget", budget)
    monkeypatch.setenv("ORCH_GATE_RECHUNK", "1")
    monkeypatch.setenv("ORCH_GATE_RECHUNK_BATCHES", "4")
    start = len(iv._GATE_RUN_EVENTS)
    fails, summary, rc = iv._pytest_failures(root, ["tests"], 600)
    ev = iv._GATE_RUN_EVENTS[start:]
    assert [e["workers"] for e in ev][0] == 1 and max(e["workers"] for e in ev) == 4, [e["workers"] for e in ev]
    assert rc == 1 and fails == {f"tests/test_f{FAIL_EARLY:02d}.py::test_a", f"tests/test_f{FAIL_LATE:02d}.py::test_a"}
    ns = iv.node_sets_summary(iv._LAST_GATE_WORKERS["phase_nodes"])
    assert ns["coverage_complete"] and ns["planned"] == N_FILES * 2 and ns["missing"] == 0, ns
    assert summary.startswith(f"2 failed, {N_FILES * 2 - 2} passed"), summary
