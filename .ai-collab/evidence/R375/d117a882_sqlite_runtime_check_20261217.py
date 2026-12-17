"""d117a882 — SQLite 실행기 격리 검증 (판정 5ec74d3b «추가 데이터 안전 결정»).

임시 폴더의 새 DB 로만 돈다. 운영 DB·설치된 Python·저널 모드는 건드리지 않는다.
같은 조건을 현재 판과 후보 판에 각각 실행해 비교한다 (후보 = _sqlite3 확장과 sqlite3.dll 이 든 폴더를 PYTHONPATH 로 지정).

  python d117a882_sqlite_runtime_check_20261217.py [--writers 4] [--seconds 20] [--out 결과.json]

확인: ① 판·영향 범위 ② 여러 프로세스 동시 쓰기 + 체크포인트 → 성공했다고 답한 행이 모두 있는가 ③ 무결성 ④ 온라인 백업 → 복원본 일치
      ⑤ 쓰는 중 강제 종료 → 다시 열었을 때 무결성과 확정 행 보존 ⑥ 저장소의 실제 스키마 생성
한계: WAL-reset 결함은 매우 드문 경쟁이라 여기서 손상 0 이어도 «영향 없음» 의 증명이 아니다 (공식 문서: 시험용 코드 없이는 재현이 어려움).
"""
import argparse
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NW = 0x08000000 if os.name == "nt" else 0


def affected(v):
    """공식 문서 wal.html 11절: 3.7.0 ~ 3.51.2 영향 · 3.51.3 이상과 3.50.7+/3.44.6+ 수정."""
    t = tuple(int(x) for x in v.split("."))
    return not (t >= (3, 51, 3) or (3, 50, 7) <= t < (3, 51, 0) or (3, 44, 6) <= t < (3, 45, 0)) and t >= (3, 7, 0)


def conn(db):
    c = sqlite3.connect(db, timeout=30, isolation_level=None)
    c.execute("PRAGMA busy_timeout=30000")
    return c


def child(db, who, seconds, ack):
    c, r, n, end = conn(db), random.Random(who), 0, time.time() + seconds
    with open(ack, "a", encoding="ascii") as f:
        while time.time() < end:
            k = r.randint(1, 5)
            c.execute("BEGIN IMMEDIATE")
            c.executemany("INSERT INTO t(w,n,body) VALUES (?,?,?)", [(who, n + i, "x" * r.randint(10, 3000)) for i in range(k)])
            c.execute("COMMIT")
            n += k
            f.write(f"{n}\n")                            # COMMIT 이 끝난 뒤에만 «확정» 으로 적는다
            f.flush()
            if r.random() < 0.15:
                try:
                    c.execute("PRAGMA wal_checkpoint(%s)" % r.choice(["PASSIVE", "RESTART", "TRUNCATE"])).fetchall()
                except sqlite3.OperationalError:
                    pass


def spawn(db, w, sec, ack):
    return subprocess.Popen([sys.executable, "-X", "utf8", __file__, "--child", str(db), str(w), str(sec), str(ack)], creationflags=NW)


def verify(db, acks):
    c = conn(db)
    ok = c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    lost = 0
    for w, a in acks.items():
        want = int((a.read_text().split() or ["0"])[-1])
        have = {x[0] for x in c.execute("SELECT n FROM t WHERE w=?", (w,))}
        lost += sum(i not in have for i in range(want))
    total = c.execute("SELECT COUNT(*) FROM t").fetchone()[0]
    c.close()
    return {"integrity_ok": ok, "lost_confirmed_rows": lost, "rows": total}


def new_db(p):
    c = conn(p)
    mode = c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    c.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, w INT, n INT, body TEXT, UNIQUE(w,n))")
    c.close()
    return mode


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        child(sys.argv[2], int(sys.argv[3]), float(sys.argv[4]), sys.argv[5])
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--writers", type=int, default=4)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--out")
    a = ap.parse_args()
    import _sqlite3
    v = sqlite3.sqlite_version
    src = sqlite3.connect(":memory:").execute("SELECT sqlite_source_id()").fetchone()[0]
    out = {"version": v, "source_id": src, "in_affected_range": affected(v), "python": sys.version.split()[0],
           "extension_dir": "설치본" if Path(_sqlite3.__file__).is_relative_to(Path(sys.base_prefix)) else "격리 폴더"}
    with tempfile.TemporaryDirectory(prefix="orca-sqlite-", ignore_cleanup_errors=True) as d:
        d = Path(d)
        # ② ③ 동시 쓰기 + 체크포인트
        db = d / "a.db"
        out["journal_mode"] = new_db(db)
        acks = {w: d / f"a{w}.txt" for w in range(a.writers)}
        ps = [spawn(db, w, a.seconds, p) for w, p in acks.items()]
        rc = [p.wait(a.seconds + 90) for p in ps]
        out["concurrent"] = {"rc": rc, **verify(db, acks)}
        # ④ 온라인 백업 → 복원본
        s, t = conn(db), sqlite3.connect(d / "b.db")
        s.backup(t)
        same = s.execute("SELECT COUNT(*),SUM(LENGTH(body)) FROM t").fetchone() == t.execute("SELECT COUNT(*),SUM(LENGTH(body)) FROM t").fetchone()
        out["backup"] = {"integrity_ok": t.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "same_content": same}
        s.close()
        t.close()
        # ⑤ 쓰는 중 강제 종료 5회 (이 스크립트가 띄운 프로세스만)
        kills = []
        for i in range(5):
            db = d / f"k{i}.db"
            new_db(db)
            acks = {w: d / f"k{i}_{w}.txt" for w in range(a.writers)}
            ps = [spawn(db, w, 60, p) for w, p in acks.items()]
            t_end = time.time() + 30
            while time.time() < t_end and not all(p.exists() and p.stat().st_size for p in acks.values()):
                time.sleep(0.05)
            time.sleep(0.5 + i * 0.3)
            for p in ps:
                p.kill()
            for p in ps:
                p.wait(30)
            kills.append(verify(db, acks))
        out["killed"] = {"runs": len(kills), "integrity_ok": all(k["integrity_ok"] for k in kills),
                         "lost_confirmed_rows": sum(k["lost_confirmed_rows"] for k in kills), "rows": sum(k["rows"] for k in kills)}
        # ⑥ 실제 스키마
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(d / "kit"), "ORCHESTRATION_ROOT": str(d / "kit")}
        (d / "kit/.claude/state").mkdir(parents=True)
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/init-state-db.py")], env=env, cwd=d / "kit",
                           capture_output=True, text=True, encoding="utf-8", timeout=120, creationflags=NW)
        k = d / "kit/.claude/state/orca.db"
        n = None
        if k.exists():
            c = sqlite3.connect(k)
            n = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            c.close()
        out["kit_schema"] = {"rc": r.returncode, "tables": n, "isolated": k.exists()}
    out["pass"] = bool(out["concurrent"]["integrity_ok"] and not out["concurrent"]["lost_confirmed_rows"] and not any(out["concurrent"]["rc"])
                       and out["backup"]["integrity_ok"] and out["backup"]["same_content"] and out["killed"]["integrity_ok"]
                       and not out["killed"]["lost_confirmed_rows"] and out["kit_schema"]["rc"] == 0 and out["kit_schema"]["isolated"])
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    print(txt)
    if a.out:
        Path(a.out).write_text(txt + "\n", encoding="utf-8", newline="\n")
    return 0 if out["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
