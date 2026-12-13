"""R375 dfa14fe6·476974b7 — 옛 스키마 orca.db (experience_type·apply_count 열 없음) 에서도 경험 주입·재사용 카탈로그가 동작.

대체 PC 실측(12-13): problem_solutions 에 두 열이 없어 SELECT 가 OperationalError → except 가 삼켜 늘 0건.
조회 쪽 열 유무 보정만 시험 (운영 DB 마이그레이션 X). 격리 임시 DB 만 사용.
"""
import sqlite3
import sys
import types
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import inject_experience as ie  # noqa: E402
import lookup_history as lh  # noqa: E402

OLD = ("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, session_id TEXT, "
       "problem TEXT, category TEXT, keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, "
       "verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5, problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, "
       "last_hit_ts TEXT)")                                   # 이 PC 실제 열 목록 그대로 (experience_type·apply_count·last_apply_ts 없음)


@pytest.fixture
def old_db(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    st = proj / ".claude" / "state"
    st.mkdir(parents=True)
    db = st / "orca.db"
    c = sqlite3.connect(db)
    c.execute(OLD)
    c.execute("INSERT INTO problem_solutions (session_id, problem, category, keywords, solution, files_modified, commands_run) "
              "VALUES ('s-1', 'dispatcher hook timeout budget 초과', 'hook', 'dispatcher hook timeout', "
              "'raise total budget in prompt-dispatch', 'prompt-dispatch.py', 'pytest test_stall')")
    c.commit()
    c.close()
    monkeypatch.setattr(_common, "ROOT", proj)
    monkeypatch.setattr(ie, "DB", db)
    return proj, db


def test_find_experiences_old_schema_returns_rows(old_db):
    proj, db = old_db
    got = ie._find_experiences(ie._extract_keywords("dispatcher hook timeout budget"), current_project=str(proj))
    assert len(got) == 1 and got[0][1].startswith("dispatcher hook timeout")   # 종전: OperationalError 삼켜 []
    assert got[0][8] is None and got[0][9] == 0                                  # experience_type=NULL · apply_count=0 대체값


def test_old_schema_not_migrated(old_db):
    proj, db = old_db
    ie._find_experiences(ie._extract_keywords("dispatcher hook timeout budget"), current_project=str(proj))
    cols = [r[1] for r in sqlite3.connect(db).execute("PRAGMA table_info(problem_solutions)")]
    assert "experience_type" not in cols and "apply_count" not in cols           # 조회만 보정 · 운영 스키마 변경 X


def test_lookup_history_old_schema_shows_solution(old_db, monkeypatch):
    """lookup_history.run 의 재사용 카탈로그가 옛 스키마에서 해결책을 보여줌 (종전: SELECT 실패를 삼켜 0건)."""
    import json
    proj, db = old_db
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY, session_id TEXT, turn INTEGER, role TEXT, content TEXT)")
    c.execute("CREATE TABLE session_summary (session_id TEXT, summary TEXT, key_decisions TEXT, ended_at TEXT)")
    c.commit()
    c.close()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    ctx = _common.Ctx(json.dumps({"session_id": "s-test", "prompt": "dispatcher hook timeout budget 문제"}))
    ctx.root = proj
    out = lh.run(ctx) or ""
    assert "재사용 가능한 해결책" in out and "dispatcher hook timeout" in out
