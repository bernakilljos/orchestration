# -*- coding: utf-8 -*-
"""75d0096b: 시험 행을 뺐을 때 통계가 어떻게 달라지는지 다시 계산한다. 운영 DB 는 읽기 전용으로만 열고 메모리 사본에서 뺀다.

사용: python -X utf8 75d0096b_stats_20261229.py <운영 DB> [기준 시각 UTC "YYYY-MM-DD HH:MM:SS"]
시험 행을 고르는 식은 75d0096b_prepare_20261229.py 와 같은 것을 가져다 쓴다. 경로는 출력하지 않는다(사용자명이 들어 있음).
"""
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

sp = importlib.util.spec_from_file_location("prep", Path(__file__).with_name("75d0096b_prepare_20261229.py"))
prep = importlib.util.module_from_spec(sp)
sp.loader.exec_module(prep)


def stats(con, now):
    one = lambda q, *a: con.execute(q, a).fetchone()[0]
    top = lambda q, *a: [r[0] for r in con.execute(q, a)]
    return {
        "파일 쓰기 기록 수 (kit-stats.py · 상태줄 이력)": one("SELECT count(*) FROM file_audit"),
        "기준 시각 앞 7일 파일 쓰기": one("SELECT count(*) FROM file_audit WHERE ts >= datetime(?,'-7 day') AND ts <= ?", now, now),
        "같은 수정이 3회 이상 반복된 묶음": one("SELECT count(*) FROM (SELECT 1 FROM ping_pong_tracker GROUP BY path, hunk_hash HAVING count(*) >= 3)"),
        "같은 수정 반복 상위 5": top("SELECT count(*) n FROM ping_pong_tracker GROUP BY path, hunk_hash ORDER BY n DESC LIMIT 5"),
        "파일별 핑퐁 기록 상위 5": top("SELECT count(*) n FROM ping_pong_tracker GROUP BY path ORDER BY n DESC LIMIT 5"),
        "수정 뒤 확인 기록 상위 5": top("SELECT count(*) n FROM verify_after_edit_patterns GROUP BY file_path ORDER BY n DESC LIMIT 5"),
        "기술 공백 수": one("SELECT count(*) FROM tech_gaps"),
    }


def main(src, now=None):
    ro = sqlite3.connect(f"file:{Path(src).as_posix()}?mode=ro", uri=True)
    con = sqlite3.connect(":memory:")
    ro.backup(con)
    ro.close()
    now = now or con.execute("SELECT datetime('now')").fetchone()[0]
    before, gone = stats(con, now), {}
    con.create_function("is_test", 1, lambda p: bool(prep.TEST.search(str(p or ""))))
    for name, (_, col) in prep.TARGETS.items():
        gone[name] = con.execute(f'DELETE FROM "{name}" WHERE is_test("{col}")').rowcount
    after = stats(con, now)
    print(json.dumps({"기준 시각(UTC)": now, "뺀 시험 행": gone, "합계": sum(gone.values()), "지표": {k: {"전": before[k], "후": after[k]} for k in before}}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
