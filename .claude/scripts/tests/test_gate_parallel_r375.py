"""회귀 동시 실행 (12-10 사용자 결정 «3개씩») — 조건이 안 맞으면 직렬 · 실패를 놓치지 않음 · 시험을 빼지 않음."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
import repair_sandbox as sb  # noqa: E402


@pytest.fixture(autouse=True)
def _pin_trial(monkeypatch):
    """산식 시험은 일꾼당 비용 실험값(사용자 2/2/2 · 12-17)을 빼고 고정 — 운영 정책이 바뀌어도 산식 검증이 흔들리지 않게 (실험값은 test_shared_admission 이 시험)."""
    base = sb._policy()
    monkeypatch.setattr(sb, "_policy", lambda: dict(base, gate_worker_threads=1, gate_worker_memory_floor_gb=0, gate_worker_commit_floor_gb=0))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    t = tmp_path / "tests"
    t.mkdir()
    for i in range(iv.GATE_PARALLEL_MIN_FILES):
        (t / f"test_f{i}.py").write_text(f"def test_a():\n    assert {i} != 7\n\n\ndef test_b():\n    pass\n", encoding="utf-8")
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    monkeypatch.setattr(iv.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "free_gb": 20, "phys_free_gb": 8})
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: object())
    return tmp_path


def test_three_by_default_and_serial_when_not_safe(repo, monkeypatch):
    # 12-14 사용자 «쓰레드도 80프로까지» (6f5c90de): 기본 = 고정 3 이 아니라 CPU 동적 예산 (_gate_cpu_budget) — 예산 값을 고정해 나머지 규칙 검증
    _pol = iv._gate_policy()
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(_pol, gate_dev_reserve_threads_per_lane=0))   # 12-15 CPU 개발 몫은 별도 시험
    # 12-15 게이트 A 실측: 앞 단언이 실제 메모리를 읽어 게이트 자신의 일꾼 9개가 쓴 메모리로 상한이 7 아래 → 전체 실행에서만 실패 (단독 통과)
    #   → 규칙만 보도록 메모리·일꾼당 추정도 처음부터 넉넉하게 고정 (메모리 상한 규칙은 아래 별도 단언)
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (1.0, "시험 고정"))
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "phys_free_gb": 32, "limit_gb": 64, "used_gb": 20})
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (3, "시험 고정"))
    # T11(12-17) CI 실측 «abc: 2 == 3»: 명시 상한 = _gate_avail_threads()//2 = min(cpu_count, affinity)//2 — fixture 는 cpu_count 만 8 로
    #   고정해 sched_getaffinity 가 있는 Linux 4스레드 러너에선 상한 2 (Windows 는 affinity 조회가 없어 8). 같은 PC 조건(8스레드)으로 고정
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: 8)
    assert iv._gate_workers(repo, ["tests"]) == 3
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (7, "시험 고정"))
    assert iv._gate_workers(repo, ["tests"]) == 7                               # 기본 = 동적 예산 그대로
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (3, "시험 고정"))
    assert iv._gate_workers(repo, ["tests/test_f1.py"]) == 0                    # 작은 묶음
    for v, want in (("0", 0), ("1", 0), ("2", 2), ("abc", 3), ("-4", 0), ("99", 4)):
        monkeypatch.setenv("ORCH_GATE_WORKERS", v)
        assert iv._gate_workers(repo, ["tests"]) == want, v
    monkeypatch.delenv("ORCH_GATE_WORKERS")
    # R824 12-14: 일꾼당 메모리 추정은 실행 PC state 의 peak 이력에 좌우됨(이 PC 0.38GB → 1GB 여유에도 2개) — 규칙만 보도록 고정
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (1.0, "시험 고정"))
    for cm in ({"percent": 85, "phys_free_gb": 8}, {"percent": 40, "phys_free_gb": 1}, {}, {"percent": None, "phys_free_gb": 8}):
        monkeypatch.setattr(sb, "commit_memory", lambda cm=cm: cm)
        assert iv._gate_workers(repo, ["tests"]) == 0, cm
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "phys_free_gb": 8})
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: None)        # 병렬 도구 없는 PC
    assert iv._gate_workers(repo, ["tests"]) == 0


def test_parallel_finds_the_same_failure_as_serial(repo, monkeypatch):
    monkeypatch.undo()
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("병렬 도구 없음 — 이 PC 는 직렬")
    got = {}
    for n in (0, 3):
        monkeypatch.setattr(iv, "_gate_workers", lambda *a, n=n: n)
        fails, summary, rc = iv._pytest_failures(repo, ["tests"], 600)   # 상한만 (12-14 게이트 8f874bbb: 전체 실행 부하에서 일꾼 3 기동이 120초 초과)
        got[n] = (fails, rc, "1 failed" in summary and f"{iv.GATE_PARALLEL_MIN_FILES * 2 - 1} passed" in summary)
    assert got[0] == got[3] == ({"tests/test_f7.py::test_a"}, 1, True), got


# --- R375 과제 4·5: 이력 기반 일꾼 메모리 추정 · CPU 우선순위·1/2/12 스레드·비유한 부하 반례 ---
import json  # noqa: E402


@pytest.fixture(autouse=True)
def _no_operational_history(monkeypatch):
    """gate-isolated 가 넘긴 ORCH_GATE_HISTORY_DIR(메인 state)를 시험이 물려받지 않게 — gate20 실측: 시험이 운영 이력에 4·800MB 행을 씀."""
    monkeypatch.delenv("ORCH_GATE_HISTORY_DIR", raising=False)
import math  # noqa: E402
import types  # noqa: E402


def _ps(monkeypatch, load, affinity):
    m = types.ModuleType("psutil")
    m.Error = Exception
    m.Process = type("P", (), {"cpu_affinity": lambda self: list(range(affinity))})
    m.cpu_percent = lambda interval=None: load
    monkeypatch.setitem(sys.modules, "psutil", m)


def _threads(monkeypatch, n):
    monkeypatch.setattr(iv.os, "cpu_count", lambda: n)
    if hasattr(iv.os, "sched_getaffinity"):
        monkeypatch.setattr(iv.os, "sched_getaffinity", lambda pid: set(range(n)))


def _policy(monkeypatch, tmp_path, rows, **extra):
    f = tmp_path / "peak.jsonl"
    f.write_text("\n".join(json.dumps(r) if isinstance(r, dict) else r for r in rows), encoding="utf-8")
    base = dict(sb._policy(), gate_cpu_target_pct=95, gate_worker_memory_history_file=str(f), **extra)
    monkeypatch.setattr(sb, "_policy", lambda: base)
    return f


def _row(w, mb):
    return {"workers": w, "peak_mb": mb, "timestamp": "2026-12-14T00:00:00+09:00"}


@pytest.mark.parametrize("cpus,load,expect", [(1, 0, 0), (1, 90, 0), (2, 0, 1), (2, 90, 0), (12, 0, 11), (12, 50, 5)])
def test_cpu_budget_1_2_12_threads(monkeypatch, cpus, load, expect):
    base = iv._gate_policy()                                   # 산식 시험 = 목표 95% 고정 (운영 정책 값 80 복귀와 무관)
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(base, gate_cpu_target_pct=95))
    _threads(monkeypatch, cpus)
    _ps(monkeypatch, load, cpus)
    n, why = iv._gate_cpu_budget()
    assert n == expect and "step-1 (동적)" in why


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -5.0, 250.0])
def test_cpu_budget_invalid_load_is_unknown_fallback(monkeypatch, bad):
    _threads(monkeypatch, 12)
    _ps(monkeypatch, bad, 12)
    n, why = iv._gate_cpu_budget()
    assert n == 3 and "[UNKNOWN]" in why and "step-2 (fallback policy)" in why and "측정 불가" in why


def test_cpu_target_95_vs_80_and_fallback_policy_keys(monkeypatch):
    _threads(monkeypatch, 12)
    _ps(monkeypatch, 0, 12)
    base = sb._policy()
    got = {}
    for t in (80, 95):
        monkeypatch.setattr(sb, "_policy", lambda t=t: dict(base, gate_cpu_target_pct=t))
        got[t] = iv._gate_cpu_budget()[0]
    assert got == {80: 9, 95: 11}
    _ps(monkeypatch, float("nan"), 12)       # fallback 단계도 정책 키를 읽는다
    monkeypatch.setattr(sb, "_policy", lambda: dict(base, gate_cpu_fallback_workers=5, gate_cpu_fallback_pct=50))
    n, why = iv._gate_cpu_budget()
    assert n == 5 and "50%" in why
    monkeypatch.setattr(sb, "_policy", lambda: dict(base, gate_cpu_fallback_workers=9, gate_cpu_fallback_pct=50))
    assert iv._gate_cpu_budget()[0] == 6     # 사용 가능 스레드 12 × 50%


@pytest.mark.parametrize("cpus", [1, 2, 12])
def test_explicit_env_invalid_value_uses_fallback_policy_and_half_cpu_cap(repo, monkeypatch, cpus):
    _threads(monkeypatch, cpus)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "phys_free_gb": 64})
    monkeypatch.setenv("ORCH_GATE_WORKERS", "abc")
    n = iv._gate_workers(repo, ["tests"])
    assert n == (min(3, max(1, cpus // 2)) if min(3, max(1, cpus // 2)) >= 2 else 0)
    assert "오류값 → fallback 정책 3" in (iv._LAST_GATE_WORKERS.get("budget") or iv._LAST_GATE_WORKERS["why"])
    monkeypatch.setenv("ORCH_GATE_WORKERS", "99")        # 명시 값도 논리 CPU 절반 상한
    assert iv._gate_workers(repo, ["tests"]) == (cpus // 2 if cpus // 2 >= 2 else 0)


def test_worker_peak_history_empty_sparse_and_corrupt(monkeypatch, tmp_path):
    _policy(monkeypatch, tmp_path, [])
    peak, why = iv._gate_worker_peak_history()
    assert peak is None and "표본 부족" in why
    _b = sb._policy()
    monkeypatch.setattr(sb, "_policy", lambda: dict(_b, gate_worker_memory_history_file=str(tmp_path / "none.jsonl")))
    assert iv._gate_worker_peak_history()[0] is None                       # 파일 없음 = 표본 0
    _policy(monkeypatch, tmp_path, [_row(10, 1735), _row(10, 1700)])       # 2건 < 3 = 부족
    assert iv._gate_worker_peak_history()[0] is None
    bad = ["not json", json.dumps({"workers": 0, "peak_mb": 100}), json.dumps(_row(10, float("nan"))),
           json.dumps({"workers": "x", "peak_mb": 5}), json.dumps({"peak_mb": 5})]
    _policy(monkeypatch, tmp_path, bad + [_row(10, 1735), _row(10, 1500), _row(5, 900)])
    peak, why = iv._gate_worker_peak_history()
    assert peak == pytest.approx(180.0) and "3건" in why                   # max(173.5, 150, 180)


def _dev_and_floor_gb() -> float:
    """12-15 d26ffd4f: _gate_workers 가 일꾼 수 계산 전에 빼는 몫 = 물리 하한 + 개발 lane × 작업당 예상 × 여유 계수 (정책 값에서 계산 · 숫자 고정 X)."""
    th = sb.admission_thresholds()
    lanes = int(iv._gate_policy().get("gate_dev_reserve_lanes", 1) or 0)
    return float(th["min_phys_free_gb"]) + lanes * float(th["task_est_gb"]) * float(th["margin"])


def test_memory_est_history_vs_conservative_and_curve(repo, monkeypatch, tmp_path):
    """표본 부족 = 보수 1GB · 이력 있으면 일꾼당 peak × 1.2 — 일꾼당 500→1500→2500MB 로 커지면 일꾼 수가 선형 이하로 줄어야 한다."""
    _threads(monkeypatch, 24)
    _ps(monkeypatch, 0, 24)                                                # CPU 예산 22
    _policy(monkeypatch, tmp_path, [_row(10, 1735)])
    est, why = iv._gate_worker_est_gb()
    assert est == 1.0 and "보수 정책" in why and "표본 부족" in why
    caps = []
    for mb in (500, 1500, 2500):
        _policy(monkeypatch, tmp_path, [_row(1, mb)] * 3)
        est, why = iv._gate_worker_est_gb()
        assert est == pytest.approx(mb * 1.2 / 1024) and "안전 1.2" in why
        monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30, "phys_free_gb": 12})
        caps.append(iv._gate_workers(repo, ["tests"]))
    room = 12 - _dev_and_floor_gb()                                        # 12-15 d26ffd4f: 물리 하한 + 개발 몫을 먼저 뺀 뒤 나눔
    assert caps == [int(room / (500 * 1.2 / 1024)), int(room / (1500 * 1.2 / 1024)), int(room / (2500 * 1.2 / 1024))]
    assert caps[0] > caps[1] > caps[2] >= 2
    assert "일꾼당" in iv._LAST_GATE_WORKERS["budget"] and "안전 1.2" in iv._LAST_GATE_WORKERS["mem_est"]


def test_gate_workers_logs_conservative_reason_on_sparse_history(repo, monkeypatch, tmp_path):
    _threads(monkeypatch, 24)
    _ps(monkeypatch, 0, 24)
    _policy(monkeypatch, tmp_path, [_row(10, 1735)])                       # 이번 실측 1회 = 표본 부족
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30, "phys_free_gb": 5})
    assert iv._gate_workers(repo, ["tests"]) == int(5 - _dev_and_floor_gb())   # (5GB − 하한 − 개발 몫) ÷ 보수 1GB (12-15 d26ffd4f · 종전 5)
    assert "보수 정책 1GB" in iv._LAST_GATE_WORKERS["budget"]
    assert math.isfinite(iv._gate_worker_est_gb()[0])


def test_4de3_run_with_peak_records_and_matches_run(tmp_path, monkeypatch):
    """4de34d67-4 메인 보강: 이력을 읽기만 하고 쓰는 곳이 0 이던 것 — 실행 중 프로세스 트리 RSS 최대를 재고 이력에 1행 기록 ·
    결과(returncode·stdout)는 subprocess.run 과 같음 · 시간 초과 = TimeoutExpired + 자기 자식만 정리."""
    import subprocess as sp
    import repair_sandbox as sb
    r = iv._run_with_peak([sys.executable, "-c", "import time; x=bytearray(30*2**20); time.sleep(2.5); print('ok')"],
                          cwd=str(tmp_path), timeout=30, env=dict(os.environ))
    assert r.returncode == 0 and r.stdout.strip() == "ok"
    assert iv._LAST_GATE_WORKERS["peak_mb"] and iv._LAST_GATE_WORKERS["peak_mb"] >= 25
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    iv._gate_worker_peak_record(4, 800.0)
    rows = (tmp_path / ".claude" / "state" / "gate-worker-peak.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(rows[-1])["workers"] == 4 and json.loads(rows[-1])["peak_mb"] == 800.0
    with pytest.raises(sp.TimeoutExpired):
        iv._run_with_peak([sys.executable, "-c", "import time; time.sleep(30)"], cwd=str(tmp_path), timeout=1, env=dict(os.environ))


def test_4de3_history_dir_env_and_pytest_guard(tmp_path, monkeypatch):
    """격리 worktree 게이트는 ORCH_GATE_HISTORY_DIR(메인 state)에 기록·읽음 · 시험 안 작은 pytest 는 운영 이력에 기록 안 함."""
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    for w, mb in ((10, 2007.4), (8, 1500.0), (9, 1800.0)):
        iv._gate_worker_peak_record(w, mb)
    assert len((tmp_path / "gate-worker-peak.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    per, why = iv._gate_worker_peak_history()
    assert per and abs(per - 200.74) < 0.5 and "3건" in why
    src = Path(iv.__file__).read_text(encoding="utf-8")
    assert 'not os.environ.get("PYTEST_CURRENT_TEST")' in src
    gi = (Path(iv.__file__).resolve().parents[1] / "gate-isolated.py").read_text(encoding="utf-8")
    assert '"ORCH_GATE_HISTORY_DIR": str(Path(__file__).resolve().parents[1] / "state")' in gi


def test_ce4f_other_session_reservation_reduces_workers(tmp_path, monkeypatch):
    """ce4f·4de34d67 «동시 세션 예약»: 다른 살아 있는 게이트가 예약한 일꾼만큼 줄임 · 죽은 PID·PID 재사용(생성 시각 다름)·손상 행은 무시 ·
    예약이 남은 몫을 2 미만으로 만들면 직렬 + 사유."""
    import subprocess as sp
    import psutil
    import repair_sandbox as sb
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    other = sp.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ct = psutil.Process(other.pid).create_time()
        (tmp_path / "gate-reservations.json").write_text(json.dumps({
            "a": {"pid": other.pid, "ct": ct, "workers": 4},
            "dead": {"pid": 999999, "ct": 1.0, "workers": 5},
            "reused": {"pid": other.pid, "ct": ct - 100, "workers": 7},
            "bad": {"pid": "x"}}), encoding="utf-8")
        tot, why = iv._gate_other_reserved()
        assert tot == 4 and "다른 게이트 예약 4" in why
        _pol = iv._gate_policy()
        monkeypatch.setattr(iv, "_gate_policy", lambda: dict(_pol, gate_dev_reserve_threads_per_lane=0))   # 12-15 CPU 개발 몫은 별도 시험(d26f)
        monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (9, "테스트 9"))
        monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 50.0})
        (tmp_path / "t").mkdir()
        for i in range(30):
            (tmp_path / "t" / f"test_{i}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        assert iv._gate_workers(tmp_path, ["t"]) == 5 and "예약 4" in iv._LAST_GATE_WORKERS["budget"]
        monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (5, "테스트 5"))
        assert iv._gate_workers(tmp_path, ["t"]) == 0 and "다른 세션 예약" in iv._LAST_GATE_WORKERS["why"]
        iv._gate_reserve(3)
        assert str(os.getpid()) in json.loads((tmp_path / "gate-reservations.json").read_text(encoding="utf-8"))
        iv._gate_release()
        assert str(os.getpid()) not in json.loads((tmp_path / "gate-reservations.json").read_text(encoding="utf-8"))
    finally:
        other.kill()
        other.wait()


def test_ce4f_reservation_disabled_inside_tests_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.delenv("ORCH_GATE_RESV_IN_TEST", raising=False)
    iv._gate_reserve(3)
    assert not (tmp_path / "gate-reservations.json").exists() and iv._gate_other_reserved() == (0, "")


def test_policy_read_failure_uses_fallback_80_not_95(monkeypatch):
    """R375 판정 5 (331d576a): _gate_policy 실패(빈 dict) 시 목표 95 기본 적용 X → UNKNOWN fallback (80% · 상한 3)."""
    import importlib, sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
    iv = importlib.import_module("independent_verifier")
    monkeypatch.setattr(iv, "_gate_policy", lambda: {})
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: 12)
    n, why = iv._gate_cpu_budget()
    assert "UNKNOWN" in why and "95" not in why
    assert n == min(3, int(12 * 80 / 100))


# 331d576a-12 의 [0,0,0,4] barrier 시험은 65deb937-12 판정(직렬 3 포함 총 7 > 예산 4 = 초과)으로 폐기 →
# test_65de_12_total_reservation_never_exceeds_budget 가 대체 (대기·예약 합 ≤ 예산)


def test_331d_corrupt_reservation_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    (tmp_path / "gate-reservations.json").write_text("{깨짐", encoding="utf-8")
    n, why = iv._gate_other_reserved()
    assert n == -1 and "UNKNOWN" in why


def _831_resv(tmp_path, monkeypatch, entries):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    (tmp_path / "gate-reservations.json").write_text(json.dumps(entries), encoding="utf-8")


def test_831987ac_psutil_missing_is_unknown_not_zero(tmp_path, monkeypatch):
    """831987ac: psutil 없음 = -1 UNKNOWN (종전 0 = «다른 예약 없음» 으로 읽혀 호출부 보수 경로를 건너뜀)."""
    import builtins
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 1, "ct": 1.0, "workers": 4}})
    real = builtins.__import__

    def boom(name, *a, **k):
        if name == "psutil":
            raise ImportError("x")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", boom)
    n, why = iv._gate_other_reserved()
    assert n == -1 and "UNKNOWN" in why and "psutil" in why


@pytest.mark.parametrize("exc", ["AccessDenied", "Error", "OSError"])
def test_831987ac_lookup_denied_is_unknown_not_zero(tmp_path, monkeypatch, exc):
    """접근 거부·조회 실패 = 살아 있을 수 있음 → -1 (종전 continue → 0)."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "ct": 1.0, "workers": 4}})
    err = {"AccessDenied": psutil.AccessDenied(424242), "Error": psutil.Error("x"), "OSError": OSError("x")}[exc]
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)

    def proc(pid):
        raise err
    monkeypatch.setattr(psutil, "Process", proc)
    n, why = iv._gate_other_reserved()
    assert n == -1 and "UNKNOWN" in why


def test_831987ac_normal_exit_stays_zero(tmp_path, monkeypatch):
    """정상 종료(PID 없음 · 확인 사이 NoSuchProcess · PID 재사용) 는 UNKNOWN 이 아니라 0 — 과잉 보수로 게이트를 막지 않음."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"gone": {"pid": 11, "ct": 1.0, "workers": 4},
                                      "race": {"pid": 22, "ct": 1.0, "workers": 4},
                                      "reused": {"pid": 33, "ct": 1.0, "workers": 4}})
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: pid != 11)

    class P:
        def __init__(self, pid):
            if pid == 22:
                raise psutil.NoSuchProcess(pid)
            self.pid = pid

        def create_time(self):
            return 999.0
    monkeypatch.setattr(psutil, "Process", P)
    assert iv._gate_other_reserved() == (0, "")


def test_831987ac_caller_uses_conservative_path(tmp_path, monkeypatch):
    """실제 소비 호출부: _gate_workers 는 -1 을 보수 상한으로, 직렬 admission 은 살아 있는 게이트 확인 경로로."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "ct": 1.0, "workers": 4}})
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)

    def proc(pid):
        raise psutil.AccessDenied(pid)
    monkeypatch.setattr(psutil, "Process", proc)
    seen = []
    monkeypatch.setattr(iv, "_gate_live_others", lambda: seen.append(1) or 1)
    assert iv._gate_admit_core(tmp_path, [], serial=True) is None and seen      # 실행 안 함 · 살아 있는 게이트 확인 경로를 탐
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (12, "테스트 12"))
    n, why = iv._gate_other_reserved()
    assert n == -1                                                              # _gate_workers 의 보수 상한 분기(other < 0) 입력


def _20fd_proc(monkeypatch, exc_for_other):
    """나(인자 없음)는 정상 · 예약 pid 424242 는 exc_for_other 를 던지는 가짜 psutil.Process."""
    import psutil

    class P:
        def __init__(self, pid=None):
            if pid is not None and pid != os.getpid():
                raise exc_for_other(pid)
            self.pid = os.getpid()

        def parents(self):
            return []

        def create_time(self):
            return 1.0
    monkeypatch.setattr(psutil, "Process", P)


@pytest.mark.parametrize("exc", ["AccessDenied", "Error", "OSError"])
def test_20fd33ee_live_reservations_denied_is_unknown(tmp_path, monkeypatch, exc):
    """20fd33ee: 직접 pytest admission 의 _live_reservations 도 조회 거부 = None(UNKNOWN) — 종전 continue 로 살아 있는 게이트 예약이 빠졌다."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "ct": 1.0, "workers": 4, "kind": "gate"}})
    mk = {"AccessDenied": psutil.AccessDenied, "Error": lambda pid: psutil.Error("x"), "OSError": lambda pid: OSError("x")}[exc]
    _20fd_proc(monkeypatch, mk)
    assert iv._live_reservations() is None


def test_20fd33ee_live_reservations_normal_exit_skipped(tmp_path, monkeypatch):
    """정상 종료(NoSuchProcess)·형식 손상 항목은 종전대로 건너뜀 → 빈 목록 (과잉 보수 X)."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "ct": 1.0, "workers": 4}, "bad": {"pid": "x"}})
    _20fd_proc(monkeypatch, psutil.NoSuchProcess)
    assert iv._live_reservations() == []


def test_20fd33ee_direct_admit_takes_conservative_path(tmp_path, monkeypatch):
    """실제 소비 호출부 direct_test_admit: None 이면 살아 있는 게이트 확인 경로 → 게이트 있으면 거부."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "ct": 1.0, "workers": 4, "kind": "gate"}})
    _20fd_proc(monkeypatch, psutil.AccessDenied)
    monkeypatch.setattr(iv, "_gate_pol_int", lambda cwd, k, d: 1)
    monkeypatch.setattr(iv, "_estimate_test_sec", lambda cwd, a: (999.0, "시험"))
    seen = []
    monkeypatch.setattr(iv, "_gate_live_others", lambda: seen.append(1) or 1)
    ok, why = iv.direct_test_admit(tmp_path, ["tests/test_heavy.py"], 2)
    assert not ok and seen and "읽지 못함" in why


def _peak_proc(args):
    libdir, hdir, bar, i = args
    import os as _o
    import sys as _s
    _o.environ["ORCH_GATE_HISTORY_DIR"] = hdir
    _o.environ.pop("PYTEST_CURRENT_TEST", None)
    _s.path.insert(0, libdir)
    import independent_verifier as m
    bar.wait()
    for k in range(40):
        m._gate_worker_peak_record(i + 1, 100.0 + k)
    return 0


def test_331d_concurrent_peak_history_integrity(tmp_path):
    """331d576a-4: 실제 동시 4 프로세스 × 40행 기록 → 160행 전부 온전한 JSON · 관측 최대(kind) 명시 · 이력 판독 정상."""
    import json as _j
    from multiprocessing import get_context
    mp = get_context("spawn")      # Windows 기본과 같게 — 3.14 Linux 기본 forkserver 는 명령 인자가 길면 BrokenPipeError (3.14.4 NEWS)
    libdir = str(Path(iv.__file__).resolve().parent)
    with mp.Manager() as mgr:
        bar = mgr.Barrier(4)
        with mp.Pool(4) as pool:
            pool.map(_peak_proc, [(libdir, str(tmp_path), bar, i) for i in range(4)])
    rows = [_j.loads(x) for x in (tmp_path / "gate-worker-peak.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 160 and all(r["kind"] == "observed_max" for r in rows)
    assert sorted({r["workers"] for r in rows}) == [1, 2, 3, 4]


def test_65de_5_policy_overflow_falls_back(monkeypatch):
    """65deb937-5: 정책 값이 거대 정수(OverflowError)·무한이어도 예외 없이 기본값 · quota 미측정 = UNKNOWN 표기."""
    monkeypatch.setattr(iv, "_gate_policy", lambda: {"gate_cpu_target_pct": "abc", "gate_cpu_fallback_workers": 10 ** 400,
                                                     "gate_cpu_fallback_pct": float("inf")})
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: 12)
    n, why = iv._gate_cpu_budget()
    assert n == min(3, int(12 * 80 / 100)) and "UNKNOWN" in why


def _admit_interval(args):
    libdir, hdir, bar, i = args
    import os as _o
    import sys as _s
    import time as _t
    _o.environ["ORCH_GATE_HISTORY_DIR"] = hdir
    _o.environ["ORCH_GATE_RESV_IN_TEST"] = "1"
    _o.environ["ORCH_GATE_RESV_WAIT_SEC"] = "60"
    _s.path.insert(0, libdir)
    import independent_verifier as m

    def gw(cwd, tests):
        o = max(0, m._gate_other_reserved()[0])
        w = 4 - o
        if w < 1:
            m._LAST_GATE_WORKERS["wait_for_others"] = True
            return 0
        return w if w >= 2 else 0
    m._gate_workers = gw
    bar.wait()
    w = m._gate_admit_and_reserve(Path("."), [])
    t1 = _t.time()
    _t.sleep(0.8)                                         # 실행 중(예약 유지)
    t2 = _t.time()
    m._gate_release()
    return (w, t1, t2)


def test_65de_12_total_reservation_never_exceeds_budget(tmp_path):
    """65deb937-12: 실제 동시 4 프로세스 — 직렬 끼어들기 없이 대기 → 어느 순간에도 예약 합(직렬=1) ≤ 예산 4 · 모두 결국 실행."""
    from multiprocessing import get_context
    mp = get_context("spawn")      # Windows 기본과 같게 — 3.14 Linux 기본 forkserver 는 명령 인자가 길면 BrokenPipeError (3.14.4 NEWS)
    libdir = str(Path(iv.__file__).resolve().parent)
    with mp.Manager() as mgr:
        bar = mgr.Barrier(4)
        with mp.Pool(4) as pool:
            res = pool.map(_admit_interval, [(libdir, str(tmp_path), bar, i) for i in range(4)])
    assert all(r[0] is not None for r in res), res
    pts = sorted({t for _, a, b in res for t in (a, b)})
    for t in pts:
        load = sum((w if w else 1) for w, a, b in res if a <= t < b)
        assert load <= 4, (t, res)


def test_65de_12_reserve_failure_means_no_run(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setattr(iv, "_gate_workers", lambda cwd, tests: 2)
    monkeypatch.setattr(iv, "_gate_reserve", lambda w: False)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None


def test_65de_12_corrupt_reservation_preserved_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    (tmp_path / "gate-reservations.json").write_text("{깨짐", encoding="utf-8")
    assert iv._gate_reserve(2) is True
    kept = list(tmp_path.glob("gate-reservations.json.corrupt-*"))
    assert kept and kept[0].read_text(encoding="utf-8") == "{깨짐"



def test_735d_12_early_serial_path_waits_when_budget_used(tmp_path, monkeypatch):
    """735d8a39-12: _gate_workers 가 이른 직렬(0) 을 돌려줘도 다른 예약 + 1 > 예산이면 실행 X (대기 → 상한 초과 = None)."""
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")
    monkeypatch.setattr(iv, "_gate_workers", lambda cwd, tests: 0)            # 예: 시험 파일 적음 = 직렬
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (4, "다른 게이트 예약 4"))
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (4, "시험"))
    assert iv._gate_admit_and_reserve(tmp_path, []) is None
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (3, "다른 게이트 예약 3"))
    assert iv._gate_admit_and_reserve(tmp_path, []) == 0                      # 3 + 1 ≤ 4 = 직렬 실행 허용


def test_735d_12_corrupt_table_with_live_gate_waits_not_reset(tmp_path, monkeypatch):
    """손상 예약 표 + 살아 있는 다른 게이트 = 빈 표로 초기화해 실행하지 않음 (대기 → None) · 다른 게이트 없으면 원본 보존 후 실행."""
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")
    (tmp_path / "gate-reservations.json").write_text("{깨짐", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_workers", lambda cwd, tests: 2)
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 1)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None
    assert (tmp_path / "gate-reservations.json").read_text(encoding="utf-8") == "{깨짐"      # 덮어쓰지 않음
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 0)
    assert iv._gate_admit_and_reserve(tmp_path, []) == 2
    assert list(tmp_path.glob("gate-reservations.json.corrupt-*"))


def test_735d_12_live_others_lookup_failure_counts_as_present(monkeypatch):
    import builtins
    real = builtins.__import__

    def boom(name, *a, **k):
        if name == "psutil":
            raise ImportError("x")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", boom)
    assert iv._gate_live_others() == 1


def test_735d_12_real_caller_does_not_run_pytest_when_not_admitted(tmp_path, monkeypatch):
    """실제 소비 호출부 _pytest_failures: admission None = pytest 실행 0 · rc 3 (통과로 보지 않음)."""
    called = []
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: None)
    monkeypatch.setattr(iv, "_run_with_peak", lambda *a, **k: called.append(a))
    fails, summary, rc = iv._pytest_failures(tmp_path, ["tests"], 60)
    assert rc == 3 and not called and "실행 안 함" in summary


def test_572d_12_unreadable_candidate_is_unknown_not_zero(monkeypatch):
    """572d86f6-12: cmdline None·조회 예외인 python(또는 이름 불명) 후보 = UNKNOWN(1 · 대기) · 이름이 python 이 아니면 게이트 아님 · 읽히는 게이트는 그대로 셈."""
    import psutil

    class P:
        def __init__(self, pid, name, cmd, boom=False):
            self._i = {"pid": pid, "name": name, "cmdline": cmd}
            self._boom = boom

        @property
        def info(self):
            if self._boom:
                return {"pid": self._i["pid"], "name": self._i["name"], "cmdline": _Boom()}
            return self._i

    class _Boom(list):
        def __iter__(self):
            raise psutil.AccessDenied()

    def run(procs):
        monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(procs))
        return iv._gate_live_others()
    assert run([P(9001, "svchost.exe", None), P(9002, "explorer.exe", None)]) == 0          # python 아님 = 게이트 아님 (확정)
    assert run([P(9003, "python.exe", None)]) == 1                                        # 읽기 불가 python = UNKNOWN → 대기
    assert iv._LAST_GATE_WORKERS["live_unknown"] == [9003]
    assert run([P(9004, "", None)]) == 1                                                  # 이름도 불명 = UNKNOWN
    assert run([P(9005, "python.exe", [], boom=True)]) == 1                               # 조회 예외 = UNKNOWN (종전 continue = 0)
    assert run([P(9006, "python.exe", ["python", "gate-isolated.py"]), P(9007, "python.exe", ["python", "x.py"])]) == 1
    assert run([P(9008, "python.exe", ["python", "x.py"])]) == 0                          # 읽히고 게이트 아님 = 0


def test_572d_10_measure_verdict_zero_sample_and_children_failure_unknown():
    """572d86f6-10: 0 표본·자손 조회 실패·개별 누락·AccessDenied = UNKNOWN · 정상 관측만 «회수 0 잔존»/«잔존 있음»."""
    import importlib.util
    f = Path(__file__).resolve().parents[3] / ".ai-collab" / "evidence" / "R375" / "cfe06603_parent_kill_cancel_measure.py"
    spec = importlib.util.spec_from_file_location("cfe0_measure", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)                       # __main__ 가드 = 불러오기만으로 실측 안 함
    ok = [{"after_s": 10, "alive": [], "unknown": []}]
    assert m.verdict({}, [], ok) == "UNKNOWN"                                   # 0 표본
    assert m.verdict({1: (0, "chrome")}, ["children:AccessDenied"], ok) == "UNKNOWN"
    assert m.verdict({1: (0, "chrome")}, [], [{"after_s": 10, "alive": [], "unknown": [{"pid": 1}]}]) == "UNKNOWN"
    assert m.verdict({1: (0, "chrome")}, [], ok) == "회수 0 잔존"
    assert m.verdict({1: (0, "chrome")}, [], [{"after_s": 10, "alive": [{"pid": 1}], "unknown": []}]) == "잔존 있음"


def test_d26f_cpu_dev_reserve_threads_taken_before_workers(repo, monkeypatch):
    """12-15 d26ffd4f · 게이트 afb576a7 blocked(시간 민감 3건 · CPU 90%↑ 173/481): 개발 lane 스레드를 CPU 일꾼 예산에서 먼저 뺀다.
    종전 코드 = 예산 그대로 7 (역검증) · 수정 = 7 − lane×스레드 · 0 이면 종전 동작 · 명시 ORCH_GATE_WORKERS 는 영향 없음."""
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (0.1, "시험 고정"))
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (7, "시험 고정"))
    pol = iv._gate_policy()
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(pol, gate_dev_reserve_lanes=1, gate_dev_reserve_threads_per_lane=2))
    assert iv._gate_workers(repo, ["tests"]) == 5 and "개발 몫 스레드 2" in iv._LAST_GATE_WORKERS["budget"]
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(pol, gate_dev_reserve_threads_per_lane=0))
    assert iv._gate_workers(repo, ["tests"]) == 7
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(pol, gate_dev_reserve_lanes=1, gate_dev_reserve_threads_per_lane=2))
    monkeypatch.setenv("ORCH_GATE_WORKERS", "2")
    assert iv._gate_workers(repo, ["tests"]) == 2


def test_few_files_with_many_cases_run_parallel_by_policy(repo, monkeypatch):
    """R824 6f6dab46: 파일 8~13개에 시험 382~469건이 직렬로 629~829초 → 시험 수가 정책 하한 이상이면 파일이 적어도 병렬."""
    pol = dict(iv._gate_policy(), gate_dev_reserve_threads_per_lane=0)
    monkeypatch.setattr(iv, "_gate_policy", lambda: pol)
    monkeypatch.setattr(iv, "_gate_worker_est_gb", lambda: (1.0, "시험 고정"))
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "phys_free_gb": 32, "limit_gb": 64, "used_gb": 20})
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (7, "시험 고정"))
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (0, ""))
    for name in ("test_big1.py", "test_big2.py", "test_big3.py"):
        (repo / "tests" / name).write_text("".join(f"def test_c{i}():\n    pass\n\n\n" for i in range(30)), encoding="utf-8")
    sel = ["tests/test_big1.py", "tests/test_big2.py", "tests/test_big3.py"]
    assert iv._gate_workers(repo, sel) == 0                      # 정책 없음 = 종전대로 파일 수만
    cfg = repo / ".claude" / "config"
    cfg.mkdir(parents=True)
    (cfg / "sandbox-policy.json").write_text('{"gate_parallel_min_tests": 60}', encoding="utf-8")
    assert iv._gate_workers(repo, sel) == 3                      # 일꾼 ≤ 파일 수 (파일 단위 분배)
    assert iv._gate_workers(repo, sel[:1]) == 0                  # 파일 1개 = 나눌 수 없음
    assert iv._gate_workers(repo, ["tests/test_f1.py", "tests/test_f2.py"]) == 0                  # 시험 4건 = 직렬
    assert iv._gate_workers(repo, sel + ["--ignore=tests/test_big2.py", "--ignore=tests/test_big3.py"]) == 0
    assert iv._selected_case_count(repo, ["tests/test_big1.py::test_c0", "tests/test_big1.py::test_c1", "tests/test_f1.py"]) == (2, 4)


# ── 12-19 831987ac·20fd33ee 부분 판정: 유효 JSON 안 개별 행 손상 경계 (살아 있는 프로세스의 예약 손상 ≠ 형식 쓰레기) ──
@pytest.mark.parametrize("row", [{"pid": 424242, "workers": 4}, {"pid": 424242, "ct": 1.0},
                                 {"pid": 424242, "ct": "x", "workers": 4}, {"pid": 424242, "ct": 1.0, "workers": "many"}])
def test_831987ac_single_damaged_live_row_is_unknown_not_zero(tmp_path, monkeypatch, row):
    """종전: 단일 손상 행 = continue → 합계 0 (다른 예약 없음으로 읽혀 예산 초과). 지금: 그 pid 가 살아 있으면 -1 UNKNOWN."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": row})
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    tot, why = iv._gate_other_reserved()
    assert tot == -1 and "[UNKNOWN]" in why and "손상" in why, (tot, why)


def test_831987ac_damaged_row_of_dead_process_or_junk_still_skipped(tmp_path, monkeypatch):
    """기존 계약 보존: pid 가 정수가 아닌 쓰레기 행·죽은 프로세스의 손상 행 = 건너뜀 (0)."""
    import psutil
    _831_resv(tmp_path, monkeypatch, {"bad": {"pid": "x"}, "dead": {"pid": 11, "workers": 4}})
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: False)
    assert iv._gate_other_reserved() == (0, "")


def test_20fd33ee_live_reservations_damaged_live_row_is_unknown(tmp_path, monkeypatch):
    import psutil
    _831_resv(tmp_path, monkeypatch, {"a": {"pid": 424242, "workers": 4}})
    _20fd_proc(monkeypatch, psutil.NoSuchProcess)
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    assert iv._live_reservations() is None
