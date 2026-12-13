"""R375 4f1cfd1e — 최근 24시간 실제 작업 시간·호출·토큰·자원·완료 건수 (기존 계측만 · 읽기 전용).

입력 (모두 읽기만):
  - Claude Code 세션 jsonl: claude_env.config_dirs() 의 projects/<프로젝트 경로 영숫자 외 '-'>/**/*.jsonl (하위 에이전트 포함)
  - .claude/logs/prompt-dispatch.log  (`[ISO+0900] total=NNNms 훅=ms ...`)
  - .claude/logs/tool-dispatch.log    (`[ISO+0900] pre|post <Tool> total=NNms ...`)
  - .claude/logs/hook-resource.jsonl  (훅별 [wall_ms, cpu_ms] · peak_rss_mb)
  - .claude/logs/regression-gate-history.jsonl (회귀 게이트 sec · cpu_avg · 메모리 peak_pct)
  - .claude/state/request-ledger.json (원장 전체)
  - git log (로컬 · 읽기 전용)
출력: 같은 폴더 4f1cfd1e_24h_time_result.json / .md (집계 수치만)

원칙: wall(시간 구간 합집합)과 task(개별 소요 합)를 따로 · 미측정은 미측정 · 비율은 같은 분모가 분명할 때만.
"""
from __future__ import annotations

import bisect
import glob
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
from claude_env import config_dirs  # noqa: E402

KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
START = NOW - timedelta(hours=24)
REF_COMMIT = "05fee056"
IDLE_GAP_SEC = 300          # 활동 구간: 같은 파일 연속 이벤트 간격이 이 값 이하일 때만 이어 붙임
MODEL_GAP_CAP_SEC = 1800    # 모델 응답 시간으로 인정하는 상한 (넘으면 제외하고 개수만 기록)
MIN_N = 10                  # 전/후 비교 판정 최소 표본


# ---------- 공통 ----------
def parse_iso(s):
    if not s:
        return None
    try:
        s = s.strip().replace("Z", "+00:00")
        if re.search(r"[+-]\d{4}$", s):
            s = s[:-2] + ":" + s[-2:]
        d = datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=KST)
        return d.astimezone(KST)
    except ValueError:
        return None


def in_win(d):
    return d is not None and START <= d <= NOW


def pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def dist(vals):
    if not vals:
        return {"n": 0, "p50": None, "p95": None, "max": None, "sum": None}
    return {"n": len(vals), "p50": pct(vals, 50), "p95": pct(vals, 95),
            "max": round(max(vals), 1), "sum": round(sum(vals), 1)}


def union_sec(intervals):
    iv = sorted((a, b) for a, b in intervals if b >= a)
    tot, cur_a, cur_b = 0.0, None, None
    for a, b in iv:
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                tot += (cur_b - cur_a).total_seconds()
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        tot += (cur_b - cur_a).total_seconds()
    return round(tot, 1)


def compare(before, after, key="p50"):
    """같은 로그·같은 PC·같은 24시간 창 안 관측 비교 (작업량은 통제 안 됨)."""
    b, a = before.get(key), after.get(key)
    nb, na = before.get("n", 0), after.get("n", 0)
    out = {"before_n": nb, "after_n": na, f"before_{key}": b, f"after_{key}": a}
    if nb < MIN_N or na < MIN_N or not b:
        out["verdict"] = f"판정 보류 (n<{MIN_N})"
    else:
        r = a / b
        out["ratio_after_over_before"] = round(r, 2)
        out["verdict"] = "개선" if r < 0.9 else ("악화" if r > 1.1 else "차이 10% 이내")
    return out


# ---------- ① ② 세션 jsonl ----------
def project_dirs():
    enc = re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))
    out = []
    for cd in config_dirs():
        p = Path(cd) / "projects" / enc
        if p.is_dir():
            out.append(p)
    return out


DEV = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ANA = {"Read", "Grep", "Glob", "WebFetch", "WebSearch", "ToolSearch"}
WAIT_TOOLS = {"Monitor", "TaskOutput", "TaskStop"}
REPORT_PATH = re.compile(r"[\\/](\.ai-collab|docs)[\\/]|_result\.(md|json)$|SubagentHandback")


def classify(name, inp):
    inp = inp or {}
    if name in DEV:
        fp = str(inp.get("file_path", ""))
        return "보고(문서·증거 작성)" if REPORT_PATH.search(fp) else "개발(Edit/Write)"
    if name in ANA:
        return "분석(Read/Grep/Glob)"
    if name in WAIT_TOOLS:
        return "대기(Monitor 등)"
    if name == "SubagentHandback":
        return "보고(문서·증거 작성)"
    if name in ("Agent", "Task"):
        return "위임(Agent)"
    if name in ("Bash", "PowerShell"):
        c = str(inp.get("command", ""))
        if inp.get("run_in_background"):
            return "대기(백그라운드 시작)"
        if re.search(r"regression[-_]gate|pytest", c):
            return "회귀(regression-gate/pytest)"
        if "ai-collab-report" in c:
            return "협업(ai-collab-report)"
        if "request-ledger" in c:
            return "원장(request-ledger)"
        if re.search(r"(^|\s)(sleep|wait|timeout)\s", c) or "Start-Sleep" in c:
            return "대기(sleep/wait)"
        return "셸 기타(Bash)"
    if name.startswith("mcp__"):
        return "MCP"
    return "기타 도구"


def bg_kind(c):
    if re.search(r"regression[-_]gate|pytest", c):
        return "회귀"
    if "ai-collab" in c:
        return "협업"
    return "기타"


def norm_cmd(c):
    return re.sub(r"\s+", " ", c.strip())


def cmd_label(c, with_hash=True, n=2):
    """명령 원문 대신 프로그램 이름 n개 + 해시 (경로·인자 노출 X)."""
    full = c
    c = re.sub(r"^\s*cd\s+\S+\s*(&&|;)\s*", "", c)
    c = re.sub(r"^(\s*[A-Z_][A-Z0-9_]*=\S*\s+)+", "", c)   # 앞쪽 환경 변수 대입
    toks = []
    skip_next = False
    for t in re.split(r"\s+", c.strip()):
        t = t.strip("'\"")
        if skip_next:
            skip_next = False
            continue
        if t in ("-X", "-m", "-c") and toks:
            skip_next = t == "-X"
            continue
        if not t or t.startswith("-") or "=" in t:
            continue
        if "/" in t or "\\" in t:
            t = re.split(r"[\\/]", t.rstrip("\\/"))[-1]
        t = re.sub(r"[^A-Za-z0-9._-]", "", t)[:40]
        # 데이터 파일명·인자 노출 방지: 첫 토큰 = 실행 파일 형태만 · 둘째 = 스크립트 파일 또는 소문자 하위 명령만
        script = re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*\.(py|sh|ps1|bat|cmd|js|exe)", t or "")
        if not toks:
            ok = bool(script or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", t or ""))
        elif toks[0].lower() in ("python", "python3", "py", "bash", "sh", "node", "powershell", "pwsh"):
            ok = bool(script)
        else:
            ok = bool(re.fullmatch(r"[a-z][a-z-]{1,19}", t or ""))
            if not ok:
                break
        if ok:
            toks.append(t)
        if len(toks) == n:
            break
    lab = " ".join(toks) or "?"
    return lab + (" #" + hashlib.sha1(full.encode("utf-8")).hexdigest()[:8] if with_hash else "")


def scan_jsonl():
    files = []
    for pd in project_dirs():
        for f in glob.glob(str(pd / "**" / "*.jsonl"), recursive=True):
            try:
                if datetime.fromtimestamp(os.path.getmtime(f), KST) >= START:
                    files.append(f)
            except OSError:
                pass
    msgs = {}            # message.id -> usage 정보 (스트리밍으로 여러 줄 → 마지막 줄)
    tool_uses = {}       # tool_use_id -> (ts, name, input, file)
    tool_results = {}    # tool_use_id -> ts
    notif = {}           # background tool_use_id -> 완료 알림 ts (최초)
    model_times = []     # (ts_end, sec)
    model_excluded = 0
    active = []
    human_prompts = 0
    sub_files = 0
    for f in files:
        is_sub = (os.sep + "subagents" + os.sep) in f or "/subagents/" in f
        sub_files += is_sub
        sid = Path(f).stem if not is_sub else Path(f).parent.parent.name
        last_ts = None
        last_user_ts = None
        msg_first_input = {}
        try:
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                ts = parse_iso(o.get("timestamp"))
                if ts is None:
                    continue
                typ = o.get("type")
                if typ in ("user", "assistant", "queue-operation", "attachment", "system"):
                    if in_win(ts) and last_ts is not None and in_win(last_ts):
                        if 0 <= (ts - last_ts).total_seconds() <= IDLE_GAP_SEC:
                            active.append((last_ts, ts))
                    last_ts = ts
                raw = line
                if "<tool-use-id>" in raw and typ in ("queue-operation", "user", "attachment"):
                    for tid in re.findall(r"<tool-use-id>(toolu_[A-Za-z0-9_]+)</tool-use-id>", raw):
                        notif.setdefault(tid, ts)
                if typ == "user":
                    c = (o.get("message") or {}).get("content")
                    if isinstance(c, list):
                        for b in c:
                            if isinstance(b, dict) and b.get("type") == "tool_result":
                                tool_results.setdefault(b.get("tool_use_id"), ts)
                    elif isinstance(c, str) and not o.get("isMeta") and not is_sub and in_win(ts):
                        if not c.lstrip().startswith("<"):
                            human_prompts += 1
                    last_user_ts = ts
                elif typ == "assistant":
                    m = o.get("message") or {}
                    mid = m.get("id") or o.get("uuid")
                    u = m.get("usage") or {}
                    msgs[mid] = {"ts": ts, "sid": sid, "sub": is_sub, "model": m.get("model"),
                                 "in": u.get("input_tokens", 0) or 0,
                                 "out": u.get("output_tokens", 0) or 0,
                                 "cc": u.get("cache_creation_input_tokens", 0) or 0,
                                 "cr": u.get("cache_read_input_tokens", 0) or 0}
                    if mid not in msg_first_input:
                        msg_first_input[mid] = last_user_ts
                    for b in m.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            tool_uses.setdefault(b.get("id"), (ts, b.get("name", "?"), b.get("input") or {}, sid))
        # 모델 응답 시간: 직전 user 이벤트 → 같은 message 마지막 줄
        for mid, st in msg_first_input.items():
            mm = msgs.get(mid)
            if not mm or st is None or not in_win(mm["ts"]):
                continue
            sec = (mm["ts"] - st).total_seconds()
            if 0 <= sec <= MODEL_GAP_CAP_SEC:
                model_times.append((mm["ts"], sec))
            elif sec > MODEL_GAP_CAP_SEC:
                model_excluded += 1
    return {"files": len(files), "sub_files": sub_files, "msgs": msgs, "uses": tool_uses,
            "results": tool_results, "notif": notif, "model": model_times,
            "model_excluded": model_excluded, "active": active, "human_prompts": human_prompts}


def token_summary(msgs, ref):
    tot = Counter()
    by_sess = defaultdict(Counter)
    by_hour = defaultdict(Counter)
    by_model = Counter()
    per_msg = {"before": [], "after": []}
    n = 0
    for mid, m in msgs.items():
        if not in_win(m["ts"]):
            continue
        n += 1
        keys = {"input": m["in"], "output": m["out"], "cache_creation": m["cc"], "cache_read": m["cr"]}
        tot.update(keys)
        tot["messages"] += 1
        s = ("sub:" if m["sub"] else "main:") + str(m["sid"])[:8]
        by_sess[s].update(keys)
        by_sess[s]["messages"] += 1
        by_hour[m["ts"].strftime("%m-%d %H")].update(keys)
        by_model[m.get("model") or "?"] += 1
        side = "after" if ref and m["ts"] >= ref else "before"
        per_msg[side].append(m["out"])
    tot["all_tokens"] = tot["input"] + tot["output"] + tot["cache_creation"] + tot["cache_read"]
    return {
        "source": "세션 jsonl assistant message.usage (message.id 중복 제거)",
        "n_messages": n,
        "total": dict(tot),
        "by_session": {k: dict(v) for k, v in sorted(by_sess.items(), key=lambda kv: -kv[1]["output"])},
        "by_hour_kst": {k: dict(v) for k, v in sorted(by_hour.items())},
        "by_model_messages": dict(by_model),
        "output_per_message_before_after": compare(dist(per_msg["before"]), dist(per_msg["after"])),
    }


def tool_summary(j, ref):
    uses, results, notif = j["uses"], j["results"], j["notif"]
    per_cat = defaultdict(lambda: {"iv": [], "dur": [], "dur_b": [], "dur_a": []})
    call_count = Counter()
    unmatched = Counter()
    cmd_counter = Counter()
    cmd_dur = defaultdict(float)
    cmd_label_map = {}
    bg = defaultdict(lambda: {"iv": [], "dur": []})
    bg_unfinished = 0
    fg_iv = []
    shell_prog = defaultdict(lambda: {"iv": [], "dur": []})
    long_calls = 0
    for tid, (ts, name, inp, sid) in uses.items():
        if not in_win(ts):
            continue
        cat = classify(name, inp)
        call_count[cat] += 1
        rts = results.get(tid)
        if rts is None or rts < ts:
            unmatched[cat] += 1
            continue
        sec = (rts - ts).total_seconds()
        pc = per_cat[cat]
        pc["iv"].append((ts, rts))
        pc["dur"].append(sec)
        (pc["dur_a"] if ref and ts >= ref else pc["dur_b"]).append(sec)
        fg_iv.append((ts, rts))
        if name in ("Bash", "PowerShell"):
            c = norm_cmd(str(inp.get("command", "")))
            if cat == "셸 기타(Bash)" and c:
                pg = cmd_label(c, with_hash=False)
                shell_prog[pg]["iv"].append((ts, rts))
                shell_prog[pg]["dur"].append(sec)
            if sec >= 590:
                long_calls += 1
            if c:
                cmd_counter[c] += 1
                cmd_dur[c] += sec
                cmd_label_map[c] = cmd_label(c)
            if inp.get("run_in_background"):
                end = notif.get(tid)
                k = bg_kind(c)
                if end and end >= ts:
                    bg[k]["iv"].append((ts, end))
                    bg[k]["dur"].append((end - ts).total_seconds())
                else:
                    bg_unfinished += 1
    cats = {}
    for cat in sorted(call_count, key=lambda c: -sum(per_cat[c]["dur"]) if c in per_cat else 0):
        pc = per_cat.get(cat, {"iv": [], "dur": [], "dur_b": [], "dur_a": []})
        d = dist(pc["dur"])
        cats[cat] = {"calls": call_count[cat], "matched_n": d["n"], "unmatched_n": unmatched[cat],
                     "wall_sec": union_sec(pc["iv"]), "task_sec": d["sum"],
                     "p50_sec": d["p50"], "p95_sec": d["p95"], "max_sec": d["max"],
                     "before_after_p50": compare(dist(pc["dur_b"]), dist(pc["dur_a"]))}
    bgs = {}
    all_bg = []
    for k, v in bg.items():
        d = dist(v["dur"])
        all_bg += v["iv"]
        bgs[k] = {"n": d["n"], "wall_sec": union_sec(v["iv"]), "task_sec": d["sum"],
                  "p50_sec": d["p50"], "max_sec": d["max"]}
    dups = []
    for c, n in cmd_counter.most_common():
        if n < 2:
            break
        dups.append({"label": cmd_label_map[c], "count": n, "task_sec": round(cmd_dur[c], 1),
                     "repeat_extra_sec": round(cmd_dur[c] * (n - 1) / n, 1)})
    dups.sort(key=lambda x: (-x["count"], -x["task_sec"]))
    progs = []
    for pg, v in shell_prog.items():
        d = dist(v["dur"])
        progs.append({"program": pg, "n": d["n"], "wall_sec": union_sec(v["iv"]), "task_sec": d["sum"],
                      "p50_sec": d["p50"], "max_sec": d["max"]})
    progs.sort(key=lambda x: -(x["task_sec"] or 0))
    return {
        "shell_other_by_program_top": progs[:10],
        "shell_calls_ge_590s": long_calls,
        "source": "세션 jsonl tool_use ↔ tool_result 시각 차 (백그라운드는 task-notification 시각)",
        "categories": cats,
        "foreground_all": {"calls": sum(call_count.values()), "wall_sec": union_sec(fg_iv),
                           "task_sec": round(sum(sum(v["dur"]) for v in per_cat.values()), 1)},
        "background_runs": {"by_kind": bgs, "wall_sec": union_sec(all_bg), "unfinished_or_no_notice": bg_unfinished},
        "duplicate_bash_top": dups[:10],
        "duplicate_bash_summary": {"distinct_repeated": len(dups),
                                   "extra_calls": sum(d["count"] - 1 for d in dups),
                                   "extra_task_sec_est": round(sum(d["repeat_extra_sec"] for d in dups), 1)},
    }, fg_iv, all_bg


# ---------- ③ 훅 로그 ----------
LINE_RE = re.compile(r"^\[(?P<ts>[^\]]+)\]\s+(?P<rest>.*)$")


def parse_prompt_dispatch(ref):
    p = ROOT / ".claude" / "logs" / "prompt-dispatch.log"
    if not p.exists():
        return {"status": "미측정 (로그 없음)"}
    tot_b, tot_a, comp = [], [], defaultdict(list)
    bad = 0
    lines_in = 0
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE_RE.match(line)
        if not m:
            bad += 1
            continue
        ts = parse_iso(m.group("ts"))
        if not in_win(ts):
            continue
        lines_in += 1
        main = m.group("rest").split("|")[0]
        mt = re.search(r"\btotal=(\d+)ms\b", main)
        if not mt:
            bad += 1
            continue
        v = int(mt.group(1))
        (tot_a if ref and ts >= ref else tot_b).append(v)
        for k, val in re.findall(r"(\S+?)=(\d+)(?:\s|$)", main):
            if k != "total":
                comp[k].append(int(val))
    allv = tot_b + tot_a
    comps = sorted(({"hook": k, **dist(v)} for k, v in comp.items()), key=lambda x: -(x["p95"] or 0))
    return {"source": "prompt-dispatch.log `total=NNNms` (1줄 = 프롬프트 1회)",
            "calls": len(allv), "all": dist(allv), "before": dist(tot_b), "after": dist(tot_a),
            "compare_p50": compare(dist(tot_b), dist(tot_a), "p50"),
            "compare_p95": compare(dist(tot_b), dist(tot_a), "p95"),
            "component_top_by_p95_ms": comps[:6], "unparsed_lines": bad,
            "note": "구성 훅 값은 줄마다 기록된 개별 ms — 합계 대비 비율로 쓰지 않음"}


def parse_tool_dispatch(ref):
    p = ROOT / ".claude" / "logs" / "tool-dispatch.log"
    if not p.exists():
        return {"status": "미측정 (로그 없음)"}
    data = defaultdict(lambda: {"b": [], "a": []})
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE_RE.match(line)
        if not m:
            continue
        ts = parse_iso(m.group("ts"))
        if not in_win(ts):
            continue
        mt = re.match(r"(pre|post)\s+(\S+)\s+total=(\d+)ms", m.group("rest"))
        if not mt:
            continue
        data[mt.group(1)]["a" if ref and ts >= ref else "b"].append(int(mt.group(3)))
    out = {"source": "tool-dispatch.log `pre|post <Tool> total=NNms` (도구 호출 1회당 훅 묶음)"}
    for ev, v in data.items():
        allv = v["b"] + v["a"]
        out[ev] = {"all": dist(allv), "compare_p50": compare(dist(v["b"]), dist(v["a"]), "p50"),
                   "compare_p95": compare(dist(v["b"]), dist(v["a"]), "p95")}
    out["note"] = "도구 훅 시간은 도구 tool_use→tool_result 구간 안에 포함될 수 있어 도구 시간과 더하지 않음"
    return out


# ---------- ⑦ 자원 ----------
def parse_hook_resource():
    p = ROOT / ".claude" / "logs" / "hook-resource.jsonl"
    if not p.exists():
        return {"status": "미측정 (로그 없음)"}
    cpu = Counter()
    wall = Counter()
    rss = []
    n = Counter()
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        at = o.get("at")
        if not isinstance(at, (int, float)) or not in_win(datetime.fromtimestamp(at, KST)):
            continue
        ev = o.get("event", "?")
        n[ev] += 1
        if isinstance(o.get("peak_rss_mb"), (int, float)):
            rss.append(o["peak_rss_mb"])
        for _h, pair in (o.get("hooks") or {}).items():
            if isinstance(pair, list) and len(pair) >= 2:
                wall[ev] += pair[0] or 0
                cpu[ev] += pair[1] or 0
    return {"source": "hook-resource.jsonl (도구 훅 실행 · 훅별 [wall_ms, cpu_ms])",
            "events_n": dict(n), "hook_cpu_ms_sum": {k: round(v, 1) for k, v in cpu.items()},
            "hook_wall_ms_sum": {k: round(v, 1) for k, v in wall.items()},
            "dispatcher_peak_rss_mb": dist(rss)}


def parse_regression():
    p = ROOT / ".claude" / "logs" / "regression-gate-history.jsonl"
    if not p.exists():
        return {"status": "미측정 (로그 없음)"}
    runs = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        at = o.get("at")
        if isinstance(at, (int, float)) and in_win(datetime.fromtimestamp(at, KST)):
            runs.append(o)
    if not runs:
        return {"source": "regression-gate-history.jsonl", "n": 0, "status": "미측정 (기간 내 기록 0)"}
    sec = [r.get("sec") for r in runs if isinstance(r.get("sec"), (int, float))]
    cpu = [r["during"]["cpu_avg"] for r in runs if isinstance((r.get("during") or {}).get("cpu_avg"), (int, float))]
    mem = [r["during"]["peak_pct"] for r in runs if isinstance((r.get("during") or {}).get("peak_pct"), (int, float))]
    return {"source": "regression-gate-history.jsonl (회귀 게이트 실행 중 계측)", "n": len(runs),
            "status_count": dict(Counter(r.get("status") for r in runs)),
            "sec": dist(sec), "cpu_avg_pct": dist(cpu), "ram_peak_pct": dist(mem)}


def parse_soak():
    p = HERE / "5b3b_soak_result.jsonl"
    if not p.exists():
        return {"status": "미측정 (기록 없음)"}
    mt = datetime.fromtimestamp(p.stat().st_mtime, KST)
    summ = None
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if "summary" in o:
            summ = o["summary"].get("entry_summary")
    if not summ:
        return {"status": "미측정 (요약 줄 없음)"}
    keep = ("n", "wall_p50", "wall_p95", "wall_max", "peak_rss_first_q_mb", "peak_rss_last_q_mb")
    return {"source": "5b3b_soak_result.jsonl (통제 반복 측정 · 1회성)", "recorded_kst": mt.isoformat(timespec="seconds"),
            "before_ref_commit": None, "entries": {k: {kk: v.get(kk) for kk in keep} for k, v in summ.items()}}


# ---------- ⑤ 완료 ----------
def ledger_summary():
    p = ROOT / ".claude" / "state" / "request-ledger.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"status": f"미측정 (원장 읽기 실패: {type(e).__name__})"}
    reqs = d.get("requests", []) if isinstance(d, dict) else d
    reg = Counter()
    done = Counter()
    ver = Counter()
    no_ct = 0
    for r in reqs:
        st = r.get("status")
        t_reg = parse_iso(r.get("ts"))
        if in_win(t_reg):
            reg[st] += 1
        if st in ("completed", "verified"):
            t_c = parse_iso(r.get("completed_at"))
            if t_c is None:
                no_ct += 1
                t_c = t_reg
            if in_win(t_c):
                done[st] += 1
                ver[r.get("verification") or "(없음)"] += 1
    return {"source": "request-ledger.json 전체 파싱", "requests_total": len(reqs),
            "registered_in_window_by_status": dict(reg),
            "completed_or_verified_in_window": dict(done),
            "completed_or_verified_in_window_total": sum(done.values()),
            "verification_of_those": dict(ver),
            "fallback_to_ts_when_no_completed_at": no_ct}


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout.strip()


def commits_summary():
    rc, ref = git("log", "-1", "--format=%cI", REF_COMMIT)
    ref_ts = parse_iso(ref) if rc == 0 else None
    rc2, out = git("log", "--all", f"--since={START.isoformat()}", "--format=%H %cI")
    rows = [line.split() for line in out.splitlines() if line.strip()] if rc2 == 0 else []
    in_w = [parse_iso(r[1]) for r in rows if len(r) == 2 and in_win(parse_iso(r[1]))]
    return ref_ts, {"source": "git log --all (로컬)", "commits_in_window": len(in_w),
                    "before_ref": sum(1 for t in in_w if ref_ts and t < ref_ts),
                    "after_ref": sum(1 for t in in_w if ref_ts and t >= ref_ts),
                    "ref_commit": REF_COMMIT, "ref_commit_kst": ref_ts.isoformat() if ref_ts else "미측정"}


# ---------- 출력 ----------
def sanitize(s: str) -> str:
    home = str(Path.home())
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    for x in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        if x:
            s = s.replace(x, "<HOME>")
    if user and len(user) >= 3:
        s = re.sub(re.escape(user), "<USER>", s, flags=re.I)
    return s


def fmt(v):
    return "미측정" if v is None else (f"{v:,}" if isinstance(v, int) else str(v))


def build_md(R):
    L = []
    a = L.append
    a("# R375 4f1cfd1e — 최근 24시간 작업 시간·호출·토큰·자원·완료 (기존 계측 재집계)")
    a("")
    a(f"- 기준 창: {R['window']['start_kst']} ~ {R['window']['end_kst']} (KST · 실행 직전 24시간)")
    a(f"- 기준 커밋 {R['commits']['ref_commit']} = {R['commits']['ref_commit_kst']} (전/후 분할점)")
    a(f"- 세션 jsonl {R['sessions']['files']}개 (하위 에이전트 {R['sessions']['sub_files']}개) · 사람 프롬프트 {R['sessions']['human_prompts']}회 · 활동 wall {R['sessions']['active_wall_sec']}s (이벤트 간격 ≤{IDLE_GAP_SEC}s 구간 합집합)")
    a("- 전/후 비교는 같은 PC·같은 로그·같은 24시간 창 안 관측값 — 작업 내용은 통제되지 않음 (n<10 은 판정 보류)")
    a("")
    t = R["tokens"]
    tt = t["total"]
    a("## ① 토큰 (출처: 세션 jsonl assistant usage · message.id 중복 제거)")
    a(f"n(assistant 메시지) = {t['n_messages']}")
    a("")
    a("| 항목 | 합계 |")
    a("|---|---:|")
    for k in ("input", "output", "cache_creation", "cache_read", "all_tokens"):
        a(f"| {k} | {fmt(tt.get(k, 0))} |")
    a("")
    a("세션별 (상위 10 · output 순)")
    a("")
    a("| 세션 | msgs | input | output | cache_creation | cache_read |")
    a("|---|---:|---:|---:|---:|---:|")
    for s, v in list(t["by_session"].items())[:10]:
        a(f"| {s} | {v.get('messages',0)} | {fmt(v.get('input',0))} | {fmt(v.get('output',0))} | {fmt(v.get('cache_creation',0))} | {fmt(v.get('cache_read',0))} |")
    a("")
    a("시간대별 (KST)")
    a("")
    a("| 시각 | output | cache_read | cache_creation |")
    a("|---|---:|---:|---:|")
    for h, v in t["by_hour_kst"].items():
        a(f"| {h} | {fmt(v.get('output',0))} | {fmt(v.get('cache_read',0))} | {fmt(v.get('cache_creation',0))} |")
    a("")
    T = R["tools"]
    a("## ② 도구 시간 (출처: 세션 jsonl tool_use→tool_result 시각 차)")
    fa = T["foreground_all"]
    a(f"전체 전경 호출 {fa['calls']}회 · wall(합집합) {fa['wall_sec']}s · task(합) {fa['task_sec']}s")
    a("")
    a("| 분류 | 호출 | 짝 n | 짝없음 | wall s | task s | p50 s | p95 s | max s | 전→후 p50 |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for c, v in T["categories"].items():
        ba = v["before_after_p50"]
        a(f"| {c} | {v['calls']} | {v['matched_n']} | {v['unmatched_n']} | {fmt(v['wall_sec'])} | {fmt(v['task_sec'])} | {fmt(v['p50_sec'])} | {fmt(v['p95_sec'])} | {fmt(v['max_sec'])} | {fmt(ba.get('before_p50'))}(n{ba['before_n']})→{fmt(ba.get('after_p50'))}(n{ba['after_n']}) {ba['verdict']} |")
    a("")
    a(f"셸 기타(Bash) 프로그램별 상위 (task 순 · 프로그램명만) · 590s 이상 걸린 셸 호출 {T['shell_calls_ge_590s']}건")
    a("")
    a("| 프로그램 | n | wall s | task s | p50 s | max s |")
    a("|---|---:|---:|---:|---:|---:|")
    for v in T["shell_other_by_program_top"]:
        a(f"| `{v['program']}` | {v['n']} | {v['wall_sec']} | {v['task_sec']} | {v['p50_sec']} | {v['max_sec']} |")
    a("")
    B = T["background_runs"]
    a(f"백그라운드 실행 (시작→완료 알림) · wall {B['wall_sec']}s · 완료 알림 없음 {B['unfinished_or_no_notice']}건")
    a("")
    a("| 종류 | n | wall s | task s | p50 s | max s |")
    a("|---|---:|---:|---:|---:|---:|")
    for k, v in B["by_kind"].items():
        a(f"| {k} | {v['n']} | {v['wall_sec']} | {v['task_sec']} | {v['p50_sec']} | {v['max_sec']} |")
    a("")
    M = R["model_response"]
    a(f"모델 응답 시간 (직전 user/tool_result → assistant 메시지 끝 · 출처 jsonl): n={M['all']['n']} · p50 {fmt(M['all']['p50'])}s · p95 {fmt(M['all']['p95'])}s · wall {fmt(M['wall_sec'])}s · task {fmt(M['all']['sum'])}s · {MODEL_GAP_CAP_SEC}s 초과 제외 {M['excluded_over_cap']}건 · 전→후 p50 {fmt(M['compare_p50'].get('before_p50'))}→{fmt(M['compare_p50'].get('after_p50'))} {M['compare_p50']['verdict']}")
    a("")
    P = R["hooks"]["prompt_dispatch"]
    a("## ③ 훅 지연")
    if "all" in P:
        a(f"프롬프트 훅 (출처 prompt-dispatch.log · 1줄=1회) 호출 {P['calls']}회 · p50 {P['all']['p50']}ms · p95 {P['all']['p95']}ms · max {P['all']['max']}ms · 합 {P['all']['sum']}ms · 파싱 실패 {P['unparsed_lines']}줄")
        a(f"(로그 호출 수 {P['calls']} ≠ jsonl 사람 프롬프트 {R['sessions']['human_prompts']}: [추정] 로그는 세션 키 없이 이 저장소의 모든 세션·작업 알림 입력을 1줄씩 기록 · 원인 [미확인])")
        a("")
        a("| 구간 | n | p50 ms | p95 ms | max ms |")
        a("|---|---:|---:|---:|---:|")
        for k in ("before", "after"):
            v = P[k]
            a(f"| {k} {REF_COMMIT} | {v['n']} | {fmt(v['p50'])} | {fmt(v['p95'])} | {fmt(v['max'])} |")
        a(f"\n판정: p50 {P['compare_p50']['verdict']} · p95 {P['compare_p95']['verdict']}")
        a("\n구성 훅 p95 상위 (개별 ms · 비율 아님)")
        a("")
        a("| 훅 | n | p50 | p95 | max |")
        a("|---|---:|---:|---:|---:|")
        for c in P["component_top_by_p95_ms"]:
            a(f"| {c['hook']} | {c['n']} | {c['p50']} | {c['p95']} | {c['max']} |")
    else:
        a(f"프롬프트 훅: {P.get('status')}")
    TD = R["hooks"]["tool_dispatch"]
    a("\n도구 훅 묶음 (출처 tool-dispatch.log · 도구 시간과 중복이라 합산 안 함)")
    a("")
    a("| 이벤트 | n | p50 ms | p95 ms | 합 ms | 전→후 p50 판정 |")
    a("|---|---:|---:|---:|---:|---|")
    for ev in ("pre", "post"):
        if ev in TD:
            v = TD[ev]
            c = v["compare_p50"]
            a(f"| {ev} | {v['all']['n']} | {v['all']['p50']} | {v['all']['p95']} | {v['all']['sum']} | {fmt(c.get('before_p50'))}(n{c['before_n']})→{fmt(c.get('after_p50'))}(n{c['after_n']}) {c['verdict']} |")
    a("")
    a("## ⑤ 완료 건수")
    Lg = R["ledger"]
    a(f"- 원장 (출처 request-ledger.json 전체 {fmt(Lg.get('requests_total'))}건): 24시간 안 completed/verified {fmt(Lg.get('completed_or_verified_in_window_total'))}건 {Lg.get('completed_or_verified_in_window')} · 검증값 {Lg.get('verification_of_those')} · 등록 {Lg.get('registered_in_window_by_status')} · completed_at 없어 ts 대체 {Lg.get('fallback_to_ts_when_no_completed_at')}건(전체 기준)")
    Cm = R["commits"]
    a(f"- 커밋 (출처 git log --all): 24시간 {Cm['commits_in_window']}건 (기준 커밋 전 {Cm['before_ref']} · 후 {Cm['after_ref']})")
    a("")
    a("## ⑥ 같은 Bash 명령 반복 (출처 jsonl · 명령은 프로그램명+해시로만)")
    S = T["duplicate_bash_summary"]
    a(f"반복된 서로 다른 명령 {S['distinct_repeated']}개 · 추가 호출 {S['extra_calls']}회 · 추가 소요 추정 {S['extra_task_sec_est']}s")
    a("")
    a("| 명령 | 횟수 | task s |")
    a("|---|---:|---:|")
    for d in T["duplicate_bash_top"]:
        a(f"| `{d['label']}` | {d['count']} | {d['task_sec']} |")
    a("")
    a("## ⑦ CPU/RAM (기존 기록만)")
    Rs = R["resources"]
    hr = Rs["hook_resource"]
    if "events_n" in hr:
        a(f"- 도구 훅 CPU 합 (hook-resource.jsonl · 이벤트 {hr['events_n']}): {hr['hook_cpu_ms_sum']} ms · 훅 wall 합 {hr['hook_wall_ms_sum']} ms · 디스패처 peak RSS p50 {hr['dispatcher_peak_rss_mb']['p50']}MB / max {hr['dispatcher_peak_rss_mb']['max']}MB (n={hr['dispatcher_peak_rss_mb']['n']})")
    rg = Rs["regression_gate"]
    if rg.get("n"):
        a(f"- 회귀 게이트 (regression-gate-history.jsonl n={rg['n']} {rg['status_count']}): 소요 합 {rg['sec']['sum']}s (p50 {rg['sec']['p50']}s) · 실행 중 CPU 평균 p50 {rg['cpu_avg_pct']['p50']}% · RAM 최고 max {rg['ram_peak_pct']['max']}%")
    else:
        a(f"- 회귀 게이트 자원: {rg.get('status')}")
    sk = Rs["soak_5b3b"]
    if "entries" in sk:
        pd_ = sk["entries"].get("prompt-dispatch", {})
        a(f"- 5b3b soak (통제 반복 · 기록 {sk['recorded_kst']} · 기준 커밋 전 1회만): prompt-dispatch n={pd_.get('n')} wall p50 {pd_.get('wall_p50')}ms / p95 {pd_.get('wall_p95')}ms · RSS {pd_.get('peak_rss_first_q_mb')}→{pd_.get('peak_rss_last_q_mb')}MB")
    a(f"- 세션 전체 프로세스 CPU/RAM 시계열: {Rs['session_process_cpu_ram']}")
    a("")
    a("## 병목 상위 3 (wall 기준 · 같은 jsonl 시간축 · 백그라운드 대기는 전경 작업과 겹칠 수 있음)")
    for i, b in enumerate(R["bottlenecks_top3"], 1):
        a(f"{i}. {b['name']} — {b['wall_sec']}s wall ({b['basis']})")
    a("")
    a("## 미측정")
    for m in R["unmeasured"]:
        a(f"- {m}")
    a("")
    a(f"생성: {Path(__file__).name} · 실행 {R['window']['end_kst']}")
    return "\n".join(L) + "\n"


def main():
    ref_ts, commits = commits_summary()
    j = scan_jsonl()
    tokens = token_summary(j["msgs"], ref_ts)
    tools, fg_iv, bg_iv = tool_summary(j, ref_ts)
    mb = [s for t, s in j["model"] if not (ref_ts and t >= ref_ts)]
    ma = [s for t, s in j["model"] if ref_ts and t >= ref_ts]
    model_iv = [(t - timedelta(seconds=s), t) for t, s in j["model"]]
    model = {"source": "세션 jsonl (user/tool_result → assistant 메시지 마지막 줄)",
             "all": dist(mb + ma), "wall_sec": union_sec(model_iv),
             "compare_p50": compare(dist(mb), dist(ma)), "excluded_over_cap": j["model_excluded"]}
    pdl = parse_prompt_dispatch(ref_ts)
    tdl = parse_tool_dispatch(ref_ts)
    res = {"hook_resource": parse_hook_resource(), "regression_gate": parse_regression(),
           "soak_5b3b": parse_soak(),
           "session_process_cpu_ram": "미측정 (세션 프로세스 CPU/RAM 연속 기록 없음 · band-hw.json 은 현재 시점 1개 스냅샷이라 24시간 집계 불가)"}
    if ref_ts and "recorded_kst" in res["soak_5b3b"]:
        res["soak_5b3b"]["before_ref_commit"] = parse_iso(res["soak_5b3b"]["recorded_kst"]) < ref_ts

    cand = []
    for c, v in tools["categories"].items():
        cand.append({"name": f"도구:{c}", "wall_sec": v["wall_sec"], "basis": f"tool_use→result 합집합 n={v['matched_n']}"})
    cand.append({"name": "모델 응답(생성·사고)", "wall_sec": model["wall_sec"], "basis": f"jsonl n={model['all']['n']}"})
    for k, v in tools["background_runs"]["by_kind"].items():
        cand.append({"name": f"백그라운드 대기:{k}", "wall_sec": v["wall_sec"], "basis": f"시작→완료 알림 n={v['n']}"})
    if "all" in pdl and pdl["all"]["sum"] is not None:
        cand.append({"name": "프롬프트 훅", "wall_sec": round(pdl["all"]["sum"] / 1000, 1), "basis": f"prompt-dispatch.log 합 n={pdl['calls']} (직렬 실행 가정)"})
    cand.sort(key=lambda x: -(x["wall_sec"] or 0))

    unmeasured = [
        "세션 프로세스 CPU/RAM 24시간 시계열 (기록 없음)",
        "프롬프트 훅 CPU (prompt-dispatch.log 에 cpu 항목 없음 · hook-resource 는 도구 훅만)",
        f"기준 커밋 이후 통제 반복 측정 (5b3b soak 은 기준 커밋 전 1회뿐 · 이후 재측정 기록 없음)",
        "Agent(위임) 내부 시간은 하위 에이전트 jsonl 에 별도 집계 · Agent 호출 시간과 겹침 (분류별 wall 은 분류 안에서만 합집합)",
        f"이 프로젝트 외 폴더(다른 작업 폴더·worktree) 세션은 포함 안 함",
    ]
    if j["files"] == 0:
        unmeasured.insert(0, "토큰·도구 시간 (세션 jsonl 0개)")
    R = {
        "item": "R375 4f1cfd1e",
        "window": {"start_kst": START.isoformat(timespec="seconds"), "end_kst": NOW.isoformat(timespec="seconds")},
        "sessions": {"source": "세션 jsonl", "files": j["files"], "sub_files": j["sub_files"],
                     "config_dirs_n": len(project_dirs()), "human_prompts": j["human_prompts"],
                     "active_wall_sec": union_sec(j["active"])},
        "tokens": tokens, "tools": tools, "model_response": model,
        "hooks": {"prompt_dispatch": pdl, "tool_dispatch": tdl},
        "ledger": ledger_summary(), "commits": commits, "resources": res,
        "bottlenecks_top3": cand[:3], "unmeasured": unmeasured,
        "method": {"wall": "시간 구간 합집합", "task": "개별 소요 합", "idle_gap_sec": IDLE_GAP_SEC,
                   "model_gap_cap_sec": MODEL_GAP_CAP_SEC, "min_n_for_verdict": MIN_N,
                   "classify": "개발=Edit/Write(문서·증거 경로는 보고) · 분석=Read/Grep/Glob · 회귀=Bash 에 regression-gate/pytest · 대기=run_in_background·sleep/wait·Monitor · 협업=ai-collab-report · 원장=request-ledger"},
    }
    js = sanitize(json.dumps(R, ensure_ascii=False, indent=2, default=str))
    (HERE / "4f1cfd1e_24h_time_result.json").write_text(js + "\n", encoding="utf-8")
    (HERE / "4f1cfd1e_24h_time_result.md").write_text(sanitize(build_md(R)), encoding="utf-8")
    print("OK files=%d msgs=%d tools=%d" % (j["files"], tokens["n_messages"], tools["foreground_all"]["calls"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
