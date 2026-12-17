# -*- coding: utf-8 -*-
"""R375 T10 — 개발이 멈추거나 느려진 시간의 원인 분리 (읽기 전용 집계).

입력(읽기만): .claude/state/regression-gate.*.json · .claude/logs/{gate-reuse.log,regression-gate-history.jsonl,
trace-events.jsonl,ai-collab-timeline.jsonl,ai-collab-wait-gaps.jsonl,stop-gate-loop.log} · .ai-collab/state.json ·
.claude/state/request-ledger.json · orca.db(임시 사본만 조회 후 삭제).
출력: 표준 출력 JSON 1개 (파일을 쓰지 않는다). 시험 실행·git 변경·프로세스 조작 없음.
사용: python -X utf8 R375_wait_causes_20261217.py [--from 2026-12-10] [--to 2026-12-18]
기록에 없는 값은 None(UNKNOWN) 으로 두고 0 으로 바꾸지 않는다.
"""
import collections
import datetime
import glob
import json
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
KST = datetime.timezone(datetime.timedelta(hours=9))
IDLE_GAP_SEC = 1800          # 도구 호출·요청 기록이 30분 넘게 없으면 «정지 구간» 으로 센다 (집계 기준 · 판정 아님)
MATCH_SEC = 120              # 실행 로그와 결과 파일을 같은 실행으로 묶는 시각 허용 오차


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _day(s):
    y, m, d = (int(x) for x in s.split("-"))
    return datetime.datetime(y, m, d, tzinfo=KST).timestamp()


T0 = _day(_arg("--from", "2026-12-10"))
T1 = min(_day(_arg("--to", "2026-12-18")), time.time())


def kst(t):
    return datetime.datetime.fromtimestamp(t, KST).strftime("%m-%d %H:%M") if t else None


def iso(s):
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def jl(rel):
    out = []
    try:
        with open(REPO / rel, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        return None
    return out


def jf(rel):
    try:
        return json.loads((REPO / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def hrs(sec):
    return round(sec / 3600, 2)


def ids(v):
    out = []
    for x in v or []:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            out.append(str(x.get("nodeid") or x.get("test") or x.get("id") or json.dumps(x, ensure_ascii=False)[:80]))
        else:
            out.append(str(x))
    return [re.sub(r"\s.*$", "", i.replace("\\", "/")) for i in out]


def in_secs(text):
    return sum(float(x) for x in re.findall(r" in ([0-9.]+)s", str(text or "")))


# ---------------------------------------------------------------- 1. 게이트 결과 파일 (트리마다 마지막 실행만 남음)
gates = []
for p in glob.glob(str(REPO / ".claude" / "state" / "regression-gate.*.json")):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        continue
    if not isinstance(d, dict) or not (T0 <= d.get("at", 0) < T1):
        continue
    isoinfo = d.get("isolated") or {}
    wall = isoinfo["ended"] - isoinfo["started"] if isoinfo.get("ended") and isoinfo.get("started") else None
    mw = (d.get("memory_wait") or {}).get("waited_sec")
    reason = str(d.get("reason") or "")
    st = d.get("status")
    if st == "blocked":
        cause = "blocked:timeout" if "시간 초과" in reason else "blocked:full_only" if "전체 실행에서만" in reason else "blocked:other"
    else:
        cause = st
    fails = sorted(set(ids(d.get("new_failures")) + ids(d.get("full_only_failures")) + ids(d.get("rerun_failures"))
                       + ids(d.get("failures"))))
    tf, rp = d.get("targeted_first") or {}, d.get("rest_phase") or {}
    gates.append({
        "at": d["at"], "tree": d.get("tree", "")[:12], "code_tree": d.get("code_tree") or "", "status": st, "cause": cause,
        "wall": wall, "mem_wait": mw, "test_main": in_secs(d.get("summary")) or None,
        "test_rerun": in_secs(d.get("rerun_summary")) + in_secs(d.get("baseline_summary")),
        "tf": tf.get("sec"), "rp": rp.get("sec"), "full": d.get("full"), "fails": fails,
        "missing": d.get("missing") or [], "env_fp": d.get("env_fp"),
        "shadow": (d.get("reuse_shadow") or {}).get("status"),
        "shadow_reusable": (d.get("reuse_shadow") or {}).get("reusable"),
        "node_complete": (d.get("node_sets") or {}).get("complete"),
        "cpu_ge90": (d.get("memory_during") or {}).get("cpu_ge90"), "cpu_samples": (d.get("memory_during") or {}).get("cpu_samples"),
    })
gates.sort(key=lambda g: g["at"])
heavy = [g for g in gates if g["wall"] and g["wall"] >= 300]
by_cause = collections.defaultdict(lambda: {"n": 0, "wall": 0, "wall_unknown": 0})
for g in gates:
    b = by_cause[g["cause"]]
    b["n"] += 1
    if g["wall"] is None:
        b["wall_unknown"] += 1
    else:
        b["wall"] += g["wall"]
total_wall = sum(g["wall"] or 0 for g in gates)
pass_wall = sum(g["wall"] or 0 for g in gates if g["status"] == "pass")
fail_wall = total_wall - pass_wall

# ---------------------------------------------------------------- 2. 실행 로그 (트리 재실행 포함 전체 실행 수)
runs = [e for e in (jl(".claude/logs/gate-reuse.log") or []) if T0 <= e.get("at", 0) < T1]
hist = [e for e in (jl(".claude/logs/regression-gate-history.jsonl") or []) if T0 - 60 <= e.get("at", 0) < T1]
run_rows = []
for e in runs:
    if e.get("event") != "run":
        continue
    t12 = str(e.get("tree", ""))[:12]
    g = next((x for x in gates if x["tree"] == t12 and abs(x["at"] - e["at"]) <= MATCH_SEC), None)
    h = next((x for x in hist if str(x.get("tree", ""))[:12] == t12 and abs(x.get("at", 0) - e["at"]) <= MATCH_SEC), None)
    wall = g["wall"] if g and g["wall"] is not None else (h.get("sec_all") or h.get("sec")) if h else None
    run_rows.append({"at": e["at"], "tree": t12, "wall": wall, "status": g["status"] if g else h.get("status") if h else None,
                     "src": "결과파일" if g and g["wall"] is not None else "이력" if h else None})
seen_tree, same_tree = {}, []
for r in run_rows:
    if r["tree"] in seen_tree:
        same_tree.append({"tree": r["tree"], "at": kst(r["at"]), "wall": r["wall"], "status": r["status"],
                          "prev_status": seen_tree[r["tree"]]["status"], "prev_wall": seen_tree[r["tree"]]["wall"]})
    seen_tree[r["tree"]] = r
# 문서만 다른 트리: 코드 지문(code_tree)이 앞선 게이트와 같고 트리만 다름
seen_code, same_code = {}, []
for g in gates:
    c = g["code_tree"]
    if c and c in seen_code and seen_code[c]["tree"] != g["tree"]:
        p = seen_code[c]
        same_code.append({"tree": g["tree"], "at": kst(g["at"]), "wall": g["wall"], "status": g["status"],
                          "prev_tree": p["tree"], "prev_status": p["status"], "gap_sec": g["at"] - p["at"],
                          "reusable_by_rule": bool(p["status"] == "pass" and g["at"] - p["at"] <= 6 * 3600 and p["env_fp"] == g["env_fp"])})
    if c:
        seen_code[c] = g

# ---------------------------------------------------------------- 3. 반복 실패 (같은 시험 · 같은 원인)
fail_gates = collections.defaultdict(list)
for g in gates:
    for f in g["fails"]:
        fail_gates[f].append(g)
repeat = {f: gs for f, gs in fail_gates.items() if len(gs) >= 2}
repeat_trees = {g["tree"] for gs in repeat.values() for g in gs}
repeat_cost = sum(g["wall"] or 0 for g in gates if g["tree"] in repeat_trees)
top_repeat = sorted(({"test": f.split("/")[-1][:110], "gates": len(gs), "wall_sum": sum(g["wall"] or 0 for g in gs),
                      "causes": dict(collections.Counter(g["cause"] for g in gs)),
                      "first": kst(gs[0]["at"]), "last": kst(gs[-1]["at"])} for f, gs in repeat.items()),
                    key=lambda r: (-r["gates"], -r["wall_sum"]))
missing_groups = collections.Counter()
for g in gates:
    if g["status"] == "incomplete_staging":
        for m in g["missing"]:
            missing_groups[re.sub(r"\s*\(.*$", "", str(m))] += 1

# ---------------------------------------------------------------- 4. 시간 분해
with_wall = [g for g in gates if g["wall"] is not None]
mem_wait = sum(g["mem_wait"] or 0 for g in with_wall)
test_main = sum(g["test_main"] or 0 for g in with_wall)
test_rerun = sum(g["test_rerun"] or 0 for g in with_wall)
other = total_wall - mem_wait - test_main - test_rerun
tf_vals = [g["tf"] for g in gates if g["tf"]]
tf_med = statistics.median(tf_vals) if tf_vals else None
phase = [g for g in gates if g["status"] == "pass" and g["tf"] and g["rp"]]
rest_ratio = (sum(g["rp"] for g in phase) / sum(g["wall"] for g in phase)) if phase else None
pass_heavy = [g for g in heavy if g["status"] == "pass"]
full_forced = [g for g in pass_heavy if g["full"]]
reg = [g for g in gates if g["status"] == "regression" and g["wall"]]
reg_no_tf = [g for g in reg if not g["tf"]]
full_reason = collections.defaultdict(lambda: [0, 0])
by_day = collections.defaultdict(lambda: {"gates": 0, "wall": 0, "non_pass_wall": 0})
for g in heavy:
    f = g["full"]
    m = re.search(r"\((.*?)\)", f) if isinstance(f, str) and "기반 변경" in f else None
    k = m.group(1) if m else re.sub(r" 를 .*", "", f) if isinstance(f, str) else "기록 없음"
    full_reason[k][0] += 1
    full_reason[k][1] += g["wall"]
    d = by_day[kst(g["at"])[:5]]
    d["gates"] += 1
    d["wall"] += g["wall"]
    d["non_pass_wall"] += 0 if g["status"] == "pass" else g["wall"]
upper = {
    "U1_same_tree_after_pass_sec": sum(r["wall"] or 0 for r in same_tree if r["prev_status"] == "pass"),
    "U1_doc_only_tree_reusable_sec": sum(r["wall"] or 0 for r in same_code if r["reusable_by_rule"]),
    "U2_regression_n": len(reg), "U2_regression_wall_sec": sum(g["wall"] for g in reg),
    "U2_fail_fast_saving_sec_est": round(sum(max(0, g["wall"] - tf_med) for g in reg_no_tf)) if tf_med else None,
    "U2_basis": {"regression_without_impact_first_n": len(reg_no_tf), "impact_first_median_sec": tf_med, "impact_first_samples": len(tf_vals)},
    "U3_blocked_full_only_sec": by_cause["blocked:full_only"]["wall"], "U3_blocked_full_only_n": by_cause["blocked:full_only"]["n"],
    "U3_timeout_sec": by_cause["blocked:timeout"]["wall"], "U3_timeout_n": by_cause["blocked:timeout"]["n"],
    "U4_rest_phase_measured_sec": sum(g["rp"] for g in phase), "U4_rest_phase_samples": len(phase),
    "U4_rest_ratio_of_wall": round(rest_ratio, 3) if rest_ratio else None,
    "U4_pass_heavy_n": len(pass_heavy), "U4_pass_heavy_wall_sec": sum(g["wall"] for g in pass_heavy),
    "U4_theoretical_saving_sec_est": round(rest_ratio * sum(g["wall"] for g in pass_heavy)) if rest_ratio else None,
    "U4_full_forced_n": len(full_forced), "U4_full_field_unrecorded_n": len([g for g in pass_heavy if g["full"] is None]),
    "U4_under_current_rule_sec_est": round(rest_ratio * sum(g["wall"] for g in pass_heavy if g["full"] is False or g["full"] == "")) if rest_ratio else None,
    "shadow_status": dict(collections.Counter(str(g["shadow"]) for g in gates)),
    "node_sets_complete_n": len([g for g in gates if g["node_complete"]]),
}

# ---------------------------------------------------------------- 5. 정지 구간 (trace: 도구 호출·요청 시작 시각)
ev, req_status, tool_block = [], collections.Counter(), collections.Counter()
try:
    with open(REPO / ".claude" / "logs" / "trace-events.jsonl", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            ts = e.get("ts") or 0
            if not (T0 <= ts < T1):
                continue
            k = e.get("kind")
            if k == "tool":
                ev.append((ts, "tool", e.get("step")))
                if e.get("status") != "success":
                    tool_block[e.get("status")] += 1
            elif k == "request":
                req_status[e.get("status")] += 1
                if e.get("status") == "start":
                    ev.append((ts, "request", e.get("step")))
    trace_ok = True
except OSError:
    trace_ok = False
ev.sort()
gate_iv = [(g["at"], g["at"] + g["wall"]) for g in heavy]


def overlap(a, b):
    return sum(max(0, min(b, e) - max(a, s)) for s, e in gate_iv)


gaps = []
for (t_a, _k, _s), (t_b, k_b, s_b) in zip(ev, ev[1:]):
    if t_b - t_a >= IDLE_GAP_SEC:
        gaps.append({"from": kst(t_a), "to": kst(t_b), "sec": round(t_b - t_a), "gate_overlap_sec": round(overlap(t_a, t_b)),
                     "ended_by": "사용자 요청" if k_b == "request" else "도구 호출(자체 재개·알림)", "next": s_b})
# 이 PC trace 에 기록이 없어도 다른 PC·다른 작업본에서 일한 구간은 정지가 아니다 → 그 구간의 커밋 수로 구분 (git log 읽기 전용)
try:
    _cts = sorted(int(x) for x in subprocess.run(
        ["git", "log", "--all", "--since=%d" % int(T0), "--format=%ct"], cwd=str(REPO), capture_output=True, text=True,
        timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split())
except (OSError, subprocess.SubprocessError, ValueError):
    _cts = None
for x, (pair) in zip(gaps, [(a[0], b[0]) for a, b in zip(ev, ev[1:]) if b[0] - a[0] >= IDLE_GAP_SEC]):
    x["commits_in_gap"] = len([c for c in _cts if pair[0] + 300 < c < pair[1] - 300]) if _cts is not None else None
worked_elsewhere = [x for x in gaps if (x["commits_in_gap"] or 0) >= 3]
gaps = [x for x in gaps if x not in worked_elsewhere]
gap_total = sum(x["sec"] for x in gaps)
gap_user = [x for x in gaps if x["ended_by"] == "사용자 요청"]
gap_ge4h = [x for x in gaps if x["sec"] >= 4 * 3600]
gate_dev = {"gates": len(heavy), "wall": sum(g["wall"] for g in heavy), "no_edit_n": 0, "no_edit_wall": 0, "no_tool_n": 0, "no_tool_wall": 0}
for g in heavy:
    inside = [x for x in ev if g["at"] + 60 <= x[0] <= g["at"] + g["wall"] and x[1] == "tool"]
    if not any(x[2] in ("Edit", "Write") for x in inside):
        gate_dev["no_edit_n"] += 1
        gate_dev["no_edit_wall"] += g["wall"]
    if not inside:
        gate_dev["no_tool_n"] += 1
        gate_dev["no_tool_wall"] += g["wall"]
loop_log = collections.Counter()
try:
    for line in (REPO / ".claude" / "logs" / "stop-gate-loop.log").read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\[(\d{4}-\d\d-\d\dT[\d:]+)\] (.+?) · session=\S+ · (.+)$", line)
        if m and T0 <= (iso(m.group(1) + "+09:00") or 0) < T1:
            what = m.group(3)
            kind = ("미착수 종료(후보 남음)" if "미착수 종료" in what else "정상 대기(미전달 문서만)" if "정상 대기" in what
                    else "UNKNOWN(목록 읽기 실패)" if "UNKNOWN" in what else "같은 미완료 3회 차단 뒤 통과")
            loop_log[m.group(2) + " / " + kind] += 1
except OSError:
    loop_log = None

# ---------------------------------------------------------------- 6. claim · 예약 · 보고/ACK
st = jf(".ai-collab/state.json") or {}
now = T1
done = set(st.get("review_items_done") or {})


def is_open(cid):
    key = str(cid).partition("@")[2]
    return not any(key and (key.startswith(d) or d.startswith(key)) for d in done)


def ages(mapping, at_of=lambda v: v):
    rows = []
    for cid, v in (mapping or {}).items():
        t = iso(at_of(v))
        if t:
            rows.append({"id": str(cid)[-16:], "age_h": hrs(now - t), "open": is_open(cid)})
    return rows


def age_sum(rows, only_open=True):
    r = [x for x in rows if x["open"] or not only_open]
    return {"n": len(r), "ge24h": len([x for x in r if x["age_h"] >= 24]), "ge72h": len([x for x in r if x["age_h"] >= 72]),
            "max_h": max([x["age_h"] for x in r], default=None), "sum_h": round(sum(x["age_h"] for x in r), 1)}


claims = ages(st.get("claims"))
owners = ages(st.get("claim_owner"), lambda v: v.get("at") if isinstance(v, dict) else None)
resv = ages(st.get("reservations"))
inflight = []
for path, v in (st.get("inflight") or {}).items():
    if isinstance(v, dict) and iso(v.get("first") or v.get("at")):
        inflight.append({"path": path.split("/")[-1], "attempts": v.get("n"), "age_h": hrs(now - iso(v.get("first") or v.get("at"))),
                         "last_h": hrs(now - iso(v.get("at")))})
replans = [r for r in st.get("replan_history") or [] if T0 <= (iso(r.get("at")) or 0) < T1]
stuck = [{"at": kst(iso(r["at"])), "reason": r.get("reason")} for r in replans if "고착" in str(r.get("reason"))]
tl = [e for e in (jl(".claude/logs/ai-collab-timeline.jsonl") or []) if T0 <= (iso(e.get("at")) or 0) < T1]
gen, pushed = {}, {}
for e in tl:
    rb = e.get("report_blob")
    if e.get("step") == "report-generated" and rb:
        gen.setdefault(rb, iso(e["at"]))
    elif e.get("step") == "report-pushed" and rb:
        pushed.setdefault(rb, iso(e["at"]))
push_delay = [pushed[b] - gen[b] for b in gen if b in pushed and pushed[b] >= gen[b]]
unpushed = [b for b in gen if b not in pushed]
last = {s: max((iso(e["at"]) for e in tl if e.get("step") == s), default=None)
        for s in ("delivered", "report-generated", "report-pushed", "exit", "rewait")}
rewait = [e.get("gap_sec") or 0 for e in tl if e.get("step") == "rewait"]
wg = [e for e in (jl(".claude/logs/ai-collab-wait-gaps.jsonl") or []) if T0 <= (iso(e.get("restart_at")) or 0) < T1]
ack = (st.get("acked") or {}).get(".ai-collab/reviews/R375.md") or {}
cur = (st.get("inflight") or {}).get(".ai-collab/reviews/R375.md") or {}
report = {
    "generated_blobs": len(gen), "pushed_blobs": len([b for b in gen if b in pushed]), "unpushed_blobs": len(unpushed),
    "push_delay_sec": {"n": len(push_delay), "median": round(statistics.median(push_delay)) if push_delay else None,
                       "max": round(max(push_delay)) if push_delay else None, "sum": round(sum(push_delay))},
    "unpushed_oldest_age_h": hrs(now - min(gen[b] for b in unpushed)) if unpushed else None,
    "last_event_kst": {k: kst(v) for k, v in last.items()},
    "hours_since_last_delivered": hrs(now - last["delivered"]) if last["delivered"] else None,
    "last_poll_hit_age_h": hrs(now - iso(st.get("last_poll_hit"))) if iso(st.get("last_poll_hit")) else None,
    "rewait": {"n": len(rewait), "sum_sec": round(sum(rewait)), "max_sec": round(max(rewait)) if rewait else None},
    "watcher_gaps": {"n": len(wg), "sum_sec": round(sum(e.get("gap_sec") or 0 for e in wg)),
                     "max_sec": round(max([e.get("gap_sec") or 0 for e in wg], default=0))},
    "review_ack": {"acked_blob": str(ack.get("blob"))[:12], "acked_at": kst(iso(ack.get("at"))), "current_blob": str(cur.get("blob"))[:12],
                   "current_first": kst(iso(cur.get("first") or cur.get("at"))),
                   "unacked_h": hrs(now - iso(cur.get("first") or cur.get("at"))) if cur and cur.get("blob") != ack.get("blob") else 0},
    "inflight_attempts_ge5": len([x for x in inflight if (x["attempts"] or 0) >= 5]),
    "inflight_attempts_ge5_max_age_h": max([x["age_h"] for x in inflight if (x["attempts"] or 0) >= 5], default=None),
}

# ---------------------------------------------------------------- 7. 원장 · orca.db 사본
led = (jf(".claude/state/request-ledger.json") or {}).get("requests") or []
lw = [r for r in led if T0 <= float(r.get("ts_epoch") or iso(str(r.get("ts")) + "+09:00") or 0) < T1]
ledger = {"n": len(lw), "status": dict(collections.Counter(r.get("status") for r in lw)),
          "verification": dict(collections.Counter(str(r.get("verification")) for r in lw))}
orca = None
tmp = tempfile.mkdtemp(prefix="r375_t10_")
try:
    src = sqlite3.connect((REPO / ".claude" / "state" / "orca.db").as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(os.path.join(tmp, "orca_copy.db"))
    src.backup(dst)
    src.close()
    lo = datetime.datetime.fromtimestamp(T0, KST).strftime("%Y-%m-%d")
    cur_db = dst.cursor()
    orca = {"recurrence_events_by_rule": cur_db.execute(
        "select rule_id, count(*) from recurrence_events where substr(detected_at,1,10) >= ? group by 1 order by 2 desc limit 8", (lo,)).fetchall(),
        "self_heal_events": cur_db.execute("select status, count(*) from self_heal_events where substr(created_at,1,10) >= ? group by 1", (lo,)).fetchall()}
    dst.close()
except (sqlite3.Error, OSError) as exc:
    orca = {"error": type(exc).__name__}
finally:
    shutil.rmtree(tmp, ignore_errors=True)

out = {
    "window_kst": [kst(T0), kst(T1)],
    "samples": {"gate_result_files": len(gates), "gate_with_wall": len(with_wall), "gate_run_log": len(run_rows),
                "gate_run_log_wall_unknown": len([r for r in run_rows if r["wall"] is None]), "history_rows": len(hist),
                "trace_events": len(ev) if trace_ok else None, "timeline_rows": len(tl), "ledger_requests": len(lw)},
    "q1_repeat_failures": {
        "failing_gates": len([g for g in gates if g["status"] != "pass"]), "distinct_failing_tests": len(fail_gates),
        "tests_failing_in_2plus_gates": len(repeat), "gates_hit_by_repeat": len(repeat_trees), "repeat_cost_sec": repeat_cost,
        "top": top_repeat[:12], "incomplete_staging_by_missing_file": dict(missing_groups),
        "by_cause": {k: v for k, v in sorted(by_cause.items(), key=lambda kv: -kv[1]["wall"])},
        "same_tree_reruns": same_tree},
    "q2_stall": {
        "idle_gap_threshold_sec": IDLE_GAP_SEC, "idle_gaps_n": len(gaps), "idle_gaps_h": hrs(gap_total),
        "idle_gaps_ended_by_user_n": len(gap_user), "idle_gaps_ended_by_user_h": hrs(sum(x["sec"] for x in gap_user)),
        "idle_gaps_gate_overlap_h": hrs(sum(x["gate_overlap_sec"] for x in gaps)),
        "idle_gaps_ge4h_n": len(gap_ge4h), "idle_gaps_ge4h_h": hrs(sum(x["sec"] for x in gap_ge4h)),
        "excluded_worked_elsewhere": worked_elsewhere,
        "idle_gaps_top": sorted(gaps, key=lambda x: -x["sec"])[:12],
        "candidate_stuck_hours_sum": sum(int(m.group(1)) for r in stuck for m in [re.search(r"(\d+)시간", r["reason"] or "")] if m),
        "candidate_stuck_replans": stuck, "replans_in_window": len(replans),
        "runnable_now": len(st.get("runnable") or []), "next_candidate": st.get("next_candidate"),
        "gate_time_dev_activity": gate_dev, "stop_gate_loop_log": dict(loop_log) if loop_log is not None else None,
        "request_status": dict(req_status), "tool_non_success": dict(tool_block),
        "claims_open": age_sum(claims), "claims_all": age_sum(claims, False), "claim_owner": age_sum(owners, False),
        "claim_owner_rows": owners, "reservations_open": age_sum(resv), "report_ack": report},
    "q3_gate_time": {
        "total_wall_sec": total_wall, "pass_wall_sec": pass_wall, "non_pass_wall_sec": fail_wall,
        "memory_wait_sec": mem_wait, "memory_wait_gates": len([g for g in with_wall if g["mem_wait"]]),
        "busy_events": len([e for e in runs if e.get("event") == "busy"]),
        "test_main_sec": round(test_main), "test_rerun_baseline_sec": round(test_rerun), "other_overhead_sec": round(other),
        "same_tree_rerun_n": len(same_tree), "same_tree_rerun_sec": sum(r["wall"] or 0 for r in same_tree),
        "doc_only_tree_n": len(same_code), "doc_only_tree_sec": sum(r["wall"] or 0 for r in same_code), "doc_only_tree_rows": same_code,
        "heavy_by_day": dict(sorted(by_day.items())),
        "full_forced_reasons": sorted(([k, v[0], v[1]] for k, v in full_reason.items()), key=lambda r: -r[2])[:12],
        "cpu_saturated_share": round(sum(g["cpu_ge90"] or 0 for g in gates) / max(1, sum(g["cpu_samples"] or 0 for g in gates)), 3),
        "upper_bounds": upper},
    "ledger": ledger, "orca_copy": orca,
}
json.dump(out, sys.stdout, ensure_ascii=False, indent=1, default=str)
