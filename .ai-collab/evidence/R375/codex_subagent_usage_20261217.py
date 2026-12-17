"""Codex 세션 이벤트(rollout jsonl)에서 메인·서브에이전트 실적을 집계한다 (읽기 전용 · 대화 원문·암호화 지시문은 출력하지 않음).

사용: python -X utf8 codex_subagent_usage_20261217.py <루트 스레드 ID> [--out 파일.json]
- 시간 = 그 스레드가 만들어진 뒤의 task_started → task_complete·turn_aborted 구간 (부모에게서 복사된 이력은 시각으로 제외)
- 토큰 = token_usage_record 중 thread_id 가 자기 자신인 것만 합산 (복사된 이력 제외)
- 결과 반환 = 메인 기록에 남은 agent_message(author = 서브에이전트) 수
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

PATH_RX = re.compile(r"[\w./\\-]+\.(?:py|md|sh|json|ps1|txt)\b")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def union(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def total(spans):
    return sum(b - a for a, b in union(spans))


def inter(x, y):
    return sum(max(0.0, min(b, d) - max(a, c)) for a, b in union(x) for c, d in union(y))


def load(p):
    rows = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            try:
                rows.append(json.loads(ln))
            except ValueError:
                pass                                    # 쓰는 중인 마지막 줄
    return rows


def read_thread(rows):
    meta = next(r["payload"] for r in rows if r["type"] == "session_meta")
    born = ts(meta["timestamp"])
    tid = meta["id"]
    usage, tools, files, spans, opened, last = Counter(), Counter(), Counter(), [], {}, born
    ended = Counter()
    models = Counter()
    start = int(meta.get("subagent_history_start_ordinal") or 0)   # 이 앞 줄은 부모 대화를 복사한 이력 (시각이 새로 찍혀 시각만으로는 못 거름)
    for i, r in enumerate(rows):
        t = ts(r["timestamp"])
        if t < born or int(r.get("ordinal", i)) < start:
            continue
        p = r.get("payload") or {}
        k = p.get("type")
        last = max(last, t)
        if r["type"] == "token_usage_record" and p.get("thread_id") == tid:
            models[p.get("model")] += 1
            for a, b in (p.get("usage") or {}).items():
                if isinstance(b, (int, float)):
                    usage[a] += b
        elif k == "task_started":
            started = float(p.get("started_at") or t)
            if started >= born - 2:
                opened[p.get("turn_id")] = t
        elif k in ("task_complete", "turn_aborted"):
            a = opened.pop(p.get("turn_id"), None)
            if a is not None:
                spans.append((a, t))
                ended[k] += 1
        elif k in ("custom_tool_call", "function_call"):
            tools[p.get("name")] += 1
            for m in set(PATH_RX.findall(str(p.get("input") or p.get("arguments") or ""))):
                files[m.replace("\\\\", "/").replace("\\", "/").split("/")[-1]] += 1
    for a in opened.values():
        spans.append((a, last))
        ended["open"] += 1
    src = meta.get("source")
    path = (((src or {}).get("subagent") or {}).get("thread_spawn") or {}).get("agent_path") if isinstance(src, dict) else None
    return {"id": tid, "parent": meta.get("parent_thread_id"), "agent": path or "/root", "born": born, "spans": spans,
            "usage": dict(usage), "tools": dict(tools), "files": files, "turns": dict(ended), "models": dict(models), "rows": rows}


def main(argv):
    root = argv[1]
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    th = []
    for p in sorted(home.rglob("rollout-*.jsonl")):
        with open(p, encoding="utf-8") as f:
            try:
                m = json.loads(f.readline()).get("payload") or {}
            except ValueError:
                continue
        if m.get("id") == root or m.get("session_id") == root:
            th.append(read_thread(load(p)))
    main_t = next(t for t in th if t["id"] == root)
    subs = [t for t in th if t["id"] != root]
    returned, calls = Counter(), Counter()
    for r in main_t["rows"]:
        p = r.get("payload") or {}
        if p.get("type") == "agent_message" and p.get("recipient") == "/root":
            returned[p.get("author")] += 1
        if p.get("type") == "function_call" and p.get("namespace") == "collaboration":
            calls[p.get("name")] += 1
    rows = []
    for t in subs:
        others = [s for o in subs if o is not t for s in o["spans"]]
        top = {f for f, _ in t["files"].most_common(40)}
        dup = max(((len(top & set(o["files"])), o["agent"]) for o in subs if o is not t), default=(0, None))
        rows.append({"agent": t["agent"], "started": datetime.fromtimestamp(t["born"]).strftime("%m-%d %H:%M:%S"),
                     "active_sec": round(total(t["spans"]), 1), "turns": t["turns"],
                     "overlap_main_sec": round(inter(t["spans"], main_t["spans"]), 1),
                     "overlap_subagents_sec": round(inter(t["spans"], others), 1),
                     "returned_messages": returned.get(t["agent"], 0), "tool_calls": sum(t["tools"].values()),
                     "files_touched": len(t["files"]), "max_shared_files": {"count": dup[0], "with": dup[1]},
                     "tokens": t["usage"], "models": t["models"]})
    S = [s for t in subs for s in t["spans"]]
    ev = sorted([(a, 1) for a, b in S] + [(b, -1) for a, b in S])
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    tok = lambda ts_: {k: sum(t["usage"].get(k, 0) for t in ts_) for k in
                       ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")}
    out = {"root": root, "main": {"active_sec": round(total(main_t["spans"]), 1), "turns": main_t["turns"], "tokens": tok([main_t]),
                                  "tool_calls": sum(main_t["tools"].values()), "collab_calls": dict(calls), "models": main_t["models"]},
           "subagents": len(subs), "subagent_sum_sec": round(sum(total(t["spans"]) for t in subs), 1),
           "subagent_union_sec": round(total(S), 1), "peak_concurrent_subagents": peak,
           "overlap_main_union_sec": round(inter(S, main_t["spans"]), 1), "subagent_tokens": tok(subs), "rows": rows}
    if "--out" in argv:
        Path(argv[argv.index("--out") + 1]).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, ensure_ascii=False, indent=1))
    for r in rows:
        u = r["tokens"]
        print("|", r["agent"], "|", r["started"], "|", r["active_sec"], "|", r["turns"], "|", r["overlap_main_sec"], "|", r["overlap_subagents_sec"],
              "|", r["returned_messages"], "|", r["tool_calls"], "|", u.get("input_tokens", 0) - u.get("cached_input_tokens", 0), "|",
              u.get("cached_input_tokens", 0), "|", u.get("output_tokens", 0), "|", r["max_shared_files"], "|")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
