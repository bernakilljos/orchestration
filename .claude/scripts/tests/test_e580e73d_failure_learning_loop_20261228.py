"""R375 e580e73d (197db9a0 완료 조건) — 시험용 실패 1건으로 원인 기록 → 해결 기록 → 다음 작업에서 조회 → 재발 기록까지 끊기지 않는다.
끊긴 곳이던 것: recurrence-tracker 의 확정 해결(recurrence_improvements)을 다음 프롬프트의 경험 조회 훅이 읽지 않았다.
실제 CLI·훅 모듈을 임시 DB 로 실행한다. «효과가 있다» 는 주장이 아니라 연결 확인이다. 각 시험의 기대값은 하나.
역검증: IE_SRC=<옛 inject_experience.py>."""
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks" / "prompt"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import RT, _cli  # noqa: E402

ASK = "배포 설정파일 누락 문제가 있는지 확인하고 고쳐줘"


def _ie(tmp, monkeypatch):
    spec = importlib.util.spec_from_file_location("ie_e580", os.environ.get("IE_SRC") or str(HOOKS / "inject_experience.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "DB", tmp / ".claude" / "state" / "orca.db")
    monkeypatch.setenv("ORCH_IMPROVEMENT_RAG", "0")
    return m


def _next_prompt(tmp, monkeypatch, text=ASK):
    return _ie(tmp, monkeypatch).run(SimpleNamespace(payload={"prompt": text}, project_dir=str(tmp))) or ""


def _fail(tmp):
    return str(json.loads(_cli(tmp, RT, "record", "미반영", "dev", "배포했는데 설정파일이 빠졌잖아").stdout)["event_id"])


def _cause(tmp, ev, status="confirmed"):
    return _cli(tmp, RT, "root-cause", ev, "--cause", "배포 목록에 설정파일 누락", "--evidence", "deploy.list 12행에 config 없음", "--status", status)


def _fix(tmp, ev, test="t_fix.py::test_ok"):
    (tmp / "t_fix.py").write_text("def test_ok():\n    assert True\n\ndef test_bad():\n    assert False\n", encoding="utf-8")
    return _cli(tmp, RT, "fix-result", ev, "passed", "--evidence", "배포 목록에 config 경로 추가", "--test", test)


def _status(tmp):
    with sqlite3.connect(tmp / ".claude" / "state" / "orca.db") as c:
        return c.execute("SELECT status FROM recurrence_improvements").fetchall()


def test_loop_from_failure_to_next_task_and_recurrence(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    seen = _next_prompt(tmp_path, monkeypatch)
    ev2 = _fail(tmp_path)
    _cause(tmp_path, ev2)
    assert ("배포 목록에 설정파일 누락" in seen, "config 경로 추가" in seen, _status(tmp_path)) == (True, True, [("REOPENED",)])


@pytest.mark.parametrize("stage", ["기록만", "원인만", "시험 실패"])
def test_unproven_fix_is_not_shown(tmp_path, monkeypatch, stage):
    ev = _fail(tmp_path)
    if stage != "기록만":
        _cause(tmp_path, ev)
    if stage == "시험 실패":
        _fix(tmp_path, ev, "t_fix.py::test_bad")
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch)


def test_reopened_fix_is_not_shown(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    _cause(tmp_path, _fail(tmp_path))
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch)


@pytest.mark.parametrize("ask", ["회의록 문서에서 설정 메뉴 목록 정리해줘", "배포 일정표를 엑셀로 만들어줘", "사용자 목록 화면에 검색 설정 추가해줘"])
def test_prompt_sharing_only_common_words_gets_nothing(tmp_path, monkeypatch, ask):
    """«설정»·«목록»·«배포» 같은 흔한 낱말 일부만 겹치는 다른 일에는 붙지 않는다."""
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch, ask)


def test_unrelated_prompt_gets_nothing(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert _next_prompt(tmp_path, monkeypatch, "회의록 요약본을 영어로 번역해줘") == ""


def test_other_project_does_not_read_this_db(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    m = _ie(tmp_path, monkeypatch)
    out = m.run(SimpleNamespace(payload={"prompt": ASK}, project_dir=str(tmp_path / "other"))) or ""
    assert "배포 목록에 설정파일 누락" not in out


def test_missing_table_is_silent(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db").close()
    assert _next_prompt(tmp_path, monkeypatch) == ""
