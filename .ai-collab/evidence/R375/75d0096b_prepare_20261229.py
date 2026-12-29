# -*- coding: utf-8 -*-
"""75d0096b 준비: 운영 DB 사본에서만 시험 행 추출 · 삭제 예행 · 복원 시험. 운영 DB 는 읽기 전용으로만 연다.

사용: python -X utf8 75d0096b_prepare_20261229.py <운영 DB> <작업 폴더>
작업 폴더에 남는 rows.jsonl(시험 행 전체)은 경로에 사용자명이 있으므로 Git 에 올리지 않는다.
"""
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

TEST = re.compile(r"pytest-of-|[/\\]pytest-\d+[/\\]|orch-gate-|regress-base-", re.I)
TARGETS = {"file_audit": ("id", "path"), "ping_pong_tracker": ("id", "path"), "verify_after_edit_patterns": ("id", "file_path"),
           "tech_gaps": ("gap_id", "project_path"), "tech_discovery_runs": ("run_id", "project_path")}


def digest(rows):
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps(r, ensure_ascii=False, default=repr).encode("utf-8") + b"\n")
    return h.hexdigest()[:16]


def table(con, name, pk):
    return [list(r) for r in con.execute(f'SELECT * FROM "{name}" ORDER BY "{pk}"')]


def main(src, work):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    if (work / "rows.jsonl").exists():
        sys.exit("거부: rows.jsonl 이 이미 있음 — 복원에 쓰는 파일이라 덮어쓰지 않는다. 새 폴더를 지정")
    copy = work / "copy.db"
    if copy.exists():
        copy.unlink()
    ro = sqlite3.connect(f"file:{Path(src).as_posix()}?mode=ro", uri=True)
    con = sqlite3.connect(copy)
    ro.backup(con)
    ro.close()
    out = {"integrity_before": con.execute("PRAGMA integrity_check").fetchone()[0], "tables": {}}
    others = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'") if r[0] not in TARGETS]
    count = lambda: {n: con.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in others}
    before_others, picked = count(), {}
    with open(work / "rows.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for name, (pk, col) in TARGETS.items():
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{name}")')]
            rows = table(con, name, pk)
            i, p = cols.index(pk), cols.index(col)
            test = [r for r in rows if TEST.search(str(r[p] or ""))]
            keep = [r for r in rows if not TEST.search(str(r[p] or ""))]
            picked[name] = (pk, i, cols, test)
            for r in test:
                f.write(json.dumps({"t": name, "r": r}, ensure_ascii=False) + "\n")
            out["tables"][name] = {"전체": len(rows), "시험": len(test), "남김": len(keep), "전체_해시": digest(rows), "시험_PK_해시": digest([r[i] for r in test]),
                                   "시험_행_해시": digest(test), "남김_해시": digest(keep), "마지막_시험_시각": max((str(r[cols.index("ts")]) for r in test), default=None) if "ts" in cols else None}
    for name, (pk, i, cols, test) in picked.items():
        n = con.executemany(f'DELETE FROM "{name}" WHERE "{pk}"=?', [(r[i],) for r in test]).rowcount if test else 0
        o = out["tables"][name]
        o["예행_삭제"] = n
        o["예행_뒤_남김_해시_같음"] = digest(table(con, name, pk)) == o["남김_해시"]
    con.commit()
    out["integrity_after_delete"] = con.execute("PRAGMA integrity_check").fetchone()[0]
    out["다른_표_건수_그대로"] = count() == before_others
    for line in open(work / "rows.jsonl", encoding="utf-8"):      # 복원은 내보낸 파일만으로
        d = json.loads(line)
        con.execute(f'INSERT INTO "{d["t"]}" VALUES ({",".join("?" * len(d["r"]))})', d["r"])
    con.commit()
    for name, (pk, *_ ) in picked.items():
        out["tables"][name]["복원_뒤_전체_해시_같음"] = digest(table(con, name, pk)) == out["tables"][name]["전체_해시"]
    out["integrity_after_restore"] = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
