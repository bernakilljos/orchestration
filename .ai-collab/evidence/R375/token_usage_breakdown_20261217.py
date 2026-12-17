#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""토큰 소비 원인 집계 (읽기 전용 · 숫자만 출력).

Claude Code 세션 기록(jsonl · 하위 subagents 포함)의 message.usage 를 집계한다.
- 같은 message id 는 1번만 센다 (블록별 중복 줄·세션 포크 복사분 제거).
- 대화 원문·비밀값은 출력하지 않는다 (문자 수·횟수·토큰 수만 · 파일은 이름만).
- 경로는 인자·환경 변수·현재 폴더에서 동적으로 찾는다 (사용자명·절대경로 없음).
- 단가는 kit 정본 `.claude/scripts/lib/pricing.py` 에서만 읽는다. 없으면 UNKNOWN.

사용:
  python token_usage_breakdown_20261217.py [--days 14] [--projects-dir <dir>] [--json out.json]
"""
import argparse
import collections
import glob
import json
import os
import re
import sys
import time

BUCKETS = [(1, 50), (51, 200), (201, 500), (501, 1000), (1001, 2000), (2001, 10 ** 9)]
KEEP = ('"type":"assistant"', '"type":"user"', '"type":"attachment"', '"type":"system"')


def find_projects_dirs(arg):
    """세션 기록 폴더들: 인자 → 환경 변수 + 홈의 .claude* 아래에서 현재 폴더 이름표로 탐색 (계정별 폴더 전부)."""
    if arg:
        return list(arg)
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.getcwd())
    roots = []
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        roots.append(env)
    roots += sorted(glob.glob(os.path.join(os.path.expanduser("~"), ".claude*")))
    found = []
    for r in roots:
        p = os.path.join(r, "projects", slug)
        if os.path.isdir(p) and os.path.realpath(p) not in [os.path.realpath(x) for x in found]:
            found.append(p)
    return found


def load_pricing():
    here = os.path.dirname(os.path.abspath(__file__))
    cur = here
    for _ in range(6):
        lib = os.path.join(cur, ".claude", "scripts", "lib")
        if os.path.isfile(os.path.join(lib, "pricing.py")):
            sys.path.insert(0, lib)
            try:
                import pricing  # type: ignore
                return pricing
            except Exception:
                return None
        cur = os.path.dirname(cur)
    return None


def text_len(content):
    """tool_result·user content 의 (문자 수, 이미지 수)."""
    if isinstance(content, str):
        return len(content), 0
    chars = images = 0
    if isinstance(content, list):
        for b in content:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text":
                chars += len(b.get("text") or "")
            elif t == "image":
                images += 1
            elif t == "tool_result":
                c, i = text_len(b.get("content"))
                chars += c
                images += i
    return chars, images


def origin_of(text, is_meta, human_turn=False):
    head = (text or "")[:400]
    if "Stop hook feedback" in head:
        return "stop_hook_feedback"
    if "<task-notification" in head:
        return "background_notification"
    if "<agent-message" in head or "Subagent hand-back" in head:
        return "agent_message"
    if is_meta and not human_turn:
        return "other_meta"
    return "human_prompt"


def bucket_of(n):
    for lo, hi in BUCKETS:
        if lo <= n <= hi:
            return "%d-%s" % (lo, hi if hi < 10 ** 9 else "+")
    return "?"


def ts_sec(s):
    try:
        return time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--projects-dir", action="append", default=None)
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    pdirs = find_projects_dirs(a.projects_dir)
    if not pdirs:
        print("UNKNOWN: 세션 기록 폴더를 찾지 못함")
        return 2
    cutoff = time.time() - a.days * 86400
    cutoff_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(cutoff))
    files = []
    root_of = {}
    for pdir in pdirs:
        for f in glob.glob(os.path.join(pdir, "**", "*.jsonl"), recursive=True):
            if os.path.getmtime(f) >= cutoff:
                files.append(f)
                root_of[f] = pdir
    # 본 세션 먼저(포크 원본 우선), 그다음 서브에이전트
    files.sort(key=lambda f: (("subagents" in f.replace("\\", "/")), os.path.getmtime(f)))

    Z = lambda: collections.Counter()
    seen = {}            # msg id -> usage slot (dict)
    by_model = collections.defaultdict(Z)
    by_scope = collections.defaultdict(Z)
    by_day = collections.defaultdict(Z)
    by_bucket = collections.defaultdict(Z)
    by_origin = collections.defaultdict(Z)
    by_effort = collections.defaultdict(Z)
    by_session = collections.defaultdict(Z)
    by_root = collections.defaultdict(Z)
    tool_chars = collections.defaultdict(Z)
    att_chars = collections.defaultdict(Z)
    hook_chars = collections.defaultdict(Z)
    read_count = collections.Counter()
    misc = collections.Counter()
    ctx_max = collections.Counter()

    def add(slot_key, u, sign=1):
        for tgt, key in slot_key:
            tgt[key]["calls"] += sign
            tgt[key]["in"] += sign * u["in"]
            tgt[key]["out"] += sign * u["out"]
            tgt[key]["cr"] += sign * u["cr"]
            tgt[key]["cw"] += sign * u["cw"]
            tgt[key]["cw1h"] += sign * u["cw1h"]
            tgt[key]["think"] += sign * u["think"]

    t0 = time.time()
    for f in files:
        pdir = root_of[f]
        root_name = os.path.basename(os.path.dirname(os.path.dirname(pdir)))
        in_file = set()
        rel = os.path.relpath(f, pdir).replace("\\", "/")
        is_sub = "subagents/" in rel
        sid = rel.split("/")[0].replace(".jsonl", "")[:8]
        misc["files_sub" if is_sub else "files_main"] += 1
        call_no = 0
        origin = "subagent" if is_sub else "human_prompt"
        tool_names = {}
        tool_started = {}
        try:
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            misc["files_unreadable"] += 1
            continue
        with fh:
            for line in fh:
                if not any(k in line[:4000] or k in line[-600:] for k in KEEP):
                    if '"type":"assistant"' not in line and '"type":"user"' not in line:
                        continue
                try:
                    o = json.loads(line)
                except ValueError:
                    misc["bad_lines"] += 1
                    continue
                t = o.get("type")
                in_win = (o.get("timestamp") or "9") >= cutoff_iso
                if t != "assistant" and not in_win:
                    if t == "user":
                        c0 = (o.get("message") or {}).get("content")
                        if not is_sub and not (isinstance(c0, list) and any(
                                isinstance(b, dict) and b.get("type") == "tool_result" for b in c0)):
                            origin = origin_of(c0 if isinstance(c0, str) else " ".join(
                                b.get("text", "") for b in (c0 or []) if isinstance(b, dict)), o.get("isMeta"))
                    continue
                if t == "assistant":
                    m = o.get("message") or {}
                    for b in m.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            tool_names[b.get("id")] = b.get("name")
                            tool_started[b.get("id")] = o.get("timestamp")
                            if b.get("name") == "Read" and in_win:
                                p = (b.get("input") or {}).get("file_path")
                                if p:
                                    read_count[(sid, p)] += 1
                    mid = m.get("id")
                    us = m.get("usage")
                    if not mid or not us or m.get("model") in (None, "<synthetic>"):
                        continue
                    u = {
                        "in": us.get("input_tokens") or 0,
                        "out": us.get("output_tokens") or 0,
                        "cr": us.get("cache_read_input_tokens") or 0,
                        "cw": us.get("cache_creation_input_tokens") or 0,
                        "cw1h": (us.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0,
                        "think": (us.get("output_tokens_details") or {}).get("thinking_tokens") or 0,
                    }
                    if mid not in in_file:
                        in_file.add(mid)
                        call_no += 1
                    if (o.get("timestamp") or "9") < cutoff_iso:
                        misc["calls_before_window_skipped"] += 1
                        continue
                    if mid in seen:
                        old, keys = seen[mid]
                        if u["out"] > old["out"]:      # 스트리밍 마지막 값이 최종
                            add(keys, old, -1)
                            add(keys, u, 1)
                            seen[mid] = (u, keys)
                        else:
                            misc["dup_usage_lines_skipped"] += 1
                        continue
                    day = (o.get("timestamp") or "")[:10]
                    keys = [
                        (by_model, m.get("model")),
                        (by_scope, "subagent" if (is_sub or o.get("isSidechain")) else "main"),
                        (by_day, day),
                        (by_bucket, ("sub " if is_sub else "main ") + bucket_of(call_no)),
                        (by_origin, origin),
                        (by_effort, str(o.get("effort") or o.get("perTurnEffort") or "unset")),
                        (by_session, ("sub:" if is_sub else "main:") + sid),
                        (by_root, root_name),
                    ]
                    add(keys, u, 1)
                    seen[mid] = (u, keys)
                    ctx = u["in"] + u["cr"] + u["cw"]
                    if ctx > ctx_max[rel]:
                        ctx_max[rel] = ctx
                elif t == "user":
                    m = o.get("message") or {}
                    c = m.get("content")
                    has_tr = isinstance(c, list) and any(
                        isinstance(b, dict) and b.get("type") == "tool_result" for b in c)
                    if has_tr:
                        for b in c:
                            if not (isinstance(b, dict) and b.get("type") == "tool_result"):
                                continue
                            name = tool_names.get(b.get("tool_use_id"), "?")
                            if name and name.startswith("mcp__"):
                                name = "mcp__" + name.split("__")[1]
                            ch, im = text_len(b.get("content"))
                            tc = tool_chars[name]
                            tc["n"] += 1
                            tc["chars"] += ch
                            tc["images"] += im
                            tc["max"] = max(tc["max"], ch)
                            if ch >= 20000:
                                tc["over20k"] += 1
                            if b.get("is_error"):
                                tc["errors"] += 1
                            a0 = ts_sec(tool_started.get(b.get("tool_use_id")) or "")
                            a1 = ts_sec(o.get("timestamp") or "")
                            if a0 and a1 and a1 >= a0:
                                tc["wait_s"] += int(a1 - a0)
                    else:
                        ch, im = text_len(c)
                        if not is_sub:
                            origin = origin_of(c if isinstance(c, str) else " ".join(
                                b.get("text", "") for b in c if isinstance(b, dict)), o.get("isMeta"))
                            misc["turn_start:" + origin] += 1
                        misc["user_text_chars"] += ch
                        misc["user_images"] += im
                elif t == "attachment":
                    at = o.get("attachment") or {}
                    ty = at.get("type") or "?"
                    body = at.get("content")
                    if body is None:
                        body = at.get("prompt") or at.get("stdout") or ""
                    n = len(body) if isinstance(body, str) else len(json.dumps(body, ensure_ascii=False))
                    if ty.startswith("hook_") or ty == "async_hook_response":
                        if ty == "hook_success" and isinstance(at.get("stdout"), str):
                            n = max(n, len(at.get("stdout")))
                        hk = hook_chars[(ty, at.get("hookEvent") or "?")]
                        hk["n"] += 1
                        hk["chars"] += n
                        hn = hook_chars[("name", (at.get("hookEvent") or "?") + ":" +
                                         os.path.basename(str(at.get("hookName") or "?"))[:48])]
                        hn["n"] += 1
                        hn["chars"] += n
                    else:
                        ac = att_chars[ty]
                        ac["n"] += 1
                        ac["chars"] += n
                    if ty == "queued_command" and not is_sub:
                        origin = origin_of(at.get("prompt") if isinstance(at.get("prompt"), str) else "",
                                           at.get("isMeta"), bool(at.get("humanTurn")))
                        misc["turn_start:" + origin] += 1
                elif t == "system":
                    st = o.get("subtype")
                    if st == "compact_boundary":
                        misc["compact_boundaries"] += 1
                    elif st == "turn_duration":
                        misc["turn_duration_ms"] += o.get("durationMs") or 0
                        misc["turn_duration_n"] += 1
                    elif st == "stop_hook_summary":
                        misc["stop_hook_runs"] += 1
                        if o.get("preventedContinuation"):
                            misc["stop_hook_prevented"] += 1
    elapsed = time.time() - t0

    pricing = load_pricing()

    def cost(model, z):
        if not pricing:
            return None
        r = pricing.rates_for(model) if hasattr(pricing, "rates_for") else None
        if not r or r.get("cache_read") is None:
            return None
        return round((z["in"] * r["input"] + z["out"] * r["output"] + z["cr"] * r["cache_read"]
                      + z["cw"] * r["cache_write"]) / 1e6, 2)

    def row(z):
        tot = z["in"] + z["out"] + z["cr"] + z["cw"]
        return {"calls": z["calls"], "input": z["in"], "output": z["out"], "thinking_in_output": z["think"],
                "cache_read": z["cr"], "cache_write": z["cw"], "cache_write_1h": z["cw1h"], "total": tot,
                "avg_ctx_per_call": int((z["in"] + z["cr"] + z["cw"]) / z["calls"]) if z["calls"] else 0}

    total = collections.Counter()
    for z in by_model.values():
        total.update(z)
    out = {
        "window_days": a.days, "files": len(files), "parse_seconds": round(elapsed, 1),
        "unique_api_calls": len(seen), "total": row(total),
        "by_model": {k: dict(row(z), api_list_price_usd=(cost(k, z) if cost(k, z) is not None else "UNKNOWN"))
                     for k, z in sorted(by_model.items(), key=lambda kv: -kv[1]["cr"])},
        "by_scope": {k: row(z) for k, z in by_scope.items()},
        "by_account_root": {k: row(z) for k, z in by_root.items()},
        "by_day": {k: row(z) for k, z in sorted(by_day.items())},
        "by_call_index_bucket": {k: row(z) for k, z in sorted(
            by_bucket.items(), key=lambda kv: (kv[0].split()[0], int(re.split(r"[-+ ]", kv[0].split()[1])[0])))},
        "by_turn_origin_main": {k: row(z) for k, z in by_origin.items()},
        "by_effort": {k: row(z) for k, z in by_effort.items()},
        "by_session_top": {k: row(z) for k, z in sorted(
            by_session.items(), key=lambda kv: -(kv[1]["cr"] + kv[1]["cw"]))[:8]},
        "tool_results_by_chars": {k: dict(z) for k, z in sorted(
            tool_chars.items(), key=lambda kv: -kv[1]["chars"])[:18]},
        "attachments_by_chars": {k: dict(z) for k, z in sorted(
            att_chars.items(), key=lambda kv: -kv[1]["chars"])[:14]},
        "hook_text_by_type_event": {"%s/%s" % k: dict(z) for k, z in sorted(
            hook_chars.items(), key=lambda kv: -kv[1]["chars"]) if k[0] != "name"},
        "hook_text_by_name_top": dict(list({k[1]: dict(z) for k, z in sorted(
            hook_chars.items(), key=lambda kv: -kv[1]["chars"]) if k[0] == "name"}.items())[:14]),
        "repeat_reads": {
            "read_calls": sum(read_count.values()),
            "distinct_session_files": len(read_count),
            "files_read_3plus": sum(1 for v in read_count.values() if v >= 3),
            "calls_beyond_first": sum(v - 1 for v in read_count.values()),
            "top": [[os.path.basename(k[1]), v] for k, v in read_count.most_common(12)],
        },
        "images": {"in_tool_results": sum(z["images"] for z in tool_chars.values()),
                   "in_user_messages": misc["user_images"]},
        "max_context_tokens_top": [[("sub" if "subagents/" in k else "main"), v]
                                   for k, v in ctx_max.most_common(6)],
        "misc": dict(misc),
        "unknown": [
            "구독제 플랜 사용률(세션·주간 %) — 세션 기록에 없음",
            "훅 문맥·도구 결과의 정확한 토큰 수 — 문자 수만 측정 (토큰 변환 계수 미측정)",
            "이미지 1장당 실제 토큰 — usage 에 분리 항목 없음",
            "1시간 캐시 쓰기 단가 — kit pricing.py 에 항목 없음 (cache_write 1종만)",
        ],
    }
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as w:
            w.write(txt)
    sys.stdout.reconfigure(encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
