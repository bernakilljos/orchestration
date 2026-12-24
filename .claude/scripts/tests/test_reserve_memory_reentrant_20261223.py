"""12-23 실행 증명(b522fc18) 발견: reserve_memory 가 예약 장부(_MemBook · _ADM_THREAD_LOCK 획득) 안에서 admission_now 를 부르고
admission_now 도 같은 스레드 잠금을 다시 잡아 재진입 불가 Lock 에서 자기 자신을 기다림 → pytest 밖(기록 경로 있음)에서 멈춤
(단일 스레드 rc 124 재현 · run_dag 경로). 두 곳이 잡는 파일 잠금은 서로 다른 파일 → 스레드 잠금을 재진입 가능(RLock)으로.
자식 프로세스는 PYTEST_CURRENT_TEST 를 지워 실제 운영과 같은 «기록 경로 있음» 분기를 탄다 · 시험 root·admission 기록은 임시 폴더."""
import json
import os
import subprocess
import sys
from pathlib import Path

LIB = Path(os.environ.get("ORCH_TEST_RS_LIB") or Path(__file__).resolve().parents[1] / "lib").resolve()

CHILD = r"""
import sys, json
sys.path.insert(0, sys.argv[1])
import repair_sandbox as rs
r = rs.reserve_memory(1, "t-reentrant", est_gb=0.1)
print("RESULT " + json.dumps({"keys": sorted(r.keys()) if isinstance(r, dict) else str(type(r))}))
"""


def test_reserve_memory_does_not_self_deadlock(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "REPAIR_SANDBOX"))}
    env.update({"REPAIR_SANDBOX_ROOT": str(tmp_path / "sb"), "ORCH_MEM_ADMISSION_STATE": str(tmp_path / "adm.json")})
    try:
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", CHILD, str(LIB)], env=env, cwd=str(tmp_path),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    except subprocess.TimeoutExpired:
        raise AssertionError("reserve_memory 가 40초 안에 돌아오지 않음 (자기 잠금)")
    assert r.returncode == 0, r.stderr[-800:]
    assert "RESULT " in r.stdout, r.stdout[-400:] + r.stderr[-400:]


# ── R375 b522fc18 검토 잔여 (reviews/R375.md:5513) — pytest 밖 분기(히스테리시스 기록 + 예약 장부 둘 다 켜짐)에서
#    단일 왕복 · 스레드 동시 예약 · 프로세스 간 상한 · 손상 장부. 모든 자식은 PYTEST_* 를 지우고 임시 폴더만 쓴다.
#    잠금 순서(정본 = repair_sandbox._ADM_THREAD_LOCK 주석): 스레드 잠금 → 예약 장부 파일 잠금 → 히스테리시스 기록 파일 잠금.
POL = {"min_commit_free_gb": 2, "max_commit_percent": 90, "mem_constrained_percent": 80, "min_phys_free_gb": 1,
       "mem_resume_percent": 75, "agent_max_parallel": 3, "mem_constrained_parallel": 1, "estimate_margin": 1.2,
       "agent_est_gb": 1.0}
FULL = {"measured": True, "percent": 50.0, "free_gb": 4.5, "phys_free_gb": 8.0, "used_gb": 20.0, "limit_gb": 25.0}
CAP = 2                                    # (4.5 − 2) ÷ (1.0 × 1.2) = 2 — 장부를 공유하는 전체가 넘으면 안 되는 수
LIMIT = 40

CHILD2 = r"""
import sys, json, threading
sys.path.insert(0, sys.argv[1])
import repair_sandbox as rs
mode, pol, cm, out = sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4]), sys.argv[5]
def emit(d):
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f)
    import os
    os.replace(out + ".tmp", out)
if mode == "roundtrip":
    a = rs.reserve_memory(3, "one", pol=pol, cm=cm)
    b = rs.reserve_memory(3, "two", pol=pol, cm=cm)            # 같은 프로세스 두 번째 = 자기 예약만큼 줄어야 함
    ok = rs.release_memory(a["granted"] + b["granted"])
    emit({"a": len(a["granted"]), "b": len(b["granted"]), "book": a["book"], "written": a["state_written"], "released": ok,
          "paths": [str(rs._admission_state_path()), str(rs._mem_reservation_path())]})
elif mode == "threads":
    got, errs = [], []
    def w(i):
        try:
            got.append(len(rs.reserve_memory(2, "th%d" % i, pol=pol, cm=cm)["granted"]))
        except Exception as e:
            errs.append(repr(e))
    ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    emit({"got": got, "errs": errs})
elif mode == "hold":
    a = rs.reserve_memory(3, "proc", pol=pol, cm=cm)
    emit({"n": len(a["granted"]), "book": a["book"]})
    sys.stdin.read()                                            # 부모가 닫을 때까지 예약을 쥔 채 살아 있음
elif mode == "corrupt":
    a = rs.reserve_memory(2, "opt", pol=pol, cm=cm)
    e = rs.reserve_memory(1, "fix", essential=True, pol=pol, cm=cm)
    emit({"opt": a["granted"], "opt_book": a["book"], "ess": e["granted"], "ess_book": e["book"]})
"""


def _env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "REPAIR_SANDBOX"))}
    env.update({"REPAIR_SANDBOX_ROOT": str(tmp_path / "sb"), "ORCH_MEM_ADMISSION_STATE": str(tmp_path / "adm.json"),
                "ORCH_MEM_RESERVATIONS": str(tmp_path / "book.json")})
    return env


def _spawn(tmp_path, mode, name):
    out = tmp_path / f"{name}.out.json"
    p = subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", CHILD2, str(LIB), mode, json.dumps(POL), json.dumps(FULL),
                          str(out)], env=_env(tmp_path), cwd=str(tmp_path), stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return p, out


def _wait_out(procs_outs, limit=LIMIT):
    """자식들의 결과 파일을 기한 안에 기다림 — 못 받으면 전부 종료시키고 실패 (자기 잠금 = 결과 없음)."""
    import time
    end = time.time() + limit
    try:
        while time.time() < end:
            if all(o.exists() for _, o in procs_outs):
                return [json.loads(o.read_text(encoding="utf-8")) for _, o in procs_outs]
            dead = [p for p, o in procs_outs if p.poll() is not None and not o.exists()]
            if dead:
                raise AssertionError("자식이 결과 없이 끝남: " + dead[0].stderr.read().decode("utf-8", "replace")[-600:])
            time.sleep(0.1)
        raise AssertionError(f"reserve_memory 가 {limit}초 안에 돌아오지 않음 (자기 잠금)")
    except AssertionError:
        for p, _ in procs_outs:
            p.kill()
        raise


def _finish(procs_outs):
    for p, _ in procs_outs:
        try:
            p.stdin.close()
        except OSError:
            pass
    for p, _ in procs_outs:
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stderr.close()


def test_b522_roundtrip_outside_pytest_writes_both_files(tmp_path):
    po = [_spawn(tmp_path, "roundtrip", "r")]
    try:
        d = _wait_out(po)[0]
    finally:
        _finish(po)
    assert d["paths"] == [str(tmp_path / "adm.json"), str(tmp_path / "book.json")]        # 두 기록이 다 켜진 운영 분기
    assert d["a"] == CAP and d["b"] == 0 and d["book"] == "active" and d["written"] is True and d["released"] is True
    assert json.loads((tmp_path / "book.json").read_text(encoding="utf-8"))["reservations"] == {}
    assert json.loads((tmp_path / "adm.json").read_text(encoding="utf-8"))["level"] in ("normal", "constrained", "blocked")


def test_b522_threads_same_process_total_within_capacity(tmp_path):
    po = [_spawn(tmp_path, "threads", "t")]
    try:
        d = _wait_out(po)[0]
    finally:
        _finish(po)
    assert d["errs"] == [] and len(d["got"]) == 4
    assert 1 <= sum(d["got"]) <= CAP, d                              # 4 스레드 × 2개 요청 → 합계는 용량 이하
    json.loads((tmp_path / "book.json").read_text(encoding="utf-8"))  # 장부 손상 없음


def test_b522_cross_process_total_within_capacity(tmp_path):
    po = [_spawn(tmp_path, "hold", f"h{i}") for i in range(3)]
    try:
        ds = _wait_out(po)
        book = json.loads((tmp_path / "book.json").read_text(encoding="utf-8"))["reservations"]
        assert 1 <= sum(d["n"] for d in ds) <= CAP, ds               # 3 프로세스가 동시에 3개씩 요청 → 합계는 용량 이하
        assert len(book) == sum(d["n"] for d in ds)                  # 장부 = 실제 허가 수 (유실·중복 없음)
    finally:
        _finish(po)


def test_b522_corrupt_book_returns_without_hang_and_is_preserved(tmp_path):
    (tmp_path / "book.json").write_text("{broken", encoding="utf-8")
    po = [_spawn(tmp_path, "corrupt", "c")]
    try:
        d = _wait_out(po)[0]
    finally:
        _finish(po)
    assert d["opt"] == [] and d["opt_book"] == "failed"              # 선택 작업 = 예약 없이 시작 X
    assert len(d["ess"]) == 1 and d["ess"][0].startswith("unbooked-")  # 필수 복구 = 장부 밖 1개
    assert (tmp_path / "book.json").read_text(encoding="utf-8") == "{broken"   # 손상 원문 보존 (덮어쓰지 않음)
