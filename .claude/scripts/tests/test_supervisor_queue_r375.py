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
