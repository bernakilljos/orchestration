"""R375@51067034 — 게이트 예약·admission 반례 시험 (2026-12-20 · 시험만 추가, 생산 코드 수정 없음).

반례 4묶음
  기아   대기자가 끝없이 밀리지 않음 · 대기 상한 도달 시 명확한 종료(None + 사유) · 잘못된 상한 값은 기본으로
  진동   같은 입력 반복·표본 순서가 달라도 일꾼 수 불변(중앙값) · 메모리 admission 히스테리시스 경계 왕복
  교착   두 예약자가 서로 기다리지 않음 · 죽은 PID·재사용 PID 예약 제외 · 자기 예약은 자기를 막지 않음 · 잠금은 유한 시간 안에 포기/해제
  예약 누락  표 손상·조회 거부(AccessDenied) = UNKNOWN 보수 경로 (0 으로 여유 추정 X)
격리: 예약 표 = ORCH_GATE_HISTORY_DIR(tmp_path) · 운영 state·orca.db 미접촉 · 시간은 가짜 시계 · 프로세스는 sleep 하위 프로세스.
역검증: independent_verifier.py / repair_sandbox.py 를 메모리에서 조건만 깬 사본으로 다시 읽어 반대 결과를 확인 (원본 파일 수정 없음).
«해당 기능 없음»: 대기자 선입선출(FIFO) 순서 보장 — 코드는 1초 간격 재시도 + 대기 상한만 있음 (새 도착이 먼저 예산을 잡을 수 있음 · 상한이 기아의 유일한 방지책).
"""
from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import psutil
import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402
import repair_sandbox as sb  # noqa: E402

IV_PATH = LIB / "independent_verifier.py"
SB_PATH = LIB / "repair_sandbox.py"


def _load_patched(name: str, path: Path, old: str, new: str):
    src = path.read_text(encoding="utf-8")
    assert old in src, f"역검증 대상 문구가 원본에서 사라짐 (시험 갱신 필요): {old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    sys.modules[name] = mod
    exec(compile(src.replace(old, new, 1), str(path), "exec"), mod.__dict__)
    return mod


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    monkeypatch.delenv("ORCH_GATE_RESV_WAIT_SEC", raising=False)
    iv._LAST_GATE_WORKERS.clear()
    yield tmp_path
    iv._LAST_GATE_WORKERS.clear()


def _file(tmp_path):
    return tmp_path / "gate-reservations.json"


_REAL_TIME, _REAL_SLEEP = time.time, time.sleep


class Clock:
    """가짜 시계 — sleep 이 시간을 앞당기고 호출 수를 센다 · cap 을 넘으면 «끝나지 않음» 으로 예외.
    time.time·time.sleep 은 프로세스 전체가 함께 쓰므로 이 시계를 만든 스레드에만 적용한다 — 앞 시험이 남긴 배경 스레드가
    sleep 할 때마다 시계를 돌려 횟수·시간이 어긋나던 것 (12-28 게이트 8090e996 · 전체 실행에서만 실패)."""

    def __init__(self, cap=5000):
        self.t, self.n, self.cap, self.owner = 1_000_000.0, 0, cap, threading.get_ident()

    def time(self):
        return self.t if threading.get_ident() == self.owner else _REAL_TIME()

    def sleep(self, s):
        if threading.get_ident() != self.owner:
            return _REAL_SLEEP(s)
        self.n += 1
        self.t += s
        if self.n > self.cap:
            raise RuntimeError("대기가 끝나지 않음 (상한 없음)")


def _clock(monkeypatch, cap=5000):
    c = Clock(cap)
    monkeypatch.setattr(time, "time", c.time)
    monkeypatch.setattr(time, "sleep", c.sleep)
    return c


@pytest.fixture
def other():
    """살아 있는 다른 프로세스 (조상 아님) — 다른 세션 게이트 역할."""
    procs = []

    def mk():
        p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"],
                             creationflags=0x08000000 if os.name == "nt" else 0)
        procs.append(p)
        return p
    yield mk
    for p in procs:
        p.kill()
        p.wait()


def _book(tmp_path, p, workers, **kw):
    f = _file(tmp_path)
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d[str(p.pid)] = {"pid": p.pid, "ct": psutil.Process(p.pid).create_time(), "workers": workers, "kind": "gate", "protect": False, **kw}
    f.write_text(json.dumps(d), encoding="utf-8")


# ════════════════════════════════════════════════════════════════════
# 기아 — 대기 상한
# ════════════════════════════════════════════════════════════════════
def _always_wait(cwd, tests):
    iv._LAST_GATE_WORKERS["wait_for_others"] = True
    return 0


def test_starve_wait_cap_ends_with_none_and_clear_reason(tmp_path, monkeypatch):
    c = _clock(monkeypatch)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "30")
    monkeypatch.setattr(iv, "_gate_workers", _always_wait)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None
    assert "30초 초과" in iv._LAST_GATE_WORKERS["why"] and "실행 안 함" in iv._LAST_GATE_WORKERS["why"]
    assert 25 <= c.n <= 40                                                    # 상한(30초)까지 1초 간격으로만 기다림
    assert not _file(tmp_path).exists()                                       # 대기 끝에 미예약 실행·예약 흔적 없음


@pytest.mark.parametrize("bad", ["abc", "nan", "-5", "inf", ""])
def test_starve_invalid_wait_value_falls_back_to_default_1800(tmp_path, monkeypatch, bad):
    c = _clock(monkeypatch, cap=5000)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", bad)
    monkeypatch.setattr(iv, "_gate_workers", _always_wait)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None
    assert "1800초 초과" in iv._LAST_GATE_WORKERS["why"]
    assert 1790 <= c.n <= 1810


def test_clock_is_not_driven_by_other_threads(tmp_path, monkeypatch):
    """앞 시험이 남긴 배경 스레드가 계속 sleep 해도 대기 횟수·시간은 이 시험의 것만 센다."""
    stop = threading.Event()

    def leaked():
        while not stop.is_set():
            time.sleep(0.01)
    th = threading.Thread(target=leaked, daemon=True)
    th.start()
    try:
        c = _clock(monkeypatch, cap=5000)
        _REAL_SLEEP(0.05)
        monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "1800")
        monkeypatch.setattr(iv, "_gate_workers", _always_wait)
        assert iv._gate_admit_and_reserve(tmp_path, []) is None
        assert 1790 <= c.n <= 1810
    finally:
        stop.set()
        th.join(timeout=5)


def test_starve_zero_cap_gives_up_immediately_no_spin(tmp_path, monkeypatch):
    c = _clock(monkeypatch)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")
    monkeypatch.setattr(iv, "_gate_workers", _always_wait)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None
    assert c.n <= 2


def test_starve_waiter_runs_as_soon_as_budget_frees_and_reserves(tmp_path, monkeypatch):
    c = _clock(monkeypatch)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "600")
    calls = {"n": 0}

    def w(cwd, tests):
        calls["n"] += 1
        if calls["n"] <= 3:
            iv._LAST_GATE_WORKERS["wait_for_others"] = True
            return 0
        return 2
    monkeypatch.setattr(iv, "_gate_workers", w)
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (0, ""))
    assert iv._gate_admit_and_reserve(tmp_path, []) == 2
    assert c.n == 3 and calls["n"] == 4                                        # 예산이 풀린 첫 판정에서 바로 진행 (더 밀리지 않음)
    assert json.loads(_file(tmp_path).read_text(encoding="utf-8"))[str(os.getpid())]["workers"] == 2


def test_starve_blocked_serial_waiter_gives_up_with_reason(tmp_path, monkeypatch):
    c = _clock(monkeypatch)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "20")
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (4, "다른 게이트 예약 4"))
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (4, "t"))
    monkeypatch.setattr(iv, "_gate_policy", lambda: {})
    assert iv._gate_admit_core(tmp_path, [], serial=True) is None
    assert "다른 게이트 예약 4 + 내 몫 1 > 예산 4" in iv._LAST_GATE_WORKERS["why"] or "20초 초과" in iv._LAST_GATE_WORKERS["why"]
    assert "20초 초과" in iv._LAST_GATE_WORKERS["why"] and c.n <= 25


def test_starve_reverse_without_cap_wait_never_ends(tmp_path, monkeypatch):
    bad = _load_patched("iv_5106_rev_cap", IV_PATH, "if _t.time() - t0 > wait_max:", "if False:")
    _clock(monkeypatch, cap=200)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "30")
    def w(cwd, tests):
        bad._LAST_GATE_WORKERS["wait_for_others"] = True
        return 0
    monkeypatch.setattr(bad, "_gate_workers", w)
    with pytest.raises(RuntimeError, match="상한 없음"):
        bad._gate_admit_and_reserve(tmp_path, [])


# ════════════════════════════════════════════════════════════════════
# 진동 — 중앙값 표본 · 히스테리시스
# ════════════════════════════════════════════════════════════════════
def _fake_ps(monkeypatch, seq, policy, threads=10):
    ps = types.ModuleType("psutil")
    ps.Error = Exception
    ps.Process = type("P", (), {"cpu_affinity": lambda self: list(range(threads))})
    it = iter(seq)
    ps.cpu_percent = lambda interval=None: next(it)
    monkeypatch.setitem(sys.modules, "psutil", ps)
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: threads)
    monkeypatch.setattr(iv, "_gate_policy", lambda: policy)


POL = {"gate_cpu_target_pct": 80, "gate_cpu_samples": 5}


def test_osc_same_samples_any_order_same_workers(monkeypatch):
    base = [10.0, 70.0, 20.0, 15.0, 65.0]                                      # 중앙값 20
    seen = set()
    for perm in itertools.permutations(base):
        _fake_ps(monkeypatch, perm, POL)
        n, why = iv._gate_cpu_budget()
        seen.add((n, why))
    assert seen == {(6, next(iter(seen))[1])} and "현재 부하 20%" in next(iter(seen))[1]


def test_osc_even_sample_count_deterministic(monkeypatch):
    res = set()
    for perm in itertools.permutations([10.0, 40.0, 30.0, 20.0]):
        _fake_ps(monkeypatch, perm, dict(POL, gate_cpu_samples=4))
        res.add(iv._gate_cpu_budget())
    assert len(res) == 1


def test_osc_repeated_identical_input_is_stable(monkeypatch):
    out = []
    for _ in range(20):
        _fake_ps(monkeypatch, [30.0, 31.0, 29.0, 30.0, 30.0], POL)
        out.append(iv._gate_cpu_budget())
    assert len(set(out)) == 1


def test_osc_reverse_single_sample_flaps(monkeypatch):
    bad = _load_patched("iv_5106_rev_med", IV_PATH,
                        "samples = [float(_ps.cpu_percent(interval=0.5)) for _ in range(k)]",
                        "samples = [float(_ps.cpu_percent(interval=0.5)) for _ in range(1)]")
    ns = set()
    for perm in itertools.permutations([10.0, 70.0, 20.0, 15.0, 65.0]):
        _fake_ps(monkeypatch, perm, POL)
        ns.add(bad._gate_cpu_budget()[0])
    assert len(ns) > 1                                                         # 표본 1번으로 깨면 같은 부하에서 일꾼 수가 흔들림


# R375 51067034 12-20 수정 완료 — 종전 xfail(strict): 표본 NaN 위치에 따라 중앙값이 정상값/NaN 으로 갈림 (independent_verifier._gate_cpu_budget)
def test_osc_nan_sample_position_must_not_change_outcome(monkeypatch):
    nan = float("nan")
    kinds = set()
    for perm in itertools.permutations([nan, 50.0, 60.0]):
        _fake_ps(monkeypatch, perm, dict(POL, gate_cpu_samples=3))
        n, why = iv._gate_cpu_budget()
        kinds.add("step-2" in why)                                              # (정상 step-1 문구에도 «quota [UNKNOWN]» 이 있어 step-2 로 구분)
    assert kinds == {True}                                                      # 어느 순서든 비유한 표본 = 측정 불가(UNKNOWN)


def _setup_workers(tmp_path, monkeypatch, budget):
    pytest.importorskip("xdist")
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (budget, "t"))
    _pol = iv._gate_policy()
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(_pol, gate_dev_reserve_threads_per_lane=0))
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 50.0})
    (tmp_path / "t").mkdir(exist_ok=True)
    for i in range(30):
        (tmp_path / "t" / f"test_{i}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")


def test_osc_gate_workers_repeated_same_input_same_answer(tmp_path, monkeypatch):
    _setup_workers(tmp_path, monkeypatch, 6)
    res = [iv._gate_workers(tmp_path, ["t"]) for _ in range(10)]
    assert len(set(res)) == 1 and res[0] >= 2


def _cm(pct):
    return {"measured": True, "percent": pct, "free_gb": 20.0, "phys_free_gb": 20.0, "used_gb": 10.0, "limit_gb": 30.0}


def test_osc_memory_admission_hysteresis_no_flap_around_block_line():
    t = sb.admission_thresholds()
    hi, lo = t["block_pct"] + 1, t["block_pct"] - 0.5
    prior, levels = None, []
    for p in [hi, lo, hi, lo, lo, hi, lo]:
        r = sb.memory_admission(_cm(p), None, prior)
        prior = r["level"]
        levels.append(r["level"])
    assert set(levels) == {"blocked"}, levels                                   # 경계 왕복에도 blocked ↔ 다른 단계로 흔들리지 않음
    r = sb.memory_admission(_cm(t["block_pct"] - t["gap"] - 1), None, "blocked")
    assert r["level"] != "blocked"                                              # 충분히 내려가면 풀림 (영구 정지 아님)


def test_osc_memory_admission_same_input_same_output_and_unknown_never_normal():
    outs = {json.dumps(sb.memory_admission(_cm(60.0), None, None), sort_keys=True, default=str) for _ in range(10)}
    assert len(outs) == 1
    r = sb.memory_admission({"measured": False}, None, "blocked")
    assert r["level"] not in ("normal",) and r["max_parallel"] <= sb.admission_thresholds()["constrained_parallel"]
    r2 = sb.memory_admission({"measured": True, "percent": 95.0, "free_gb": float("nan"), "phys_free_gb": 20.0}, None, None)
    assert r2["level"] == "blocked" and r2["max_parallel"] == 0                  # 부분 측정이라도 확정 가능한 blocked 는 unknown 으로 느슨해지지 않음


def test_osc_reverse_without_hysteresis_flaps():
    bad = _load_patched("sb_5106_rev_hys", SB_PATH, 'if prior == "blocked" and level != "blocked" and pct > t["block_pct"] - t["gap"]:', "if False:")
    t = sb.admission_thresholds()
    hi, lo = t["block_pct"] + 1, t["block_pct"] - 0.5
    prior, levels = None, []
    for p in [hi, lo, hi, lo]:
        r = bad.memory_admission(_cm(p), None, prior)
        prior = r["level"]
        levels.append(r["level"])
    assert len(set(levels)) > 1


# ════════════════════════════════════════════════════════════════════
# 교착 — 서로 기다리지 않음 · 죽은 PID 제외
# ════════════════════════════════════════════════════════════════════
def test_dead_lock_dead_and_reused_pid_reservations_excluded(tmp_path, other):
    p = other()
    ct = psutil.Process(p.pid).create_time()
    _file(tmp_path).write_text(json.dumps({
        "live": {"pid": p.pid, "ct": ct, "workers": 3},
        "dead": {"pid": 999999, "ct": 1.0, "workers": 9},
        "reused": {"pid": p.pid, "ct": ct - 500, "workers": 7},
    }), encoding="utf-8")
    assert iv._gate_other_reserved()[0] == 3
    live = iv._live_reservations()
    assert [r["workers"] for r in live] == [3] and live[0]["owner"] is False
    p.kill()
    p.wait()
    assert iv._gate_other_reserved() == (0, "")                                 # 죽은 뒤에는 예약이 남아 있어도 0


def test_dead_lock_live_pid_with_damaged_row_is_unknown_not_zero(tmp_path, other):
    p = other()
    ct = psutil.Process(p.pid).create_time()
    _file(tmp_path).write_text(json.dumps({"neg": {"pid": p.pid, "ct": ct, "workers": -5}}), encoding="utf-8")
    assert iv._gate_other_reserved()[0] == -1                                # (_live_reservations 는 workers 를 검사하지 않고 소비처가 max(0,·) 로 보정 — 결함 아님)
    p.kill()
    p.wait()
    assert iv._gate_other_reserved() == (0, "")                                 # 프로세스가 없는 손상 행은 종전 계약대로 건너뜀


def test_dead_lock_own_reservation_never_blocks_self(tmp_path, monkeypatch):
    _file(tmp_path).write_text(json.dumps({"me": {"pid": os.getpid(), "ct": psutil.Process().create_time(), "workers": 4}}), encoding="utf-8")
    assert iv._gate_other_reserved() == (0, "")
    monkeypatch.setattr(iv, "_gate_workers", lambda c, t: 2)
    monkeypatch.setattr(iv, "_gate_policy", lambda: {})
    assert iv._gate_admit_and_reserve(tmp_path, []) == 2                        # 내 예약(이전 실행 잔여)이 나를 기다리게 하지 않음


def test_dead_lock_ancestor_reservation_is_owner(tmp_path):
    parent = psutil.Process().parent()
    if parent is None:
        pytest.skip("부모 프로세스 없음")
    _file(tmp_path).write_text(json.dumps({"anc": {"pid": parent.pid, "ct": parent.create_time(), "workers": 2, "kind": "gate"}}), encoding="utf-8")
    live = iv._live_reservations()
    assert live and live[0]["owner"] is True                                    # 조상 예약 = «내 범위» (서로 기다림 방지)


def test_dead_lock_waiter_proceeds_after_other_reservation_holder_dies(tmp_path, monkeypatch, other):
    a, b = other(), other()
    _book(tmp_path, a, 2)
    _book(tmp_path, b, 2)
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (4, "t"))
    monkeypatch.setattr(iv, "_gate_policy", lambda: {})
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "60")
    threading.Timer(0.6, a.kill).start()                                        # 대기 중에 한 쪽이 죽음
    t0 = time.time()
    r = iv._gate_admit_core(tmp_path, [], serial=True)                          # 직렬 = 예약 1 · 다른 4 + 1 > 4 → 대기
    assert r == 0 and time.time() - t0 < 30                                     # 서로 영원히 기다리지 않고 진행
    d = json.loads(_file(tmp_path).read_text(encoding="utf-8"))
    assert str(os.getpid()) in d and d[str(os.getpid())]["workers"] == 1


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_dead_lock_reservation_lock_gives_up_in_bounded_time(tmp_path, monkeypatch):
    orig = iv._GateResvLock
    with orig():                                                                # 다른 쪽이 잠금을 쥐고 있음
        monkeypatch.setattr(iv, "_GateResvLock", lambda *a, **k: orig(wait=0.3))
        monkeypatch.setattr(iv, "_gate_workers", lambda c, t: 2)
        t0 = time.time()
        assert iv._gate_admit_and_reserve(tmp_path, []) is None
        assert time.time() - t0 < 10
        assert "예약 잠금 실패" in iv._LAST_GATE_WORKERS["why"] and "UNKNOWN" in iv._LAST_GATE_WORKERS["why"]
    with orig(wait=2.0):                                                        # 풀린 뒤에는 다시 잡힘 (잠금이 남아 막지 않음)
        pass


def test_dead_lock_lock_released_after_exception(tmp_path):
    with pytest.raises(ValueError):
        with iv._GateResvLock():
            raise ValueError("x")
    with iv._GateResvLock(wait=2.0):
        pass


def test_dead_lock_two_processes_reserving_concurrently_both_finish(tmp_path):
    code = ("import sys,os,time;sys.path.insert(0,sys.argv[1]);import independent_verifier as iv;"
            "ok=False\n"
            "with iv._GateResvLock(wait=20):\n"
            "    time.sleep(0.3)\n"
            "    ok=iv._gate_reserve(2)\n"
            "print('OK' if ok else 'FAIL')\n"
            "time.sleep(0.5)")
    env = dict(os.environ, ORCH_GATE_HISTORY_DIR=str(tmp_path), ORCH_GATE_RESV_IN_TEST="1")
    env.pop("PYTEST_CURRENT_TEST", None)
    procs = [subprocess.Popen([sys.executable, "-c", code, str(LIB)], env=env, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    outs = [p.communicate(timeout=60)[0].strip() for p in procs]
    assert outs == ["OK", "OK"]


def test_dead_lock_reverse_self_reservation_counted_blocks_self(tmp_path):
    bad = _load_patched("iv_5106_rev_self", IV_PATH, "        if pid == os.getpid():\n            continue\n        try:\n            if not _ps.pid_exists(pid):",
                        "        try:\n            if not _ps.pid_exists(pid):")
    _file(tmp_path).write_text(json.dumps({"me": {"pid": os.getpid(), "ct": psutil.Process().create_time(), "workers": 4}}), encoding="utf-8")
    assert bad._gate_other_reserved()[0] == 4                                   # 자기 제외 조건을 깨면 자기 예약이 자기를 막음
    assert iv._gate_other_reserved() == (0, "")


def test_dead_lock_reverse_pid_reuse_counted(tmp_path, other):
    # 12-25: 생존 판정이 공용 _resv_same_live(생성 시각 + 좀비 아님)로 모임 → 같은 «생성 시각 검사 제거» 역검증 대상 문구만 갱신 (의미 계약 그대로)
    bad = _load_patched("iv_5106_rev_reuse", IV_PATH, "if _resv_same_live(_ps, pid, ct):\n                tot += max(0, w)", "if True:\n                tot += max(0, w)")
    p = other()
    _file(tmp_path).write_text(json.dumps({"reused": {"pid": p.pid, "ct": 1.0, "workers": 7}}), encoding="utf-8")
    assert bad._gate_other_reserved()[0] == 7 and iv._gate_other_reserved() == (0, "")


# ════════════════════════════════════════════════════════════════════
# 예약 누락 — 조회 거부·표 손상 = UNKNOWN 보수 경로
# ════════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("content", ["{깨짐", "[]", "null", "123"])
def test_unknown_corrupt_or_wrong_type_table_is_minus_one(tmp_path, content):
    _file(tmp_path).write_text(content, encoding="utf-8")
    n, why = iv._gate_other_reserved()
    assert n == -1 and "UNKNOWN" in why
    assert iv._live_reservations() is None


def test_unknown_unreadable_table_path_is_unknown(tmp_path):
    _file(tmp_path).mkdir()                                                     # 파일 자리에 폴더 = 읽기 실패
    assert iv._gate_other_reserved()[0] == -1 and iv._live_reservations() is None


def _deny_access(monkeypatch, pid):
    real = psutil.Process

    class P(real):
        def create_time(self):
            if self.pid == pid:
                raise psutil.AccessDenied(pid)
            return super().create_time()
    monkeypatch.setattr(psutil, "Process", P)


def test_unknown_access_denied_on_live_pid_is_not_zero(tmp_path, monkeypatch, other):
    p = other()
    _book(tmp_path, p, 4)
    _deny_access(monkeypatch, p.pid)
    n, why = iv._gate_other_reserved()
    assert n == -1 and "AccessDenied" in why
    assert iv._live_reservations() is None


def test_unknown_gate_workers_capped_to_fallback_when_reservations_unknown(tmp_path, monkeypatch):
    _setup_workers(tmp_path, monkeypatch, 9)
    (tmp_path / "t").mkdir(exist_ok=True)
    _file(tmp_path).write_text("{깨짐", encoding="utf-8")
    fw = int(iv._gate_policy().get("gate_cpu_fallback_workers", 3) or 3)
    w = iv._gate_workers(tmp_path, ["t"])
    assert 0 <= w <= fw and "보수 상한" in iv._LAST_GATE_WORKERS["budget"] if w else "UNKNOWN" in iv._LAST_GATE_WORKERS["why"]
    assert w < 9                                                                # 표를 못 읽는데 예산 전부(9)를 쓰지 않음


def test_unknown_admit_waits_when_live_gate_exists_and_runs_when_none(tmp_path, monkeypatch, other):
    p = other()
    _book(tmp_path, p, 4)
    _deny_access(monkeypatch, p.pid)
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")
    monkeypatch.setattr(iv, "_gate_workers", lambda c, t: 2)
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 1)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None                     # 실행 중인 게이트가 있을 수 있음 → 실행 안 함
    assert "실행 안 함" in iv._LAST_GATE_WORKERS["why"] and not _file(tmp_path).read_text(encoding="utf-8").count(str(os.getpid()))
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 0)
    assert iv._gate_admit_and_reserve(tmp_path, []) == 2


def test_unknown_direct_test_denied_when_table_unknown_and_gate_maybe_running(tmp_path, monkeypatch):
    _file(tmp_path).write_text("{깨짐", encoding="utf-8")
    monkeypatch.setattr(iv, "_estimate_test_sec", lambda cwd, args: (500.0, "t"))
    monkeypatch.setattr(iv, "_gate_pol_int", lambda cwd, k, d: 60 if k == "direct_test_light_sec" else d)
    monkeypatch.setattr(iv, "_gate_policy", lambda: {})
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 1)
    ok, why = iv.direct_test_admit(tmp_path, ["x"], 2)
    assert ok is False and "읽지 못함" in why
    monkeypatch.setattr(iv, "_gate_live_others", lambda: 0)
    assert iv.direct_test_admit(tmp_path, ["x"], 2)[0] is True


def test_unknown_reserve_failure_means_not_run_and_corrupt_preserved(tmp_path, monkeypatch):
    _file(tmp_path).write_text("{깨짐", encoding="utf-8")
    assert iv._gate_reserve(2) is True and list(tmp_path.glob("gate-reservations.json.corrupt-*"))
    monkeypatch.setattr(iv, "_gate_resv_save", lambda d: (_ for _ in ()).throw(OSError("디스크 가득")))
    monkeypatch.setattr(iv, "_gate_workers", lambda c, t: 2)
    assert iv._gate_admit_and_reserve(tmp_path, []) is None                     # 예약을 못 쓰면 미예약 실행 X


def test_unknown_reverse_corrupt_table_read_as_zero(tmp_path):
    bad = _load_patched("iv_5106_rev_unk", IV_PATH, 'return -1, "[UNKNOWN] 예약 파일 손상·접근 실패"', 'return 0, ""')
    _file(tmp_path).write_text("{깨짐", encoding="utf-8")
    assert bad._gate_other_reserved() == (0, "") and iv._gate_other_reserved()[0] == -1
