"""R375 02e1b556 «DB해시차이_운영쓰기하네스격리구분» — 운영 orca.db 읽기 전용 행 단위 스냅샷·비교.

사용: python 02e1b556_db_rowdiff.py snap <db> <out.json>   (sqlite uri mode=ro · 쓰기 없음)
      python 02e1b556_db_rowdiff.py diff <before.json> <after.json>
스냅샷 = 파일 sha256(본체·-wal) + 표별 행 수 + 표별 행 해시 집합(sha1 16자 · 행 원문은 저장 안 함 · 비밀값 노출 X).
diff = 해시 변경 여부 · 표별 추가/삭제 행 수 · 바뀐 표 목록.
"""
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path


def _sha(p: Path):
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def snap(db: Path, out: Path):
    c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=10)
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    res = {"file_sha": _sha(db), "wal_sha": _sha(Path(str(db) + "-wal")), "tables": {}}
    for t in tables:
        try:
            rows = c.execute(f'SELECT * FROM "{t}"').fetchall()
        except sqlite3.Error as e:
            res["tables"][t] = {"error": type(e).__name__}
            continue
        hs = sorted(hashlib.sha1(repr(r).encode("utf-8", "surrogatepass")).hexdigest()[:16] for r in rows)
        res["tables"][t] = {"rows": len(rows), "hashes": hs}
    c.close()
    out.write_text(json.dumps(res), encoding="utf-8")
    print(json.dumps({"file_sha": res["file_sha"], "wal_sha": res["wal_sha"], "tables": len(tables),
                      "rows": sum(v.get("rows", 0) for v in res["tables"].values())}))


def diff(a: Path, b: Path):
    A, B = json.loads(a.read_text(encoding="utf-8")), json.loads(b.read_text(encoding="utf-8"))
    # 12-17 리뷰(411ac94d 대상): 집합 비교는 같은 행의 개수 변화를 잃는다 → 개수까지(Counter) · 표 조회 오류는 따로 드러낸다
    errors = sorted({t for d in (A, B) for t, v in d["tables"].items() if "error" in v})
    changed = {}
    for t in sorted(set(A["tables"]) | set(B["tables"])):
        ha, hb = (Counter(d["tables"].get(t, {}).get("hashes") or []) for d in (A, B))
        if ha != hb or (t in A["tables"]) != (t in B["tables"]):
            changed[t] = {"added": sum((hb - ha).values()), "removed": sum((ha - hb).values())}
    print(json.dumps({"file_sha_same": A["file_sha"] == B["file_sha"], "wal_sha_same": A["wal_sha"] == B["wal_sha"],
                      "tables_changed": changed, "table_errors": errors, "comparable": not errors, "rows_before": sum(v.get("rows", 0) for v in A["tables"].values()),
                      "rows_after": sum(v.get("rows", 0) for v in B["tables"].values())}, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1] == "snap":
        snap(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        diff(Path(sys.argv[2]), Path(sys.argv[3]))
