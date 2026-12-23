# -*- coding: utf-8 -*-
"""R375@711faa90 잔여 «워커별 시간 미측정 및 원시 기록 독립 대조» 측정 (읽기 전용).

입력: .claude/state/regression-gate.*.json 전부 (게이트 실기록 · 쓰지 않음).
1) 원시 기록 독립 대조: run_events 의 planned/executed/outcomes packed(z) 를 직접 풀어
   count·sha256[:16]·중복을 다시 계산해 기록값과 비교 (게이트 코드 미사용 · 직접 구현).
2) 수집 시간: 실행별 collection_sec · workers · 계획 수 → 워커 수 구간별 분포 · 최소제곱 a+b*workers+c*(items/1000).
3) 직렬 격리 재수집: 단계 summary «시간 민감 직렬 격리: X passed, Y deselected» → 직렬 실행이 모은 뒤 버린 수.
출력: JSON(stdout).
사용: python -X utf8 -B 711faa90_collection_all_gates_20261223.py <kit_root>
"""
import base64
import glob
import hashlib
import json
import os
import re
import statistics
import sys
import zlib

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
PHASES = ("symbol_first", "targeted_first", "rest_phase")
RX_SERIAL = re.compile(r"시간 민감 직렬 격리:\s*([^·]*?)\s+in\s+([\d.]+)s")
RX_N = re.compile(r"(\d+)\s+(passed|failed|skipped|deselected|error|errors|xfailed|xpassed)")


def unpack(p):
    raw = zlib.decompress(base64.b64decode(p["z"]))
    rows = raw.decode("utf-8").split("\n") if raw else []
    return raw, rows


def check_packed(p):
    """기록 count·sha 와 직접 계산값 비교. z 없으면 None."""
    if not isinstance(p, dict) or "z" not in p:
        return None
    raw, rows = unpack(p)
    sha = hashlib.sha256(raw).hexdigest()[:16]
    ids = [r.split("\t", 1)[0] for r in rows]
    dup = len(ids) - len(set(ids))
    return {"count_ok": p.get("count") == len(rows), "sha_ok": p.get("sha") == sha,
            "rows": len(rows), "dup": dup, "ids": ids}


def counts(text):
    out = {}
    for n, k in RX_N.findall(text or ""):
        k = "error" if k == "errors" else k
        out[k] = out.get(k, 0) + int(n)
    return out


def lstsq3(rows):
    """y = a + b*x1 + c*x2 정규방정식 (3x3 가우스 소거)."""
    n = len(rows)
    if n < 4:
        return None
    X = [(1.0, x1, x2) for x1, x2, _ in rows]
    Y = [y for _, _, y in rows]
    A = [[sum(X[k][i] * X[k][j] for k in range(n)) for j in range(3)] for i in range(3)]
    B = [sum(X[k][i] * Y[k] for k in range(n)) for i in range(3)]
    M = [A[i] + [B[i]] for i in range(3)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-12:
            return None
        M[c], M[piv] = M[piv], M[c]
        for r in range(3):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [M[r][j] - f * M[c][j] for j in range(4)]
    coef = [M[i][3] / M[i][i] for i in range(3)]
    pred = [coef[0] + coef[1] * x1 + coef[2] * x2 for x1, x2, _ in rows]
    my = sum(Y) / n
    ss_res = sum((y - p) ** 2 for y, p in zip(Y, pred))
    ss_tot = sum((y - my) ** 2 for y in Y) or 1e-12
    return {"a_sec": round(coef[0], 3), "b_sec_per_worker": round(coef[1], 3),
            "c_sec_per_1000_items": round(coef[2], 3), "r2": round(1 - ss_res / ss_tot, 3), "n": n}


def q(vals):
    if not vals:
        return None
    s = sorted(vals)
    return {"n": len(s), "min": round(s[0], 3), "p50": round(statistics.median(s), 3),
            "p90": round(s[min(len(s) - 1, int(len(s) * 0.9))], 3), "max": round(s[-1], 3),
            "sum": round(sum(s), 3)}


files = sorted(glob.glob(os.path.join(ROOT, ".claude", "state", "regression-gate.*.json")))
runs, serial, integrity, skipped = [], [], {"checked": 0, "count_bad": [], "sha_bad": [], "dup": [],
                                             "exec_ne_plan": [], "stage_sum_bad": []}, []
for f in files:
    try:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError) as e:
        skipped.append({"file": os.path.basename(f), "why": type(e).__name__})
        continue
    if not isinstance(d, dict):
        skipped.append({"file": os.path.basename(f), "why": "not dict"})
        continue
    g = os.path.basename(f)
    for ph in PHASES:
        p = d.get(ph)
        if not isinstance(p, dict):
            continue
        pe = p.get("phase_evidence") or {}
        evs = pe.get("run_events") or []
        plan_sum = 0
        has_serial = "시간 민감 직렬 격리:" in (p.get("summary") or "")
        evs = [e for e in evs if isinstance(e, dict)]
        for i, e in enumerate(evs):
            pp = e.get("planned_ids_packed")
            # 직렬 격리 실행 = 요약에 직렬 부분이 있을 때 마지막 실행 (옛 형식 main 은 packed 가 아니라 목록 → 위치로 판정)
            kind = "serial" if has_serial and len(evs) >= 2 and i == len(evs) - 1 else "main"
            if isinstance(pp, dict):
                n = pp.get("count")
                c = check_packed(pp)
                ce = check_packed(e.get("executed_ids_packed"))
                if c is not None:
                    integrity["checked"] += 1
                    tag = f"{g}:{ph}:{i}"
                    if not c["count_ok"]:
                        integrity["count_bad"].append(tag)
                    if not c["sha_ok"]:
                        integrity["sha_bad"].append(tag)
                    if c["dup"]:
                        integrity["dup"].append([tag, c["dup"]])
                    if ce is not None and set(ce["ids"]) != set(c["ids"]) and e.get("state") == "completed" \
                            and e.get("coverage_complete"):
                        integrity["exec_ne_plan"].append(tag)
            else:
                lst = e.get("planned_ids")
                n = len(lst) if isinstance(lst, list) else None
            plan_sum += n or 0
            runs.append({"gate": g, "at": d.get("at"), "phase": ph, "i": i, "kind": kind,
                         "role": e.get("attempt_role"), "workers": e.get("workers"), "items": n,
                         "collection_sec": e.get("collection_sec"), "session_sec": e.get("session_sec"),
                         "duration_sec": e.get("duration_sec"), "state": e.get("state")})
        stage_plan = (pe.get("planned_ids_packed") or {}).get("count")
        if evs and isinstance(stage_plan, int) and pe.get("coverage_complete") and plan_sum != stage_plan:
            roles = [e.get("attempt_role") for e in evs if isinstance(e, dict)]
            if all(r == "primary" for r in roles):
                integrity["stage_sum_bad"].append([f"{g}:{ph}", stage_plan, plan_sum])
        m = RX_SERIAL.search(p.get("summary") or "")
        if m:
            cnt = counts(m.group(1))
            ser_ev = [r for r in runs if r["gate"] == g and r["phase"] == ph and r["kind"] == "serial"]
            serial.append({"gate": g, "phase": ph, "executed": sum(v for k, v in cnt.items() if k != "deselected"),
                           "deselected": cnt.get("deselected", 0), "summary_sec": float(m.group(2)),
                           "collection_sec": ser_ev[-1]["collection_sec"] if ser_ev else None})

for k in ("count_bad", "sha_bad", "dup", "exec_ne_plan", "stage_sum_bad"):
    integrity[k + "_n"] = len(integrity[k])

main = [r for r in runs if r["kind"] == "main" and isinstance(r["collection_sec"], (int, float))
        and isinstance(r["workers"], int) and isinstance(r["items"], int) and r["items"] > 0]
by_w = {}
for r in main:
    b = "1" if r["workers"] == 1 else ("2-4" if r["workers"] <= 4 else ("5-7" if r["workers"] <= 7 else "8+"))
    by_w.setdefault(b, []).append(r)
bucket = {b: {"collection_sec": q([r["collection_sec"] for r in v]), "items": q([r["items"] for r in v]),
              "sec_per_1000_items": q([r["collection_sec"] / r["items"] * 1000 for r in v])}
          for b, v in sorted(by_w.items())}
fit_all = lstsq3([(r["workers"], r["items"] / 1000, r["collection_sec"]) for r in main])
ser = [s for s in serial if isinstance(s["collection_sec"], (int, float))]
tot_c = sum(s["executed"] + s["deselected"] for s in ser)
out = {
    "source_files": len(files), "skipped_files": skipped, "run_events": len(runs),
    "main_runs_with_collection": len(main),
    "serial_runs": len([r for r in runs if r["kind"] == "serial"]),
    "integrity": {k: v for k, v in integrity.items() if not isinstance(v, list) or len(v) <= 30},
    "integrity_lists_truncated": {k: v[:30] for k, v in integrity.items() if isinstance(v, list) and len(v) > 30},
    "main_collection_by_workers": bucket,
    "main_collection_fit": fit_all,
    "serial_recollect": {
        "stages": len(ser), "collected_total": tot_c, "executed_total": sum(s["executed"] for s in ser),
        "deselected_total": sum(s["deselected"] for s in ser),
        "deselected_ratio": round(sum(s["deselected"] for s in ser) / tot_c, 4) if tot_c else None,
        "collection_sec": q([s["collection_sec"] for s in ser]),
        "collection_sec_share_of_stage_collection": None,
    },
    "gate116_854770d08f77": [r for r in runs if r["gate"] == "regression-gate.854770d08f77.json"],
}
# 직렬 수집이 단계 전체 수집에서 차지하는 비율 (같은 단계의 main+serial collection_sec)
num = den = 0.0
for s in ser:
    rr = [r for r in runs if r["gate"] == s["gate"] and r["phase"] == s["phase"]
          and isinstance(r["collection_sec"], (int, float))]
    allr = [r for r in runs if r["gate"] == s["gate"] and r["phase"] == s["phase"]]
    if len(rr) != len(allr) or not any(r["kind"] == "main" for r in rr):
        continue    # 주 실행 수집 시간이 비어 있는 단계(12-22 이전 xdist)는 비율 분모에서 제외 (편향 방지)
    s["paired"] = True
    tot = sum(r["collection_sec"] for r in rr)
    if tot > 0:
        num += s["collection_sec"]
        den += tot
out["serial_recollect"]["collection_sec_share_of_stage_collection"] = round(num / den, 4) if den else None
out["serial_recollect"]["paired_stages"] = sum(1 for s in ser if s.get("paired"))
out["serial_recollect"]["serial_collection_sec_sum"] = round(num, 3)
out["serial_recollect"]["stage_collection_sec_sum"] = round(den, 3)
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
