"""R795 Q05 배정 큐 잔여 (12-23 실측): goal 이 종결 FAILED 로 바뀌어도 아직 시작 안 한 하위 작업(tasks.status='pending')이
그대로 남아 영원히 «대기» 로 집계됐다 (실제 orca.db 대기 46건 중 42건 = FAILED goal 35개 소속 · 32개는 «timeout 24h 초과»).
FAILED 는 종결(ALLOWED_TRANSITIONS 빈 집합)이라 다시 실행될 길이 없다 → 전환과 같은 트랜잭션에서 pending 만 cancelled 로 닫는다.
시작했거나 끝난 작업(running·locked·done·failed …)·다른 goal 작업·goal 없는 작업은 건드리지 않는다. 임시 DB."""
import sqlite3
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
import orch_names as _orch_names  # noqa: E402  (12-23 3490ba71: DB 파일 이름은 명칭 변환기 정본 · 물리 전환 뒤에도 같은 경로)


def _sup(tmp_path, monkeypatch):
    import supervisor as sup
    monkeypatch.setattr(sup, "DB", tmp_path / _orch_names.state_db_filename())
    sup.ensure_schema()
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, task_file TEXT, status TEXT, "
                  "created_at INTEGER, completed_at INTEGER)")
    return sup


def _task(sup, gid, tid, status):
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("INSERT INTO tasks (task_id, task_file, status, created_at) VALUES (?, '{}', ?, 0)", (tid, status))
        if gid is not None:
            c.execute("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, ?, 0)", (gid, tid))


def _status(sup):
    with sqlite3.connect(str(sup.DB)) as c:
        return dict(c.execute("SELECT task_id, status FROM tasks"))


def test_failed_goal_closes_only_its_pending_tasks(tmp_path, monkeypatch):
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("시간 초과될 goal")
    other = sup.create_goal("다른 goal")
    _task(sup, g, "g-p", "pending")
    _task(sup, g, "g-r", "running")
    _task(sup, g, "g-d", "done")
    _task(sup, other, "o-p", "pending")
    _task(sup, None, "free-p", "pending")
    assert sup.advance(g, "FAILED", "timeout 24h 초과")
    st = _status(sup)
    assert st["g-p"] == "cancelled"                     # 종결 goal 의 미시작 작업 = 닫힘 (수정 전: pending 그대로)
    assert st["g-r"] == "running" and st["g-d"] == "done"   # 시작·완료 작업은 그대로
    assert st["o-p"] == "pending" and st["free-p"] == "pending"   # 다른 goal·goal 없는 작업 그대로


def test_retry_limit_forced_failed_also_closes(tmp_path, monkeypatch):
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("재시도 한도", max_retry=0)
    _task(sup, g, "t1", "pending")
    for s in ("PLANNING", "RUNNING", "REPAIRING"):
        assert sup.advance(g, s)
    assert sup.advance(g, "RUNNING")                     # retry 1 > max 0 → FAILED 강제
    with sqlite3.connect(str(sup.DB)) as c:
        assert c.execute("SELECT status FROM goals WHERE goal_id=?", (g,)).fetchone()[0] == "FAILED"
    assert _status(sup)["t1"] == "cancelled"


def test_rejected_transition_and_non_failed_keep_tasks(tmp_path, monkeypatch):
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("정상")
    _task(sup, g, "t1", "pending")
    assert sup.advance(g, "PLANNING")
    assert not sup.advance(g, "VERIFIED")               # 허용 안 되는 전환 = 아무것도 안 바뀜
    assert _status(sup)["t1"] == "pending"


def test_lost_fencing_does_not_close(tmp_path, monkeypatch):
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("소유 상실")
    _task(sup, g, "t1", "pending")
    for s in ("PLANNING", "RUNNING"):
        assert sup.advance(g, s)
    assert sup._try_claim_goal(g)                        # 다른 실행자가 claim 소유
    assert not sup.advance(g, "FAILED", "늦은 결과", owner_token="not-owner")   # claim 없음 → 전환 거부
    assert _status(sup)["t1"] == "pending"


def test_missing_tasks_table_still_fails_goal(tmp_path, monkeypatch):
    import supervisor as sup
    monkeypatch.setattr(sup, "DB", tmp_path / _orch_names.state_db_filename())
    sup.ensure_schema()                                  # tasks 표 없음 (supervisor 단독 DB)
    g = sup.create_goal("표 없음")
    assert sup.advance(g, "FAILED", "x")


def test_shared_task_of_live_goal_not_cancelled(tmp_path, monkeypatch):
    """review1052 L3 (12-23): goal_tasks PK 가 (goal_id, task_id) 라 한 작업이 여러 goal 에 걸릴 수 있다 —
    한 goal 이 FAILED 여도 아직 살아 있는 다른 goal 이 같은 작업을 쓰면 닫지 않는다 (종결 goal 끼리만 공유면 닫음)."""
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("실패할 goal")
    live = sup.create_goal("진행 중 goal")
    dead = sup.create_goal("이미 실패한 goal")
    _task(sup, g, "shared-live", "pending")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, 'shared-live', 0)", (live,))
    _task(sup, g, "shared-dead", "pending")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, 'shared-dead', 0)", (dead,))
        c.execute("UPDATE goals SET status='FAILED' WHERE goal_id=?", (dead,))
    assert sup.advance(g, "FAILED", "timeout")
    st = _status(sup)
    assert st["shared-live"] == "pending"      # 수정 전: cancelled (진행 중 goal 의 작업까지 취소)
    assert st["shared-dead"] == "cancelled"


@pytest.mark.parametrize("why", ["full", "column"])
def test_cleanup_error_rolls_back_whole_transition(tmp_path, monkeypatch, why):
    """2027-01-02 R795 검토 반례: tasks 표가 있는데 정리 SQL 이 실패하면 전환 전체가 없던 일이어야 한다
    (수정 전: 디스크 가득 = goal PENDING 인데 True 반환 + FAILED 전환 기록 · 칸 없음 = goal FAILED 인데 작업 pending)."""
    sup = _sup(tmp_path, monkeypatch)
    g = sup.create_goal("정리 실패")
    with sqlite3.connect(str(sup.DB)) as c:
        ids = [f"t{i}" for i in range(4000 if why == "full" else 1)]
        c.executemany("INSERT INTO tasks (task_id, status) VALUES (?, 'pending')", [(i,) for i in ids])
        c.executemany("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, ?, 0)", [(g, i) for i in ids])
        if why == "column":
            c.execute("ALTER TABLE tasks DROP COLUMN completed_at")
    real = sqlite3.connect

    def capped(*a, **k):                                 # 더 늘릴 수 없는 DB = 디스크 가득과 같은 SQLITE_FULL
        c = real(*a, **k)
        c.execute("PRAGMA max_page_count=%d" % c.execute("PRAGMA page_count").fetchone()[0])
        return c

    with monkeypatch.context() as m:
        if why == "full":
            m.setattr(sup.sqlite3, "connect", capped)
        with pytest.raises(sqlite3.OperationalError):
            sup.advance(g, "FAILED", "x")
    with real(str(sup.DB)) as c:
        assert c.execute("SELECT status FROM goals WHERE goal_id=?", (g,)).fetchone()[0] == "PENDING"
        assert c.execute("SELECT COUNT(*) FROM goal_transitions WHERE goal_id=? AND to_status='FAILED'", (g,)).fetchone()[0] == 0
    assert set(_status(sup).values()) == {"pending"}


def _goal_status(sup):
    with sqlite3.connect(str(sup.DB)) as c:
        return dict(c.execute("SELECT goal_id, status FROM goals"))


def _first_goal_cannot_fail(tmp_path, monkeypatch):
    """첫 goal 은 시간 초과인데 딸린 작업 정리가 거부되고(그 goal 만의 오류), 둘째는 독립 goal 인 임시 DB."""
    sup = _sup(tmp_path, monkeypatch)
    bad = sup.create_goal("정리가 실패할 goal")
    good = sup.create_goal("독립 goal")
    _task(sup, bad, "bad-t", "pending")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET created_at=created_at-200000 WHERE goal_id=?", (bad,))
        c.execute("CREATE TRIGGER deny BEFORE UPDATE ON tasks WHEN OLD.task_id='bad-t' BEGIN SELECT RAISE(ABORT, 'denied'); END")
    return sup, bad, good


def test_one_goal_db_error_does_not_stop_independent_goal(tmp_path, monkeypatch):
    """2027-01-02 R795 검토(961a1ddb): 한 goal 의 전환이 DB 오류로 실패하면 전체 루프가 끝나 뒤의 독립 goal 이 멈췄다."""
    sup, bad, good = _first_goal_cannot_fail(tmp_path, monkeypatch)
    res = sup.advance_all_pending()
    assert (_goal_status(sup), _status(sup)["bad-t"], res["advanced"]["FAILED"], [e["goal_id"] for e in res["errors"]]) == (
        {bad: "PENDING", good: "PLANNING"}, "pending", 0, [bad])


def test_cli_reports_goal_error_with_exit_1(tmp_path, monkeypatch, capsys):
    """일부만 실패해도 성공(0)으로 끝나지 않고, 표준 오류의 마지막 줄에 실패한 goal 과 원문이 남는다 (훅·10분 루프가 그 줄을 기록)."""
    sup, bad, _good = _first_goal_cannot_fail(tmp_path, monkeypatch)
    rc = sup.main(["supervisor.py", "advance-all"])
    last = capsys.readouterr().err.strip().splitlines()[-1:]
    assert (rc, [f"#{bad}" in x and "denied" in x for x in last]) == (1, [True])


def test_dry_run_changes_nothing_and_has_no_error(tmp_path, monkeypatch):
    sup, bad, good = _first_goal_cannot_fail(tmp_path, monkeypatch)
    res = sup.advance_all_pending(dry_run=True)
    assert (_goal_status(sup), res["errors"]) == ({bad: "PENDING", good: "PENDING"}, [])


@pytest.mark.parametrize("fault", ["full", "readonly", "locked"])
def test_shared_db_fault_stops_the_run(tmp_path, monkeypatch, fault):
    """디스크 가득·읽기 전용·잠금은 모든 goal 에 걸리는 장애 — 다음 goal 로 넘어가며 반복하지 않고 종전처럼 오류로 끝난다."""
    sup = _sup(tmp_path, monkeypatch)
    for i in range(3):
        sup.create_goal(f"goal {i}")
    calls = []

    def fail(goal_id, *a, **k):
        calls.append(goal_id)
        e = sqlite3.OperationalError(fault)
        e.sqlite_errorcode = {"full": sqlite3.SQLITE_FULL, "readonly": sqlite3.SQLITE_READONLY, "locked": sqlite3.SQLITE_BUSY}[fault]
        raise e
    monkeypatch.setattr(sup, "advance", fail)
    with pytest.raises(sqlite3.OperationalError):
        sup.advance_all_pending()
    assert len(calls) == 1


def _two_running(tmp_path, monkeypatch):
    sup = _sup(tmp_path, monkeypatch)
    ids = [sup.create_goal(f"실행 중 {i}") for i in range(2)]
    for g in ids:
        assert sup.advance(g, "PLANNING") and sup.advance(g, "RUNNING")
        assert sup._release_claim(g, sup._try_claim_goal(g))      # claim 칸을 미리 만들고 비워 둔다
    return sup, ids


def test_claim_db_fault_is_not_reported_as_success(tmp_path, monkeypatch):
    """설계 134회차: 선점(claim)의 DB 장애를 «다른 실행자가 처리 중» 으로 삼켜 오류 없이 종료 코드 0 으로 끝났다 (실제 읽기 전용 파일)."""
    sup, _ids = _two_running(tmp_path, monkeypatch)
    sup.DB.chmod(0o444)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            sup.advance_all_pending()
    finally:
        sup.DB.chmod(0o644)


def test_claim_error_of_one_goal_is_recorded_and_next_runs(tmp_path, monkeypatch):
    sup, (bad, good) = _two_running(tmp_path, monkeypatch)
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("CREATE TRIGGER deny BEFORE UPDATE OF executor_claim_by ON goals WHEN OLD.goal_id=%d "
                  "BEGIN SELECT RAISE(ABORT, 'denied'); END" % bad)
    ran = []
    monkeypatch.setattr(sup, "execute_goal", lambda gid, owner_token=None: ran.append(gid) or {})
    res = sup.advance_all_pending()
    assert ([e["goal_id"] for e in res["errors"]], ran) == ([bad], [good])
