"""R375 메모리 압박 P0 — 공통 자원 admission (repair_sandbox.memory_admission) 표적 시험.
정상·저메모리·회복·진동(히스테리시스)·작업 비용·여유 중복 소비·측정 불가·정책값 검증·상태 기록(잠금·미래 시각)·
호출부(broker 접수 중 재판정·회귀 게이트 절대 여유·run_dag wave 재판정) 정합. (2026-11-28 독립 검토 864fda9d 반례 포함)"""
import json
import os
import sys
import threading
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import repair_sandbox as sb  # noqa: E402

POL = {"min_commit_free_gb": 2, "max_commit_percent": 90, "mem_constrained_percent": 80, "min_phys_free_gb": 1,
       "mem_resume_percent": 75, "agent_max_parallel": 3, "mem_constrained_parallel": 1, "estimate_margin": 1.2,
       "agent_est_gb": 1.0}


def cm(pct, free=8.0, phys=8.0):
    d = {"measured": True, "percent": pct, "free_gb": free, "used_gb": 20.0, "limit_gb": 25.0}
    if phys is not None:
        d["phys_free_gb"] = phys
    return d


def walk(seq, pol=POL):
    prior, out = None, []
    for p in seq:
        prior = sb.memory_admission(cm(p), pol, prior)["level"]
        out.append(prior)
    return out


def test_levels_and_parallel():
    assert [sb.memory_admission(cm(p), POL)["level"] for p in (50, 80, 89.9, 90.0, 90.5)] == \
        ["normal", "constrained", "constrained", "constrained", "blocked"]          # 90% 경계 = 초과만 blocked
    a = sb.memory_admission(cm(50), POL)
    assert a["max_parallel"] == 3 and not a["defer_optional"]
    c = sb.memory_admission(cm(85), POL)
    assert c["max_parallel"] == 1 and c["defer_optional"]
    assert sb.memory_admission(cm(95), POL)["max_parallel"] == 0


def test_hysteresis_prevents_oscillation():
    assert walk([70, 81, 79, 78, 76, 74]) == ["normal", "constrained", "constrained", "constrained", "constrained", "normal"]
    assert walk([91, 89, 86, 84, 76, 74]) == ["blocked", "blocked", "blocked", "constrained", "constrained", "normal"]


def test_old_gate_oscillated_new_gate_holds():
    """역검증: 예전 memory_gate(상한 단독)는 91→89→91 에서 거부·허용·거부를 번갈아 냈다 · 지금은 회복 전까지 보류."""
    def old_gate(c):   # 055e4fd5 이전 정의 재현
        return c["free_gb"] < 2 or c["percent"] > 90
    assert [old_gate(cm(p)) for p in (91, 89, 91)] == [True, False, True]
    assert walk([91, 89, 91]) == ["blocked", "blocked", "blocked"]


def test_low_percent_but_low_free_or_phys_blocks():
    """검토 반례: 퍼센트가 낮아도 commit 여유 1GB · 물리 RAM 부족이면 blocked (예전 broker·게이트는 퍼센트만 봤다)."""
    assert sb.memory_admission(cm(40, free=1.0), POL)["level"] == "blocked"
    a = sb.memory_admission(cm(40, free=8.0, phys=0.5), POL)
    assert a["level"] == "blocked" and "물리" in a["reason"]
    assert sb.memory_admission(cm(40, free=8.0, phys=4.0), POL)["level"] == "normal"


def test_job_cost_and_duplicate_consumption_budget():
    # 작업 비용 0 이면 여유 2.5GB 도 normal · 작업당 1GB(×1.2) 이면 2.5-1.2 < 2 = blocked
    assert sb.memory_admission(cm(60, free=2.5), POL, est_gb=0)["level"] == "normal"
    a = sb.memory_admission(cm(60, free=2.5), POL, est_gb=1.0)
    assert a["level"] == "blocked" and a["max_parallel"] == 0
    # 여유 5GB · 작업당 1.2GB → (5-2)/1.2 = 2개만 동시에 (정책 3개라도 같은 여유를 3번 쓰지 않게)
    assert sb.memory_admission(cm(60, free=5.0), POL, est_gb=1.0)["max_parallel"] == 2
    # 물리 여유도 예산: 물리 2.5GB · 최소 1 → (2.5-1)/1.2 = 1개
    assert sb.memory_admission(cm(60, free=20.0, phys=2.5), POL, est_gb=1.0)["max_parallel"] == 1


def test_unknown_keeps_essential_limits_optional():
    a = sb.memory_admission({"measured": False, "reason": "x"}, POL)
    assert a["level"] == "unknown" and a["max_parallel"] == 1 and a["defer_optional"]   # 최대 병렬 복귀 X
    assert sb.memory_gate(POL, {"measured": False}) is None                            # 필수 작업은 계속


def test_policy_values_validated(monkeypatch):
    bad = {**POL, "max_commit_percent": float("nan"), "min_commit_free_gb": -3, "agent_max_parallel": "x",
           "mem_resume_percent": 85}
    t = sb.admission_thresholds(bad)
    assert t["block_pct"] == 90 and t["min_free_gb"] == 2 and t["max_parallel"] == 3     # 기본값으로
    assert t["resume_pct"] == 80                                                         # 재개 > 진입 = 진입선으로
    assert {"max_commit_percent", "min_commit_free_gb", "agent_max_parallel"} <= set(t["invalid"])
    monkeypatch.setenv("ORCH_MEM_CONSTRAINED_PERCENT", "70")
    assert sb.memory_admission(cm(72), POL)["level"] == "constrained"
    monkeypatch.setenv("ORCH_MAX_COMMIT_PERCENT", "60")                                   # 상한 < 진입선 = 진입선으로
    assert sb.admission_thresholds(POL)["block_pct"] == 70


def test_state_persists_across_calls(tmp_path, monkeypatch):
    st = tmp_path / "adm.json"
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(st))
    a = sb.admission_now(cm(91), POL, est_gb=0)
    assert a["level"] == "blocked" and a["state_written"]
    assert json.loads(st.read_text(encoding="utf-8"))["level"] == "blocked"
    b = sb.admission_now(cm(88), POL, est_gb=0)
    assert b["level"] == "blocked" and b["prior"] == "blocked"
    g = sb.memory_gate(POL, cm(88), est_gb=0)
    assert g and g["deferred"] and "회복 대기" in g["reason"]


def test_corrupt_stale_future_state_ignored(tmp_path, monkeypatch):
    import time
    st = tmp_path / "adm.json"
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(st))
    st.write_text("{깨짐", encoding="utf-8")
    assert sb.admission_now(cm(50), POL, est_gb=0)["level"] == "normal"
    for ts, lvl in ((0, "blocked"), (time.time() + 3600, "blocked"), (time.time(), "weird")):   # 만료·미래 시각·모르는 값
        st.write_text(json.dumps({"level": lvl, "ts": ts}), encoding="utf-8")
        a = sb.admission_now(cm(88), POL, est_gb=0)
        assert a["prior"] is None and a["level"] == "constrained"


def test_concurrent_threads_and_lock_unavailable(tmp_path, monkeypatch):
    st = tmp_path / "adm.json"
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(st))
    errs, out = [], []

    def worker(p):
        try:
            out.append(sb.admission_now(cm(p), POL, est_gb=0)["level"])
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ths = [threading.Thread(target=worker, args=(50 + i % 3,)) for i in range(12)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert not errs and len(out) == 12 and set(out) == {"normal"}
    assert not list(tmp_path.glob("*.tmp"))                                        # 스레드 간 tmp 충돌·잔여 없음
    import proc_lock
    fd = proc_lock.try_lock(str(st) + ".lock")                                     # 다른 프로세스가 잠금을 쥔 상황
    try:
        a = sb.admission_now(cm(91), POL, est_gb=0)
        assert a["level"] == "blocked" and a["state_written"] is False             # 판정은 하되 기록 안 함
    finally:
        proc_lock.release(fd)


def test_state_not_written_under_pytest_unless_explicit(monkeypatch):
    monkeypatch.delenv("ORCH_MEM_ADMISSION_STATE", raising=False)
    assert sb._admission_state_path() is None
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    p = sb._admission_state_path()
    assert p is not None and p.name.endswith("memory-admission.json")
    assert ("_memory-admission" in p.name) == (not sb.IS_OPERATIONAL_ROOT)


def test_broker_uses_full_measurement_and_rechecks(monkeypatch, tmp_path):
    import broker as b
    monkeypatch.delenv("ORCH_MEM_ADMISSION_STATE", raising=False)
    assert b._memory_level(cm(50)) == "normal" and b._memory_level(cm(85)) == "constrained"
    assert b._memory_level(cm(40, free=1.0)) == "blocked"                 # 예전: 퍼센트만 넘겨 normal 이었음
    assert b._memory_level({"measured": False}) == "unknown"
    gc = b.gc(tmp_path, force=True, cm={"measured": False})
    assert gc == {"ran": False, "reason": "memory None%"}                 # 측정 불가 = 선택 작업(gc) 미룸


def test_regression_gate_wait_blocks_on_absolute_shortage(monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(40, free=1.0))      # 낮은 퍼센트 + 여유 1GB
    res = {}
    msg = iv._wait_memory_for_heavy(res)
    assert msg and "절대 여유 부족" in msg                                   # 예전: 40% < 80 이라 즉시 진행
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(65, free=8.0))
    monkeypatch.setenv("ORCH_MEM_CONSTRAINED_PERCENT", "60")
    assert iv._wait_memory_for_heavy({}) is None                              # 60~90%: 대기 만료 후 순차 진행 (사용자 정책 유지)
    monkeypatch.setenv("ORCH_MAX_COMMIT_PERCENT", "64")
    assert "64" in (iv._wait_memory_for_heavy({}) or "")


def _dag(monkeypatch, tmp_path, seq, max_parallel=None, wait="0"):
    import agent_registry as ar
    it = iter(seq)
    last = {"v": seq[-1]}

    def fake_adm(*a, **k):
        v = next(it, last["v"])
        return {"max_parallel": v, "level": "blocked" if v == 0 else "normal"}
    monkeypatch.setattr(sb, "admission_now", fake_adm)
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", wait)
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    calls = []
    tasks = [{"id": f"t{i}", "needs": ["read"], "prompt": "p", "allow_paths": [f"f{i}"],
              "depends_on": ([f"t{i-1}"] if i in (3, 4) else [])} for i in range(5)]
    r = ar.run_dag(tasks, str(tmp_path), max_parallel=max_parallel,
                   dispatch=lambda *a, **k: calls.append(1) or {"ok": True, "result": ""})
    return r, calls


def test_run_dag_rechecks_each_wave_and_defers_when_blocked(monkeypatch, tmp_path):
    # wave1 = normal 3 → wave2 판정 blocked 지속 → 남은 작업 deferred (예전: 시작 때 한 번 판정 · blocked 를 1 로 바꿔 실행)
    r, calls = _dag(monkeypatch, tmp_path, [3, 0])
    assert [len(w) for w in r["waves"]] == [3] and len(calls) == 3
    deferred = [k for k, v in r["results"].items() if v.get("deferred")]
    assert deferred and all("admission blocked" in r["results"][k]["reason"] for k in deferred)
    assert [m["start"] for m in r["memory_admission"]][:2] == [3, 0]


def test_run_dag_explicit_parallel_is_cap_not_bypass(monkeypatch, tmp_path):
    r, calls = _dag(monkeypatch, tmp_path, [1, 1, 1, 1, 1], max_parallel=3)     # 명시 3 이어도 admission 1 이면 1개씩
    assert max(len(w) for w in r["waves"]) == 1 and len(calls) == 5
    r2, _ = _dag(monkeypatch, tmp_path, [3, 3, 3], max_parallel=2)              # admission 3 · 명시 2 → 2
    assert max(len(w) for w in r2["waves"]) == 2


def test_run_dag_waits_then_resumes(monkeypatch, tmp_path):
    import agent_registry as ar
    monkeypatch.setattr(ar.time, "sleep", lambda s: None)
    r, calls = _dag(monkeypatch, tmp_path, [0, 0, 2], wait="60")                # 대기 중 회복 → 재개
    assert len(calls) == 5 and not any(v.get("deferred") for v in r["results"].values())


# ── 2026-11-28 2차 독립 검토 f2376021 반례 ──────────────────────────────────────
FULL = {"measured": True, "percent": 50.0, "free_gb": 4.5, "phys_free_gb": 8.0, "used_gb": 20.0, "limit_gb": 25.0}


def _book(monkeypatch, tmp_path):
    p = tmp_path / "mem-res.json"
    monkeypatch.setenv("ORCH_MEM_RESERVATIONS", str(p))
    monkeypatch.delenv("ORCH_MEM_ADMISSION_STATE", raising=False)
    return p


def test_cross_process_reservation_prevents_double_spend(monkeypatch, tmp_path):
    """독립 프로세스 2개가 같은 여유를 각각 소비하던 반례 — 자식이 예약을 쥔 동안 부모는 시작 0 · 자식이 죽으면(OOM·강제 종료) 자동 만료."""
    import subprocess
    import time
    p = _book(monkeypatch, tmp_path)
    child = ("import sys,time,json;sys.path.insert(0,sys.argv[1]);import repair_sandbox as sb;"
             "a=sb.reserve_memory(3,'child',pol=json.loads(sys.argv[2]),cm=json.loads(sys.argv[3]));"
             "print(len(a['granted']),flush=True);time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", child, str(LIB), json.dumps(POL), json.dumps(FULL)],
                            stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "2"                 # (4.5−2)÷1.2 = 2
        a = sb.reserve_memory(3, "parent", pol=POL, cm=FULL)
        assert a["granted"] == [] and a["level"] == "blocked" and a["reserved_gb_others"] == 2.4
        assert sb.memory_admission(FULL, POL)["max_parallel"] == 2    # 예약 장부 없이 판정하면 2 를 또 줬다 (예전 동작)
    finally:
        proc.kill()
        proc.wait()
    time.sleep(0.2)
    b = sb.reserve_memory(3, "parent", pol=POL, cm=FULL)
    assert len(b["granted"]) == 2                                     # 죽은 주인의 예약은 제외
    assert sb.release_memory(b["granted"]) and json.loads(p.read_text(encoding="utf-8"))["reservations"] == {}


def test_reservation_pid_reuse_ttl_only_when_unverifiable_and_essential(monkeypatch, tmp_path):
    """3차 검토: 살아 있는 소유자의 예약은 TTL·시계 이동과 무관하게 유지 · TTL 은 소유 상태 조회 불가일 때만 · PID 재사용 = 제외."""
    import os
    import time
    p = _book(monkeypatch, tmp_path)
    now = time.time()
    me = sb._proc_start(os.getpid())
    ghost = 999999                                                  # 조회 불가로 만들 PID
    real = sb._proc_start
    monkeypatch.setattr(sb, "_proc_start", lambda pid: None if int(pid) == ghost else real(pid))
    base = {"gb": 2.4, "ttl": 600, "owner": "x"}
    p.write_text(json.dumps({"reservations": {
        "reused": dict(base, pid=os.getpid(), start=(me or 0) - 1000, ts=now),   # 같은 PID · 다른 시작 시각 = 재사용 → 제외
        "unk_old": dict(base, pid=ghost, start=None, ts=now - 700)}}), encoding="utf-8")   # 조회 불가 + TTL 지남 → 4차: 유지
    a = sb.reserve_memory(3, "t", pol=dict(POL, agent_max_parallel=3), cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    assert a["reserved_gb_others"] == 2.4 and a["unverified"] == ["unk_old"] and len(a["granted"]) == 3
    d = json.loads(p.read_text(encoding="utf-8"))["reservations"]
    for rid in a["granted"]:                                        # 내 예약을 TTL 지난·미래 시각으로 바꿔도 살아 있으면 유지
        d[rid]["ts"] = now - 99999
    p.write_text(json.dumps({"reservations": d}), encoding="utf-8")
    assert set(sb._live_mem({"reservations": d}, time.time())) == set(a["granted"]) | {"unk_old"}
    d.pop("unk_old")
    p.write_text(json.dumps({"reservations": d}), encoding="utf-8")
    sb.release_memory(a["granted"])
    a = sb.reserve_memory(2, "t", pol=POL, cm=FULL)
    b = sb.reserve_memory(1, "fix", essential=True, pol=POL, cm=FULL)  # 선택 작업 예약 2.4 가 필수 복구를 굶기지 않음
    assert len(b["granted"]) == 1
    c = sb.reserve_memory(1, "opt", pol=POL, cm=FULL)                 # 선택 작업은 필수 예약까지 합산 → 0
    assert c["granted"] == []
    sb.release_memory(a["granted"] + b["granted"])


def test_observed_cost_raises_estimate(monkeypatch, tmp_path):
    _book(monkeypatch, tmp_path)
    for _ in range(5):
        g = sb.reserve_memory(1, "t", pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))["granted"]
        sb.release_memory(g, observed_gb=3.0)
    a = sb.reserve_memory(3, "t", pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    assert a["est_gb_used"] == 3.0 and len(a["granted"]) == 3         # (20−2)÷3.6 = 5 → 상한 3
    sb.release_memory(a["granted"], observed_gb=float("nan"))          # 비정상 관측값은 기록 안 함


@pytest.mark.parametrize("bad", [{"free_gb": float("nan")}, {"phys_free_gb": float("inf")}, {"percent": 120},
                                 {"free_gb": None}, {"phys_free_gb": "x"}, {"percent": float("nan")}])
def test_partial_or_nonfinite_measurement_is_unknown(bad):
    m = dict(FULL, **bad)
    a = sb.memory_admission(m, dict(POL, mem_constrained_parallel=5, agent_max_parallel=2))
    assert a["level"] == "unknown" and a["max_parallel"] == 2 and a["measure_invalid"]   # unknown 도 전체 상한 이하
    assert sb.memory_gate(POL, m) is None                              # 필수 작업은 계속


def test_missing_field_and_bad_est_and_stale_ts():
    m = dict(FULL)
    m.pop("phys_free_gb")
    assert sb.memory_admission(m, POL)["level"] == "unknown"           # 예전: 물리 여유 누락 = 정상 통과
    assert sb.memory_admission(dict(FULL, ts=0), POL)["level"] == "unknown"
    a = sb.memory_admission(FULL, POL, est_gb=float("nan"))
    assert a["level"] == "normal" and "est_gb" in a["thresholds"]["invalid"]


def test_broker_cap_follows_level_change_mid_intake(monkeypatch, tmp_path):
    """normal 로 시작해 접수 중 constrained 로 바뀌면 누적 5건에서 멈춤 (예전: 최초 cap 50 유지)."""
    import broker as b
    seq = iter([cm(50)] + [cm(50)] * 2 + [cm(85)] * 100)
    monkeypatch.setattr(b, "_memory_cm", lambda: next(seq))
    monkeypatch.setattr(b, "_memory_level", lambda c: "constrained" if c["percent"] >= 80 else "normal")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    for i in range(12):
        (inbox / f"r{i:02}.json").write_text("{}", encoding="utf-8")
    taken = []
    monkeypatch.setattr(b, "_guard", lambda r: None)
    lk = tmp_path / "lock"
    lk.write_text("", encoding="utf-8")
    monkeypatch.setattr(b, "_lock", lambda r: lk)
    monkeypatch.setattr(b, "_config", lambda r: {"inbox": str(inbox)})
    monkeypatch.setattr(b, "_gate", lambda r: None)
    monkeypatch.setattr(b, "_Git", lambda r: None)
    monkeypatch.setattr(b, "_recover", lambda *a: [])
    monkeypatch.setattr(b, "_intake", lambda r, c, g, gi, src, log: taken.append(src.stem))
    monkeypatch.setattr(b, "_execute_approved", lambda *a: [])
    gc_cm = []
    monkeypatch.setattr(b, "gc", lambda *a, **k: gc_cm.append(k.get("cm")) or {"ran": False})
    log = b.process(tmp_path)
    assert len(taken) == 5 and any("상한 5" in (x.get("reason") or "") for x in log)
    assert gc_cm == [None]                                              # gc 는 승인 실행 뒤 새로 측정


def test_gc_pct_only_compat_uses_full_measurement(monkeypatch, tmp_path):
    import broker as b
    monkeypatch.setattr(b, "_memory_cm", lambda: {"measured": False})
    assert b.gc(tmp_path, pct=10, force=True)["ran"] is False          # 퍼센트만으로 정상 판정 X → 측정 불가 = 미룸


def test_run_dag_releases_reservation_on_failure_and_bad_wait(monkeypatch, tmp_path):
    import agent_registry as ar
    p = _book(monkeypatch, tmp_path)
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    monkeypatch.setattr(sb, "_policy", lambda: dict(POL, dag_mem_wait_sec=0))
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "nan")                 # 예전: NaN 이면 blocked 때 영원히 대기
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    seen = []

    def boom(*a, **k):
        seen.append(len(json.loads(p.read_text(encoding="utf-8"))["reservations"]))
        raise RuntimeError("start failed")
    tasks = [{"id": f"t{i}", "needs": ["read"], "prompt": "p", "allow_paths": [f"f{i}"]} for i in range(2)]
    r = ar.run_dag(tasks, str(tmp_path), dispatch=boom)
    assert seen and max(seen) >= 1 and all(v["status"] == "failed" for v in r["results"].values())
    assert json.loads(p.read_text(encoding="utf-8"))["reservations"] == {}      # 시작 실패에도 해제
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(FULL, free_gb=1.0))  # blocked + 대기값 NaN → 정책 0초 → 즉시 deferred
    r2 = ar.run_dag(tasks, str(tmp_path), dispatch=boom)
    assert all(v.get("deferred") for v in r2["results"].values())


def test_partial_measurement_never_looser_than_known_fields():
    """부분 측정을 unknown 으로 풀어 주면 이미 확정된 부족을 놓친다 — 유효 필드만으로 blocked 면 blocked."""
    for m in ({"measured": True, "percent": 50.0, "free_gb": 0.5},                      # 물리 여유 누락 + commit 여유 부족
              {"measured": True, "percent": 95.0, "free_gb": float("nan")},             # 여유 NaN + 95%
              {"measured": True, "percent": 50.0, "free_gb": 8.0, "phys_free_gb": 0.2, "used_gb": None}):
        m2 = dict(m)
        a = sb.memory_admission(m2, POL)
        assert a["level"] in ("blocked",) or not sb._measure_problems(m2), (m, a)
        assert a["max_parallel"] == 0 or not sb._measure_problems(m2)
    assert sb.memory_admission({"measured": True, "percent": 50.0, "free_gb": 8.0}, POL)["level"] == "unknown"


# ── 2026-11-28 3차 독립 검토 0d49fa5e 반례 ──────────────────────────────────────
def _own(gb=2.4, **k):
    import os
    import time
    return dict({"pid": os.getpid(), "start": sb._proc_start(os.getpid()), "gb": gb, "ttl": 600, "ts": time.time(),
                 "owner": "other", "pids": []}, **k)


def test_lock_failure_blocks_optional_but_essential_gets_limited_budget(monkeypatch, tmp_path):
    import proc_lock
    p = _book(monkeypatch, tmp_path)
    fd = proc_lock.try_lock(str(p) + ".lock")                       # 다른 쪽이 장부 잠금을 쥔 상태
    try:
        a = sb.reserve_memory(3, "opt", pol=POL, cm=FULL)
        assert a["max_parallel"] == 0 and a["granted"] == [] and a["book"] == "failed" and "잠금" in a["book_problem"]
        e = sb.reserve_memory(3, "fix", essential=True, pol=POL, cm=FULL)
        assert len(e["granted"]) == 1 and e["granted"][0].startswith("unbooked-")   # 필수 = 제한 예산 1 · 장부 밖 표시
        assert sb.release_memory(e["granted"])
    finally:
        proc_lock.release(fd)


def test_corrupt_or_unreadable_book_blocks_optional_and_is_preserved(monkeypatch, tmp_path):
    p = _book(monkeypatch, tmp_path)
    p.write_text("{not json", encoding="utf-8")
    a = sb.reserve_memory(2, "opt", pol=POL, cm=FULL)
    assert a["granted"] == [] and "손상" in a["book_problem"]
    assert p.read_text(encoding="utf-8") == "{not json"             # 손상 장부를 덮어쓰지 않음 (진단 보존)
    p.write_text(json.dumps({"reservations": []}), encoding="utf-8")   # 형식 오류도 손상
    assert sb.reserve_memory(2, "opt", pol=POL, cm=FULL)["granted"] == []
    p.unlink()
    assert len(sb.reserve_memory(2, "opt", pol=POL, cm=FULL)["granted"]) == 2   # 파일 없음 = 빈 장부 (정상)


def test_write_failure_yields_no_reservation(monkeypatch, tmp_path):
    p = _book(monkeypatch, tmp_path)
    monkeypatch.setattr(sb._MemBook, "write", lambda self, d: (_ for _ in ()).throw(OSError("disk")))
    a = sb.reserve_memory(2, "opt", pol=POL, cm=FULL)
    assert a["granted"] == [] and a["max_parallel"] == 0 and "쓰기" in a["book_problem"]
    assert not p.exists()


def test_run_dag_does_not_dispatch_without_reservation(monkeypatch, tmp_path):
    import agent_registry as ar
    import proc_lock
    p = _book(monkeypatch, tmp_path)
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    monkeypatch.setattr(sb, "_policy", lambda: dict(POL, dag_mem_wait_sec=0))
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    calls = []
    fd = proc_lock.try_lock(str(p) + ".lock")
    try:
        r = ar.run_dag([{"id": "t0", "needs": ["read"], "prompt": "p"}], str(tmp_path),
                       dispatch=lambda *a, **k: calls.append(1) or {"ok": True})
    finally:
        proc_lock.release(fd)
    assert calls == [] and r["results"]["t0"].get("deferred")       # 예전: 예약 실패여도 n_start 만큼 실행


def test_child_alive_keeps_reservation_after_parent_exit(monkeypatch, tmp_path):
    import os
    import subprocess
    import time
    p = _book(monkeypatch, tmp_path)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    time.sleep(0.2)
    me = {"pid": os.getpid(), "start": sb._proc_start(os.getpid())}
    book = {"reservations": {"r1": {"pid": dead.pid, "start": 1.0, "gb": 2.4, "ttl": 1, "ts": time.time() - 999,
                                    "pids": [me]},                        # 부모 종료 · 자식(여기선 이 프로세스) 생존 · TTL 지남
                             "r2": {"pid": dead.pid, "start": 1.0, "gb": 2.4, "ttl": 600, "ts": time.time(), "pids": []}}}
    assert set(sb._live_mem(book, time.time())) == {"r1"}
    g = sb.reserve_memory(1, "t", pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))["granted"]
    assert sb.update_reservations(g, pids=[os.getpid()], used_commit_gb=0.5, used_phys_gb=0.4, exact=True)
    e = json.loads(p.read_text(encoding="utf-8"))["reservations"][g[0]]
    assert e["used_commit_gb"] == 0.5 and e["used_phys_gb"] == 0.4 and e["attrib"] == "exact" and e["pids"][0]["pid"] == os.getpid()
    assert sb.update_reservations(g, used_commit_gb=0.5, used_phys_gb=0.4, exact=False)   # 귀속 불명 → 실사용 지움
    assert "used_commit_gb" not in json.loads(p.read_text(encoding="utf-8"))["reservations"][g[0]]
    sb.release_memory(g)


def test_reservation_ids_unique_in_same_ms(monkeypatch, tmp_path):
    _book(monkeypatch, tmp_path)
    ids = []
    for _ in range(20):
        ids += sb.reserve_memory(3, "t", pol=dict(POL, agent_max_parallel=3), cm=dict(FULL, free_gb=500.0, phys_free_gb=500.0))["granted"]
    assert len(ids) == len(set(ids)) == 60
    sb.release_memory(ids)


def test_executor_failure_releases_reservations(monkeypatch, tmp_path):
    import agent_registry as ar
    p = _book(monkeypatch, tmp_path)
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])

    class Boom:
        def __init__(self, *a, **k):
            raise RuntimeError("cannot start thread")
    monkeypatch.setattr(ar, "ThreadPoolExecutor", Boom)
    with pytest.raises(RuntimeError):
        ar.run_dag([{"id": f"t{i}", "needs": ["read"], "prompt": "p", "allow_paths": [f"f{i}"]} for i in range(2)],
                   str(tmp_path), dispatch=lambda *a, **k: {"ok": True})
    assert json.loads(p.read_text(encoding="utf-8"))["reservations"] == {}


def test_ts_nan_and_partial_measurement_subtracts_and_unknown_global_cap(monkeypatch, tmp_path):
    assert "ts" in sb._measure_problems(dict(FULL, ts=float("nan")))
    p = _book(monkeypatch, tmp_path)
    p.write_text(json.dumps({"reservations": {"o1": _own(2.4)}}), encoding="utf-8")
    part = {k: v for k, v in FULL.items() if k != "phys_free_gb"}         # 물리 누락 · commit 여유 4.5
    a = sb.reserve_memory(1, "t", pol=POL, cm=part)
    assert a["granted"] == [] and a["level"] == "blocked"            # 4.5 − 2.4 예약 = 2.1 → 작업 1.2 넣으면 최소 2 미만
    p.write_text(json.dumps({"reservations": {"o1": _own(0.1)}}), encoding="utf-8")
    big = {k: v for k, v in dict(FULL, free_gb=50.0).items() if k != "phys_free_gb"}
    b = sb.reserve_memory(3, "t", pol=POL, cm=big)                   # unknown · 전역 상한 1 − 다른 예약 1 = 0
    assert b["level"] == "unknown" and b["granted"] == []


def test_used_gb_not_double_counted_and_observed_from_run_dag(monkeypatch, tmp_path):
    import agent_registry as ar
    p = _book(monkeypatch, tmp_path)
    import time
    p.write_text(json.dumps({"reservations": {"o1": _own(2.4, attrib="exact", used_commit_gb=2.0, used_phys_gb=1.0,
                                                          used_ts=time.time())}}), encoding="utf-8")
    a = sb.reserve_memory(1, "t", pol=POL, cm=FULL)
    assert a["reserved_commit_gb_others"] == 0.4 and a["reserved_phys_gb_others"] == 1.4   # commit·물리 따로 · 측정에 잡힌 몫 제외
    sb.release_memory(a["granted"])
    p.write_text(json.dumps({"reservations": {"o1": _own(2.4, attrib="exact", used_commit_gb=2.0, used_phys_gb=1.0,
                                                          used_ts=time.time() - 60)}}), encoding="utf-8")
    assert sb.reserve_memory(1, "t", pol=POL, cm=FULL)["reserved_commit_gb_others"] == 2.4  # 오래된 실사용 = 차감 X
    p.write_text(json.dumps({"reservations": {"o1": _own(2.4, used_commit_gb=2.0, used_phys_gb=1.0,
                                                          used_ts=time.time())}}), encoding="utf-8")
    assert sb.reserve_memory(1, "t", pol=POL, cm=FULL)["reserved_commit_gb_others"] == 2.4  # 귀속 불명(exact 아님) = 차감 X
    p.write_text(json.dumps({"reservations": {}}), encoding="utf-8")
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    monkeypatch.setattr(ar._TreeWatch, "stop", lambda self: 2.5)
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    ar.run_dag([{"id": "t0", "needs": ["read"], "prompt": "p"}], str(tmp_path), dispatch=lambda *a, **k: {"ok": True})
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["reservations"] == {} and d["observed"]["default"] == [2.5]   # 예전: run_held 가 관측 없이 해제


# ── 2026-11-28 4차 독립 검토 8ffe8974 반례 ──────────────────────────────────────
def test_suspect_entries_preserved_and_block_optional(monkeypatch, tmp_path):
    p = _book(monkeypatch, tmp_path)
    bad = {"pid": 1234, "ts": "soon", "gb": 2.4, "ttl": 600}               # 스키마 이상 (ts 문자열)
    weird = dict(_own(1.0), start="x")                                     # start 이상 — 예외·dead 오판 X
    p.write_text(json.dumps({"reservations": {"bad": bad, "weird": weird}}), encoding="utf-8")
    a = sb.reserve_memory(2, "opt", pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    assert a["granted"] == [] and "이상 항목 2건" in a["book_problem"] and set(a["suspect"]) == {"bad", "weird"}
    e = sb.reserve_memory(1, "fix", essential=True, pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))
    assert len(e["granted"]) == 1 and not e["granted"][0].startswith("unbooked-")   # 필수는 이상 항목 보존한 채 기록
    d = json.loads(p.read_text(encoding="utf-8"))["reservations"]
    assert d["bad"] == bad and d["weird"]["start"] == "x"                 # 조용히 버리거나 덮어쓰지 않음
    assert sb.release_memory(e["granted"])
    assert json.loads(p.read_text(encoding="utf-8"))["reservations"]["bad"] == bad
    assert sb._holder_state({"pid": 1, "start": "x", "pids": "y"}) == "unknown"


def test_essential_cap_is_shared_across_processes(monkeypatch, tmp_path):
    import subprocess
    p = _book(monkeypatch, tmp_path)
    child = ("import sys,time,json;sys.path.insert(0,sys.argv[1]);import repair_sandbox as sb;"
             "a=sb.reserve_memory(1,'c',essential=True,pol=json.loads(sys.argv[2]),cm=json.loads(sys.argv[3]));"
             "print(len(a['granted']),flush=True);time.sleep(60)")
    big = dict(FULL, free_gb=20.0, phys_free_gb=20.0)
    proc = subprocess.Popen([sys.executable, "-c", child, str(LIB), json.dumps(POL), json.dumps(big)],
                            stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "1"
        a = sb.reserve_memory(1, "fix", essential=True, pol=POL, cm=big)
        assert a["granted"] == []                                         # 예전: 호출마다 1 → 두 프로세스가 각각 1
    finally:
        proc.kill()
        proc.wait()
    b = sb.reserve_memory(1, "fix", essential=True, pol=POL, cm=big)      # 주인이 죽으면 커널이 슬롯 해제
    assert len(b["granted"]) == 1
    sb.release_memory(b["granted"])
    assert len(sb.reserve_memory(1, "fix", essential=True, pol=POL, cm=big)["granted"]) == 1


def test_treewatch_exact_attribution_only_for_single_active(monkeypatch):
    import agent_registry as ar
    calls = []

    class S:
        @staticmethod
        def update_reservations(rids, **k):
            calls.append((list(rids), k["exact"]))
    w = ar._TreeWatch(["r1", "r2"], S)
    w._sample()
    w.discard("r2")
    w._sample()
    assert [c[1] for c in calls] == [False, True] and calls[1][0] == ["r1"]   # 두 작업 동시 = 귀속 불명 · 하나 남으면 exact
    import psutil
    monkeypatch.setattr(psutil, "Process", lambda *a: (_ for _ in ()).throw(OSError("denied")))
    w2 = ar._TreeWatch(["r1"], S)
    w2._sample()
    assert w2.stop() is None                                              # 측정 실패 = 관측 기록 안 함


def test_release_failure_retried_then_flushed(monkeypatch, tmp_path):
    p = _book(monkeypatch, tmp_path)
    g = sb.reserve_memory(1, "t", pol=POL, cm=dict(FULL, free_gb=20.0, phys_free_gb=20.0))["granted"]
    real = sb._edit_book
    monkeypatch.setattr(sb, "_edit_book", lambda fn: False)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)
    assert sb.release_memory(g) is False and set(g) <= sb._PENDING_RELEASE
    monkeypatch.setattr(sb, "_edit_book", real)
    sb.reserve_memory(0, "flush", pol=POL, cm=FULL)                        # 다음 장부 접근 때 정리
    assert not (set(g) & sb._PENDING_RELEASE)
    assert g[0] not in json.loads(p.read_text(encoding="utf-8"))["reservations"]


def test_truncated_children_keep_reservation(monkeypatch, tmp_path):
    import subprocess
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    e = {"pid": dead.pid, "start": 1.0, "pids": [], "pids_truncated": True}
    assert sb._holder_state(e) == "unknown"                               # 자식을 다 못 붙였으면 «전부 종료» 단정 X


def test_64_gate_holds_when_headroom_below_expected_peak_after_wait(monkeypatch):
    """64차 P0: 63차 실제 강제 종료 = 88.6%·commit 여유 2.93GB 에서 300초 대기 뒤 그대로 시작 → 직전 게이트들의 실측 증가량
    (최대 2.19GB × 1.5 + 0.5 = 3.79GB) 보다 여유가 작으면 보류. 여유가 넉넉하면 종전대로 순차 진행 (오차단 X)."""
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    hist = [1.8, 1.9, 1.31, 1.66, 2.19]                                     # 실제 regression-gate.json memory_history
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(88.6, free=2.93, phys=4.56))
    res = {"memory_history": hist}
    msg = iv._wait_memory_for_heavy(res)
    assert msg and "예상 최대 사용량" in msg and "보류" in msg
    assert "여유 부족" in res["memory_wait"]["reason"]
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(85.0, free=6.0, phys=6.0))
    assert iv._wait_memory_for_heavy({"memory_history": hist}) is None       # 여유 충분 = 진행


def _chunk_repo(tmp_path):
    d = tmp_path / "crepo" / "tests"
    d.mkdir(parents=True)
    for i in range(5):
        body = "def test_ok():\n    assert True\n" if i != 3 else "def test_bad():\n    assert False\n"
        (d / ("test_c%d.py" % i)).write_text(body, encoding="utf-8")
    return tmp_path / "crepo"


def test_user_1202_chunked_run_completes_under_low_headroom(tmp_path, monkeypatch):
    """사용자 지시 2026-12-02 «메모리가 없어도 할 수 있게»: 여유가 예상 최대 사용량보다 작으면 보류 대신 분할 실행 → 결과 합산."""
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(85.0, free=1.5, phys=4.0))
    r = _chunk_repo(tmp_path)
    res = {}
    fails, summary, rc = iv._pytest_chunked(r, ["tests"], 300, res, need_gb=3.8)
    assert res["chunked"]["batches"] >= 2 and res["chunked"]["done"] == res["chunked"]["batches"]
    assert rc == 1 and any("test_c3.py::test_bad" in f for f in fails)
    assert "4 passed" in summary and "1 failed" in summary


def test_user_1202_chunked_run_stops_when_memory_stays_critical(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(95.0, free=0.5, phys=1.0))
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and "보류" in summary and res["chunked"]["done"] == 0    # 90%+ 지속 = 남은 묶음 보류 (통과 처리 X)


# ── 65·66차 독립 검토 P0: 분할 실행 안전성 (격리 fixture · 실제 OOM 유발 X · 다른 프로세스 종료 X) ──
import hashlib as _hl
import subprocess as _sp


def _ids_hash(*nodeids):
    return _hl.sha1("\n".join(sorted(nodeids)).encode("utf-8")).hexdigest()[:12]


def _rows_for(args, rename=None, extra=(), dup=False):
    """가짜 묶음 실행 기록 — 넘긴 인자(파일 또는 nodeid)마다 실제 시험 이름으로 call 기록."""
    rows = []
    for a in args:
        nid = a if "::" in a else a + "::" + ("test_bad" if "c3" in a else "test_ok")
        nid = rename(nid) if rename else nid
        rows.append({"id": nid, "when": "call", "outcome": "passed"})
        if dup:
            rows.append({"id": nid, "when": "call", "outcome": "passed"})
    rows += [{"id": x, "when": "call", "outcome": "passed"} for x in extra]
    return rows


def _fake_batch(seq=None, peak=0.7):
    calls = []

    def fake(cwd, args, timeout):
        calls.append((list(args), timeout))
        if seq:
            r = seq[min(len(calls), len(seq)) - 1]
            if isinstance(r, BaseException):
                raise r
            return r(args)
        return set(), "%d passed" % len(args), 0, _rows_for(args), peak, 5
    fake.calls = calls
    return fake


def test_65_chunk_phys_shortage_holds_before_run(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(85.0, free=6.0, phys=0.4))   # commit 넉넉 · 물리 부족
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and res["chunked"]["done"] == 0 and "물리 여유" in summary


@pytest.mark.parametrize("bad", [{"phys": None}, {"phys": float("nan")}, {"phys": float("inf")}, {"phys": -1.0},
                                 {"phys": True}, {"free": float("nan")}, {"pct": 150.0}, {"phys": "6"}])
def test_66_chunk_admission_rejects_missing_or_invalid_readings(tmp_path, monkeypatch, bad):
    """66차 P0: phys 키 누락·None·NaN·inf·음수·bool·문자열·범위 밖 percent = 측정 불가로 보류 (통과 X)."""
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    d = cm(bad.get("pct", 70.0), free=bad.get("free", 6.0), phys=bad.get("phys", 6.0))
    if "phys" in bad and bad["phys"] is None:
        d.pop("phys_free_gb", None)
    monkeypatch.setattr(sb, "commit_memory", lambda: d)
    fb = _fake_batch()
    monkeypatch.setattr(iv, "_pytest_batch", fb)
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and fb.calls == [] and ("측정" in summary)


def test_65_chunk_unmeasured_memory_holds(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: {"measured": False, "reason": "x"})
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and "측정 불가" in summary and res["chunked"]["done"] == 0   # 측정 실패 = 통과 아님


def test_66_chunk_single_heavy_file_holds_with_valid_context(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(85.0, free=2.0, phys=6.0))
    res = {"file_peaks": {"ctx": iv._peaks_ctx(), "peaks": {
        "tests/test_c2.py": {"gb": 4.5, "ids": _ids_hash("tests/test_c2.py::test_ok")}}}}   # 4.5×1.2+0.2 > 여유 1.5
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and "단일 시험 파일" in summary and res["chunked"]["stopped"] == "single_file_exceeds"


def test_66_legacy_or_foreign_peaks_are_not_trusted(tmp_path, monkeypatch):
    """65차 평평한 형식(시스템 commit 최소 관측값) · 다른 환경 표식 · 수집 nodeid 해시 불일치 = 사용 X."""
    import independent_verifier as iv
    assert iv._clean_file_peaks({"tests/test_c2.py": 9.0}) == {}
    assert iv._clean_file_peaks({"ctx": "py0|pytest 0", "peaks": {"a.py": {"gb": 1.0, "ids": "x"}}}) == {}
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=2.0, phys=6.0))
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch())
    res = {"file_peaks": {"ctx": iv._peaks_ctx(), "peaks": {"tests/test_c2.py": {"gb": 9.0, "ids": "stale-ids"}}}}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == 0 and "stopped" not in res["chunked"]                                 # 해시 불일치 = 상한 무시 → 실행


def test_66_clean_file_peaks_contract():
    import independent_verifier as iv
    ctx = iv._peaks_ctx()
    raw = {"ctx": ctx, "peaks": {"a.py": {"gb": 1.2, "ids": "h1"}, "b.py": {"gb": True, "ids": "h"}, "c.py": {"gb": "9", "ids": "h"},
                                 "d.py": {"gb": -1, "ids": "h"}, "e.py": {"gb": float("nan"), "ids": "h"},
                                 "f.py": {"gb": float("inf"), "ids": "h"}, "g.py": {"gb": 2048, "ids": "h"},
                                 "h.py": {"gb": 1.0}, "i.py": 3.0}}
    assert iv._clean_file_peaks(raw) == {"ctx": ctx, "peaks": {"a.py": {"gb": 1.2, "ids": "h1"}}}
    for bad in (None, [], "x", 5, {"ctx": ctx}, {"ctx": ctx, "peaks": []}):
        assert iv._clean_file_peaks(bad) == {}


def test_65_chunk_rc1_without_fail_list_is_not_masked(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    first = lambda a: (set(), "%d failed" % len(a), 1, _rows_for(a), 0.5, 5)          # noqa: E731 — 실패라는데 목록 없음
    rest = lambda a: (set(), "%d passed" % len(a), 0, _rows_for(a), 0.5, 5)           # noqa: E731
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch([first, rest, rest, rest, rest]))
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == 3 and res["chunked"]["batch_results"][0]["kind"] == "fail_no_list" and "비정상" in summary


def test_65_chunk_timeout_keeps_partial_results(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    ok = lambda a: (set(), "%d passed" % len(a), 0, _rows_for(a), 0.5, 5)              # noqa: E731
    fb = _fake_batch([ok, _sp.TimeoutExpired("pytest", 1)])
    monkeypatch.setattr(iv, "_pytest_batch", fb)
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    ch = res["chunked"]
    assert rc == -1 and ch["done"] == 1 and ch["batch_results"][0]["kind"] == "ok" and ch["batch_results"][1]["kind"] == "timeout"
    assert all(t <= 300 for _, t in fb.calls)                                           # 묶음 제한 ≤ 전체 남은 시간


def test_66_chunk_virtual_clock_no_spawn_after_deadline(tmp_path, monkeypatch):
    """66차 P0: 단일 monotonic 기한 — 수집이 기한을 거의 다 쓰면 새 묶음 프로세스 0 · 대기 sleep ≤ 남은 시간 (가상 시계)."""
    import time as _time
    import independent_verifier as iv
    import threading as _th
    clock = {"t": 1000.0}
    sleeps = []
    monkeypatch.setattr(_time, "monotonic", lambda: clock["t"])
    # T11(12-17) CI 실측 «sum([30, 30, …]) = 4343070»: time.sleep 을 프로세스 전체에서 바꿔, 앞 시험이 남긴 배경 스레드의
    #   30초 주기 sleep(대상 코드는 한 번에 15초 이하)이 가상 시계와 기록에 섞였다 → 이 시험 스레드의 sleep 만 가상 시계로
    me, real_sleep = _th.get_ident(), _time.sleep

    def fake_sleep(s):
        if _th.get_ident() != me:
            return real_sleep(s)
        sleeps.append(s)
        clock["t"] += s
    monkeypatch.setattr(_time, "sleep", fake_sleep)
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "1000")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    real_collect = iv._pytest_collect

    def slow_collect(cwd, tests, timeout):
        out = real_collect(cwd, tests, 120)
        clock["t"] += timeout - 0.5                                                     # 수집이 남은 시간을 거의 다 씀
        return out
    monkeypatch.setattr(iv, "_pytest_collect", slow_collect)
    fb = _fake_batch()
    monkeypatch.setattr(iv, "_pytest_batch", fb)
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 10, res, need_gb=3.8)
    assert rc == -1 and fb.calls == [] and res["chunked"]["batch_results"][0]["kind"] == "not_run_timeout"
    # 메모리가 계속 부족해 기다리는 경우: 대기 sleep 합이 기한을 넘지 않고 새 프로세스 0
    clock["t"] = 5000.0
    sleeps.clear()
    monkeypatch.setattr(iv, "_pytest_collect", real_collect)
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(95.0, free=0.3, phys=0.3))
    fb2 = _fake_batch()
    monkeypatch.setattr(iv, "_pytest_batch", fb2)
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path / "b"), ["tests"], 10, {}, need_gb=3.8)
    assert rc == -1 and fb2.calls == [] and sum(sleeps) <= 10 and all(s <= 10 for s in sleeps)


def test_65_chunk_memory_stop_midway_keeps_done(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    ok, bad = cm(70.0, free=6.0, phys=6.0), cm(95.0, free=0.3, phys=0.3)
    state = {"n": 0}

    def probe():                                   # 수집 admission · 묶음 구성 · 1묶음 admission 은 정상 → 이후 악화
        state["n"] += 1
        return ok if state["n"] <= 3 else bad
    monkeypatch.setattr(sb, "commit_memory", probe)
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch())
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == -2 and res["chunked"]["done"] == 1 and "남은 묶음 보류" in summary


def test_66_chunk_real_run_collection_set_exact_ids_and_learns_peaks(tmp_path, monkeypatch):
    """실제 pytest: 수집 집합(collect_ignore 적용) = 실행 nodeid 집합 · 프로세스 최대 commit 학습 · 다음 실행은 실측 상한 사용."""
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=1.5, phys=6.0))
    r = _chunk_repo(tmp_path)
    # 73차 CI: 학습 조건 = 묶음 프로세스 메모리 표본 2개 이상(0.5초 간격) — 빠른 CI 기계는 작은 묶음이 0.5초 안에 끝나 표본 1개 →
    #   학습 0 (KeyError 'ctx'). 운영 조건(표본 2 이상)은 그대로 두고 시험 묶음이 표본 간격보다 오래 살게 한다
    (r / "tests" / "conftest.py").write_text('import time\ncollect_ignore = ["test_c3.py"]\n\n\ndef pytest_sessionfinish(session):\n'
                                             '    time.sleep(1.2)\n', encoding="utf-8")
    res = {}
    fails, summary, rc = iv._pytest_chunked(r, ["tests"], 300, res, need_gb=3.8)
    ch = res["chunked"]
    assert all(row.get("peak_samples", 0) >= 2 for row in ch["batch_results"]), ch["batch_results"]   # 실패 시 원인(표본 수) 그대로 보임
    assert rc == 0 and not fails                                                         # 실패 파일 c3 은 수집 제외 = 실행 X
    assert ch["collect"]["nodeids"] == 4 and ch["executed"] == 4 and ch["completed_files"] == 4
    assert all(row["kind"] == "ok" and row["need_basis"].startswith("UNKNOWN") for row in ch["batch_results"])
    fp = res["file_peaks"]
    assert fp["ctx"] == iv._peaks_ctx() and set(fp["peaks"]) == {"tests/test_c%d.py" % i for i in (0, 1, 2, 4)}
    res2 = {"file_peaks": fp}
    iv._pytest_chunked(r, ["tests"], 300, res2, need_gb=3.8)
    assert all(row["need_basis"] == "실측 상한+여유" for row in res2["chunked"]["batch_results"])


def test_66_peaks_learned_only_from_complete_batches_and_keep_max(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setenv("ORCH_GATE_CHUNKS", "5")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    broken = lambda a: (set(), "1 failed", 1, _rows_for(a), 2.0, 5)                    # noqa: E731 — fail_no_list = 학습 X
    low = lambda a: (set(), "1 passed", 0, _rows_for(a), 1.0, 5)                       # noqa: E731
    nosamp = lambda a: (set(), "1 passed", 0, _rows_for(a), 0.9, 1)                    # noqa: E731 — 표본 1개 = 측정 품질 부족
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch([broken, low, nosamp, low, low]))
    h1 = _ids_hash("tests/test_c1.py::test_ok")
    res = {"file_peaks": {"ctx": iv._peaks_ctx(), "peaks": {"tests/test_c1.py": {"gb": 3.0, "ids": h1}}}}
    iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    pk = res["file_peaks"]["peaks"]
    assert "tests/test_c0.py" not in pk                                                 # 비정상 묶음 관측 = 학습 X
    assert pk["tests/test_c1.py"]["gb"] == 3.0                                          # 더 낮은 관측(1.0)으로 낮추지 않음 (최대 유지)
    assert "tests/test_c2.py" not in pk                                                 # 표본 부족 = 학습 X


@pytest.mark.parametrize("mode", ["renamed", "extra", "dup", "missing"])
def test_66_chunk_exact_nodeid_mismatch_is_not_pass(tmp_path, monkeypatch, mode):
    """같은 개수 다른 ID · 초과 · 중복 · 누락 = 비정상 (실행 수 ≥ 수집 수 만으로 통과 X)."""
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))

    def bad(a):
        if mode == "renamed":
            rows = _rows_for(a, rename=lambda x: x.replace("test_ok", "test_other"))
        elif mode == "extra":
            rows = _rows_for(a, extra=["tests/test_zz.py::test_x"])
        elif mode == "dup":
            rows = _rows_for(a, dup=True)
        else:
            rows = _rows_for(a)[1:]
        return set(), "%d passed" % len(rows), 0, rows, 0.5, 5
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch([bad] * 5))
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == 3 and any(row["kind"] == "nodeid_mismatch" for row in res["chunked"]["batch_results"])


def test_66_chunk_specific_nodeid_selection_runs_only_that_test(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    r = _chunk_repo(tmp_path)
    (r / "tests" / "test_c0.py").write_text("def test_ok():\n    assert True\n\ndef test_bad():\n    assert False\n", encoding="utf-8")
    res = {}
    fails, summary, rc = iv._pytest_chunked(r, ["tests/test_c0.py::test_ok"], 300, res, need_gb=3.8)
    ch = res["chunked"]
    assert rc == 0 and ch["collect"]["nodeids"] == 1 and ch["executed"] == 1             # 같은 파일의 test_bad 가 섞이지 않음


def test_66_chunk_outcomes_unavailable_is_not_pass(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    none_rows = lambda a: (set(), "%d passed" % len(a), 0, None, 0.5, 5)              # noqa: E731
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch([none_rows] * 5))
    res = {}
    fails, summary, rc = iv._pytest_chunked(_chunk_repo(tmp_path), ["tests"], 300, res, need_gb=3.8)
    assert rc == 3 and res["chunked"]["batch_results"][0]["kind"] == "outcomes_unavailable"


def test_65_chunk_collect_error_distinct(tmp_path, monkeypatch):
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    r = _chunk_repo(tmp_path)
    (r / "tests" / "test_broken.py").write_text("import no_such_module_65\n", encoding="utf-8")
    res = {}
    fails, summary, rc = iv._pytest_chunked(r, ["tests"], 300, res, need_gb=3.8)
    assert rc == 2 and "수집 실패" in summary and res["chunked"]["done"] == 0


def test_66_collect_with_ini_verbose_addopts_and_rootdir_paths(tmp_path, monkeypatch):
    """실제 결함 재현 (66차 직전 실측 1732건 수집 → 0건 판독): 하위 폴더 pytest.ini 의 addopts=-v 가 -q 와 상쇄돼 트리 형식 출력 ·
    nodeid 파일 부분이 rootdir 기준 → --verbosity=-1 고정 + 저장소 루트 기준 경로 변환."""
    import independent_verifier as iv
    root = tmp_path / "repo"
    sub = root / "sub"
    (sub / "tests").mkdir(parents=True)
    (sub / "pytest.ini").write_text("[pytest]\naddopts = -v\ntestpaths = tests\n", encoding="utf-8")
    (sub / "tests" / "test_a.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [cwd, sub])
    ids, where, rc, summ = iv._pytest_collect(root, ["sub/tests"], 120)
    assert rc == 0 and ids == ["tests/test_a.py::test_one"] and where[ids[0]] == "sub/tests/test_a.py"


def _param_repo(tmp_path, volatile=True):
    """모듈을 불러올 때 tempfile.mkdtemp 경로를 매개변수 id 에 넣는 시험 (66차 실측 오탐과 같은 구조) + 고정 매개변수 시험."""
    d = tmp_path / "prepo" / "tests"
    d.mkdir(parents=True)
    src = ["import tempfile", "import pytest", ("D = __import__('os').path.basename(tempfile.mkdtemp(prefix='agd-', dir=%r))" % str(tmp_path) if volatile else "D = 'fixed-agd-dir'"), "",   # 12-25: 시험 임시 폴더 안 (TEMP 에 빈 폴더 4천 개 남던 것) · 12-28: pytest 9.2 는 긴 문자열 id 를 x0 으로 바꿔 긴 임시 경로(CI)에서만 실패 → 폴더 이름만
           "@pytest.mark.parametrize('x', [D + '/a', D + '/b'])", "def test_p(x):", "    assert x", "",
           "@pytest.mark.parametrize('y', ['k', 'm'])", "def test_s(y):", "    assert y", ""]
    (d / "test_p.py").write_text(chr(10).join(src), encoding="utf-8")
    return tmp_path / "prepo"


@pytest.mark.parametrize("mode,ok", [("exact", True), ("real_tmp_path", False), ("same_fn_other_params", False),
                                     ("other_fn", False), ("normalized_duplicate", False), ("plain_id_renamed", False)])
def test_70_exact_nodeid_contract(tmp_path, monkeypatch, mode, ok):
    """70차 P0: 수집·실행 nodeid 가 정확히 같을 때만 정상 · 임시 폴더 이름만 다른 id 도 정확한 대응이 아니므로 nodeid_mismatch
    (비결정 id 는 시험 쪽 고정 명시 id 로 해결) · 같은 함수·같은 개수 다른 사례·다른 함수·중복·이름 변경 = nodeid_mismatch."""
    import tempfile
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "0")
    monkeypatch.setenv("ORCH_GATE_CHUNKS", "1")
    monkeypatch.setattr(sb, "commit_memory", lambda: cm(70.0, free=6.0, phys=6.0))
    repo = _param_repo(tmp_path, volatile=(mode != "exact"))
    ids0, _w, _rc, _s = iv._pytest_collect(repo, ["tests"], 120)
    p_ids = [x for x in ids0 if "::test_p[" in x]
    assert len(p_ids) == 2 and all("agd-" in x for x in p_ids)
    other = tempfile.mkdtemp(prefix="agd-", dir=str(tmp_path))                  # 실행 프로세스가 만든 다른 임시 폴더 (같은 접두어)

    def swap(x):
        import re
        return re.sub(r"agd-[a-z0-9_]{8}", os.path.basename(other), x)

    def run(args):
        ids = list(ids0)
        if mode == "exact":
            pass
        elif mode == "real_tmp_path":
            ids = [swap(x) if "::test_p[" in x else x for x in ids]
        elif mode == "same_fn_other_params":
            ids = [x.replace("::test_s[k]", "::test_s[z]").replace("::test_s[m]", "::test_s[w]") for x in ids]
        elif mode == "other_fn":
            ids = [swap(x).replace("::test_p[", "::test_q[") for x in ids]
        elif mode == "normalized_duplicate":
            ids = [swap(p_ids[0]) if "::test_p[" in x else x for x in ids]      # 두 사례가 같은 사례 하나로
        else:
            ids = [swap(x) if "::test_p[" in x else x.replace("::test_s[k]", "::test_s_renamed[k]") for x in ids]
        rows = [{"id": x, "when": "call", "outcome": "passed"} for x in ids]
        return set(), "%d passed" % len(rows), 0, rows, 0.5, 5
    monkeypatch.setattr(iv, "_pytest_batch", _fake_batch([run]))
    res = {}
    fails, summary, rc = iv._pytest_chunked(repo, ["tests"], 300, res, need_gb=3.8)
    rows = res["chunked"]["batch_results"]
    os.rmdir(other)
    if ok:
        assert rc == 0 and rows[0]["kind"] == "ok", (rc, rows)
    else:
        assert rc == 3 and rows[0]["kind"] == "nodeid_mismatch", (rc, rows)


def test_r375_8_min_hold_relax_delayed_tighten_immediate_and_grades(tmp_path, monkeypatch):
    """사용자 합의 8: 강화(느슨→엄격)는 즉시 · 완화는 직전 단계 진입 뒤 min_hold_sec 가 지나야 (경계 진동 방지) ·
    등급 = S 다중 · A 제한 다중(측정 불완전) · B 단일 · C 최소 복구(새 작업 0) — 숫자는 정책 정본에서."""
    import time
    st = tmp_path / "adm.json"
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(st))
    pol = {**POL, "mem_min_hold_sec": 30}
    a = sb.admission_now(cm(91), pol, est_gb=0)
    assert a["level"] == "blocked" and a["grade"] == "C" and a["max_parallel"] == 0           # 강화 즉시
    b = sb.admission_now(cm(50), pol, est_gb=0)                                              # 크게 회복해도
    assert b["level"] == "blocked" and "최소 유지" in b["reason"] and b["grade"] == "C"      # 유지 시간 전 = 완화 X
    d = json.loads(st.read_text(encoding="utf-8"))
    d["since"] = time.time() - 31                                                            # 유지 시간 경과
    st.write_text(json.dumps(d), encoding="utf-8")
    c = sb.admission_now(cm(50), pol, est_gb=0)
    assert c["level"] == "normal" and c["grade"] == "S" and c["max_parallel"] >= 1
    e = sb.admission_now(cm(85), pol, est_gb=0)                                              # 다시 강화 = 즉시
    assert e["level"] == "constrained" and e["grade"] == "B"
    assert sb.execution_grade({"level": "unknown", "max_parallel": 2})["grade"] == "A"
    pol0 = {**POL, "mem_min_hold_sec": 0}                                                    # 유지 시간 0 = 종전 히스테리시스만
    sb.admission_now(cm(91), pol0, est_gb=0)
    assert sb.admission_now(cm(50), pol0, est_gb=0)["level"] == "normal"


def test_r375_6468_grade_desc_matches_allowed_parallel():
    """6468f2a4: 등급 설명의 허용량 = 실제 max_parallel (constrained_parallel≥2 정책에서 «단일» 오기 X) · unknown = A."""
    g = sb.execution_grade({"level": "constrained", "max_parallel": 2})
    assert g["grade"] == "B" and "최대 2" in g["desc"] and "단일" not in g["desc"]
    assert "단일" in sb.execution_grade({"level": "constrained", "max_parallel": 1})["desc"]
    u = sb.execution_grade({"level": "unknown", "max_parallel": 1})
    assert u["grade"] == "A" and "측정 불완전" in u["desc"]
    a = sb.memory_admission(cm(85), {**POL, "mem_constrained_parallel": 2}, None, 0)
    assert a["level"] == "constrained" and sb.execution_grade(a)["max_parallel"] == a["max_parallel"]
