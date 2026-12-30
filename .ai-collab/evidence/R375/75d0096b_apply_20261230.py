# -*- coding: utf-8 -*-
"""75d0096b 실행: 사용자 직접 승인(2026-12-30) 4,503건 삭제. 백업 → 잠금 안에서 준비 문서 해시 대조 → 삭제 → 남은 행 대조 → 확정. 다르면 전부 되돌림.

사용: python -X utf8 75d0096b_apply_20261230.py <운영 DB> <백업 폴더(새 폴더)>
"""
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

_s = importlib.util.spec_from_file_location("prep", Path(__file__).with_name("75d0096b_prepare_20261229.py"))
prep = importlib.util.module_from_spec(_s)
_s.loader.exec_module(prep)
EXPECT = {"file_audit": (2386, "87c3297fd8e4d348", "c04dfedeb4caaccc"), "ping_pong_tracker": (1204, "5468350d1810cf0e", "9791848d6a1722dc"),
          "verify_after_edit_patterns": (910, "5d6f337d81b967b8", "f25cb485e6f887b1"), "tech_gaps": (1, "dfbcf5a21b1ae876", "06cdbcb5906274d5"),
          "tech_discovery_runs": (1, "bf335a61bf8c81a3", "33fad350e4c3145a")}
CHILD = ("tech_candidates", "candidate_id", 387, 389, "somepkg: 1.0 → 2.0")


def main(src, dest):
    dest = Path(dest)
    dest.mkdir(parents=True)                       # 이미 있으면 멈춤 — 백업을 덮지 않는다
    con = sqlite3.connect(src, timeout=30, isolation_level=None)
    bak = sqlite3.connect(dest / "orca-before.db")
    con.backup(bak)
    assert bak.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    bak.close()
    out = {}
    con.execute("BEGIN IMMEDIATE")
    try:
        picked = {}
        with open(dest / "rows.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for name, (pk, col) in prep.TARGETS.items():
                cols = [r[1] for r in con.execute(f'PRAGMA table_info("{name}")')]
                rows, i, p = prep.table(con, name, pk), cols.index(pk), cols.index(col)
                test = [r for r in rows if prep.TEST.search(str(r[p] or ""))]
                got = (len(test), prep.digest([r[i] for r in test]), prep.digest(test))
                if got != EXPECT[name]:
                    raise RuntimeError(f"{name}: 준비 문서와 다름 {got}")
                picked[name] = (pk, [r[i] for r in test], prep.digest([r for r in rows if not prep.TEST.search(str(r[p] or ""))]))
                f.writelines(json.dumps({"t": name, "r": r}, ensure_ascii=False) + "\n" for r in test)
            t, pk, cid, run, title = CHILD
            kids = [list(r) for r in con.execute(f'SELECT * FROM {t} WHERE run_id=?', (run,))]
            if len(kids) != 1 or kids[0][0] != cid or title not in kids[0]:
                raise RuntimeError(f"{t}: 딸린 행이 준비 문서와 다름")
            f.write(json.dumps({"t": t, "r": kids[0]}, ensure_ascii=False) + "\n")
        total = con.execute(f'DELETE FROM {t} WHERE {pk}=?', (cid,)).rowcount
        for name, (pk, ids, keep) in picked.items():
            n = con.executemany(f'DELETE FROM "{name}" WHERE "{pk}"=?', [(x,) for x in ids]).rowcount
            if n != len(ids) or prep.digest(prep.table(con, name, pk)) != keep:
                raise RuntimeError(f"{name}: 삭제 뒤 대조 실패")
            out[name], total = n, total + n
        if total != 4503:
            raise RuntimeError(f"합계 {total}")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    out |= {"합계": total, "무결성": con.execute("PRAGMA integrity_check").fetchone()[0], "백업": (dest / "orca-before.db").stat().st_size}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:3])
