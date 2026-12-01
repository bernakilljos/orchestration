"""R375 개선 1 (2026-12-01): supervisor 큐 = 동적 점수 재평가 (긴급·대기 시간·사용자 질문·재발 수리·의존) — 임시 DB · 실행은 mock."""
import sqlite3
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))


def _sup(tmp_path, monkeypatch):
    import supervisor as sup
    monkeypatch.setattr(sup, "DB", tmp_path / "orca.db")
    sup.ensure_schema()
    order = []
    monkeypatch.setattr(sup, "execute_goal", lambda gid, owner_token=None: order.append(gid) or {"executed": 0, "verified": 0, "failed": 0})
    monkeypatch.setattr(sup, "_count_goal_tasks", lambda gid: 0)
    monkeypatch.setattr(sup, "_all_tasks_verified", lambda gid: False)
    monkeypatch.setattr(sup, "_any_task_unverified", lambda gid: False)
    monkeypatch.setattr(sup, "_should_auto_execute", lambda gid: True)
    return sup, order


def _age(sup, gid, hours):
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET created_at=created_at-? WHERE goal_id=?", (int(hours * 3600), gid))


def _to_running(sup):
    sup.advance_all_pending()
    sup.advance_all_pending()


def test_long_waiting_goal_is_not_starved_by_new_urgent(tmp_path, monkeypatch):
    """종전 «긴급 먼저 · 같은 등급 등록순» 은 긴급이 계속 들어오면 일반 goal 이 끝없이 밀렸다(기아) →
    대기 시간 가산(상한 1500 > 긴급 1000): 시간 제한을 길게 둔 일반 goal 이 120시간 기다렸으면 새 긴급보다 먼저."""
    sup, order = _sup(tmp_path, monkeypatch)
    old = sup.create_goal("오래 기다린 일반", timeout_h=500)
    _to_running(sup)
    _age(sup, old, 120)
    urgent = sup.create_goal("새 긴급", priority=1)
    sup.advance_all_pending()
    assert order[:2] == [old, urgent]


def test_user_question_and_repair_rank_above_plain(tmp_path, monkeypatch):
    sup, order = _sup(tmp_path, monkeypatch)
    plain = sup.create_goal("일반")
    q = sup.create_goal("사용자 질문", source_ref="user:prompt-1")
    _to_running(sup)
    res = sup.advance_all_pending()
    assert order[:2] == [q, plain]
    why = {d["goal_id"]: d.get("why", "") for d in res["details"] if d.get("action") == "queue"}
    assert "사용자 질문" in why[q]                            # 설명 가능한 근거


def test_dependency_waits_until_prerequisite_done(tmp_path, monkeypatch):
    sup, order = _sup(tmp_path, monkeypatch)
    pre = sup.create_goal("선행")
    dep = sup.create_goal("후행", source_ref=f"after:{pre}")
    res = sup.advance_all_pending()
    assert any(d.get("goal_id") == dep and "의존 goal" in d.get("action", "") for d in res["details"])
    assert sup.show_goal(dep)["status"] == "PENDING"
    with sqlite3.connect(str(sup.DB)) as c:              # 선행 완료 (상태 전이 규칙과 무관한 시험 준비)
        c.execute("UPDATE goals SET status='VERIFIED' WHERE goal_id=?", (pre,))
    sup.advance_all_pending()
    assert sup.show_goal(dep)["status"] != "PENDING"


def test_score_is_explainable_and_capped():
    import supervisor as sup
    now = int(time.time())
    s, why = sup._queue_score((1, "PENDING", "REPAIR", "", 24, now - 1000 * 3600, 1), now)
    assert s == 1000 + 1500 + 100 and "긴급" in why and "재발 수리" in why
    assert sup._depends_on("x after:12, y") == 12 and sup._depends_on("") == 0


# ── 54차 독립 검토: 다중 의존·순환·누락·실패 선행 · 지속 긴급 유입 굶주림 상한 · claim 소유 토큰 ──

def _set_status(sup, gid, st):
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET status=? WHERE goal_id=?", (st, gid))


def _skip_reason(res, gid):
    return " ".join(d.get("action", "") for d in res["details"] if d.get("goal_id") == gid)


def test_54_multiple_dependencies_all_required(tmp_path, monkeypatch):
    sup, order = _sup(tmp_path, monkeypatch)
    a = sup.create_goal("선행 A")
    b = sup.create_goal("선행 B")
    d = sup.create_goal("후행", source_ref=f"after:{a} after:{b}")
    _set_status(sup, a, "VERIFIED")                          # A 만 끝남 (종전: 첫 after 만 봐서 바로 실행)
    res = sup.advance_all_pending()
    assert "미완료" in _skip_reason(res, d) and str(b) in _skip_reason(res, d)
    _set_status(sup, b, "VERIFIED")
    sup.advance_all_pending()
    assert sup.show_goal(d)["status"] != "PENDING"


def test_54_failed_missing_and_cycle_are_held_for_human(tmp_path, monkeypatch):
    sup, order = _sup(tmp_path, monkeypatch)
    p = sup.create_goal("실패할 선행")
    after_fail = sup.create_goal("실패 뒤", source_ref=f"after:{p}")
    _set_status(sup, p, "FAILED")
    ghost = sup.create_goal("없는 선행", source_ref="after:99999")
    x = sup.create_goal("순환 X")
    y = sup.create_goal("순환 Y", source_ref=f"after:{x}")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET source_ref=? WHERE goal_id=?", (f"after:{y}", x))
    res = sup.advance_all_pending()
    assert "실패" in _skip_reason(res, after_fail)            # 종전: FAILED 를 '끝남' 으로 보고 실행
    assert "없음" in _skip_reason(res, ghost)
    assert "순환" in _skip_reason(res, x) and "순환" in _skip_reason(res, y)
    for g in (after_fail, ghost, x, y):
        assert sup.show_goal(g)["status"] == "PENDING"


def test_54_continuous_urgent_inflow_has_bounded_starvation():
    import supervisor as sup
    bound = sup.starvation_bound_h(worst=False)
    assert bound == 100                                        # 보너스 없는 새 긴급 = 1000 / 10
    now = int(time.time())
    plain = lambda h: sup._queue_score((1, "RUNNING", "", "", 500, now - int(h * 3600), 0), now)[0]
    fresh_urgent = sup._queue_score((2, "PENDING", "", "", 24, now, 1), now)[0]
    assert plain(bound - 1) < fresh_urgent < plain(bound + 1)  # 상한 시간 뒤엔 새 긴급보다 앞섬 (무한 밀림 X)


def test_55_worst_case_bound_includes_question_and_repair_bonus():
    """55차 검토: 새 긴급 goal 이 사용자 질문·재발 수리 보너스까지 받으면 상한이 더 길다 — 기본 = (1000+300+100)/10 = 140시간."""
    import supervisor as sup
    worst = sup.starvation_bound_h()
    assert worst == 140
    now = int(time.time())
    plain = lambda h: sup._queue_score((1, "RUNNING", "", "", 900, now - int(h * 3600), 0), now)[0]
    urgent_q_repair = sup._queue_score((2, "PENDING", "REPAIR", "user:p", 24, now, 1), now)[0]
    assert plain(worst - 1) < urgent_q_repair < plain(worst + 1)


def test_54_policy_weights_configurable(monkeypatch):
    import importlib
    import supervisor as sup
    monkeypatch.setenv("SUPERVISOR_AGING_PER_H", "50")
    importlib.reload(sup)
    try:
        assert sup.starvation_bound_h(worst=False) == 20 and sup.starvation_bound_h() == 28
        monkeypatch.setenv("SUPERVISOR_AGING_PER_H", "0")
        importlib.reload(sup)
        assert sup.starvation_bound_h() is None                # 나이 가중치 0 = 상한 없음 (정직 표시)
        for bad in ("inf", "nan", "-5", "x"):                  # 55차: 유한한 0 이상만 · 그 밖은 기본값
            monkeypatch.setenv("SUPERVISOR_AGING_PER_H", bad)
            importlib.reload(sup)
            assert sup._AGING_PER_H == 10, bad
    finally:
        monkeypatch.delenv("SUPERVISOR_AGING_PER_H")
        importlib.reload(sup)


def _claim_db(tmp_path, monkeypatch):
    import supervisor as sup
    monkeypatch.setattr(sup, "DB", tmp_path / "orca.db")
    sup.ensure_schema()
    return sup


def _expire(sup, g):
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET executor_claim_at=executor_claim_at-1000 WHERE goal_id=?", (g,))


def test_55_same_process_reclaim_old_executor_cannot_release_new(tmp_path, monkeypatch):
    """55차 검토: goal_id 별 전역 토큰을 꺼내던 구조 → 같은 프로세스에서 lease 만료 뒤 재claim 하면 이전 실행자가 새 토큰을
    꺼내 새 claim 을 풀 수 있었다 → 토큰은 호출자가 받아 명시 전달."""
    sup = _claim_db(tmp_path, monkeypatch)
    g = sup.create_goal("claim 경합")
    old_tok = sup._try_claim_goal(g, "w", lease_s=300)
    assert isinstance(old_tok, str) and old_tok
    _expire(sup, g)
    new_tok = sup._try_claim_goal(g, "w", lease_s=300)          # 같은 프로세스 · 같은 worker_id
    assert new_tok and new_tok != old_tok
    assert sup._release_claim(g, old_tok) is False             # 이전 실행자
    assert sup._release_claim(g) is False                      # 토큰 생략 = 해제 안 함 (전역 꺼내기 없음)
    assert sup._claim_owned(g, new_tok) and not sup._claim_owned(g, old_tok)
    assert sup._release_claim(g, new_tok) is True


def test_55_late_completion_after_takeover_records_no_result(tmp_path, monkeypatch):
    """실제 호출 경로: 실행자 A 가 실행하는 동안 lease 가 만료되고 B 가 claim 을 가져가면, A 의 늦은 완료는 결과 상태를 기록하지 않음."""
    sup = _claim_db(tmp_path, monkeypatch)
    g = sup.create_goal("늦은 완료")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET status='RUNNING' WHERE goal_id=?", (g,))
    monkeypatch.setenv("SUPERVISOR_LEASE_RENEW_SEC", "0")      # 갱신 끔 = 실행자가 멈춘 상황
    takeover = {}

    def slow_exec(gid, owner_token=None):                                         # 실행 도중 만료 + 다른 실행자 B 가 가져감
        _expire(sup, gid)
        takeover["b"] = sup._try_claim_goal(gid, "B", lease_s=300)
        return {"executed": 1, "verified": 1, "failed": 0}
    monkeypatch.setattr(sup, "execute_goal", slow_exec)
    monkeypatch.setattr(sup, "_count_goal_tasks", lambda gid: 1)
    monkeypatch.setattr(sup, "_all_tasks_verified", lambda gid: True)
    monkeypatch.setattr(sup, "_any_task_unverified", lambda gid: False)
    import importlib  # noqa: F401
    res = sup.advance_all_pending()
    assert takeover["b"]
    assert any("소유 상실" in d.get("action", "") for d in res["details"] if d.get("goal_id") == g)
    assert sup.show_goal(g)["status"] == "RUNNING"              # A 가 VERIFIED 로 기록하지 않음
    assert sup._claim_owned(g, takeover["b"])                   # B 의 claim 그대로 (A 가 풀지 않음)


def test_55_lease_keeper_renews_while_running_and_stops(tmp_path, monkeypatch):
    sup = _claim_db(tmp_path, monkeypatch)
    g = sup.create_goal("lease 갱신")
    tok = sup._try_claim_goal(g, "w", lease_s=300)
    _expire(sup, g)                                             # 만료 직전 상태로 만든 뒤
    with sup._LeaseKeeper(g, tok, every=0.05) as lk:
        time.sleep(0.3)
    assert lk.renewed >= 1 and not lk.lost
    assert not sup._try_claim_goal(g, "other", lease_s=300)     # 갱신됐으니 다른 실행자가 못 가져감
    other_tok = "w#0-fake"
    with sup._LeaseKeeper(g, other_tok, every=0.05) as lk2:     # 남의 토큰 = 갱신 실패 → lost 표시 후 중단
        time.sleep(0.2)
    assert lk2.lost and lk2.renewed == 0


def test_61_advance_with_stale_token_is_fenced(tmp_path, monkeypatch):
    """61차 P1 fencing: 소유 토큰이 바뀐 뒤 늦은 실행자의 상태 전환은 같은 UPDATE 안에서 거부 (전환 기록도 없음)."""
    sup = _claim_db(tmp_path, monkeypatch)
    g = sup.create_goal("fencing")
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("UPDATE goals SET status='RUNNING' WHERE goal_id=?", (g,))
    old = sup._try_claim_goal(g, "A", lease_s=300)
    _expire(sup, g)
    new = sup._try_claim_goal(g, "B", lease_s=300)
    assert sup.advance(g, "VERIFIED", "늦은 A", "t", owner_token=old) is False
    assert sup.show_goal(g)["status"] == "RUNNING"
    with sqlite3.connect(str(sup.DB)) as c:
        n = c.execute("SELECT COUNT(*) FROM goal_transitions WHERE goal_id=? AND to_status='VERIFIED'", (g,)).fetchone()[0]
    assert n == 0
    assert sup.advance(g, "VERIFIED", "소유자 B", "t", owner_token=new) is True
    assert sup.show_goal(g)["status"] == "VERIFIED"


def test_61_execute_goal_stops_remaining_tasks_after_claim_lost(tmp_path, monkeypatch):
    """61차 P1: 실행 중 claim 을 잃으면 남은 task 의 부작용(명령 실행)을 하지 않음."""
    sup = _claim_db(tmp_path, monkeypatch)
    g = sup.create_goal("중단")
    tok = sup._try_claim_goal(g, "A", lease_s=300)
    with sqlite3.connect(str(sup.DB)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, task_file TEXT, status TEXT, completed_at INTEGER)")   # 임시 시험 DB 최소 열
        for i in range(3):
            tid = "t61-%d" % i
            c.execute("INSERT INTO tasks (task_id, task_file, status) VALUES (?,?,?)",   # NOT NULL 열 채우기 (스키마 변화에 견딤)
                      (tid, '{"cmd": "echo hi"}', "pending"))
            c.execute("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?,?,?)", (g, tid, i))
    ran = []

    class _R:
        @staticmethod
        def run(cmd, **kw):
            ran.append(kw.get("task_id"))
            if len(ran) == 1:                                  # 첫 task 도중 다른 실행자가 가져감
                _expire(sup, g)
                sup._try_claim_goal(g, "B", lease_s=300)
            return {"exit_code": 0}
    import importlib.util as ilu
    from types import SimpleNamespace
    real_spec, real_mod = ilu.spec_from_file_location, ilu.module_from_spec
    fake = SimpleNamespace(name="_runner", loader=SimpleNamespace(exec_module=lambda m: None))
    monkeypatch.setattr(ilu, "spec_from_file_location", lambda n, p, *a, **k: fake if n == "_runner" else real_spec(n, p, *a, **k))
    monkeypatch.setattr(ilu, "module_from_spec", lambda spec: _R if spec is fake else real_mod(spec))
    monkeypatch.setattr(sup, "_check_approval_gate", lambda cmd: {})
    monkeypatch.setattr(sup, "_is_allowed_cmd", lambda cmd: True)
    res = sup.execute_goal(g, owner_token=tok)   # 대역 runner 에 없는 속성 접근 = 이미 1건 이후 경로 (대역은 run 만)
    assert ran == ["t61-0"]
    assert res.get("stopped_claim_lost") is True
