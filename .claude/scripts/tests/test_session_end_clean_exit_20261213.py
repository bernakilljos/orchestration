"""12-13 장애 분석: 도구 실행 중 끊긴 세션 중 «사용자 /quit» 과 «CLI 비정상 종료» 를 cost-state 종료 표지로 가른다."""
import importlib.util
import json
import sqlite3
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("shdb", KIT / ".claude" / "scripts" / "session-history-db.py")
shdb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shdb)


def _conn(path):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE sessions (session_id TEXT, file TEXT)")
    c.execute("INSERT INTO sessions VALUES ('s', ?)", (str(path) if path else None,))
    return c


def _write(p: Path, types):
    p.write_text("\n".join(json.dumps({"type": t}) for t in types) + "\n", encoding="utf-8")


def test_quit_during_tool_has_cost_state(tmp_path):
    f = tmp_path / "a.jsonl"
    _write(f, ["user", "assistant", "cost-state", "last-prompt", "cost-state"])
    assert shdb._clean_exit_record("s", _conn(f)) is True


def test_crash_without_cost_state(tmp_path):
    f = tmp_path / "b.jsonl"
    _write(f, ["user", "assistant", "cost-state", "user", "assistant", "last-prompt", "ai-title"])  # 앞 판의 표지는 무효
    assert shdb._clean_exit_record("s", _conn(f)) is False


def test_missing_or_broken_file_is_not_clean(tmp_path):
    assert shdb._clean_exit_record("s", _conn(tmp_path / "none.jsonl")) is False
    assert shdb._clean_exit_record("s", _conn(None)) is False
    f = tmp_path / "c.jsonl"
    f.write_bytes(b"\xff\xfe garbage\n{not json\n")
    assert shdb._clean_exit_record("s", _conn(f)) is False
