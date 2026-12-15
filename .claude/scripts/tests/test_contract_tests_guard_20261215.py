"""12-15 기존 계약 시험 미실행 감지 — 고친 파일을 쓰는 기존 시험을 안 돌리고 멈추려 하면 Stop 1회 차단 (동적 · 세션별)."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SID = "s-ct"


def _load(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture()
def proj(tmp_path):
    t = tmp_path / ".claude" / "scripts" / "tests"
    t.mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "widget_core.py").write_text("x = 1\n", encoding="utf-8")
    (t / "test_widget.py").write_text("import widget_core\n", encoding="utf-8")
    (t / "test_other.py").write_text("pass\n", encoding="utf-8")
    return tmp_path


def test_edit_records_dynamic_contract_tests_and_run_clears(proj):
    ct = _load("ct1", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    assert ct.pending(proj, SID) == {".claude/scripts/widget_core.py": [".claude/scripts/tests/test_widget.py"]}
    ct.record_bash(proj, SID, "python -m pytest .claude/scripts/tests/test_widget.py", "== 1 failed, 2 passed in 1.0s ==")
    assert ct.pending(proj, SID)                       # 실패 실행은 해소 아님
    ct.record_bash(proj, SID, "python -m pytest .claude/scripts/tests/test_widget.py", "== 3 passed in 1.0s ==")
    assert ct.pending(proj, SID) == {}
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))   # 다시 고치면 다시 필요
    assert ct.pending(proj, SID)
    ct.record_bash(proj, SID, "pytest -q .claude/scripts/tests", "== 9 passed in 2.0s ==")  # 폴더 실행도 포함
    assert ct.pending(proj, SID) == {}
    assert ct.pending(proj, "other-session") == {}     # 세션 분리


def test_background_run_result_file_is_read(proj, tmp_path):
    ct = _load("ct2", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    out = tmp_path / "bg.output"
    out.write_text("", encoding="utf-8")
    ct.record_bash(proj, SID, "python -m pytest .claude/scripts/tests/test_widget.py",
                   f"Command running in background. Output is being written to: {out}")
    assert ct.pending(proj, SID)                       # 결과 아직 없음
    out.write_text("== 4 passed in 3.0s ==\n", encoding="utf-8")
    assert ct.pending(proj, SID) == {}


def test_untracked_or_short_names_and_docs_are_not_guarded(proj):
    ct = _load("ct3", ".claude/scripts/lib/contract_tests.py")
    (proj / "db.py").write_text("", encoding="utf-8")
    ct.record_edit(proj, SID, str(proj / "db.py"))
    ct.record_edit(proj, SID, str(proj / "README.md"))
    assert ct.pending(proj, SID) == {}


def test_stop_gate_blocks_once_then_loop_guard_releases(proj, monkeypatch, capsys):
    rl = _load("rl_ct", ".claude/scripts/request-ledger.py")
    (proj / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(rl, "ROOT", proj)
    monkeypatch.setattr(rl, "LEDGER", proj / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_gate_loop_file", lambda sid: proj / f"loop-{sid}.json")
    ct = _load("ct4", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    rl._STOP_PAYLOAD = {"session_id": SID, "hook_event_name": "Stop"}
    assert rl.cmd_gate() == 2 and "test_widget.py" in capsys.readouterr().err
    rl._STOP_PAYLOAD = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True}
    rcs = [rl.cmd_gate() for _ in range(rl.GATE_LOOP_MAX + 1)]
    assert rcs[-1] != 2 or rcs.count(2) <= rl.GATE_LOOP_MAX      # 무한 차단 없음


def test_git_diff_catches_bash_edit_without_hook_record_and_other_session_excluded(proj):
    """P0-7: 훅 Edit 기록이 없어도(Bash·Python 수정·기록 실패) git diff 로 다시 잡힘 · 다른 세션 기록 파일은 그 세션 몫 · git 실패 = 보류."""
    import subprocess
    import time as _t
    ct = _load("ct5", ".claude/scripts/lib/contract_tests.py")
    g = lambda *a: subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True)
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    g("add", "-A"); g("commit", "-qm", "init")
    ct.touch_session(proj, SID)
    _t.sleep(0.05)
    (proj / ".claude/scripts/widget_core.py").write_text("x = 2\n", encoding="utf-8")   # Bash 로 고친 것처럼 (훅 기록 없음)
    assert ct.pending(proj, SID) == {".claude/scripts/widget_core.py": [".claude/scripts/tests/test_widget.py"]}
    ct.record_edit(proj, "other-sess", str(proj / ".claude/scripts/widget_core.py"))
    assert ct.pending(proj, SID) == {}                # 다른 세션이 고친 파일
    assert ct._git_changed(proj / "nope") == []       # git 실패 = 대조 보류 (허위 차단 X)


def test_incident_is_saved_to_solution_db_once(proj, monkeypatch):
    """누락 감지 순간 해결책 DB 적재 (세션 종료 대기 X) · 같은 문제는 행 1개로 갱신."""
    ct = _load("ct6", ".claude/scripts/lib/contract_tests.py")
    saved = []
    sp = proj / ".claude" / "scripts" / "save_solution.py"
    sp.write_text("SAVED = []\ndef save(data, verified=0, reusable_score=5):\n    import json, pathlib\n"
                  "    f = pathlib.Path(__file__).with_name('saved.jsonl')\n"
                  "    f.open('a', encoding='utf-8').write(json.dumps(data, ensure_ascii=False) + '\\n')\n    return 1\n", encoding="utf-8")
    ct.record_incident(proj, SID, {".claude/scripts/widget_core.py": [".claude/scripts/tests/test_widget.py"]})
    rows = (proj / ".claude" / "scripts" / "saved.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 and "계약 시험" in json.loads(rows[0])["problem"] and "widget_core.py" in json.loads(rows[0])["files_modified"]
