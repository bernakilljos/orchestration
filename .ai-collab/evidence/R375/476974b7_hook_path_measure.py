"""R375 476974b7 — «실제 훅 경로» 격리 표적 재현 (운영 orca.db 무관 · 임시 프로젝트 복사본).

기존 fixture(476974b7_fixture_load_measure.py)는 state_db.bounded_insert 를 직접 불렀다. 이 측정기는 운영과 같은 진입점
`python -X utf8 <proj>/.claude/hooks/tool-dispatch.py post` 를 PostToolUse(Edit) stdin 으로 띄운다 →
verify_after_edit_logger → verify-after-edit-logger.record_edit → bounded_insert(stream="verify_after_edit_patterns") ·
enforce_file_naming → audit_file_write(stream="file_audit") 가 실제로 탄다.

시나리오: normal(동시 M 프로세스 × N 이벤트) · contended(+ 0.3초 쓰기 잠금/0.2초 쉼 반복 locker)
측정: 훅 1회 wall(전체 post 처리기 포함 · DB 예산 0.5초와 다른 값이라 따로 표기) · drain 전/후 DB 행 · 스풀 잔여 ·
      유실(이벤트−행) · 중복(같은 eid 2행+) · 순서(같은 파일 edit_count 가 1..k 연속인지) · 로그 [SKIP] 사유 집계.
1f88ce4d 보완(12-17): 임시 복사본의 state_db.bounded_insert 만 감싸 «안쪽 DB 기록 시간»을 따로 남긴다(원본 소스 무변경) ·
      unique 시나리오 = 사건마다 다른 파일 이름(=사건 ID) → 보낸 ID 집합과 DB 행의 ID 집합을 하나씩 대조(개수 비교 아님).
사용법: python 476974b7_hook_path_measure.py <kit> <out.json> [M] [N] [scenario normal|contended|unique|unique_contended|both|all]
"""
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

KIT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
M = int(sys.argv[3]) if len(sys.argv) > 3 else 4
N = int(sys.argv[4]) if len(sys.argv) > 4 else 20
SCEN = sys.argv[5] if len(sys.argv) > 5 else "both"
NOWIN = 0x08000000 if os.name == "nt" else 0


PROBE = '''

# --- 측정용 (임시 복사본에만 붙는다) ---
_bi_orig = bounded_insert


def bounded_insert(db_path, kind, ops, budget=None, setup=(), stream=None):  # noqa: F811
  import json as _j, os as _o, time as _t
  t0 = _t.perf_counter()
  r = "raised"
  try:
    r = _bi_orig(db_path, kind, ops, budget, setup, stream)
    return r
  finally:
    ms = round(1000 * (_t.perf_counter() - t0), 2)
    fp = _o.environ.get("ORCA_476_PROBE")
    if fp:
      fd = _o.open(fp, _o.O_WRONLY | _o.O_APPEND | _o.O_CREAT | getattr(_o, "O_BINARY", 0))
      try:
        _o.write(fd, (_j.dumps({"kind": kind, "ms": ms, "r": r.split(":")[0], "budget": budget}) + "\\n").encode())
      finally:
        _o.close(fd)
'''


def make_project(tmp: Path) -> Path:
    proj = tmp / "proj"
    for sub in (".claude/hooks", ".claude/scripts", ".claude/config", ".claude/rules"):
        src = KIT / sub
        if src.exists():
            shutil.copytree(src, proj / sub, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "backups"))
    (proj / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (proj / ".claude" / "logs").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "ORCHESTRATION_ROOT": str(proj)}
    code = "import sys;sys.path.insert(0,sys.argv[1]);import state_db;state_db.init_schema()"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(proj / ".claude" / "scripts" / "lib")],
                       cwd=str(proj), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=60, creationflags=NOWIN)
    if r.returncode:
        raise RuntimeError("임시 계측 DB 정본 schema 초기화 실패: " + (r.stderr or "").strip()[-500:])
    (proj / "work").mkdir()
    sd = proj / ".claude" / "scripts" / "lib" / "state_db.py"
    sd.write_text(sd.read_text(encoding="utf-8") + PROBE, encoding="utf-8", newline="\n")
    return proj


def hook_once(proj: Path, fp: str, env: dict):
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "session_id": "measure-476974b7",
               "cwd": str(proj), "tool_input": {"file_path": fp, "old_string": "a", "new_string": "b"},
               "tool_response": {"filePath": fp, "success": True}}
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(proj / ".claude" / "hooks" / "tool-dispatch.py"), "post"],
                       input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, cwd=str(proj), timeout=60, creationflags=NOWIN)
    return time.perf_counter() - t0, r.returncode


def locker(db: Path, stop: threading.Event):
    while not stop.is_set():
        try:
            c = sqlite3.connect(db, timeout=0.05)
            c.execute("BEGIN IMMEDIATE")
            time.sleep(0.3)
            c.rollback()
            c.close()
        except sqlite3.Error:
            pass
        time.sleep(0.2)


def drain(proj: Path, env: dict):
    code = ("import sys;sys.path.insert(0,r'%s');import state_db as s;"
            "print(s.spool_drain(r'%s') if hasattr(s,'spool_drain') else 'no-drain')"
            % (proj / ".claude" / "scripts" / "lib", proj / ".claude" / "state" / "orca.db"))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, env=env,
                       timeout=120, creationflags=NOWIN)
    return (r.stdout or r.stderr).strip()[-200:]


def rows(proj: Path):
    c = sqlite3.connect(proj / ".claude" / "state" / "orca.db")
    try:
        va = c.execute("SELECT file_path, edit_count FROM verify_after_edit_patterns ORDER BY id").fetchall()
    except sqlite3.Error:
        va = []
    try:
        fa = [p for (p,) in c.execute("SELECT path FROM file_audit")]
    except sqlite3.Error:
        fa = None
    c.close()
    return va, fa


def id_match(sent, got):
    """보낸 사건 ID 와 행의 ID 를 하나씩 대조 — 유실 1·중복 1 이 서로 상쇄되지 않는다."""
    if got is None:
        return None
    norm = lambda x: Path(str(x).replace("\\", "/")).name  # noqa: E731
    a, b = Counter(map(norm, sent)), Counter(map(norm, got))
    return {"sent": sum(a.values()), "rows": sum(b.values()), "missing": sum((a - b).values()), "extra": sum((b - a).values())}


def inner(probe: Path):
    """안쪽 DB 기록 시간 (종류별) · 기록 없으면 None (미측정)."""
    if not probe.exists():
        return None
    by = {}
    for ln in probe.read_text(encoding="utf-8").splitlines():
        d = json.loads(ln)
        by.setdefault(d["kind"], []).append(d)
    out = {}
    for k, v in by.items():
        ms = sorted(x["ms"] for x in v)
        out[k] = {"calls": len(ms), "p50": statistics.median(ms), "p95": ms[int(0.95 * (len(ms) - 1))], "max": ms[-1],
                  "over_500ms": sum(1 for m in ms if m > 500), "results": dict(Counter(x["r"].split("+")[0] for x in v)),
                  "budget_args": sorted({str(x["budget"]) for x in v})}
    return out


def spool_left(proj: Path):
    d = proj / ".claude" / "state"
    return sum(1 for p in d.rglob("*") if p.is_file() and "spool" in str(p).lower())


def scenario(name: str):
    tmp = Path(tempfile.mkdtemp(prefix="orca-476974b7-hook-"))
    try:
        proj = make_project(tmp)
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PYTHONDONTWRITEBYTECODE": "1",
               "ORCA_476_PROBE": str(tmp / "probe.jsonl")}
        stop = threading.Event()
        lk = None
        if name.endswith("contended"):
            lk = threading.Thread(target=locker, args=(proj / ".claude" / "state" / "orca.db", stop), daemon=True)
            lk.start()
        lat, rcs, sent = [], [], []
        uniq = name.startswith("unique")
        lock = threading.Lock()

        def proc(i):
            for k in range(N):
                fp = str(proj / "work" / (f"e{i}_{k}.txt" if uniq else f"f{i}.txt"))   # 프로세스별 파일 = 흐름 안 순서 검사 대상
                w, rc = hook_once(proj, fp, env)
                with lock:
                    sent.append(fp)
                    lat.append(w)
                    rcs.append(rc)
        ths = [threading.Thread(target=proc, args=(i,)) for i in range(M)]
        t0 = time.perf_counter()
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        wall = time.perf_counter() - t0
        stop.set()
        if lk:
            lk.join(timeout=2)
        va0, fa0 = rows(proj)
        sp0 = spool_left(proj)
        dr = drain(proj, env)
        va, fa = rows(proj)
        per = {}
        for fp, cnt in va:
            per.setdefault(fp, []).append(cnt)
        order_bad = sum(1 for v in per.values() if v != list(range(1, len(v) + 1)))
        log = proj / ".claude" / "logs" / "verify-after-edit.log"
        skip = {}
        if log.exists():
            for ln in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if "[SKIP]" in ln:
                    why = ln.rsplit("—", 1)[-1].strip().split(":")[0]
                    skip[why] = skip.get(why, 0) + 1
        lat_s = sorted(lat)
        return {"scenario": name, "events": M * N, "procs": M, "per_proc": N, "wall_sec": round(wall, 2),
                "hook_rc": {str(k): rcs.count(k) for k in sorted(set(rcs))},
                "hook_wall_ms": {"p50": round(1000 * statistics.median(lat_s), 1),
                                 "p95": round(1000 * lat_s[int(0.95 * (len(lat_s) - 1))], 1),
                                 "max": round(1000 * lat_s[-1], 1)},
                "rows_before_drain": len(va0), "file_audit_before_drain": None if fa0 is None else len(fa0), "spool_files_before_drain": sp0,
                "drain": dr, "rows_after_drain": len(va), "file_audit_after_drain": None if fa is None else len(fa), "spool_files_after_drain": spool_left(proj),
                "lost": M * N - len(va), "files": len(per), "order_broken_files": order_bad, "skip_reasons": skip,
                "inner_db_ms": inner(tmp / "probe.jsonl"),
                "id_match_verify": id_match(sent, [p for p, _ in va]), "id_match_file_audit": id_match(sent, fa),
                "note": "hook_wall = tool-dispatch post 전체(모든 처리기·파이썬 기동 포함) · DB 예산 0.5초는 record_edit 안쪽 값"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    scen = {"both": ["normal", "contended"], "all": ["normal", "contended", "unique", "unique_contended"]}.get(SCEN, [SCEN])
    res = {"kit": str(KIT), "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0],
           "results": [scenario(s) for s in scen]}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False)[:1500])


if __name__ == "__main__":
    main()
