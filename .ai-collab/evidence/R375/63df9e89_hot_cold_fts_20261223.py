# -*- coding: utf-8 -*-
"""R375@63df9e89 잔여 «hot/cold 분리 · FTS5 external-content 동기화 및 추가 실측» 측정 (읽기 전용).

5차 보고(상태줄 1회 파일 열기 · 중복 25ms)와 다른 근거:
1) hot/cold — 매 프롬프트·Stop 마다 통째로 읽히는 원장 2개의 «열린(hot) 행 vs 닫힌(cold) 행» 바이트·json.loads 시간.
   열린 행만 따로 직렬화해 파싱했을 때 시간도 잰다 (분리했을 때의 상한 이득 [추정] · 생산 코드 변경 없음).
   읽기 빈도 = sessions.db(mode=ro) hook_events 의 최근 7일 UserPromptSubmit·Stop 수 [확인 · 훅 실행 기록] ×
   훅 1회당 읽기 1회 [추정 · 정적 참조만 확인].
2) FTS5 — kit 상태 DB 전부의 FTS 가상 표 종류(external content 여부)·원본 표와 rowid/내용 일치·journal 모드·WAL 크기.
사용: python -X utf8 -B 63df9e89_hot_cold_fts_20261223.py <kit_root>
"""
import glob
import json
import os
import sqlite3
import statistics
import sys
import time

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
REPEAT = 7


def parse_ms(txt):
    v = []
    for _ in range(REPEAT):
        s = time.perf_counter_ns()
        json.loads(txt)
        v.append((time.perf_counter_ns() - s) / 1e6)
    return {"first": round(v[0], 2), "p50": round(statistics.median(v), 2), "max": round(max(v), 2)}


def b(o):
    return len(json.dumps(o, ensure_ascii=False).encode("utf-8"))


out = {"hot_cold": {}, "fts": [], "readers": {}}

# ── 1a. request-ledger.json ─────────────────────────────────────────────
p = os.path.join(ROOT, ".claude", "state", "request-ledger.json")
txt = open(p, encoding="utf-8").read()
d = json.loads(txt)
reqs = d.get("requests") or []
HOT = {"pending", "in_progress", "partial", "blocked"}      # 아직 닫히지 않은 상태 (Stop 게이트가 보는 것)
by = {}
for r in reqs:
    s = r.get("status")
    by.setdefault(s, [0, 0])
    by[s][0] += 1
    by[s][1] += b(r)
hot = [r for r in reqs if r.get("status") in HOT]
semi = [r for r in reqs if r.get("status") == "deferred"]
hot_doc = json.dumps({**{k: v for k, v in d.items() if k != "requests"}, "requests": hot + semi}, ensure_ascii=False)
out["hot_cold"]["request-ledger.json"] = {
    "file_bytes": os.path.getsize(p), "rows": len(reqs),
    "by_status": {k: {"rows": n, "bytes": by_} for k, (n, by_) in sorted(by.items(), key=lambda kv: -kv[1][1])},
    "hot_statuses": sorted(HOT), "hot_rows": len(hot), "deferred_rows": len(semi),
    "hot_plus_deferred_bytes": len(hot_doc.encode("utf-8")),
    "parse_full_ms": parse_ms(txt), "parse_hot_plus_deferred_ms": parse_ms(hot_doc),
}

# ── 1b. .ai-collab/state.json ───────────────────────────────────────────
p = os.path.join(ROOT, ".ai-collab", "state.json")
txt = open(p, encoding="utf-8").read()
s = json.loads(txt)
done = set((s.get("review_items_done") or {}).keys())
sec = {}
for k in ("review_items_seen", "review_items_criteria", "review_items_required"):
    m = s.get(k) or {}
    cold = {i: v for i, v in m.items() if i in done}
    sec[k] = {"items": len(m), "items_done": len(cold), "bytes": b(m), "bytes_done": b(cold)}
top = {k: b(v) for k, v in s.items()}
hot_s = {k: ({i: v for i, v in val.items() if i not in done} if k in sec and isinstance(val, dict) else val)
         for k, val in s.items() if k not in ("review_items_history", "replan_history")}
hot_s_txt = json.dumps(hot_s, ensure_ascii=False)
out["hot_cold"][".ai-collab/state.json"] = {
    "file_bytes": os.path.getsize(p), "top_keys_bytes": dict(sorted(top.items(), key=lambda kv: -kv[1])),
    "done_items": len(done), "sections_done_vs_open": sec,
    "history_lists_bytes": top.get("review_items_history", 0) + top.get("replan_history", 0),
    "hot_only_bytes": len(hot_s_txt.encode("utf-8")),
    "parse_full_ms": parse_ms(txt), "parse_hot_only_ms": parse_ms(hot_s_txt),
}

# ── 1c. 읽기 빈도 (실기록 훅 실행 수) ───────────────────────────────────
db = os.path.join(ROOT, ".claude", "state", "sessions.db")
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
mx = con.execute("SELECT max(ts) FROM hook_events").fetchone()[0]
since = con.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ', ?, '-7 days')", (mx,)).fetchone()[0]
cnt = dict(con.execute("SELECT hook_name, count(*) FROM hook_events WHERE ts>=? AND hook_name IN "
                       "('UserPromptSubmit','Stop') GROUP BY 1", (since,)).fetchall())
con.close()
out["readers"] = {"window": [since, mx], "hook_events_7d": cnt,
                  "static_readers_request_ledger": [".claude/hooks/prompt/ledger_auto_register.py",
                                                    ".claude/hooks/stop-request-ledger-gate.sh",
                                                    ".claude/hooks/tool/protect_critical_files.py"],
                  "static_readers_ai_collab_state": [".claude/hooks/prompt/_common.py", ".claude/hooks/tool-dispatch.py"]}
rl = out["hot_cold"]["request-ledger.json"]
n7 = cnt.get("UserPromptSubmit", 0) + cnt.get("Stop", 0)
out["readers"]["request_ledger_parse_ms_7d_estimate"] = {
    "full": round(n7 * rl["parse_full_ms"]["p50"], 1), "hot_plus_deferred": round(n7 * rl["parse_hot_plus_deferred_ms"]["p50"], 1),
    "assumption": "UserPromptSubmit·Stop 1회당 원장 1회 파싱 [추정]"}

# ── 2. FTS5 ────────────────────────────────────────────────────────────
dbs = sorted(set(glob.glob(os.path.join(ROOT, ".claude", "state", "*.db")) +
                 glob.glob(os.path.join(ROOT, ".claude", "state", "*", "*.db")) +
                 glob.glob(os.path.join(ROOT, ".claude", "state", "*", "*.sqlite3"))))
for path in dbs:
    rec = {"db": os.path.relpath(path, ROOT).replace("\\", "/"), "bytes": os.path.getsize(path),
           "wal_bytes": os.path.getsize(path + "-wal") if os.path.exists(path + "-wal") else 0}
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        rec["journal_mode"] = c.execute("PRAGMA journal_mode").fetchone()[0]
        vt = c.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND sql LIKE 'CREATE VIRTUAL TABLE%'").fetchall()
        rec["virtual_tables"] = []
        for name, sql in vt:
            low = (sql or "").lower()
            t = {"name": name, "module": "fts5" if "fts5" in low else "fts4" if "fts4" in low else "other",
                 "external_content": "content=" in low.replace(" ", "") and "content=''" not in low.replace(" ", ""),
                 "contentless": "content=''" in low.replace(" ", "")}
            try:
                t["rows"] = c.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            except sqlite3.Error as e:
                t["rows_error"] = str(e)
            rec["virtual_tables"].append(t)
        if any(t["name"] == "improvements_fts" for t in rec["virtual_tables"]):
            src = {r[0]: r[1:] for r in c.execute(
                "SELECT id, coalesce(title,''), coalesce(hypothesis,''), coalesce(method,''), coalesce(conditions,''), coalesce(effect,'') FROM improvements")}
            fts = {r[0]: r[1:] for r in c.execute(
                "SELECT rowid, title, hypothesis, method, conditions, effect FROM improvements_fts")}
            mism = [i for i in set(src) & set(fts) if tuple(src[i]) != tuple(fts[i])]
            rec["improvements_sync"] = {"source_rows": len(src), "fts_rows": len(fts),
                                        "missing_in_fts": len(set(src) - set(fts)), "orphan_in_fts": len(set(fts) - set(src)),
                                        "content_mismatch": len(mism), "mismatch_ids_sample": sorted(mism)[:10],
                                        "missing_ids_sample": sorted(set(src) - set(fts))[:10],
                                        "orphan_ids_sample": sorted(set(fts) - set(src))[:10]}
        c.close()
    except sqlite3.Error as e:
        rec["error"] = str(e)
    out["fts"].append(rec)
out["fts_summary"] = {
    "dbs": len(dbs),
    "virtual_tables": sum(len(r.get("virtual_tables") or []) for r in out["fts"]),
    "external_content_tables": sum(1 for r in out["fts"] for t in (r.get("virtual_tables") or []) if t["external_content"]),
}
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
