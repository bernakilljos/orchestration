# -*- coding: utf-8 -*-
"""R375@2f1a5cb7 잔여 «호출별 read/open/stat/parse/hash 비용 · 토큰 · 실제 물리 I/O» 측정 (읽기 전용).

afd6633e 인벤토리(크기·개수·변경률 · 내용 안 읽음)와 다른 근거:
A. 실기록 — .claude/state/sessions.db (mode=ro) tool_calls: 이 kit 세션들의 Read 호출을 파일별로 세어
   «모델이 실제로 읽은 횟수·결과 글자 수(=컨텍스트로 들어간 양)» 를 낸다 (atime 대신 호출 기록 = 접근 빈도).
B. 호출별 비용 — A 의 상위 파일(존재하는 것)에 대해 이 프로세스에서 stat·open·read·json/ast parse·sha256·zlib(6)
   을 각 REPEAT 회 재고 중앙값(µs) · psutil io_counters 로 이 프로세스의 논리 I/O(read_count/read_bytes) 차분.
   첫 회(차가울 수 있음)와 나머지(OS 캐시 따뜻함)를 나눠 기록 — 물리 디스크 읽기 여부는 프로세스 단위로 알 수 없음 [미확인].
사용: python -X utf8 -B 2f1a5cb7_call_cost_20261223.py <kit_root>
"""
import ast
import hashlib
import json
import os
import sqlite3
import statistics
import sys
import time
import zlib

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
TOP = 40
REPEAT = 7

# ── A. 실기록: Read 호출 빈도·결과 크기 ─────────────────────────────────────
db = os.path.join(ROOT, ".claude", "state", "sessions.db")
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
proj = os.path.normcase(ROOT)
sess = {sid: (cwd or "") for sid, cwd in con.execute("SELECT session_id, cwd FROM sessions")}
by_file, tool_tot, span = {}, {}, con.execute("SELECT min(ts), max(ts) FROM tool_calls").fetchone()
for tool, brief, rl, sid in con.execute(
        "SELECT tool_name, input_brief, result_len, session_id FROM tool_calls WHERE tool_name IN ('Read','Grep','Glob')"):
    tool_tot.setdefault(tool, [0, 0])
    tool_tot[tool][0] += 1
    tool_tot[tool][1] += rl or 0
    if tool != "Read":
        continue
    try:
        fp = json.loads(brief).get("file_path")
    except (ValueError, TypeError, AttributeError):
        fp = None
    if not fp:
        continue
    p = os.path.normcase(os.path.abspath(fp))
    if not p.startswith(proj + os.sep):
        continue                      # 이 kit 파일만 (다른 프로젝트·임시 폴더 제외)
    r = by_file.setdefault(p, {"reads": 0, "result_chars": 0, "partial": 0, "sessions": set(), "shown": os.path.abspath(fp)})
    r["reads"] += 1
    r["result_chars"] += rl or 0
    r["sessions"].add(sid)
    try:
        if json.loads(brief).get("offset") or json.loads(brief).get("limit"):
            r["partial"] += 1
    except (ValueError, TypeError, AttributeError):
        pass
con.close()
reads = sorted(by_file.items(), key=lambda kv: -kv[1]["reads"])
n_files = len(reads)
tot_reads = sum(v["reads"] for _, v in reads)
tot_chars = sum(v["result_chars"] for _, v in reads)
dist = {"1": 0, "2-4": 0, "5-19": 0, "20+": 0}
for _, v in reads:
    n = v["reads"]
    dist["1" if n == 1 else "2-4" if n <= 4 else "5-19" if n <= 19 else "20+"] += 1
top10 = sum(v["reads"] for _, v in reads[:max(1, n_files // 10)])
part_a = {
    "tool_calls_span": span, "tool_totals_all_projects": {k: {"calls": a, "result_chars": b} for k, (a, b) in tool_tot.items()},
    "kit_read_files": n_files, "kit_read_calls": tot_reads, "kit_read_result_chars": tot_chars,
    "partial_read_calls": sum(v["partial"] for _, v in reads),
    "reads_per_file_distribution": dist,
    "top10pct_files_share_of_reads": round(top10 / tot_reads, 4) if tot_reads else None,
    "top": [{"path": os.path.relpath(v["shown"], ROOT).replace("\\", "/"), "reads": v["reads"], "result_chars": v["result_chars"],
             "partial": v["partial"], "sessions": len(v["sessions"])} for p, v in reads[:TOP]],
}

# ── B. 호출별 비용 (상위 파일 · 존재하는 것만) ──────────────────────────────
try:
    import psutil
    me = psutil.Process()
except Exception:  # noqa: BLE001
    psutil = me = None


def io():
    if me is None:
        return None
    c = me.io_counters()
    return {"read_count": c.read_count, "read_bytes": c.read_bytes, "other_count": c.other_count}


def t_us(fn):
    s = time.perf_counter_ns()
    fn()
    return (time.perf_counter_ns() - s) / 1000.0


rows = []
io0 = io()
for p, v in reads[:TOP]:
    if not os.path.isfile(p):
        continue
    size = os.stat(p).st_size
    m = {"stat": [], "open_close": [], "read": [], "parse": [], "sha256": [], "zlib6": []}
    data = b""
    parse_kind = "json" if p.endswith(".json") else "ast" if p.endswith(".py") else None
    for _ in range(REPEAT):
        m["stat"].append(t_us(lambda: os.stat(p)))
        m["open_close"].append(t_us(lambda: open(p, "rb").close()))

        def rd():
            nonlocal_data[0] = open(p, "rb").read()
        nonlocal_data = [b""]
        m["read"].append(t_us(rd))
        data = nonlocal_data[0]
        txt = data.decode("utf-8", "replace")
        if parse_kind == "json":
            try:
                m["parse"].append(t_us(lambda: json.loads(txt)))
            except ValueError:
                parse_kind = "json(오류)"
        elif parse_kind == "ast":
            try:
                m["parse"].append(t_us(lambda: ast.parse(txt)))
            except SyntaxError:
                parse_kind = "ast(오류)"
        m["sha256"].append(t_us(lambda: hashlib.sha256(data).digest()))
        m["zlib6"].append(t_us(lambda: zlib.compress(data, 6)))
    rows.append({"path": os.path.relpath(v["shown"], ROOT).replace("\\", "/"), "bytes": size, "reads_recorded": v["reads"],
                 "parse_kind": parse_kind,
                 "first_us": {k: round(x[0], 1) for k, x in m.items() if x},
                 "warm_p50_us": {k: round(statistics.median(x[1:]), 1) for k, x in m.items() if len(x) > 1}})
io1 = io()


def wsum(key):
    """기록된 Read 횟수로 가중한 1회 따뜻한 비용 합 (µs) — 실제 호출이 같은 방식이라고 가정 [추정]."""
    return round(sum(r["warm_p50_us"].get(key, 0) * r["reads_recorded"] for r in rows), 1)


part_b = {
    "files_measured": len(rows), "repeat": REPEAT,
    "process_io_delta": ({k: io1[k] - io0[k] for k in io0} if io0 and io1 else None),
    "bytes_measured_once": sum(r["bytes"] for r in rows),
    "weighted_by_recorded_reads_us": {k: wsum(k) for k in ("stat", "open_close", "read", "parse", "sha256", "zlib6")},
    "rows": rows,
}
try:
    load = {"cpu_pct_1s": psutil.cpu_percent(interval=1.0), "mem_pct": psutil.virtual_memory().percent,
            "pytest_procs": sum(1 for x in psutil.process_iter(["cmdline"])
                                if any("pytest" in str(a) for a in (x.info.get("cmdline") or [])))} if psutil else None
except Exception:  # noqa: BLE001
    load = None
json.dump({"root_hint": "<kit_root>", "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "load_at_end": load,
           "A_recorded_reads": part_a, "B_call_cost": part_b}, sys.stdout, ensure_ascii=False, indent=1)
