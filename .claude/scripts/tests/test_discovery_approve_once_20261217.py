"""R375 L4 1단계(2a30b0d8·7915a61c) — 후보 1건의 승인은 goal 1개만 만든다 (동시 승인 · 중간 종료 뒤 재승인)."""
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import supervisor  # noqa: E402
import tech_discovery as td  # noqa: E402


@pytest.fixture
def cand(tmp_path, monkeypatch):
    db = tmp_path / "orca.db"
    for m in (td, supervisor):
        monkeypatch.setattr(m, "DB", db)
    td._ensure_candidate_schema()
    supervisor.ensure_schema()
    with sqlite3.connect(str(db)) as c:
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(tech_candidates)")}
        vals = {"title": "t", "rationale": "r", "evidence_urls": "[]", "status": "proposed"}
        for n, r in cols.items():                       # NOT NULL 인 나머지 열은 빈 값
            if r[3] and r[4] is None and not r[5] and n not in vals:
                vals[n] = 0 if "INT" in (r[2] or "").upper() else ""
        cid = c.execute(f"INSERT INTO tech_candidates({','.join(vals)}) VALUES({','.join('?' * len(vals))})", tuple(vals.values())).lastrowid
    return db, cid


def _q(db, sql, *a):
    c = sqlite3.connect(str(db))
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def test_concurrent_approvals_make_one_goal(cand):
    db, cid = cand
    go, res = threading.Barrier(8), []

    def one():
        go.wait()
        try:
            res.append(td.approve_candidate(cid, "t"))
        except sqlite3.OperationalError as e:
            res.append({"ok": False, "reason": str(e)})
    ths = [threading.Thread(target=one) for _ in range(8)]
    [t.start() for t in ths]
    [t.join(60) for t in ths]
    goals = _q(db, "SELECT goal_id FROM goals WHERE source_ref=?", f"discovery:{cid}")
    assert len(goals) == 1 and sum(r["ok"] for r in res) == 1
    assert _q(db, "SELECT status, goal_id FROM tech_candidates") == [("approved", goals[0][0])]
    assert _q(db, "SELECT COUNT(*) FROM goal_transitions")[0][0] == 1


def test_crash_in_the_middle_leaves_nothing_half_done(cand, monkeypatch):
    """goal 을 만든 뒤 후보 상태를 쓰기 전에 끝나면 둘 다 없던 일 → 다시 승인해도 goal 은 1개."""
    db, cid = cand
    with sqlite3.connect(str(db)) as c:
        c.execute("CREATE TRIGGER boom BEFORE UPDATE ON tech_candidates BEGIN SELECT RAISE(ABORT,'crash'); END")
    with pytest.raises(sqlite3.Error):
        td.approve_candidate(cid, "t")
    assert _q(db, "SELECT COUNT(*) FROM goals")[0][0] == 0 and _q(db, "SELECT status FROM tech_candidates") == [("proposed",)]
    with sqlite3.connect(str(db)) as c:
        c.execute("DROP TRIGGER boom")
    assert td.approve_candidate(cid, "t")["ok"] and td.approve_candidate(cid, "t")["reason"] == "already approved"
    assert _q(db, "SELECT COUNT(*) FROM goals")[0][0] == 1


def test_create_goal_contract_is_unchanged(cand):
    db, _cid = cand
    g = supervisor.create_goal("설명", max_retry=2, timeout_h=5, workflow_type="REPAIR", source_ref="x", priority=1)
    assert _q(db, "SELECT description,status,workflow_type,source_ref,max_retry,timeout_h,priority FROM goals WHERE goal_id=?", g) == [
        ("설명", "PENDING", "REPAIR", "x", 2, 5, 1)]
    assert _q(db, "SELECT from_status,to_status,reason FROM goal_transitions WHERE goal_id=?", g) == [(None, "PENDING", "workflow=REPAIR")]


# ── 12-30 4단계 Discovery: 끝나지 않은 조사 실행이 «running» 으로 남던 것 (운영 기록 5건 중 2건 · 10-26·10-27 시작 · 끝난 시각 없음) ──

@pytest.fixture
def runs(tmp_path, monkeypatch):
    db = tmp_path / "state" / "t.db"
    monkeypatch.setattr(td, "DB", db)
    monkeypatch.setattr(td, "STATE_DIR", tmp_path / "state" / "tech-discovery")
    td._ensure_schema()
    proj = tmp_path / "proj"
    proj.mkdir()
    return db, proj


def _old_run(db, age_sec):
    import time
    with sqlite3.connect(str(db)) as c:
        return c.execute("INSERT INTO tech_discovery_runs (project_path, domains_scanned, evidence_count, gaps_found, "
                         "innovations_proposed, started_at, status) VALUES ('p', 0, 0, 0, 0, ?, 'running')",
                         (int(time.time()) - age_sec,)).lastrowid


def test_run_is_closed_as_failed_when_the_agent_call_dies(runs):
    db, proj = runs

    def dies(*a, **k):
        raise RuntimeError("agent died")
    with pytest.raises(RuntimeError):
        td.run_discovery(str(proj), dispatch=dies)
    (status, ended), = _q(db, "SELECT status, ended_at FROM tech_discovery_runs")
    assert status == "failed" and ended


def _mark(run_id):
    td.STATE_DIR.mkdir(parents=True, exist_ok=True)
    td._marker(run_id).write_text("x", encoding="utf-8")


def test_discover_run_left_unfinished_is_closed_when_the_next_one_starts(runs):
    """조사(discover)가 강제 종료로 끊긴 실행 = 표식이 남아 있다 → 상한이 지나면 다음 실행 때 failed."""
    db, proj = runs
    old = _old_run(db, td.RUN_STALE_SEC + 60)
    _mark(old)
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status, ended_at IS NOT NULL FROM tech_discovery_runs WHERE run_id=?", old) == [("failed", 1)]
    assert not td._marker(old).exists()


def test_discover_run_still_within_its_time_is_not_closed(runs):
    db, proj = runs
    live = _old_run(db, td.RUN_STALE_SEC - 60)
    _mark(live)
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status, ended_at FROM tech_discovery_runs WHERE run_id=?", live) == [("running", None)]


def test_old_running_row_of_unknown_origin_is_left_alone(runs):
    """표식이 없는 옛 «running» 은 끊긴 조사인지 분석만 한 실행인지 알 수 없다 → 근거 없이 failed 로 만들지 않는다 (운영 기록 2건이 이 모양)."""
    db, proj = runs
    old = _old_run(db, td.RUN_STALE_SEC * 100)
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status, ended_at FROM tech_discovery_runs WHERE run_id=?", old) == [("running", None)]


def test_analysis_that_finished_is_recorded_as_completed_and_stays_so(runs):
    """분석(analyze·trigger)만 하고 정상으로 끝난 실행이 다음 실행 때 failed 로 바뀌던 것."""
    db, proj = runs
    first = td.analyze_project(str(proj))["run_id"]
    assert _q(db, "SELECT status, ended_at IS NOT NULL FROM tech_discovery_runs WHERE run_id=?", first) == [("completed", 1)]
    with sqlite3.connect(str(db)) as c:
        c.execute("UPDATE tech_discovery_runs SET started_at = started_at - ? WHERE run_id=?", (td.RUN_STALE_SEC * 2, first))
    td.trigger_discovery_prompt(str(proj))
    assert _q(db, "SELECT status FROM tech_discovery_runs ORDER BY run_id") == [("completed",), ("completed",)]


@pytest.mark.parametrize("reply", ['{"findings":["x"]}', '{"findings":[],"gaps":["x"]}', '{"findings":[{"source_url":1,"technology":"a"}]}'])
def test_run_is_closed_as_failed_when_the_answer_cannot_be_processed(runs, reply):
    db, proj = runs
    with pytest.raises(Exception):
        td.run_discovery(str(proj), dispatch=lambda *a, **k: {"ok": True, "result": reply})
    (rid, status, ended), = _q(db, "SELECT run_id, status, ended_at FROM tech_discovery_runs")
    assert status == "failed" and ended and not td._marker(rid).exists()


def test_discover_run_that_succeeds_is_completed_and_leaves_no_marker(runs):
    db, proj = runs
    r = td.run_discovery(str(proj), dispatch=lambda *a, **k: {"ok": True, "result": "{}"})
    assert _q(db, "SELECT status, ended_at IS NOT NULL FROM tech_discovery_runs") == [("completed", 1)]
    assert not td._marker(r["run_id"]).exists()


def test_finished_runs_are_never_touched(runs):
    db, proj = runs
    done = _old_run(db, td.RUN_STALE_SEC * 10)
    with sqlite3.connect(str(db)) as c:
        c.execute("UPDATE tech_discovery_runs SET status='completed', ended_at=123 WHERE run_id=?", (done,))
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status, ended_at FROM tech_discovery_runs WHERE run_id=?", done) == [("completed", 123)]


def test_trigger_makes_queries_for_the_detected_domains(runs):
    """분석은 detected_domains 로 주는데 domains 를 읽어, 02-discovery 가 늘 질의 0개를 만들던 것."""
    _db, proj = runs
    (proj / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    want = td.analyze_project(str(proj))["detected_domains"]
    got = td.trigger_discovery_prompt(str(proj), 2)
    assert want and [q["domain_id"] for q in got["websearch_queries"]] == want and all(len(q["queries"]) == 2 for q in got["websearch_queries"])


def test_trigger_reports_a_missing_folder(runs):
    _db, proj = runs
    assert td.trigger_discovery_prompt(str(proj / "없음")).get("ok") is False


def test_marker_stays_when_closing_the_run_fails(runs, monkeypatch):
    """마감 기록이 실패했는데 표식까지 지우면 다음 실행이 끊긴 조사인 줄 몰라 «running» 이 영영 남는다."""
    db, proj = runs
    real = td._close_run
    monkeypatch.setattr(td, "_close_run", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    with pytest.raises(RuntimeError, match="agent down"):
        td.run_discovery(str(proj), dispatch=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("agent down")))
    (rid, status), = _q(db, "SELECT run_id, status FROM tech_discovery_runs")
    assert status == "running" and td._marker(rid).is_file()
    monkeypatch.setattr(td, "_close_run", real)
    with sqlite3.connect(str(db)) as c:
        c.execute("UPDATE tech_discovery_runs SET started_at = started_at - ? WHERE run_id=?", (td.RUN_STALE_SEC * 2, rid))
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status FROM tech_discovery_runs WHERE run_id=?", rid) == [("failed",)] and not td._marker(rid).exists()


@pytest.mark.parametrize("call", ["td.analyze_project(sys.argv[2])", "td.run_discovery(sys.argv[2], dispatch=lambda *a, **k: None)"])
def test_killed_before_the_analysis_is_saved_leaves_no_running_row(runs, call):
    """분석 결과를 쓰는 도중 강제 종료되면 표식 없는 «running» 이 영영 남던 것 — 행·표식·결과를 한 번에 확정한다."""
    import subprocess
    db, proj = runs
    code = ("import os, sys, pathlib; sys.path.insert(0, sys.argv[1]); import tech_discovery as td\n"
            "td.DB, td.STATE_DIR = pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4])\n"
            "w = pathlib.Path.write_text\n"
            "pathlib.Path.write_text = lambda self, *a, **k: os._exit(9) if self.name.startswith('analyze-') else w(self, *a, **k)\n" + call)
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(Path(td.__file__).parent), str(proj), str(db), str(td.STATE_DIR)], timeout=60)
    assert r.returncode == 9
    td.analyze_project(str(proj))
    assert _q(db, "SELECT status FROM tech_discovery_runs") == [("completed",)]


def test_run_is_not_completed_when_its_result_cannot_be_saved(runs, monkeypatch):
    """결과 파일보다 먼저 completed 로 적어, 쓰기에 실패하면 결과 없는 «완료» 가 남던 것."""
    db, proj = runs
    real = Path.write_text

    def no_space(self, *a, **k):
        if self.name.startswith("discovery-"):
            raise OSError("no space")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", no_space)
    with pytest.raises(OSError):
        td.run_discovery(str(proj), dispatch=lambda *a, **k: {"ok": True, "result": "{}"})
    assert _q(db, "SELECT status FROM tech_discovery_runs") == [("failed",)] and not list(td.STATE_DIR.glob("discovery-*"))
