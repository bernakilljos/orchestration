"""R375 d09a9756 Skill Distillation (Q04/Q07~09/Q12) — 후보 «기록만». 격리 임시 DB·원장·결과 파일 (운영 orca.db 미사용)."""
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402

COLS = ("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, session_id TEXT, problem TEXT, category TEXT, "
        "keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, verified INTEGER DEFAULT 0, "
        "reusable_score INTEGER DEFAULT 5, problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, last_hit_ts TEXT, "
        "experience_type TEXT, apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)")
SHA = "c0ffee12" + "0" * 32


def _pe():
    spec = importlib.util.spec_from_file_location("pe_distill", ROOT / ".claude/scripts/promote-experience.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def iso(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    (proj / ".claude" / "state").mkdir(parents=True)
    (proj / ".ai-collab").mkdir()
    (proj / ".ai-collab" / "state.json").write_text(json.dumps({
        "review_items_done": {"k": {"rid": "R1"}},
        "review_approvals": [{"rid": "R1", "key": "k", "evidence_sha": SHA, "gen": 0}]}), encoding="utf-8")
    db = proj / ".claude" / "state" / "orca.db"
    c = sqlite3.connect(db)
    c.execute(COLS)
    c.execute("CREATE TABLE recurrence_improvements (improvement_id INTEGER, rule_id TEXT, pre_metric REAL, post_metric REAL, "
              "status TEXT, verified INTEGER)")
    c.commit()
    c.close()
    monkeypatch.setattr(_common, "ROOT", proj)
    monkeypatch.setenv("ORCH_DISTILL_CANDIDATES", str(tmp_path / "cand.jsonl"))
    pe = _pe()
    monkeypatch.setattr(pe, "DB", str(db))
    monkeypatch.setattr(pe, "ROOT", str(proj))
    return pe, proj, db, tmp_path / "cand.jsonl"


def _add(db, proj, pid_problem, cmds="python -m pytest tests/x -q", sol="x.py 수정", files="x.py", sessions=("s-2", "s-3"),
         age_days=1, approved=True, env=None, result="success", ver=1):
    c = sqlite3.connect(db)
    cur = c.execute("INSERT INTO problem_solutions (ts, session_id, problem, solution, files_modified, commands_run, verified, "
                    "reusable_score, problem_hash) VALUES (?,?,?,?,?,?,?,9,?)",
                    (datetime.now().isoformat(), "s-1", pid_problem, sol, files, cmds, ver, pid_problem))
    pid = cur.lastrowid
    c.commit()
    c.close()
    fp = _common.content_fingerprint(sol, files, cmds)
    ts = (datetime.now() - timedelta(days=age_days)).isoformat(timespec="seconds")
    with (proj / ".claude" / "state" / "experience-outcomes.jsonl").open("a", encoding="utf-8") as f:
        for s in sessions:
            rec = {"id": pid, "fingerprint": fp, "result": result, "session_id": s, "origin_session": "s-1",
                   "evidence": ("pytest 통과 " + SHA[:8]) if approved else "통과", "ts": ts}
            if env:
                rec["env"] = env
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return pid


def _recs(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def _by(recs):
    return {r["source_id"]: r for r in recs}


def test_only_verified_repeatable_procedure_becomes_candidate(iso):
    pe, proj, db, out = iso
    ok = _add(db, proj, "정형 반복 절차")
    unv = _add(db, proj, "승인 없음", approved=False)                        # 독립 승인 증거 없음 = 미검증
    noc = _add(db, proj, "명령 없음 절차", cmds="")                           # 명령 기록 없음 = 절차 아님
    ai = _add(db, proj, "AI 호출 섞임", cmds="codex exec 'fix it'")           # 미확정 AI 응답 의존
    once = _add(db, proj, "한 번만 성공", sessions=("s-2",))                  # 반복 근거 부족
    pe.cmd_distill([])
    r = _by(_recs(out))
    assert r[ok]["status"] == "candidate" and r[ok]["procedure"] == ["python -m pytest tests/x -q"]
    assert r[ok]["valid_until"] and r[ok]["env"]["platform"] and "conditions" in r[ok] and "kit_version" in r[ok]
    for pid, word in ((unv, "미검증"), (noc, "정형 절차 아님"), (ai, "정형 절차 아님"), (once, "반복 근거 부족")):
        assert r[pid]["status"] == "excluded" and word in r[pid]["reason"], (pid, r[pid])
        assert r[pid]["procedure"] is None


def test_expired_and_env_mismatch_excluded(iso):
    pe, proj, db, out = iso
    old = _add(db, proj, "오래된 성공", age_days=400)
    bad_env = _add(db, proj, "다른 환경 성공", env={"platform": "plan9-nonexistent"})
    pe.cmd_distill([])
    r = _by(_recs(out))
    assert r[old]["status"] == "excluded" and "만료" in r[old]["reason"]
    assert r[bad_env]["status"] == "excluded" and "환경 불일치" in r[bad_env]["reason"]


def test_ttl_and_repeat_from_env_not_hardcoded(iso, monkeypatch):
    pe, proj, db, out = iso
    pid = _add(db, proj, "TTL 조정", age_days=10)
    monkeypatch.setenv("ORCH_DISTILL_TTL_DAYS", "5")
    pe.cmd_distill([])
    assert _by(_recs(out))[pid]["status"] == "excluded"
    monkeypatch.setenv("ORCH_DISTILL_TTL_DAYS", "30")
    monkeypatch.setenv("ORCH_DISTILL_MIN_REPEAT", "3")
    pe.cmd_distill([])
    assert "반복 근거 부족" in _recs(out)[-1]["reason"]


def test_no_auto_promotion_and_db_untouched(iso):
    pe, proj, db, out = iso
    pid = _add(db, proj, "승격 금지 확인")
    before = sqlite3.connect(db).execute("SELECT id, experience_type, ts, solution FROM problem_solutions").fetchall()
    pe.cmd_distill([])
    assert _by(_recs(out))[pid]["status"] == "candidate"
    assert sqlite3.connect(db).execute("SELECT id, experience_type, ts, solution FROM problem_solutions").fetchall() == before
    assert "none" in _by(_recs(out))[pid]["promotion"]
    # 기존 승격 경로는 그대로: 승인 절차 없이는 PROMOTED 아님 · auto 는 --confirm 필요
    with pytest.raises(SystemExit):
        pe.cmd_auto([])
    assert sqlite3.connect(db).execute("SELECT experience_type FROM problem_solutions WHERE id=?", (pid,)).fetchone() == (None,)


def test_existing_promotion_path_unchanged(iso):
    pe, proj, db, out = iso
    pid = _add(db, proj, "기존 승격 동작")
    assert [r[0] for r in pe._candidates()[0]] == [pid]                  # 기존 후보 계약 그대로
    pe.cmd_distill([])                                                    # 후보 기록이 기존 후보 목록을 바꾸지 않음
    assert [r[0] for r in pe._candidates()[0]] == [pid]
    pe.cmd_mark([str(pid)])                                               # 수동 승인 승격 = 기존 방식
    assert sqlite3.connect(db).execute("SELECT experience_type FROM problem_solutions WHERE id=?", (pid,)).fetchone() == ("PROMOTED",)


def test_dry_and_idempotent(iso):
    pe, proj, db, out = iso
    _add(db, proj, "멱등")
    pe.cmd_distill(["--dry"])
    assert not out.exists()
    pe.cmd_distill([])
    pe.cmd_distill([])
    assert len(_recs(out)) == 1                                           # 같은 판정 재실행 = 중복 기록 없음


def test_check_invalidates_on_counterexample_and_expiry(iso):
    pe, proj, db, out = iso
    pid = _add(db, proj, "반례 발생")
    old = _add(db, proj, "유효기간 지남")
    pe.cmd_distill([])
    assert all(r["status"] == "candidate" for r in _recs(out))
    fp = _common.content_fingerprint("x.py 수정", "x.py", "python -m pytest tests/x -q")
    with (proj / ".claude" / "state" / "experience-outcomes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": pid, "fingerprint": fp, "result": "fail", "session_id": "s-9", "evidence": "깨짐"}) + "\n")
    recs = _recs(out)                                                     # 유효기간 지난 후보로 조작 (과거 시각 기록)
    for r in recs:
        if r["source_id"] == old:
            r["valid_until"] = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")
    pe.cmd_distill_check()
    last = {}
    for r in _recs(out):
        last[r["source_id"]] = r
    assert last[pid]["status"] == "invalidated" and "반례" in last[pid]["reason"]
    assert last[old]["status"] == "invalidated" and "만료" in last[old]["reason"]
