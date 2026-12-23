"""R375 b522fc181f818b59 잔여 — 메모리 admission 상태 전이·경계·동시 예약 실행 증거 (2026-12-23).

실행: python -B .ai-collab/evidence/R375/b522fc18_state_transition_20261223.py
- 운영 상태 파일에 쓰지 않는다: ORCH_MEM_ADMISSION_STATE · ORCH_MEM_RESERVATIONS 를 임시 폴더로 지정 (환경 변수 경로 우선 · repair_sandbox._admission_state_path/_mem_reservation_path).
- 입력 측정값(cm)은 [예시] 합성값 · 판정은 설치된 실제 함수(repair_sandbox.memory_admission/admission_now/reserve_memory) 그대로 실행.
- 정책은 실제 .claude/config/sandbox-policy.json (읽기만).
- 감사 훅(sys.addaudithook)으로 이 프로세스의 운영 state 폴더 쓰기 열기를 전부 기록 → 0 건이어야 함.
"""
import json
import math
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = (ROOT / ".claude" / "state").resolve()
OUT = Path(__file__).with_suffix("")
TMP = Path(tempfile.mkdtemp(prefix="b522fc18_"))
os.environ["ORCH_MEM_ADMISSION_STATE"] = str(TMP / "adm.json")
os.environ["ORCH_MEM_RESERVATIONS"] = str(TMP / "resv.json")
os.environ.pop("PYTEST_CURRENT_TEST", None)

op_writes = []


def _audit(ev, args):
    if ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        mode = str(args[1] or "") if len(args) > 1 else ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        wr = any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND))
        if wr:
            try:
                p = Path(os.fsdecode(args[0])).resolve()
                if str(p).lower().startswith(str(STATE).lower()):
                    op_writes.append(str(p))
            except Exception:
                pass


sys.addaudithook(_audit)
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

POL = rs._policy()
T = rs.admission_thresholds(POL)


def cm(pct, phys_pct, free=8.0, phys_free=3.0, total=15.7, limit=24.0, ts=None):
    d = {"measured": True, "percent": pct, "free_gb": free, "phys_free_gb": phys_free, "phys_percent": phys_pct,
         "phys_total_gb": total, "limit_gb": limit, "used_gb": round(limit - free, 2)}
    if ts is not None:
        d["ts"] = ts
    return d


def brief(a):
    return {"level": a.get("level"), "max_parallel": a.get("max_parallel"), "grade": a.get("grade"),
            "prior": a.get("prior"), "state_written": a.get("state_written"), "reason": a.get("reason")}


res = {"thresholds": {k: T[k] for k in ("constrained_pct", "block_pct", "resume_pct", "gap", "min_hold_sec",
                                         "max_parallel", "constrained_parallel", "min_free_gb", "min_phys_free_gb",
                                         "task_est_gb", "margin")},
       "ram_table_multiagent": (POL.get("agent_counts_by_memory") or {}).get("multiagent")}

# 1) 실제 현재 측정 (실측 · 판정만 · 상태 기록은 임시 경로)
real = rs.commit_memory()
res["real_now"] = {"commit": {k: real.get(k) for k in ("measured", "percent", "free_gb", "limit_gb", "phys_percent",
                                                        "phys_free_gb", "phys_total_gb")},
                   "admission": brief(rs.memory_admission(real, POL))}

# 2) 경계 스윕 — 물리 RAM 69~81% (commit 71.3% 고정) · commit 74~91% (물리 60% 고정)
res["sweep_phys"] = [{"phys_pct": p, **{k: v for k, v in brief(rs.memory_admission(cm(71.3, p), POL)).items()
                                       if k in ("level", "max_parallel")}}
                     for p in [69.0, 69.9, 70.0, 70.1, 74.9, 75.0, 75.1, 79.9, 80.0, 80.1, 81.0]]
res["sweep_commit"] = [{"commit_pct": p, **{k: v for k, v in brief(rs.memory_admission(cm(p, 60.0), POL)).items()
                                           if k in ("level", "max_parallel")}}
                       for p in [74.9, 75.0, 79.9, 80.0, 84.9, 85.0, 85.1, 89.9, 90.0, 90.1, 91.0]]
# 71.3/80 사례 (eef8804a 재생과 같은 입력 모양 · 이번엔 단계·사유만 다시 확인)
res["case_71_3_80"] = brief(rs.memory_admission(cm(71.3, 80.0), POL))

# 3) 측정 이상 — stale·NaN·필드 누락 (unknown/blocked 경로)
now = time.time()
res["measure_invalid"] = {
    "stale_ts_120s": brief(rs.memory_admission(cm(60.0, 60.0, ts=now - 120), POL)),
    "nan_percent": brief(rs.memory_admission(cm(float("nan"), 60.0), POL)),
    "nan_phys_percent": brief(rs.memory_admission(cm(60.0, float("nan")), POL)),
    "missing_free_but_commit_95": brief(rs.memory_admission({"measured": True, "percent": 95.0, "phys_free_gb": 3.0}, POL)),
    "not_measured": brief(rs.memory_admission({"measured": False}, POL)),
}

# 4) 시간 순 상태 전이 (admission_now · 직전 단계 = 임시 상태 파일 · 경과 시간은 상태 파일 since 를 과거로 옮겨 재현)
adm_path = Path(os.environ["ORCH_MEM_ADMISSION_STATE"])


def age_state(sec):
    st = json.loads(adm_path.read_text(encoding="utf-8"))
    st["since"] = float(st["since"]) - sec
    st["ts"] = float(st["ts"])
    adm_path.write_text(json.dumps(st), encoding="utf-8")


seq = []


def step(label, c, age=0):
    if age:
        age_state(age)
    a = rs.admission_now(c, POL)
    st = json.loads(adm_path.read_text(encoding="utf-8")) if adm_path.exists() else None
    seq.append({"step": label, "input": {"commit_pct": c.get("percent"), "phys_pct": c.get("phys_percent")},
                **brief(a), "state_level_after": (st or {}).get("level")})


step("t0 정상", cm(60.0, 55.0))
step("t1 commit 92% → 즉시 강화", cm(92.0, 55.0))
step("t2 86% (blocked 해제선 85% 위 · 히스테리시스)", cm(86.0, 55.0), age=120)
step("t3 84% (해제선 아래 · 최소 유지 경과 120초)", cm(84.0, 55.0), age=120)
step("t4 70% 즉시 (constrained 들어선 지 0초 · 최소 유지 60초 미충족)", cm(70.0, 55.0))
step("t5 70% · 30초 경과", cm(70.0, 55.0), age=30)
step("t6 70% · 61초 경과 → normal", cm(70.0, 55.0), age=31)
step("t7 물리 80% (RAM 표 0 구간) → 즉시 blocked", cm(70.0, 80.0))
step("t8 물리 70% · 0초 (blocked 최소 유지)", cm(70.0, 70.0))
step("t9 물리 70% · 61초 경과", cm(70.0, 70.0), age=61)
res["transitions"] = seq

# 5) 예약 장부 (reserve_memory) — 별도 프로세스 · 30초 제한 (12-23 실행에서 무한 대기 관측 → 결함 재현으로 기록)
#    A = 히스테리시스 기록 경로 + 장부 경로 둘 다 있음 (pytest 밖 기본 동작과 같은 분기)
#    B = 장부 경로만 (기존 시험 test_r375j 와 같은 조건: ORCH_MEM_ADMISSION_STATE 해제 + PYTEST_CURRENT_TEST)
import subprocess  # noqa: E402

PROBE = r"""
import sys, time, json, threading
sys.path.insert(0, sys.argv[1]); import repair_sandbox as rs
cm = {'measured': True, 'percent': 60.0, 'free_gb': 5.6, 'phys_free_gb': 8.0, 'phys_percent': 55.0, 'phys_total_gb': 15.7}
out, lk = [], threading.Lock()
def w(i):
    r = rs.reserve_memory(2, owner='b522fc18-probe-%d' % i, cm=dict(cm, ts=time.time()))
    with lk: out.append({'owner': i, 'granted': len(r.get('granted') or []), 'book': r.get('book'), 'level': r.get('level')})
ths = [threading.Thread(target=w, args=(i,)) for i in range(int(sys.argv[2]))]
[t.start() for t in ths]; [t.join() for t in ths]
print(json.dumps(out))
"""


def probe(label, env_extra, n):
    d = Path(tempfile.mkdtemp(prefix=f"b522_{label}_", dir=TMP))
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_MEM_ADMISSION_STATE", "ORCH_MEM_RESERVATIONS",
                                                             "PYTEST_CURRENT_TEST")}
    env.update({k: v.replace("{d}", str(d)) for k, v in env_extra.items()})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, "-B", "-c", PROBE, str(ROOT / ".claude" / "scripts" / "lib"), str(n)],
                           env=env, capture_output=True, text=True, timeout=30)
        rc, so = p.returncode, p.stdout.strip()[-2000:]
    except subprocess.TimeoutExpired:
        rc, so = "timeout", ""
    return {"label": label, "env": env_extra, "threads": n, "rc": rc, "sec": round(time.time() - t0, 2),
            "stdout": so, "files": sorted(x.name for x in d.iterdir())}


cap = int(min((5.6 - T["min_free_gb"]) / (T["task_est_gb"] * T["margin"]),
              (8.0 - T["min_phys_free_gb"]) / (T["task_est_gb"] * T["margin"])))
res["reserve_probe"] = {
    "capacity_by_formula": cap,
    "A_both_paths_1thread": probe("A1", {"ORCH_MEM_ADMISSION_STATE": "{d}/adm.json", "ORCH_MEM_RESERVATIONS": "{d}/resv.json"}, 1),
    "A_default_temp_root_1thread": probe("A2", {"REPAIR_SANDBOX_ROOT": "{d}"}, 1),
    "B_book_only_like_tests_4threads": probe("B4", {"ORCH_MEM_RESERVATIONS": "{d}/resv.json", "PYTEST_CURRENT_TEST": "probe"}, 4),
}
b = res["reserve_probe"]["B_book_only_like_tests_4threads"]
try:
    bg = json.loads(b["stdout"])
    b["total_granted"] = sum(x["granted"] for x in bg)
    b["ok_le_capacity"] = b["total_granted"] <= cap
except Exception:
    b["total_granted"], b["ok_le_capacity"] = None, False
res["operational_state_writes"] = sorted(set(op_writes))
res["tmp"] = str(TMP)

# 판정 요약
tr = {s["step"].split()[0]: s["level"] for s in seq}
checks = {
    "71.3/80 = blocked (RAM 표 0 구간)": res["case_71_3_80"]["level"] == "blocked",
    "강화 즉시 (t1 blocked)": tr["t1"] == "blocked",
    "blocked 히스테리시스 (t2 86% 유지)": tr["t2"] == "blocked",
    "해제선 아래 완화 (t3 → constrained)": tr["t3"] == "constrained",
    "최소 유지 미충족 시 유지 (t4·t5 constrained)": tr["t4"] == "constrained" and tr["t5"] == "constrained",
    "최소 유지 충족 후 완화 (t6 normal)": tr["t6"] == "normal",
    "물리 80% 즉시 blocked (t7)": tr["t7"] == "blocked",
    "blocked 최소 유지 (t8 blocked)": tr["t8"] == "blocked",
    "61초 뒤 완화 (t9 != blocked)": tr["t9"] != "blocked",
    "stale 측정 = unknown": res["measure_invalid"]["stale_ts_120s"]["level"] == "unknown",
    "NaN commit = unknown/blocked (normal 아님)": res["measure_invalid"]["nan_percent"]["level"] in ("unknown", "blocked"),
    "부분 측정 commit 95% = blocked": res["measure_invalid"]["missing_free_but_commit_95"]["level"] == "blocked",
    "장부만(시험 조건) 동시 예약 총량 ≤ 공식 용량": bool(b.get("ok_le_capacity")),
    "기록 경로+장부(pytest 밖) 예약이 30초 안에 반환": res["reserve_probe"]["A_both_paths_1thread"]["rc"] == 0,
    "기본 경로(임시 root) 예약이 30초 안에 반환": res["reserve_probe"]["A_default_temp_root_1thread"]["rc"] == 0,
    "운영 state 쓰기 0": not res["operational_state_writes"],
}
res["checks"] = checks
res["all_pass"] = all(checks.values())
OUT.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=2,
                                               default=lambda o: None if isinstance(o, float) and math.isnan(o) else str(o)),
                                    encoding="utf-8")
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)
print("all_pass", res["all_pass"], "tmp", TMP)
