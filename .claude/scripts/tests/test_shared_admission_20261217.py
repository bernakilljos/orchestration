"""R824 5bcfa6d9 — 게이트와 직접 시작한 시험이 같은 예약 표를 쓰는 판정 + 시험 시간·실패 상세 기록. 격리: tmp 예약 표·이력 (운영 파일 미접촉)."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"


@pytest.fixture
def iv(tmp_path, monkeypatch):
    sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("_iv_adm", LIB / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    d = tmp_path / "state"
    d.mkdir()
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(d))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setattr(m, "_gate_policy", lambda: {"direct_test_light_sec": 60, "gate_dev_reserve_lanes": 1, "gate_dev_reserve_threads_per_lane": 2})
    monkeypatch.setattr(m, "_gate_pol_int", lambda cwd, k, dflt: {"direct_test_light_sec": 60}.get(k, dflt))
    t = tmp_path / "tests"
    t.mkdir()
    for n, k in (("test_heavy.py", 10), ("test_light.py", 3), ("test_new.py", 20)):
        (t / n).write_text("\n".join(f"def test_{i}():\n    pass" for i in range(k)), encoding="utf-8")
    (d / "regression-gate.aaaa.json").write_text(json.dumps({"rest_phase": {"phase_evidence": {"run_events": [
        {"test_execution_sec": 1000.0, "executed_ids_packed": {"count": 100}, "file_sec": {"test_heavy.py": 300.0, "test_light.py": 9.0}}]}}}), encoding="utf-8")
    return m


@pytest.fixture
def other():
    """살아 있는 다른 프로세스 (조상 아님) — 게이트 역할."""
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"], creationflags=0x08000000 if os.name == "nt" else 0)
    yield p
    p.kill()
    p.wait()


def _book(m, p, **kw):
    row = {"pid": p.pid, "ct": psutil.Process(p.pid).create_time(), "workers": 9, "kind": "gate", "protect": False, **kw}
    f = m._gate_resv_file()
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d[str(p.pid)] = row
    f.write_text(json.dumps(d), encoding="utf-8")


def test_cost_comes_from_measured_seconds_not_count(iv, tmp_path):
    assert iv._estimate_test_sec(tmp_path, ["tests/test_light.py"])[0] == 9.0
    assert iv._estimate_test_sec(tmp_path, ["tests/test_heavy.py::test_1"])[0] == 30.0              # 10개 중 1개 = 300초의 1/10
    assert iv._estimate_test_sec(tmp_path, ["tests/test_new.py"])[0] == 200.0                        # 이력 없음 = 20개 × 평균 10초
    assert iv._estimate_test_sec(tmp_path, ["tests", "--ignore=tests/test_new.py"])[0] == 309.0


def test_light_runs_during_gate_and_expensive_stays_within_dev_share(iv, tmp_path, other):
    _book(iv, other)
    assert iv.direct_test_admit(tmp_path, ["tests/test_light.py"], 1)[0]
    ok, why = iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 4)
    assert not ok and "개발 몫 2" in why and "예상 300초" in why                                      # 사유·예약 비용이 함께 나옴
    assert str(os.getpid()) not in iv._gate_resv_load()                                              # 보류 = 예약을 남기지 않음
    assert iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 2)[0]
    assert iv._gate_resv_load()[str(os.getpid())]["kind"] == "pytest"
    iv._gate_release()
    assert list(iv._gate_resv_load()) == [str(other.pid)]                                            # 내 행만 지움


def test_protected_serial_stage_defers_expensive_only(iv, tmp_path, other):
    _book(iv, other, workers=1, protect=True)
    assert iv.direct_test_admit(tmp_path, ["tests/test_light.py"], 1)[0]
    ok, why = iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 1)
    assert not ok and "단독 실행 중" in why


def test_real_gate_admission_marks_only_the_serial_stage_protected(iv, tmp_path, monkeypatch):
    """예약 함수의 종전 호출 형태(일꾼 수 하나)를 유지하면서 직렬 단계만 보호 표시 · 다음 예약으로 새지 않음."""
    monkeypatch.setattr(iv, "_gate_workers", lambda c, t: iv._gw(3, "시험"))
    mine = lambda: json.loads(iv._gate_resv_file().read_text(encoding="utf-8"))[str(os.getpid())]
    for serial, want in ((True, (1, True)), (False, (3, False))):
        iv._gate_admit_core(tmp_path, ["tests"], serial=serial)
        assert (mine()["workers"], mine()["protect"]) == want and "protect" not in iv._LAST_GATE_WORKERS
    assert iv._gate_reserve(2, kind="pytest") and mine()["protect"] is False


@pytest.mark.parametrize("tpw,floor,want_cpu,want_gb", [(1, 0, 9, 0.5), (2, 2, 4, 2.0), (2, 0.1, 4, 0.5), ("깨짐", "깨짐", 9, 0.5), (0, -1, 9, 0.5)])
def test_worker_thread_and_memory_cost_policy(iv, tmp_path, monkeypatch, tpw, floor, want_cpu, want_gb):
    """cb66019b «1워커 2스레드·2GB»: 개발 몫을 뺀 스레드를 나눔(내림) · 메모리는 이력과 하한 중 큰 값 · 없음·오류 = 종전 계산."""
    pol = {"gate_dev_reserve_lanes": 1, "gate_dev_reserve_threads_per_lane": 2, "gate_worker_memory_safety_margin": 1.0,
           "gate_worker_threads": tpw, "gate_worker_memory_floor_gb": floor}
    monkeypatch.setattr(iv, "_gate_policy", lambda: pol)
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (11, "시험"))
    monkeypatch.setattr(iv, "_gate_worker_peak_history", lambda: (512.0, "이력"))
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    assert iv._gate_worker_est_gb()[0] == want_gb
    sys.path.insert(0, str(LIB))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 10.0, "phys_free_gb": 100.0, "used_gb": 1.0, "limit_gb": 200.0})
    monkeypatch.setattr(iv, "GATE_PARALLEL_MIN_FILES", 1)
    assert iv._gate_workers(tmp_path, ["tests"]) == want_cpu
    if tpw == 2 and floor == 2:                       # 메모리가 더 빠듯하면 그쪽이 정한다: (9 − 하한 1 − 개발 몫 1.2) ÷ 2GB = 3
        monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 10.0, "phys_free_gb": 9.0, "used_gb": 1.0, "limit_gb": 200.0})
        monkeypatch.setattr(sb, "admission_thresholds", lambda: {"constrained_pct": 80, "block_pct": 90, "min_phys_free_gb": 1.0, "task_est_gb": 1.0, "margin": 1.2})
        assert iv._gate_workers(tmp_path, ["tests"]) == 3
        monkeypatch.setattr(iv, "_gate_worker_peak_history", lambda: (None, "표본 부족"))
        assert iv._gate_worker_est_gb()[0] == 2.0


def test_commit_budget_is_a_separate_dimension(iv, tmp_path, monkeypatch):
    """5fdffaff: 물리는 넉넉하고 commit 만 빠듯한 경우 commit 비용으로 줄임 · 실측은 private commit 이력 · RSS 이력으로 대신하지 않음."""
    pol = {"gate_worker_memory_safety_margin": 1.0, "gate_worker_commit_floor_gb": 2, "gate_dev_reserve_lanes": 0}
    monkeypatch.setattr(iv, "_gate_policy", lambda: pol)
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (9, "시험"))
    monkeypatch.setattr(iv, "GATE_PARALLEL_MIN_FILES", 1)
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    sys.path.insert(0, str(LIB))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 10.0, "phys_free_gb": 100.0, "used_gb": 12.0, "limit_gb": 20.0})
    monkeypatch.setattr(sb, "admission_thresholds", lambda: {"constrained_pct": 80, "block_pct": 100, "min_phys_free_gb": 1.0, "task_est_gb": 1.0, "margin": 1.2})
    for _ in range(3):
        iv._LAST_GATE_WORKERS.clear()
        iv._gate_worker_peak_record(1, 4096.0)             # RSS 만 있는 옛 행
    assert iv._gate_worker_commit_est_gb()[0] == 2.0 and "표본 부족" in iv._gate_worker_commit_est_gb()[1]
    assert iv._gate_workers(tmp_path, ["tests"]) == 4      # (20 − 12) ÷ 2
    for _ in range(3):
        iv._LAST_GATE_WORKERS["peak_commit_mb"] = 8192.0
        iv._gate_worker_peak_record(2, 100.0)
    assert iv._gate_worker_commit_est_gb()[0] == 4.0
    assert iv._gate_workers(tmp_path, ["tests"]) == 2      # 실측 4GB 가 하한보다 큼
    pol["gate_worker_commit_floor_gb"] = 0
    assert iv._gate_worker_commit_est_gb() == (None, "")


@pytest.mark.skipif(os.name != "nt", reason="private commit 은 Windows 값")
def test_peak_sampler_measures_private_commit(iv, tmp_path):
    iv._run_with_peak([sys.executable, "-c", "import time; x=bytearray(60*2**20); time.sleep(2.5)"], cwd=str(tmp_path), timeout=60, env=dict(os.environ))
    assert iv._LAST_GATE_WORKERS["peak_commit_mb"] >= 60


def test_gate_sees_direct_test_reservation(iv, other):
    _book(iv, other, workers=3, kind="pytest")
    assert iv._gate_other_reserved()[0] == 3                                                         # 나중에 시작한 게이트가 그만큼 줄이거나 기다림


def test_dead_or_reused_pid_and_inner_runs(iv, tmp_path, other):
    _book(iv, other)
    d = iv._gate_resv_load()
    d[str(other.pid)]["ct"] -= 100                                                                   # pid 재사용
    d["999999"] = {"pid": 999999, "ct": 1.0, "workers": 9}
    iv._gate_resv_file().write_text(json.dumps(d), encoding="utf-8")
    assert iv._live_reservations() == []
    assert iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 8)[0]
    iv._gate_release()
    _book(iv, psutil.Process(os.getppid()))                                                          # 조상이 예약한 실행의 안쪽 = 다시 세지 않음
    ok, why = iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 8)
    assert ok and "안쪽" in why and str(os.getpid()) not in iv._gate_resv_load()


def test_unknown_is_conservative_when_a_gate_may_be_running(iv, tmp_path, monkeypatch):
    iv._gate_resv_file().write_text("{깨짐", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 1)
    assert not iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 1)[0]
    assert iv.direct_test_admit(tmp_path, ["tests/test_light.py"], 1)[0]
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 0)
    assert iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 1)[0]
    assert iv._gate_resv_file().read_text(encoding="utf-8") == "{깨짐"                                # 손상 원본을 덮지 않음


def test_concurrent_starts_never_exceed_dev_share(iv, tmp_path, other):
    _book(iv, other)
    code = ("import sys,os,time,json;sys.path.insert(0,sys.argv[1]);from pathlib import Path;import independent_verifier as m;"
            "P={'direct_test_light_sec':60,'gate_dev_reserve_lanes':1,'gate_dev_reserve_threads_per_lane':2};"
            "m._gate_policy=lambda:P;m._gate_pol_int=lambda c,k,d:P.get(k,d);"
            "r=m.direct_test_admit(Path(sys.argv[2]),['tests/test_heavy.py'],1);print(json.dumps(r),flush=True);time.sleep(6)")
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(LIB), str(tmp_path)], stdout=subprocess.PIPE,
                           creationflags=0x08000000 if os.name == "nt" else 0) for _ in range(5)]
    got = [json.loads(p.stdout.readline())[0] for p in ps]
    for p in ps:
        p.wait(timeout=60)
        p.stdout.close()
    assert sum(got) == 2, got                                                                        # 몫 2 스레드 · 동시 시작 5개


def test_plugin_records_seconds_and_masked_failure_detail_only_on_failure(iv, tmp_path):
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    t = tmp_path / "run"
    t.mkdir()
    (t / "test_x.py").write_text(f"import time\ndef test_ok():\n    time.sleep(0.2)\ndef test_bad():\n    home = {str(Path.home())!r}\n"
                                 f"    assert 3.4 < 3, home + ' {secret}'\n", encoding="utf-8")
    (t / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(t), "ORCH_BATCH_OUTCOMES": str(t / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(t / "planned.json"),
           "ORCH_BATCH_STATUS": str(t / "session.json"), "PYTHONUTF8": "1"}
    subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_x.py"],
                   cwd=t, env=env, capture_output=True, timeout=120)
    ns = iv._read_node_sets(t)
    assert ns["file_sec"]["test_x.py"] >= 0.2
    (k, txt), = ns["failure_details"].items()                                                        # 통과한 시험은 상세 없음
    assert "test_bad" in k and "3.4 < 3" in txt and secret not in txt and str(Path.home()) not in txt and len(txt) < 1700
