"""12-26 결함 점검 영역2 #5: HOOK-01 평문 출력은 디스패처가 JSON 과 병합하지 못해 로그에만 남았다 (12 기법 누락 경고 포함).
알릴 것이 있으면 systemMessage(JSON) · 없으면 출력 없음. 옛 판 지정: H1_SRC."""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("H1_SRC") or ROOT / ".claude" / "hooks" / "tool" / "hook_01_pre_task.py")
sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "hooks" / "tool")]
spec = importlib.util.spec_from_file_location("h1_json", SRC)
h1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h1)


class _Ctx:
    payload = {}
    raw = "{}"


def _out(r):
    return None if r is None else r.out


def test_nothing_to_report_prints_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    (tmp_path / ".claude" / "tasks").mkdir(parents=True)
    (tmp_path / ".claude" / "tasks" / "current-tasks.json").write_text('{"tasks":[]}\n', encoding="utf-8")
    assert h1.run(_Ctx()) is None


def test_missing_techniques_warning_is_json_system_message(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    d = tmp_path / ".claude" / "tasks"
    d.mkdir(parents=True)
    (d / "current-tasks.json").write_text('{"tasks":[]}\n', encoding="utf-8")
    (d / "task-instruction.md").write_text("# 작업\n그냥 해\n", encoding="utf-8")
    r = h1.run(_Ctx())
    msg = json.loads(_out(r))["systemMessage"]
    assert ("12 기법 누락" in msg, r.rc) == (True, 0)


def _conflict(tmp_path, monkeypatch, tasks_json, instr: bytes):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    d = tmp_path / ".claude" / "tasks"
    d.mkdir(parents=True)
    (d / "current-tasks.json").write_text(tasks_json, encoding="utf-8")
    (d / "task-instruction.md").write_bytes(instr)
    monkeypatch.setattr(h1.shutil, "which", lambda n: "jq")
    r = h1.run(_Ctx())
    return r.rc, json.loads(_out(r))["systemMessage"]


def test_r51_lock_conflict_is_json_system_message(tmp_path, monkeypatch):
    """51차 #1: 잠금 충돌 경고가 rc 1 평문이라 디스패처가 버렸다 → 막지 않는 경고를 systemMessage 로."""
    rc, msg = _conflict(tmp_path, monkeypatch, '{"tasks":[{"locked_files":["a.py"]}]}', b"- target: a.py\n")
    assert (rc, "잠금 충돌: a.py" in msg) == (0, True)


def test_r51_crlf_target_matches_lock(tmp_path, monkeypatch):
    rc, msg = _conflict(tmp_path, monkeypatch, '{"tasks":[{"locked_files":["a.py"]}]}', b"- target: a.py\r\n")
    assert "잠금 충돌: a.py" in msg


def test_r51_list_shaped_tasks_file_still_checks_lock(tmp_path, monkeypatch):
    rc, msg = _conflict(tmp_path, monkeypatch, '[{"locked_files":["a.py"]}]', b"- target: a.py\n")
    assert "잠금 충돌: a.py" in msg


def test_r52_13_bom_tasks_json_still_checks_lock(tmp_path, monkeypatch):
    """52차 #13: PowerShell 이 BOM 을 붙여 저장한 current-tasks.json → json 예외가 삼켜져 잠금 확인이 꺼지던 것."""
    rc, msg = _conflict(tmp_path, monkeypatch, '\ufeff{"tasks":[{"locked_files":["a.py"]}]}', b"- target: a.py\n")
    assert "잠금 충돌: a.py" in msg


def test_r52_13_bom_instruction_first_target(tmp_path, monkeypatch):
    rc, msg = _conflict(tmp_path, monkeypatch, '{"tasks":[{"locked_files":["a.py"]}]}', "\ufeff- target: a.py\n".encode("utf-8"))
    assert "잠금 충돌: a.py" in msg


def test_r52_13_unreadable_tasks_json_is_reported(tmp_path, monkeypatch):
    """반쯤 쓴 current-tasks.json — 잠금 확인을 못 한 사실을 알린다 (종전: 말없이 확인 생략)."""
    rc, msg = _conflict(tmp_path, monkeypatch, '{"tasks":[{"locked_fi', b"- target: a.py\n")
    assert "잠금 확인 못 함" in msg
