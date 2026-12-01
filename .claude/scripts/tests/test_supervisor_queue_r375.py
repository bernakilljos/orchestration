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
    monkeypatch.setattr(sup, "execute_goal", lambda gid: order.append(gid) or {"executed": 0, "verified": 0, "failed": 0})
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
    bound = sup.starvation_bound_h()
    assert bound == 100                                        # 기본 정책 = 1000 / 10
    now = int(time.time())
    plain = lambda h: sup._queue_score((1, "RUNNING", "", "", 500, now - int(h * 3600), 0), now)[0]
    fresh_urgent = sup._queue_score((2, "PENDING", "", "", 24, now, 1), now)[0]
    assert plain(bound - 1) < fresh_urgent < plain(bound + 1)  # 상한 시간 뒤엔 새 긴급보다 앞섬 (무한 밀림 X)


def test_54_policy_weights_configurable(monkeypatch):
    import importlib
    import supervisor as sup
    monkeypatch.setenv("SUPERVISOR_AGING_PER_H", "50")
    importlib.reload(sup)
    try:
        assert sup.starvation_bound_h() == 20
        monkeypatch.setenv("SUPERVISOR_AGING_PER_H", "0")
        importlib.reload(sup)
        assert sup.starvation_bound_h() is None                # 나이 가중치 0 = 상한 없음 (정직 표시)
    finally:
        monkeypatch.delenv("SUPERVISOR_AGING_PER_H")
        importlib.reload(sup)


def test_54_expired_claim_cannot_be_released_by_previous_owner(tmp_path, monkeypatch):
    import supervisor as sup
    monkeypatch.setattr(sup, "DB", tmp_path / "orca.db")
    sup.ensure_schema()
    g = sup.create_goal("claim 경합")
    assert sup._try_claim_goal(g, "w", lease_s=300)
    old_tok = sup._CLAIM_TOKENS.pop(g)
    with sqlite3.connect(str(sup.DB)) as c:                    # lease 만료
        c.execute("UPDATE goals SET executor_claim_at=executor_claim_at-1000 WHERE goal_id=?", (g,))
    assert sup._try_claim_goal(g, "w", lease_s=300)            # 새 실행자가 가져감
    new_tok = sup._CLAIM_TOKENS[g]
    assert new_tok != old_tok
    assert sup._release_claim(g, token=old_tok) is False       # 이전 실행자 해제 시도 = 무효 (종전: 새 claim 이 풀렸다)
    with sqlite3.connect(str(sup.DB)) as c:
        assert c.execute("SELECT executor_claim_by FROM goals WHERE goal_id=?", (g,)).fetchone()[0] == new_tok
    assert sup._release_claim(g) is True                       # 자기 토큰은 해제
    assert sup._release_claim(g) is False                      # 토큰 모름 = 해제 안 함
