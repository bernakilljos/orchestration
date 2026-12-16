"""R375 476974b7 — «실제 훅 경로» 격리 표적 재현 (운영 orca.db 무관 · 임시 프로젝트 복사본).

기존 fixture(476974b7_fixture_load_measure.py)는 state_db.bounded_insert 를 직접 불렀다. 이 측정기는 운영과 같은 진입점
`python -X utf8 <proj>/.claude/hooks/tool-dispatch.py post` 를 PostToolUse(Edit) stdin 으로 띄운다 →
verify_after_edit_logger → verify-after-edit-logger.record_edit → bounded_insert(stream="verify_after_edit_patterns") ·
enforce_file_naming → audit_file_write(stream="file_audit") 가 실제로 탄다.

시나리오: normal(동시 M 프로세스 × N 이벤트) · contended(+ 0.3초 쓰기 잠금/0.2초 쉼 반복 locker)
측정: 훅 1회 wall(전체 post 처리기 포함 · DB 예산 0.5초와 다른 값이라 따로 표기) · drain 전/후 DB 행 · 스풀 잔여 ·
      유실(이벤트−행) · 중복(같은 eid 2행+) · 순서(같은 파일 edit_count 가 1..k 연속인지) · 로그 [SKIP] 사유 집계.
사용법: python 476974b7_hook_path_measure.py <kit> <out.json> [M] [N] [scenario normal|contended|both]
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
from pathlib import Path

KIT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
M = int(sys.argv[3]) if len(sys.argv) > 3 else 4
N = int(sys.argv[4]) if len(sys.argv) > 4 else 20
SCEN = sys.argv[5] if len(sys.argv) > 5 else "both"
NOWIN = 0x08000000 if os.name == "nt" else 0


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
        fa = c.execute("SELECT COUNT(*) FROM file_audit").fetchone()[0]
    except sqlite3.Error:
        fa = None
    c.close()
    return va, fa


def spool_left(proj: Path):
    d = proj / ".claude" / "state"
    return sum(1 for p in d.rglob("*") if p.is_file() and "spool" in str(p).lower())


def scenario(name: str):
    tmp = Path(tempfile.mkdtemp(prefix="orca-476974b7-hook-"))
    try:
        proj = make_project(tmp)
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PYTHONDONTWRITEBYTECODE": "1"}
        stop = threading.Event()
        lk = None
        if name == "contended":
            lk = threading.Thread(target=locker, args=(proj / ".claude" / "state" / "orca.db", stop), daemon=True)
            lk.start()
        lat, rcs = [], []
        lock = threading.Lock()

        def proc(i):
            for k in range(N):
                w, rc = hook_once(proj, str(proj / "work" / f"f{i}.txt"), env)   # 프로세스별 파일 = 흐름 안 순서 검사 대상
                with lock:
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
                "rows_before_drain": len(va0), "file_audit_before_drain": fa0, "spool_files_before_drain": sp0,
                "drain": dr, "rows_after_drain": len(va), "file_audit_after_drain": fa, "spool_files_after_drain": spool_left(proj),
                "lost": M * N - len(va), "files": len(per), "order_broken_files": order_bad, "skip_reasons": skip,
                "note": "hook_wall = tool-dispatch post 전체(모든 처리기·파이썬 기동 포함) · DB 예산 0.5초는 record_edit 안쪽 값"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    scen = ["normal", "contended"] if SCEN == "both" else [SCEN]
    res = {"kit": str(KIT), "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0],
           "results": [scenario(s) for s in scen]}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False)[:1500])


if __name__ == "__main__":
    main()
