"""37432fa8 잔여 «FTS 동기화 실측» (12-23) — 개선 DB(improvement.db) 본표 improvements ↔ 독립 FTS5 표 improvements_fts.

운영 DB 는 읽기만 한다: sqlite backup API 로 임시 사본을 만들고 모든 검사·쓰기 시험은 사본에서.
  A. 실데이터 일치: rowid 집합 차이 · 색인 열 5개 내용 불일치 · FTS5 'integrity-check'
  B. 정적 대조: improvements 쓰기 경로가 색인 열을 바꾸면 같은 함수에서 _fts_sync 를 부르는가 (소스 줄)
  C. 동기화 지연: 사본에서 _fts_sync 를 N 행에 실행한 시간 (ms/행 · 중앙값·p95)
  D. 원자성: 같은 트랜잭션 안 갱신+동기화 뒤 rollback → 본표·색인 둘 다 원상 (불일치 0)
  E. 부하 [예시 데이터]: 사본에 합성 행 2,000개 add_improvement (행마다 _fts_sync) → 행당 시간 · 일치 · integrity
  G. 강제 종료 복구 [예시 데이터]: 사본에 쓰기 중인 자식 프로세스를 3회 강제 종료(kill) → 재연결 뒤 일치 · integrity
  F. 동시 쓰기 [예시 데이터]: 사본에 연결 4개(스레드)가 각 250행 동시 add_improvement + set_result → busy 오류 수 · 일치 · integrity
"""
import json
import re
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import improvement_db as idb  # noqa: E402

COLS = ("title", "hypothesis", "method", "conditions", "effect")


def snapshot(src: Path, dst: Path) -> None:
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(str(dst))
    s.backup(d)
    s.close()
    d.close()


def consistency(c: sqlite3.Connection) -> dict:
    base = {r[0]: tuple(x or "" for x in r[1:]) for r in c.execute(f"SELECT id, {', '.join(COLS)} FROM improvements")}
    fts = {r[0]: tuple(x or "" for x in r[1:]) for r in c.execute(f"SELECT rowid, {', '.join(COLS)} FROM improvements_fts")}
    only_base, only_fts = sorted(set(base) - set(fts)), sorted(set(fts) - set(base))
    mism = sorted(k for k in set(base) & set(fts) if base[k] != fts[k])
    try:
        c.execute("INSERT INTO improvements_fts(improvements_fts) VALUES('integrity-check')")
        integ = "ok"
    except sqlite3.DatabaseError as e:
        integ = f"FAIL: {e}"
    return {"rows_base": len(base), "rows_fts": len(fts), "only_base": only_base[:20], "only_base_n": len(only_base),
            "only_fts": only_fts[:20], "only_fts_n": len(only_fts), "content_mismatch_n": len(mism), "content_mismatch": mism[:20],
            "integrity_check": integ}


def static_paths() -> list:
    src = (ROOT / ".claude" / "scripts" / "lib" / "improvement_db.py").read_text(encoding="utf-8").splitlines()
    out = []
    fn_start = 0
    for i, ln in enumerate(src, 1):
        if ln.startswith("def "):
            fn_start = i
        m = re.search(r'"(UPDATE improvements SET [^"]*|INSERT INTO improvements \([^"]*)', ln)
        if not m:
            continue
        stmt = m.group(1)
        cols = set(re.findall(r"\b(" + "|".join(COLS) + r")\b", stmt))
        if stmt.startswith("INSERT"):
            # 다음 줄까지 이어지는 열 목록 포함
            stmt2 = stmt + " " + (src[i] if i < len(src) else "")
            cols = set(re.findall(r"\b(" + "|".join(COLS) + r")\b", stmt2))
        end = next((j for j in range(i, len(src)) if src[j].startswith("def ")), len(src))
        syncs = [j + 1 for j in range(i - 1, min(end, i + 12)) if "_fts_sync(" in src[j]]
        out.append({"line": i, "kind": stmt.split()[0], "indexed_cols_written": sorted(cols),
                    "fts_sync_within_12_lines": syncs[:1], "ok": (not cols) or bool(syncs)})
    return out


def timing(c: sqlite3.Connection, n: int = 300) -> dict:
    ids = [r[0] for r in c.execute("SELECT id FROM improvements ORDER BY id DESC LIMIT ?", (n,))]
    ms = []
    for iid in ids:
        t0 = time.perf_counter()
        idb._fts_sync(c, iid)
        ms.append((time.perf_counter() - t0) * 1000)
    c.commit()
    if not ms:
        return {"n": 0}
    q = statistics.quantiles(ms, n=20) if len(ms) >= 20 else [max(ms)] * 19
    return {"n": len(ms), "median_ms": round(statistics.median(ms), 3), "p95_ms": round(q[18], 3), "max_ms": round(max(ms), 3)}


def atomicity(c: sqlite3.Connection) -> dict:
    iid = c.execute("SELECT id FROM improvements ORDER BY id LIMIT 1").fetchone()
    if not iid:
        return {"skipped": "행 없음"}
    iid = iid[0]
    before = consistency(c)
    c.execute("BEGIN")
    c.execute("UPDATE improvements SET title = title || ' [rollback-probe]' WHERE id=?", (iid,))
    idb._fts_sync(c, iid)
    mid_hit = c.execute("SELECT count(*) FROM improvements_fts WHERE improvements_fts MATCH ?", ('"rollback-probe"',)).fetchone()[0]
    c.execute("ROLLBACK")
    after = consistency(c)
    gone = c.execute("SELECT count(*) FROM improvements_fts WHERE improvements_fts MATCH ?", ('"rollback-probe"',)).fetchone()[0]
    return {"probe_id": iid, "visible_inside_tx": mid_hit, "visible_after_rollback": gone,
            "mismatch_before": before["content_mismatch_n"], "mismatch_after": after["content_mismatch_n"],
            "integrity_after": after["integrity_check"]}


def load(cp: Path, n: int = 2000) -> dict:
    c = sqlite3.connect(str(cp))   # 함수가 스스로 commit (운영 호출과 같은 기본 연결 방식)
    ms = []
    for i in range(n):
        t0 = time.perf_counter()
        idb.add_improvement(c, f"합성 개선 {i} 캐시 정리", hypothesis=f"가설 {i} 디스크 IO 줄임", method="방법 예시",
                            conditions=f"조건 {i % 17}")
        ms.append((time.perf_counter() - t0) * 1000)
    q = statistics.quantiles(ms, n=20)
    out = {"n": n, "median_ms_per_row": round(statistics.median(ms), 3), "p95_ms": round(q[18], 3), "max_ms": round(max(ms), 3),
           "consistency": consistency(c)}
    hit = c.execute("SELECT count(*) FROM improvements_fts WHERE improvements_fts MATCH ?", ('"합성"',)).fetchone()[0]
    out["fts_match_synthetic"] = hit
    c.close()
    return out


def concurrent(cp: Path, workers: int = 4, per: int = 250) -> dict:
    import threading
    errs, done = [], [0]
    lock = threading.Lock()

    def w(k):
        c = sqlite3.connect(str(cp), timeout=30)   # 운영 호출과 같은 기본 연결 · 함수가 스스로 commit
        c.execute("PRAGMA busy_timeout=30000")
        for i in range(per):
            try:
                iid, _ = idb.add_improvement(c, f"동시 {k}-{i}", hypothesis="동시 쓰기 시험", conditions=f"w{k}")
                if iid and i % 3 == 0:
                    idb.set_result(c, iid, "failed", effect=f"효과 {k}-{i}", reason="시험")
                with lock:
                    done[0] += 1
            except Exception as e:  # noqa: BLE001 — 오류 종류를 그대로 센다
                with lock:
                    errs.append(type(e).__name__ + ": " + str(e)[:80])
                try:
                    c.rollback()
                except sqlite3.Error:
                    pass
        c.close()
    t0 = time.perf_counter()
    ts = [threading.Thread(target=w, args=(k,)) for k in range(workers)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    c = sqlite3.connect(str(cp), isolation_level=None)
    out = {"workers": workers, "per_worker": per, "committed": done[0], "errors_n": len(errs), "errors": errs[:10],
           "sec": round(time.perf_counter() - t0, 2), "journal_mode": c.execute("PRAGMA journal_mode").fetchone()[0],
           "consistency": consistency(c)}
    c.close()
    return out


CHILD = r"""
import sys, sqlite3
sys.path.insert(0, sys.argv[2])
import improvement_db as idb
c = sqlite3.connect(sys.argv[1], timeout=30)
i = 0
while True:
    idb.add_improvement(c, f"강제종료 {sys.argv[3]}-{i}", hypothesis="복구 시험 " * 20, conditions="kill")
    i += 1
"""


def crash(cp: Path, rounds: int = 3, run_sec: float = 1.5) -> dict:
    import subprocess
    res = []
    for r in range(rounds):
        pr = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", CHILD, str(cp), str(ROOT / ".claude" / "scripts" / "lib"), str(r)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        time.sleep(run_sec)
        pr.kill()
        pr.wait(timeout=30)
        c = sqlite3.connect(str(cp), isolation_level=None)
        cons = consistency(c)
        n = c.execute("SELECT count(*) FROM improvements WHERE title LIKE ?", (f"강제종료 {r}-%",)).fetchone()[0]
        c.close()
        res.append({"round": r, "rc": pr.returncode, "rows_written_before_kill": n,
                    "mismatch": cons["content_mismatch_n"] + cons["only_base_n"] + cons["only_fts_n"], "integrity": cons["integrity_check"]})
    return {"rounds": res, "all_consistent": all(x["mismatch"] == 0 and x["integrity"] == "ok" for x in res)}


def main():
    src = idb.db_path()
    tmp = Path(tempfile.mkdtemp(prefix="fts-sync-"))
    try:
        cp = tmp / "improvement.db"
        snapshot(src, cp)
        c = sqlite3.connect(str(cp), isolation_level=None)
        out = {"source": str(src.relative_to(ROOT)).replace("\\", "/"), "source_bytes": src.stat().st_size,
               "A_real_consistency": consistency(c), "B_static_write_paths": static_paths()}
        c.isolation_level = ""
        out["C_sync_timing"] = timing(c)
        c.isolation_level = None
        out["D_atomic_rollback"] = atomicity(c)
        out["A_after_resync_consistency"] = consistency(c)
        c.close()
        out["E_load_synthetic"] = load(cp)
        out["F_concurrent_synthetic"] = concurrent(cp)
        out["G_crash_kill_synthetic"] = crash(cp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
