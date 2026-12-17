# -*- coding: utf-8 -*-
"""R824 회귀 게이트 병목 분석 (읽기 전용 · pytest 를 실행하지 않는다).

입력: 저장소의 .claude/state/regression-gate.<tree12>.json + (있으면) 이웃 Codex 작업본의 같은 파일.
       이웃 작업본 위치 = 환경 변수 R824_EXTRA_STATE 또는 <저장소 부모>/orch-codex-r375/.claude/state.
출력: 표준 출력으로 JSON 한 덩어리 (파일을 쓰지 않는다).

계산:
  A. 게이트별·실행(pytest 프로세스)별 벽시계·시험 수·일꾼 수·수집/기동·실행 합·종료 뒤 시간
  B. 같은 게이트 안에서 nodeid 가 여러 실행에 중복 계획됐는지
  C. xdist 실행의 일꾼 가동률 = 시험 실행 합 ÷ (일꾼 × 실행 구간 벽시계) 와 꼬리 파일(보고 순서 끝 구간)
  D. 파일별 소요 [추정] — 가동률이 높은 실행의 보고 순서(첫 보고~끝 보고 위치)로 추정 → xdist 3.8.0 loadfile 배치 모의
     (현재 배치 · 소요 긴 파일 먼저 · 가장 긴 파일 분할 · 시험 단위 배분 하한) · 다른 일꾼 수 실측과 대조해 모형 오차를 같이 낸다
  E. 게이트 기록의 느린 시험(--durations 상위 15 · 1초 이상) 합집합
"""
import base64
import glob
import json
import os
import statistics
import sys
import zlib
from collections import Counter, OrderedDict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MAIN_STATE = ROOT / ".claude" / "state"
EXTRA_STATE = Path(os.environ.get("R824_EXTRA_STATE") or (ROOT.parent / "orch-codex-r375" / ".claude" / "state"))
PHASES = (("symbol_first", "바뀐 함수 시험"), ("targeted_first", "영향 시험"), ("rest_phase", "나머지 전체"))


def ts(s):
    try:
        return datetime.fromisoformat(s).timestamp()
    except (TypeError, ValueError):
        return None


def unpack(ev, key):
    """run_events 의 목록 — 풀린 형태(key) 또는 압축 형태(key_packed.z) 둘 다 읽는다."""
    v = ev.get(key)
    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, dict):
        return list(v)
    p = ev.get(key + "_packed")
    if isinstance(p, dict) and p.get("z"):
        raw = zlib.decompress(base64.b64decode(p["z"])).decode("utf-8")
        return [ln.split("\t")[0] for ln in raw.split("\n")] if raw else []
    return None


def load_gates():
    out = []
    for origin, d in (("main", MAIN_STATE), ("codex", EXTRA_STATE)):
        for f in sorted(glob.glob(str(d / "regression-gate.????????????.json")), key=os.path.getmtime):
            try:
                g = json.loads(Path(f).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(g, dict):
                out.append((origin, Path(f).name, g))
    return out


def runs_of(g):
    """[(단계 이름, run_event)] — 단계 증거가 있는 게이트만."""
    rows = []
    for key, label in PHASES:
        ev = (g.get(key) or {}).get("phase_evidence") or {}
        for i, e in enumerate(ev.get("run_events") or []):
            if isinstance(e, dict):
                rows.append((label + (" · 시간 민감 직렬" if i else ""), e))
    return rows


def run_row(label, e):
    st, pl, fin = ts(e.get("started_at")), ts(e.get("planned_at")), ts(e.get("finished_at"))
    planned = unpack(e, "planned_ids")
    w = int(e.get("workers") or 1)
    sess, coll, execs, dur = e.get("session_sec"), e.get("collection_sec"), e.get("test_execution_sec"), e.get("duration_sec")
    startup = round(pl - st, 1) if st and pl else None            # 프로세스 시작 → 계획 확정(직렬 = 수집 끝 · xdist = 첫 일꾼 수집 끝)
    pre = round(startup - coll, 1) if startup is not None and isinstance(coll, (int, float)) else None
    exec_wall = round(fin - pl, 1) if fin and pl else None        # 계획 확정 → 프로세스 끝
    post = None
    if isinstance(sess, (int, float)) and isinstance(dur, (int, float)) and pre is not None:
        post = round(dur - pre - sess, 1)                         # 세션 종료 기록 뒤 ~ 프로세스 끝
    util = None
    if w > 1 and exec_wall and isinstance(execs, (int, float)) and execs > 0:
        util = round(execs / (w * exec_wall), 3)
    return {"phase": label, "workers": w, "tests": len(planned) if planned is not None else None,
            "wall_sec": dur, "session_sec": round(sess, 1) if isinstance(sess, (int, float)) else None,
            "startup_to_plan_sec": startup, "collection_sec": round(coll, 1) if isinstance(coll, (int, float)) else None,
            "pre_session_sec": pre, "post_session_sec": post,
            "test_exec_sum_sec": round(execs, 1) if isinstance(execs, (int, float)) and execs > 0 else None,
            "exec_wall_sec": exec_wall, "utilization": util,
            "idle_worker_sec": round(w * exec_wall - execs, 1) if util else None,
            "reservation_wait_sec": e.get("reservation_wait_sec"), "returncode": e.get("returncode")}


def tail_of(e, k=2):
    """보고 순서 끝에서 서로 다른 파일이 k 개 이하인 구간 — 그 파일들이 꼬리."""
    order = unpack(e, "executed_report_order")
    if not order:
        return None
    files = [x.split("::")[0].split("/")[-1] for x in order]
    seen, n = set(), 0
    for x in reversed(files):
        if x not in seen and len(seen) == k:
            break
        seen.add(x)
        n += 1
    first, last = {}, {}
    for i, x in enumerate(files):
        first.setdefault(x, i)
        last[x] = i
    c = Counter(files)
    longest_span = sorted(c, key=lambda x: -(last[x] - first[x]))[:5]
    return {"reports": len(files), "tail_reports": n, "tail_files": dict(Counter(files[len(files) - n:])),
            "widest_span_files": [{"file": x, "tests": c[x], "first": first[x], "last": last[x]} for x in longest_span]}


def file_estimates(e):
    """보고 순서로 파일별 소요 추정 — 보고가 일정한 빠르기로 온다고 보고 (끝−첫+1) ÷ 빠르기 · 합을 실행 합에 맞춰 보정."""
    order = unpack(e, "executed_report_order")
    st, fin, execs = ts(e.get("planned_at")), ts(e.get("finished_at")), e.get("test_execution_sec")
    if not order or not st or not fin or not execs:
        return None
    files = [x.split("::")[0].split("/")[-1] for x in order]
    rate = len(files) / (fin - st)
    first, last = {}, {}
    for i, x in enumerate(files):
        first.setdefault(x, i)
        last[x] = i
    c = Counter(files)
    raw = {x: (last[x] - first[x] + 1) / rate for x in c}
    scale = execs / sum(raw.values())
    return {"raw_sum": round(sum(raw.values()), 1), "exec_sum": round(execs, 1), "scale": round(scale, 3),
            "files": {x: {"tests": c[x], "sec": raw[x] * scale} for x in c}}


def simulate(files, n, order="count", steal=False):
    """xdist 3.8.0 LoadScopeScheduling(loadfile) 모의: 작업 단위 = 파일 · 대기열 정렬 = 시험 수 내림차순(--loadscope-reorder 기본) ·
    일꾼마다 처음 1단위 · 일꾼의 남은 시험이 2개 이하가 되면 대기열 맨 앞 단위를 더 받음 · 파일 안 시험 시간은 균등하다고 가정.
    order: count(현행) · duration(소요 긴 파일 먼저 · xdist 에 없는 가상 배치) · steal=True 면 시험 단위 배분의 하한만 계산."""
    if steal:
        total = sum(v["sec"] for v in files.values())
        longest_test = max(v["sec"] / v["tests"] for v in files.values())
        return max(total / n, longest_test)
    key = (lambda kv: -kv[1]["tests"]) if order == "count" else (lambda kv: -kv[1]["sec"])
    queue = [[name, v["tests"], v["sec"] / v["tests"]] for name, v in sorted(files.items(), key=key)]
    workers = [{"t": 0.0, "pending": []} for _ in range(min(n, len(queue)))]

    def give(w):
        if queue:
            name, cnt, per = queue.pop(0)
            w["pending"].extend([per] * cnt)

    for w in workers:
        give(w)
    for w in workers:
        if len(w["pending"]) <= 2:
            give(w)
    while True:
        live = [w for w in workers if w["pending"]]
        if not live:
            break
        w = min(live, key=lambda x: x["t"])            # 다음에 시험을 끝낼 일꾼 (각자 직렬이라 시각 순서만 맞으면 됨)
        w["t"] += w["pending"].pop(0)
        if len(w["pending"]) <= 2:
            give(w)
    return max(w["t"] for w in workers)


def split_longest(files, parts):
    name = max(files, key=lambda x: files[x]["sec"])
    v = files[name]
    out = {k: dict(x) for k, x in files.items() if k != name}
    for i in range(parts):
        out[f"{name}#{i + 1}"] = {"tests": max(1, v["tests"] // parts), "sec": v["sec"] / parts}
    return out, name


def main():
    gates = load_gates()
    res = {"inputs": {"main_gate_files": sum(1 for o, _, _ in gates if o == "main"),
                      "codex_gate_files": sum(1 for o, _, _ in gates if o == "codex")}}
    table, dup, tails, slow = [], [], [], {}
    best = None                                            # 파일 추정에 쓸 실행 (xdist · 가동률 최고)
    for origin, name, g in gates:
        for s in ((g.get("parallel") or {}).get("slowest") or []):
            if isinstance(s, dict) and s.get("test") and s.get("phase") == "call":
                cur = slow.setdefault(s["test"], {"max": 0.0, "n": 0, "vals": []})
                cur["max"] = max(cur["max"], float(s["sec"]))
                cur["n"] += 1
                cur["vals"].append(float(s["sec"]))
        rr = runs_of(g)
        if not rr:
            continue
        md, gt, cmp_ = g.get("memory_during") or {}, g.get("gate_timing") or {}, g.get("comparison_timing") or {}
        rows = [run_row(lb, e) for lb, e in rr]
        table.append({"origin": origin, "file": name, "tree": g.get("tree"), "status": g.get("status"),
                      "gate_wall_sec": round(gt["duration_sec"], 1) if gt.get("duration_sec") else None,
                      "pytest_processes": gt.get("pytest_processes"),
                      "preflight_sec": (g.get("preflight_execution") or {}).get("duration_sec"),
                      "baseline_rerun_sec": round(cmp_["total_sec"], 1) if cmp_.get("total_sec") else None,
                      "cpu_avg": md.get("cpu_avg"), "cpu_max": md.get("cpu_max"),
                      "cpu_ge90": f"{md.get('cpu_ge90')}/{md.get('cpu_samples')}",
                      "commit_start_peak_pct": [md.get("start_pct"), md.get("peak_pct")],
                      "mem_used_gb": md.get("used_gb"), "runs": rows,
                      "sum_run_wall_sec": round(sum(r["wall_sec"] or 0 for r in rows), 1)})
        seen = Counter()
        for _, e in rr:
            seen.update(set(unpack(e, "planned_ids") or []))
        dup.append({"file": name, "planned_total": sum(seen.values()), "distinct": len(seen),
                    "in_two_or_more_runs": sum(1 for v in seen.values() if v > 1),
                    "duplicate_ids": sorted(k for k, v in seen.items() if v > 1)[:10]})
        iso = g.get("isolated") or {}
        accounted = sum(r["wall_sec"] or 0 for r in rows) + (cmp_.get("total_sec") or 0) + ((g.get("preflight_execution") or {}).get("duration_sec") or 0)
        table[-1]["symbol_first_files"] = [str(x).split("/")[-1] for x in ((g.get("symbol_first") or {}).get("tests") or [])]
        table[-1]["isolated_wall_sec"] = (iso.get("ended") - iso.get("started")) if iso.get("ended") and iso.get("started") else None
        table[-1]["unaccounted_in_gate_sec"] = round(gt["duration_sec"] - accounted, 1) if gt.get("duration_sec") else None
        for (lb, e), row in zip(rr, rows):
            if row["workers"] > 1:
                t = tail_of(e)
                if t:
                    tails.append({"file": name, "phase": lb, "workers": row["workers"], "utilization": row["utilization"], **t})
                if row["utilization"] and row["tests"] and row["tests"] > 2000 and (best is None or row["utilization"] > best[0]):
                    best = (row["utilization"], name, e, row)
    res["gates"] = table
    res["nodeid_duplicates"] = dup
    res["tails"] = tails

    # 실행 종류별 요약 (단계 증거가 있는 게이트)
    agg = {}
    for g in table:
        for r in g["runs"]:
            k = r["phase"] + (" [직렬]" if r["workers"] == 1 else " [병렬]")
            agg.setdefault(k, []).append(r)
    res["by_phase"] = {k: {"runs": len(v), "wall_median": statistics.median([r["wall_sec"] for r in v if r["wall_sec"]]),
                           "wall_min_max": [min(r["wall_sec"] for r in v if r["wall_sec"]), max(r["wall_sec"] for r in v if r["wall_sec"])],
                           "tests_median": statistics.median([r["tests"] for r in v if r["tests"] is not None] or [0]),
                           "workers": sorted({r["workers"] for r in v}),
                           "startup_median": statistics.median([r["startup_to_plan_sec"] for r in v if r["startup_to_plan_sec"] is not None] or [0]),
                           "post_median": statistics.median([r["post_session_sec"] for r in v if r["post_session_sec"] is not None] or [0])}
                       for k, v in agg.items()}

    # 파일별 추정 + 배치 모의
    if best:
        util, name, e, row = best
        est = file_estimates(e)
        files = est["files"]
        top = sorted(files.items(), key=lambda kv: -kv[1]["sec"])[:20]
        sim = {"source_gate": name, "source_workers": row["workers"], "source_utilization": util,
               "estimate_raw_sum_vs_exec_sum": [est["raw_sum"], est["exec_sum"]],
               "files": len(files), "top20_files": [{"file": k, "tests": v["tests"], "est_sec": round(v["sec"], 1)} for k, v in top]}
        # 모형 검증: 다른 일꾼 수로 돈 같은 규모(나머지 전체) 실행의 실측 실행 구간과 대조 (부하로 시험이 느려진 만큼 합 비율로 보정)
        val = []
        for g in table:
            for r in g["runs"]:
                if r["workers"] > 1 and r["tests"] and r["tests"] > 2000 and r["test_exec_sum_sec"]:
                    k = r["test_exec_sum_sec"] / est["exec_sum"]
                    scaled = {f: {"tests": v["tests"], "sec": v["sec"] * k} for f, v in files.items()}
                    tl = next((t for t in tails if t["file"] == g["file"] and t["reports"] > 2000), None)
                    tail_file = max(tl["tail_files"], key=tl["tail_files"].get) if tl and tl["tail_reports"] >= 20 else None
                    calibrated = None
                    if tail_file and tail_file in scaled:
                        # 꼬리 파일이 처음부터 끝까지 돌았다고 보고(시험 수 상위 단위라 첫 배정) 그 파일 = 실행 구간, 나머지는 남은 합에 맞춤
                        rest_sum = sum(v["sec"] for f, v in scaled.items() if f != tail_file)
                        k2 = (r["test_exec_sum_sec"] - r["exec_wall_sec"]) / rest_sum
                        cal = {f: {"tests": v["tests"], "sec": (r["exec_wall_sec"] if f == tail_file else v["sec"] * k2)} for f, v in scaled.items()}
                        c2, _ = split_longest(cal, 2)
                        c3, _ = split_longest(cal, 3)
                        second = sorted(cal.items(), key=lambda kv: -kv[1]["sec"])[1]
                        calibrated = {"tail_file": tail_file, "sim_current": round(simulate(cal, r["workers"]), 1),
                                      "sim_split_in_2": round(simulate(c2, r["workers"]), 1),
                                      "sim_split_in_3": round(simulate(c3, r["workers"]), 1),
                                      "bound_test_level": round(simulate(cal, r["workers"], steal=True), 1),
                                      "second_longest": [second[0], round(second[1]["sec"], 1)]}
                    s2, lname = split_longest(scaled, 2)
                    s3, _ = split_longest(scaled, 3)
                    cur = simulate(scaled, r["workers"])
                    val.append({"gate": g["file"], "workers": r["workers"], "actual_exec_wall": r["exec_wall_sec"],
                                "sim_current": round(cur, 1),
                                "model_error_pct": round(100 * (cur - r["exec_wall_sec"]) / r["exec_wall_sec"], 1),
                                "sim_longest_first_by_duration": round(simulate(scaled, r["workers"], order="duration"), 1),
                                "sim_split_longest_in_2": round(simulate(s2, r["workers"]), 1),
                                "sim_split_longest_in_3": round(simulate(s3, r["workers"]), 1),
                                "bound_test_level_distribution": round(simulate(scaled, r["workers"], steal=True), 1),
                                "longest_file": lname, "longest_file_sec": round(scaled[lname]["sec"], 1),
                                "ideal_total_over_workers": round(r["test_exec_sum_sec"] / r["workers"], 1),
                                "calibrated": calibrated})
        sim["validation_and_alternatives"] = val
        res["simulation"] = sim
    res["slowest_tests_union_top20"] = [{"test": k, "max_sec": v["max"], "median_sec": round(statistics.median(v["vals"]), 2), "seen_in_gates": v["n"]}
                                         for k, v in sorted(slow.items(), key=lambda kv: -kv[1]["max"])[:20]]
    res["slowest_tests_distinct"] = len(slow)
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
