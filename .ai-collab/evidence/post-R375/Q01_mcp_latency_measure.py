"""Q01 (R791) MCP 호출 지연 실측 — Claude Code 대화 기록(jsonl)의 tool_use 시각 → 같은 id tool_result 시각 차이.
기준선(Q01_perf_baseline) 미측정 «MCP/worker latency — hook-resource.jsonl 에 MCP 기록 없음» 보완.
비교군: 같은 기록의 Bash·Read·Grep. 원문·인자·결과 내용은 읽지 않음(이름·시각·오류 여부만) · 개인정보·비밀 미수집.
사용법: python Q01_mcp_latency_measure.py <대화 기록 폴더> <out.json> [최근 일수]
"""
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

src = Path(sys.argv[1])
out = Path(sys.argv[2])
days = float(sys.argv[3]) if len(sys.argv) > 3 else 7.0
cut = time.time() - days * 86400


def ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


lat, err, files = {}, {}, 0
for f in src.glob("*.jsonl"):
    if f.stat().st_mtime < cut:
        continue
    files += 1
    pend = {}
    with open(f, encoding="utf-8", errors="replace") as fh:
        for ln in fh:
            try:
                e = json.loads(ln)
            except ValueError:
                continue
            t = ts(e.get("timestamp"))
            c = (e.get("message") or {}).get("content")
            if t is None or not isinstance(c, list):
                continue
            for b in c:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    pend[b.get("id")] = (b.get("name") or "", t)
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in pend:
                    name, t0 = pend.pop(b["tool_use_id"])
                    g = "mcp:" + name.split("__")[1] if name.startswith("mcp__") and name.count("__") >= 2 else name
                    if g in ("Bash", "Read", "Grep", "Glob", "Edit", "Write") or g.startswith("mcp:"):
                        lat.setdefault(g, []).append(max(0.0, t - t0))
                        err[g] = err.get(g, 0) + bool(b.get("is_error"))


def q(v, p):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p))], 2)


res = {"files": files, "days": days, "groups": {
    g: {"n": len(v), "p50_s": q(v, 0.5), "p95_s": q(v, 0.95), "max_s": round(max(v), 2),
        "mean_s": round(statistics.mean(v), 2), "errors": err.get(g, 0)} for g, v in sorted(lat.items()) if len(v) >= 3}}
out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False))
