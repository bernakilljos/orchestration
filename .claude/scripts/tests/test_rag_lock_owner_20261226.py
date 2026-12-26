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


def test_worker_sweeps_stale_tmp_only(tmp_path, monkeypatch):
    """32차 N8: 강제 종료로 남은 오래된 rag-last.json.tmp.<pid> 는 다음 워커가 정리 · 지금 쓰는 중일 수 있는 새 것은 둔다."""
    m = _mod()
    import _common
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    old, fresh = state / "rag-last.json.tmp.11111", state / "rag-last.json.tmp.22222"
    old.write_text("x", encoding="utf-8")
    fresh.write_text("y", encoding="utf-8")
    t = old.stat().st_mtime - m.RAG_TMP_STALE_SEC - 60
    os.utime(old, (t, t))
    monkeypatch.setattr(_common, "ROOT", tmp_path)
    monkeypatch.setenv("AP_PROMPT", "q")
    monkeypatch.setattr(m, "load_script", lambda _n: (_ for _ in ()).throw(RuntimeError("x")))
    m.rag_worker()
    assert sorted(p.name for p in state.glob("rag-last.json.tmp*")) == ["rag-last.json.tmp.22222"]


def test_concurrent_spawn_on_stale_lock_starts_one_worker(tmp_path, monkeypatch):
    """32차 W6: 오래된 잠금을 여러 훅이 동시에 보면 워커가 겹쳐 떴다 (읽고 지우고 쓰기가 원자적이 아님) → 한 번만.
    환경 변수 UPAP_PATH 로 옛 판 지정 (역검증)."""
    import subprocess
    import threading
    path = os.environ.get("UPAP_PATH")
    if path:
        sys.path.insert(0, str(HOOKS))
        sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
        spec = importlib.util.spec_from_file_location("upap_old", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    else:
        m = _mod()
    root = tmp_path
    (root / ".claude" / "scripts").mkdir(parents=True)
    (root / ".claude" / "scripts" / "rag-recall.py").write_text("", encoding="utf-8")
    lock = root / ".claude" / "state" / "rag-running"
    lock.parent.mkdir(parents=True)
    lock.write_text("dead", encoding="utf-8")
    t = lock.stat().st_mtime - m.RAG_LOCK_STALE_SEC - 60
    os.utime(lock, (t, t))
    monkeypatch.delenv("PROMPT_DISPATCH_NO_SPAWN", raising=False)
    spawned = []
    gate = threading.Barrier(8)

    class P:
        def __init__(self, *a, **k):
            spawned.append(1)
    monkeypatch.setattr(subprocess, "Popen", P)
    real_stat = type(lock).stat

    def slow_stat(self, *a, **k):        # 판정과 쓰기 사이를 넓혀 경쟁을 재현
        r = real_stat(self, *a, **k)
        try:
            gate.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return r
    monkeypatch.setattr(type(lock), "stat", slow_stat)
    ths = [threading.Thread(target=m._spawn_rag, args=(root, "q")) for _ in range(8)]
    for th in ths:
        th.start()
    for th in ths:
        th.join(10)
    assert len(spawned) == 1


def test_future_mtime_lock_is_reclaimed(tmp_path):
    """34차 #3: 잠금 시각이 1분 넘게 미래면(시계 되돌림 등) 영구히 건너뛰던 것 → 오래된 잠금으로 회수 · 회수 파일(.stale.*)도 안 남김."""
    import time
    m = _mod()
    lock = tmp_path / "rag-running"
    lock.write_text("future", encoding="utf-8")
    t = time.time() + 10 * 365 * 86400
    os.utime(lock, (t, t))
    assert m._acquire_rag_lock(lock, "tok") is True
    assert lock.read_text(encoding="utf-8") == "tok"
    assert not list(tmp_path.glob("rag-running.stale*"))
