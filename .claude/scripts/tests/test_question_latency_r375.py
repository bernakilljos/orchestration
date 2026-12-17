"""R375 원장 [J]·57차 — 사용자 직접 질문 응답 지연 실측 (session-history-db.py question_latency · 기존 기록만 읽음).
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
    c.execute("CREATE TABLE turns (uuid TEXT, session_id TEXT, ts TEXT, text_len INTEGER)")
    c.execute("CREATE TABLE tool_calls (id INTEGER, session_id TEXT, ts TEXT, tool_name TEXT, input_brief TEXT)")
    return c


B = datetime(2026, 12, 1, 3, 0, 0, tzinfo=timezone.utc)
NOW = B + timedelta(hours=1)


def _z(sec):
    return (B + timedelta(seconds=sec)).isoformat().replace("+00:00", "Z")


def test_first_text_excludes_tool_only_turns_and_done():
    c = _db()
    c.execute("INSERT INTO turns VALUES ('t0','S',?,10)", (_z(0),))
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed','멈춘건 아니지?',NULL)", (_z(100),))
    c.execute("INSERT INTO turns VALUES ('a0','S',?,0)", (_z(103),))           # 도구 호출만 (글 없음)
    c.execute("INSERT INTO turns VALUES ('a1','S',?,42)", (_z(108),))          # 첫 글 응답
    c.execute("INSERT INTO turns VALUES ('a2','S',?,0)", (_z(118),))
    c.execute("INSERT INTO prompts VALUES ('p2','S',?,'system','<task-notification>x',NULL)", (_z(600),))
    c.execute("INSERT INTO turns VALUES ('late','S',?,5)", (_z(900),))         # 다음 프롬프트 뒤 = 이 질문 답 아님
    r = shdb.question_latency(c, days=1, now=NOW)["rows"][0]
    assert (r["first_any"], r["first_text"], r["done"], r["idle_before"]) == (3.0, 8.0, 18.0, True)


def test_mixed_timezone_formats_normalized_to_utc():
    c = _db()
    kst = (B + timedelta(seconds=100)).astimezone(timezone(timedelta(hours=9))).isoformat()   # +09:00 형식 프롬프트
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed','지금 뭐해?',NULL)", (kst,))
    c.execute("INSERT INTO turns VALUES ('a1','S',?,9)", (_z(104),))           # Z 형식
    c.execute("INSERT INTO turns VALUES ('b0','S',?,9)", ((B + timedelta(seconds=50)).replace(tzinfo=None).isoformat(),))  # naive = UTC
    r = shdb.question_latency(c, days=1, now=NOW)["rows"][0]
    assert r["first_text"] == 4.0 and r["idle_before"] is True               # naive 50초 = 질문 50초 전


def test_waiting_bg_from_real_background_gate_and_notification():
    c = _db()
    c.execute("INSERT INTO tool_calls VALUES (1,'S',?,'Bash',?)", (_z(10), '{"command": "python x/independent_verifier.py regression-gate", "run_in_background": true}'))
    c.execute("INSERT INTO prompts VALUES ('q1','S',?,'typed','다 됐어?',NULL)", (_z(60),))      # 게이트 도는 중
    c.execute("INSERT INTO turns VALUES ('a1','S',?,9)", (_z(65),))
    c.execute("INSERT INTO prompts VALUES ('n1','S',?,'system','<task-notification>done',NULL)", (_z(120),))
    c.execute("INSERT INTO prompts VALUES ('q2','S',?,'typed','이제 뭐해?',NULL)", (_z(200),))   # 완료 알림 뒤
    c.execute("INSERT INTO turns VALUES ('a2','S',?,9)", (_z(205),))
    rows = shdb.question_latency(c, days=1, now=NOW)["rows"]
    assert [r["waiting_bg"] for r in rows] == [True, False]
    s = shdb.question_latency(c, days=1, now=NOW)["summary"]["백그라운드 게이트·대기 중"]
    assert s["n"] == 1 and s["first_text_p50"] == 5.0


def test_waiting_bg_follows_its_own_task_notification():
    """판정 5ec74d3b M02-07 반례: 게이트 A 시작 → 다른 작업 B 완료 알림 → 질문 → A 완료 = 질문 때 A 는 아직 실행 중."""
    c = _db()
    c.execute("ALTER TABLE tool_calls ADD COLUMN tool_use_id TEXT")
    gate = '{"command": "python -X utf8 .claude/scripts/gate-isolated.py", "run_in_background": true}'
    note = "<task-notification>\n<task-id>x</task-id>\n<tool-use-id>%s</tool-use-id>"
    c.execute("INSERT INTO tool_calls VALUES (1,'S',?,'Bash',?,'toolu_A')", (_z(10), gate))
    c.execute("INSERT INTO prompts VALUES ('nB','S',?,'system',?,NULL)", (_z(30), note % "toolu_B"))
    c.execute("INSERT INTO prompts VALUES ('q1','S',?,'typed','끝났어?',NULL)", (_z(60),))
    c.execute("INSERT INTO prompts VALUES ('nA','S',?,'system',?,NULL)", (_z(120), note % "toolu_A"))
    c.execute("INSERT INTO prompts VALUES ('q2','S',?,'typed','이제는?',NULL)", (_z(200),))
    assert [r["waiting_bg"] for r in shdb.question_latency(c, days=1, now=NOW)["rows"]] == [True, False]


def test_unanswered_counted_separately_not_zero():
    c = _db()
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed','답 없음?',NULL)", (_z(10),))
    c.execute("INSERT INTO turns VALUES ('a0','S',?,0)", (_z(12),))            # 도구 기록만 있고 글 응답 없음
    res = shdb.question_latency(c, days=1, now=NOW)
    r = res["rows"][0]
    assert r["first_text"] is None and res["summary"]["전체"]["unanswered"] == 1
    assert res["summary"]["전체"]["first_text_p50"] is None                  # 미측정 (0 아님)


def test_excludes_long_pasted_notifications_and_old():
    c = _db()
    c.execute("INSERT INTO prompts VALUES ('p1','S',?,'typed',?,NULL)", (_z(0), "가" * 200))
    c.execute("INSERT INTO prompts VALUES ('p2','S',?,'typed','<pasted_content> x',NULL)", (_z(10),))
    c.execute("INSERT INTO prompts VALUES ('p3','S',?,'system','짧은 시스템',NULL)", (_z(20),))
    old = (B - timedelta(days=30)).isoformat().replace("+00:00", "Z")
    c.execute("INSERT INTO prompts VALUES ('p4','S',?,'typed','옛 질문?',NULL)", (old,))
    assert shdb.question_latency(c, days=7, now=NOW)["rows"] == []
