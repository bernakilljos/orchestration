"""12-26 결함 점검 D4: RAG 워커는 자기 표식의 잠금만 지운다 (옛 워커가 새 워커 잠금을 지워 겹치던 것)."""
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks" / "prompt"


def _mod():
    sys.path.insert(0, str(HOOKS))
    sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
    spec = importlib.util.spec_from_file_location("upap_t", HOOKS / "user_prompt_auto_planner.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_old_worker_keeps_new_lock(tmp_path):
    m = _mod()
    lock = tmp_path / "rag-running"
    lock.write_text("new-token", encoding="utf-8")
    m._release_rag_lock(lock, "old-token")
    assert lock.read_text(encoding="utf-8") == "new-token"


def test_own_lock_removed(tmp_path):
    m = _mod()
    lock = tmp_path / "rag-running"
    lock.write_text("tok", encoding="utf-8")
    m._release_rag_lock(lock, "tok")
    assert not lock.exists()


def test_no_token_legacy_removes(tmp_path):
    m = _mod()
    lock = tmp_path / "rag-running"
    lock.write_text("", encoding="utf-8")
    m._release_rag_lock(lock, "")
    assert not lock.exists()


def test_spawn_writes_token(tmp_path, monkeypatch):
    m = _mod()
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "rag-recall.py").write_text("", encoding="utf-8")
    seen = {}

    class P:
        def __init__(self, *a, **k):
            seen["env"] = k["env"]

    import subprocess
    monkeypatch.setattr(subprocess, "Popen", P)
    monkeypatch.delenv("PROMPT_DISPATCH_NO_SPAWN", raising=False)
    m._spawn_rag(tmp_path, "질문")
    lock = tmp_path / ".claude" / "state" / "rag-running"
    assert lock.read_text(encoding="utf-8") == seen["env"]["AP_LOCK_TOKEN"] != ""
