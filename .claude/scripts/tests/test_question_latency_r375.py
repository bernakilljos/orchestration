"""R375 원장 [J] — 사용자 직접 질문 응답 지연 실측 (session-history-db.py question_latency · 기존 기록만 읽음).
격리: 임시 sqlite (운영 sessions.db 미접촉)."""
import importlib.util
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

_S = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("shdb", _S / "session-history-db.py")
shdb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shdb)


def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE prompts (uuid TEXT, session_id TEXT, ts TEXT, source TEXT, text TEXT, agent_id TEXT)")
    c.execute("CREATE TABLE turns (uuid TEXT, session_id TEXT, ts TEXT)")
    return c


def _ts(base, sec):
    return (base + timedelta(seconds=sec)).isoformat().replace("+00:00", "Z")


def test_first_and_done_latency_and_idle_flag():
    c = _db()
    b = datetime.now(timezone.utc) - timedelta(hours=1)
    c.execute("INSERT INTO turns VALUES ('t0','S',?)", (_ts(b, 0),))                     # 직전 응답 (질문 100초 전)
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed','멈춘건 아니지?',NULL)", (_ts(b, 100),))
    for i, s in enumerate((105, 110, 118)):
        c.execute("INSERT INTO turns VALUES (?, 'S', ?)", ("a%d" % i, _ts(b, s)))
    c.execute("INSERT INTO prompts VALUES ('p2','S',?,'system','<task-notification>',NULL)", (_ts(b, 600),))
    c.execute("INSERT INTO turns VALUES ('late','S',?)", (_ts(b, 900),))                 # 다음 프롬프트 뒤 = 이 질문 답 아님
    res = shdb.question_latency(c, days=1)
    r = res["rows"][0]
    assert (r["first"], r["done"], r["idle_before"]) == (5.0, 18.0, True)
    assert res["summary"]["전체"]["n"] == 1 and res["summary"]["전체"]["first_p50"] == 5.0


def test_excludes_long_pasted_and_notifications_and_old():
    c = _db()
    b = datetime.now(timezone.utc) - timedelta(hours=1)
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed',?,NULL)", (_ts(b, 0), "가" * 200))       # 긴 지시
    c.execute("INSERT INTO prompts VALUES ('p2','S',?,'typed','<pasted_content> x',NULL)", (_ts(b, 10),))
    c.execute("INSERT INTO prompts VALUES ('p3','S',?,'system','짧은 시스템',NULL)", (_ts(b, 20),))
    old = datetime.now(timezone.utc) - timedelta(days=30)
    c.execute("INSERT INTO prompts VALUES ('p4','S',?,'typed','옛 질문?',NULL)", (_ts(old, 0),))
    assert shdb.question_latency(c, days=7)["rows"] == []


def test_working_flag_and_no_answer_is_none_not_zero():
    c = _db()
    b = datetime.now(timezone.utc) - timedelta(hours=1)
    c.execute("INSERT INTO turns VALUES ('t0','S',?)", (_ts(b, 0),))
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed','지금 뭐해?',NULL)", (_ts(b, 10),))   # 직전 10초 = 작업 중
    r = shdb.question_latency(c, days=1)["rows"][0]
    assert r["idle_before"] is False and r["first"] is None and r["done"] is None   # 응답 없음 = 미측정 (0 아님)
