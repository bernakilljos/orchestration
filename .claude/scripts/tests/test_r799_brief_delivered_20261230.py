"""12-30 R799: compact·clear 뒤 진행 중 요청 요약은 Claude 에게 실제로 전달되는 SessionStart 출력에 들어간다."""
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
SRC = Path(os.environ.get("KIT_RESUME_SRC") or SCRIPTS / "resume-last-24h.py")      # 역검증: 고치기 전 사본
REQS = [{"id": "R2", "desc": "상태줄 고쳐\n디자인 임의 변경 금지", "status": "pending", "session_id": "S1",
         "items": [{"i": 1, "text": "레이아웃 유지", "state": "open"}]},
        {"id": "R3", "desc": "다른 세션 일", "status": "pending", "session_id": "S2"}]


@pytest.fixture()
def run(tmp_path, monkeypatch, capsys):
    s = tmp_path / ".claude" / "scripts"
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    shutil.copytree(SCRIPTS / "lib", s / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    for n in ("request-ledger.py", "auto-save-next-actions.py"):
        shutil.copy2(SCRIPTS / n, s / n)
    shutil.copy2(SRC, s / "resume-last-24h.py")
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    led.write_text(json.dumps({"requests": REQS}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / ".claude" / "state" / "next-actions.md").write_text("- 남은 일 하나\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["resume-last-24h.py", "--json"])

    def go(event, **patch):
        monkeypatch.setenv("ORCH_SESSION_START", event if isinstance(event, str) else json.dumps(event))
        spec = importlib.util.spec_from_file_location("resume799", s / "resume-last-24h.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        monkeypatch.setattr(m, "_sot_drift_section", lambda: "")
        for k, v in patch.items():
            monkeypatch.setattr(m, k, v)
        capsys.readouterr()
        m.main()
        return json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    go.ledger = led
    return go


@pytest.mark.parametrize("source", ["compact", "clear"])
def test_open_request_reaches_context(run, source):
    out = run({"source": source, "session_id": "S1"})
    assert "R2" in out and "디자인 임의 변경 금지" in out and "레이아웃 유지" in out and "R3" not in out
    assert out.count("[원장 재주입") == 1 and out.index("[원장 재주입") < out.index("이어서 할 일")


@pytest.mark.parametrize("event", [{"source": "startup", "session_id": "S1"}, {"source": "resume"}, "", "깨진 입력", "[]"])
def test_other_starts_are_unchanged(run, event):
    out = run(event)
    assert "원장 재주입" not in out and "진행 중 요청 읽기 실패" not in out and "남은 일 하나" in out


def test_broken_ledger_is_told_not_hidden(run):
    run.ledger.write_text("{깨짐", encoding="utf-8")
    assert "진행 중 요청 읽기 실패" in run({"source": "compact", "session_id": "S1"})


@pytest.mark.parametrize("source", ["compact", "clear"])
def test_other_sessions_request_text_is_not_carried(run, source):
    out = run({"source": source, "session_id": "NEW"})
    assert "R2" not in out and "R3" not in out and "다른 세션 일" not in out and "다른 세션의 열린 요청은 있음" in out


def test_open_request_is_delivered_even_without_history(run):
    (run.ledger.parent / "next-actions.md").unlink()
    empty = {n: (lambda: "") for n in ("section_current_trace", "section_session_summary", "section_pending_tasks", "section_recent_commits", "section_last_prompts", "section_snapshot")}
    assert "R2" in run({"source": "clear", "session_id": "S1"}, **empty)


def test_nothing_open_adds_nothing(run):
    run.ledger.write_text(json.dumps({"requests": []}), encoding="utf-8")
    assert "진행 중 요청" not in run({"source": "compact", "session_id": "S1"})


def test_output_stays_under_the_hook_limit(run):
    big = [{"id": f"R{i}", "desc": "가" * 5000, "status": "pending", "session_id": "S1"} for i in range(9)]
    run.ledger.write_text(json.dumps({"requests": big}), encoding="utf-8")
    out = run({"source": "compact", "session_id": "S1"}, section_snapshot=lambda: "나" * 20000, MAX_CHARS=20000)
    assert len(out) < 10000 and "[원장 재주입" in out and "남은 일 하나" in out
