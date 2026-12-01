"""R375 개선 8 (2026-12-01): 세션 간 겹치는 쓰기 보류 — 다른 세션이 최근 고친 미커밋 파일만 보류 · 커밋되면 통과.
격리: CLAUDE_PROJECT_DIR = tmp_path git 저장소."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HOOKS = Path(__file__).resolve().parents[2] / "hooks"


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


def _mod(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "b")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
    for p in (HOOKS / "prompt", HOOKS / "tool"):
        sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location("swg_test", HOOKS / "tool" / "session_write_guard.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m, r


def _ctx(sid, fp):
    return SimpleNamespace(raw=json.dumps({"session_id": sid, "tool_input": {"file_path": str(fp)}}))


def test_other_session_uncommitted_write_is_held_then_released_after_commit(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 2  # 세션 A 미커밋\n", encoding="utf-8")
    assert m.run_action(_ctx("SESSION-A", f), "post") is None                 # A 가 고침 → 기록
    res = m.run_action(_ctx("SESSION-B", f), "pre")
    assert res is not None and res.rc == 2 and "다른 세션" in res.err           # B 는 보류
    assert m.run_action(_ctx("SESSION-A", f), "pre") is None                    # 같은 세션은 통과
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "A 커밋")
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None                    # 커밋 뒤 = 자동 해제


def test_old_record_and_unknown_session_pass(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 3\n", encoding="utf-8")
    m.run_action(_ctx("SESSION-A", f), "post")
    monkeypatch.setenv("SESSION_WRITE_GUARD_SEC", "0")
    time.sleep(0.01)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None                    # 창 밖 = 통과
    monkeypatch.delenv("SESSION_WRITE_GUARD_SEC")
    assert m.run_action(SimpleNamespace(raw=json.dumps({"tool_input": {"file_path": str(f)}})), "pre") is None   # 세션 미상 = 통과


def test_store_prunes_records_older_than_a_day(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    m._STORE.parent.mkdir(parents=True, exist_ok=True)
    m._STORE.write_text(json.dumps({"old.py": {"sid": "X", "ts": time.time() - 2 * 86400}}), encoding="utf-8")
    m.run_action(_ctx("SESSION-A", r / "a.py"), "post")
    d = json.loads(m._STORE.read_text(encoding="utf-8"))
    assert "old.py" not in d and len(d) == 1
