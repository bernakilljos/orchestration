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


def _two_running(tmp_path, monkeypatch, n=2):
    sup = _sup(tmp_path, monkeypatch)
    ids = [sup.create_goal(f"실행 중 {i}") for i in range(n)]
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


def test_db_lock_after_execution_is_not_reported_as_success(tmp_path, monkeypatch):
    """결함 점검 영역 6: 실행 뒤 소유 확인의 DB 잠금을 «다른 실행자 소유» 로 삼켜 오류 없이 종료 코드 0 으로 끝났다 (실제 쓰기 잠금)."""
    sup, _ids = _two_running(tmp_path, monkeypatch, n=1)   # 둘째 목표가 있으면 그 선점 단계가 대신 오류를 낸다
    real, held = sqlite3.connect, []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0}))

    def execute(_gid, owner_token=None):
        held.append(real(str(sup.DB)))
        held[0].execute("BEGIN EXCLUSIVE")
        return {"executed": 1, "verified": 1, "failed": 0}
    monkeypatch.setattr(sup, "execute_goal", execute)
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            sup.advance_all_pending()
    finally:
        held[0].close()


def test_db_lock_during_lease_renewal_is_not_claim_loss(tmp_path, monkeypatch):
    """설계 140회차: 실행 중 lease 갱신이 DB 잠금에 걸리면 «소유 상실» 로 굳어, 잠금이 풀린 뒤에도 결과를 버리고 성공으로 끝났다."""
    import threading
    sup, ids = _two_running(tmp_path, monkeypatch, n=1)
    real, renew, tried = sqlite3.connect, sup._renew_claim, threading.Event()
    monkeypatch.setenv("SUPERVISOR_LEASE_RENEW_SEC", "0.01")
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0}))

    def renew_once(*a):
        r = renew(*a)
        tried.set()
        return r

    def execute(_gid, owner_token=None):
        lock = real(str(sup.DB))
        lock.execute("BEGIN EXCLUSIVE")
        try:
            assert tried.wait(10)
        finally:
            lock.close()
        return {"executed": 1, "verified": 1, "failed": 0}
    monkeypatch.setattr(sup, "_renew_claim", renew_once)
    monkeypatch.setattr(sup, "execute_goal", execute)
    assert [g["goal_id"] for g in sup.advance_all_pending()["executed_goals"]] == ids


def _lock_between_tasks(tmp_path, monkeypatch, spec):
    sup, (gid,) = _two_running(tmp_path, monkeypatch, n=1)
    lib = tmp_path / "root" / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    (lib / "runner.py").write_text("def run(cmd, **k):\n    return {'exit_code': 1}\n", encoding="utf-8")
    (lib / "repair_sandbox.py").write_text(
        "import types\nfrom pathlib import Path\nLOG = Path(__file__).with_name('log.txt')\n"
        "def _git(*a, **k):\n    return types.SimpleNamespace(returncode=1, stdout='')\n"
        "def create(key, base_ref='HEAD'):\n    return {'ok': True, 'path': str(LOG.parent), 'branch': 'b'}\n"
        "def discard(key):\n    LOG.write_text('discard')\n    return {'ok': True}\n", encoding="utf-8")
    monkeypatch.setattr(sup, "ROOT", tmp_path / "root")
    monkeypatch.setattr(sup, "_is_allowed_cmd", lambda c: True)
    monkeypatch.setattr(sup, "_check_approval_gate", lambda c: {})
    for i in (1, 2):
        _task(sup, gid, f"t{i}", "pending")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE tasks SET task_file=? WHERE task_id IN ('t1', 't2')", (spec,))
    real, owned, calls = sqlite3.connect, sup._claim_owned, []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0}))

    def locked_second(*a, **k):
        calls.append(1)
        if len(calls) != 2:
            return owned(*a, **k)
        lock = real(str(sup.DB))
        lock.execute("BEGIN EXCLUSIVE")
        try:
            return owned(*a, **k)
        finally:
            lock.close()
    monkeypatch.setattr(sup, "_claim_owned", locked_second)
    return sup, lib / "log.txt"


def test_db_lock_between_tasks_does_not_cancel_the_rest(tmp_path, monkeypatch):
    """설계 142회차: 작업 사이 소유 확인의 DB 잠금을 소유 상실로 삼켜, 재시도 한도의 목표가 남은 작업을 실행하지 않고 오류 없이 FAILED 로 끝났다."""
    sup, _log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x"}')
    with sqlite3.connect(str(sup.DB)) as c:
        gid = c.execute("SELECT goal_id FROM goal_tasks WHERE task_id='t2'").fetchone()[0]
        c.execute("UPDATE goals SET retry_count=? WHERE goal_id=?", (sup._get_retry_count(gid)[1], gid))
    err = ""
    try:
        sup.advance_all_pending()
    except sqlite3.OperationalError as e:
        err = str(e)
    with sqlite3.connect(str(sup.DB)) as c:
        goal = c.execute("SELECT status FROM goals WHERE goal_id=?", (gid,)).fetchone()[0]
    assert (_status(sup)["t2"], goal, "locked" in err) == ("pending", "RUNNING", True)


def test_db_lock_while_resuming_sandbox_is_not_reported_as_success(tmp_path, monkeypatch):
    """설계 158회차: 검증 브랜치에서 이어 갈지 정하는 목표 조회의 DB 잠금을 sandbox 생성 실패로 삼켜, 남은 작업을 건너뛰고도 오류 없이 끝났다."""
    sup, _log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "safe_mode": true}')
    sandbox = tmp_path / "root" / ".claude" / "scripts" / "lib" / "repair_sandbox.py"
    sandbox.write_text(sandbox.read_text(encoding="utf-8").replace("returncode=1, stdout=''", "returncode=0, stdout='abc 9999999999'"), encoding="utf-8")
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    resume = sup._resume_from_verified

    def locked(*a):
        lock = sqlite3.connect(str(sup.DB))
        lock.execute("BEGIN EXCLUSIVE")
        try:
            return resume(*a)
        finally:
            lock.close()
    monkeypatch.setattr(sup, "_resume_from_verified", locked)
    err = ""
    try:
        sup.advance_all_pending()
    except sqlite3.OperationalError as e:
        err = str(e)
    assert ("locked" in err, _status(sup)["t1"]) == (True, "pending")


def test_db_lock_between_tasks_still_closes_sandbox(tmp_path, monkeypatch):
    """설계 143회차: 작업 사이에서 바로 예외를 올리면 sandbox 가 남아, 다음 실행이 «이미 존재» 로 계속 건너뛴다."""
    sup, log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "safe_mode": true}')
    with pytest.raises(sqlite3.OperationalError):
        sup.advance_all_pending()
    assert log.exists()


def _fail_sql(sup, when):
    """조건에 맞는 tasks 쓰기만 그 목표의 제약 오류로 실패시킨다."""
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute(f"CREATE TRIGGER boom BEFORE {when} BEGIN SELECT RAISE(ABORT, 'one goal only'); END")


def test_task_registration_error_keeps_goal_pending_and_recovers(tmp_path, monkeypatch):
    """설계 160회차: 작업 등록의 DB 오류를 삼켜, 작업 없는 목표가 RUNNING 으로 넘어가 시간 초과까지 멈췄다(오류 기록 없음)."""
    sup = _sup(tmp_path, monkeypatch)
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("ALTER TABLE tasks ADD COLUMN retry_count INTEGER")
    bad = sup.create_goal("[CMD: echo a] [VERIFY: echo ok] [CMD: echo b] [VERIFY: echo ok]")
    sup.create_goal("[CMD: echo c] [VERIFY: echo ok]")
    _fail_sql(sup, f"INSERT ON tasks WHEN NEW.task_id = 'g{bad}-t1'")      # 두 번째 작업만 실패 → 첫 작업도 남지 않아야 다시 분해된다
    first = sup.advance_all_pending(auto_execute=False)
    state = (_goal_status(sup), sorted(_status(sup)), [e["goal_id"] for e in first["errors"]])
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("DROP TRIGGER boom")
    sup.advance_all_pending(auto_execute=False)
    assert (state, sorted(_status(sup))) == (
        ({1: "PENDING", 2: "PLANNING"}, ["g2-t0"], [bad]), ["g1-t0", "g1-t1", "g2-t0"])


@pytest.mark.parametrize("fail_on, expected", [
    ("t1", {"t1": "pending", "t2": "pending"}),      # 첫 작업의 상태 저장 실패
    ("t2", {"t1": "pending", "t2": "pending"}),      # 완료로 적힌 t1 의 변경도 sandbox 와 함께 버려지므로 다시 대기
])
def test_task_status_write_error_closes_sandbox(tmp_path, monkeypatch, fail_on, expected):
    """설계 160회차: 작업 상태 저장의 DB 오류를 바로 올려 sandbox 가 남고, 다음 실행이 «이미 존재» 로 계속 건너뛰었다."""
    sup, log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "verify": "echo ok", "safe_mode": true}')
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    (log.parent / "runner.py").write_text(
        "def run(cmd, task_id='', **k):\n"
        "    return {'exit_code': 1 if task_id == '%s' else 0, 'stdout': '1 passed', 'stderr': ''}\n"
        "def mark_verified(*a):\n    pass\n" % fail_on, encoding="utf-8")
    _fail_sql(sup, f"UPDATE ON tasks WHEN NEW.task_id = '{fail_on}'")
    res = sup.advance_all_pending()
    assert (len(res["errors"]), log.exists(), _status(sup)) == (1, True, expected)


def _apply_fails(*a, **k):
    return {"ok": False, "reason": "병합 충돌"}


def _apply_raises(*a, **k):
    raise OSError("상태 저장 실패")


@pytest.mark.parametrize("apply", [_apply_fails, _apply_raises])
def test_failed_apply_is_not_verified_and_ends_failed(tmp_path, monkeypatch, apply):
    """01-02: 검증된 변경의 반영이 실패(반환·예외)해 버려졌는데, 작업이 모두 completed 라 목표가 오류 없이 VERIFIED 로 끝났다."""
    sup, log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "verify": "echo ok", "safe_mode": true}')
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    (log.parent / "runner.py").write_text(
        "def run(cmd, **k):\n    return {'exit_code': 0, 'stdout': '1 passed', 'stderr': ''}\n"
        "def mark_verified(*a):\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(sup, "_apply_goal_sandbox", apply)
    first = sup.advance_all_pending()
    state = (list(_goal_status(sup).values()), first["executed_goals"][0]["verified"])
    for _ in range(12):                                  # 계속 실패하면 기존 재시도 한도에서 끝난다 (무한 재시도 아님)
        sup.advance_all_pending()
    assert (state, list(_goal_status(sup).values()), log.exists()) == ((["REPAIRING"], 0), ["FAILED"], True)


def test_sandboxed_task_is_completed_only_after_apply(tmp_path, monkeypatch):
    """설계 161회차: 반영 전에 completed 로 적으면 반영 전 강제 종료 뒤 변경 없이 VERIFIED 로 끝난다. 안전 모드가 아닌 작업은 바로 적는다."""
    sup, log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "verify": "echo ok", "safe_mode": true}')
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE tasks SET task_file='{\"cmd\": \"echo x\", \"verify\": \"echo ok\"}' WHERE task_id='t1'")
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    (log.parent / "runner.py").write_text(
        "def run(cmd, **k):\n    return {'exit_code': 0, 'stdout': '1 passed', 'stderr': ''}\n"
        "def mark_verified(*a):\n    pass\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(sup, "_apply_goal_sandbox", lambda *a, **k: seen.append(_status(sup)) or {"ok": True, "merged_to": "b"})
    sup.advance_all_pending()
    assert (seen, _status(sup), list(_goal_status(sup).values())) == (
        [{"t1": "completed", "t2": "pending"}], {"t1": "completed", "t2": "completed"}, ["VERIFIED"])


def _sandbox_refused(*a, **k):
    return {"ok": False, "reason": "메모리 부족", "retryable": True}


def _sandbox_raises(*a, **k):
    raise RuntimeError("메모리 부족")


@pytest.mark.parametrize("acquire", [_sandbox_refused, _sandbox_raises])
def test_sandbox_unavailable_reason_is_in_run_result(tmp_path, monkeypatch, acquire):
    """설계 180회차: sandbox 를 못 만들면 작업은 대기로 남는데 사유가 실행 결과에 없어, 목표가 왜 안 나아가는지 알 수 없었다."""
    sup, _log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "safe_mode": true}')
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    monkeypatch.setattr(sup, "_acquire_goal_sandbox", acquire)
    res = sup.advance_all_pending()
    why = [e["error"] for d in res["details"] for e in d.get("sandbox_errors", [])]
    assert (why, _status(sup), list(_goal_status(sup).values())) == (
        ["메모리 부족"] * 2, {"t1": "pending", "t2": "pending"}, ["RUNNING"])


def test_apply_stage_error_is_not_reported_as_skipped_work(tmp_path, monkeypatch, capsys):
    """설계 182회차: 작업은 실행·검증됐고 반영 뒤 폐기에서 예외가 났는데, «작업을 건너뜀 (대기로 둠)» 으로 기록했다."""
    sup, log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "verify": "echo ok", "safe_mode": true}')
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    (log.parent / "runner.py").write_text(
        "def run(cmd, **k):\n    return {'exit_code': 0, 'stdout': '1 passed', 'stderr': ''}\n"
        "def mark_verified(*a):\n    pass\n", encoding="utf-8")
    box = log.parent / "repair_sandbox.py"
    box.write_text(box.read_text(encoding="utf-8") + "def discard(key):\n    raise OSError('폐기 실패')\n", encoding="utf-8")
    monkeypatch.setattr(sup, "_apply_goal_sandbox", _apply_fails)
    rc = sup.main(["supervisor.py", "advance-all"])
    out = capsys.readouterr()
    assert (rc, "건너뜀" in out.err, "sandbox 사용 불가" in out.out, list(_goal_status(sup).values())) == (0, False, False, ["REPAIRING"])


def test_cli_prints_sandbox_skip_line_without_failing(tmp_path, monkeypatch, capsys):
    """설계 181회차: 훅과 10분 루프는 JSON 전체를 적지 않아, 건너뛴 사유가 로그에 남지 않았다. 일시 건너뜀이라 종료 코드는 0 그대로다."""
    sup, _log = _lock_between_tasks(tmp_path, monkeypatch, '{"cmd": "echo x", "safe_mode": true}')
    monkeypatch.setattr(sup, "_claim_owned", lambda *a, **k: True)
    monkeypatch.setattr(sup, "_acquire_goal_sandbox", lambda *a, **k: {"ok": False, "reason": "메모리 부족\n두 번째 줄"})
    rc = sup.main(["supervisor.py", "advance-all"])
    assert (rc, capsys.readouterr().err.splitlines()) == (
        0, ["[supervisor] sandbox 사용 불가로 작업을 건너뜀 (대기로 둠): #1 메모리 부족 두 번째 줄"])
