"""12-25 결함 후보 ⑤: state/gate-isolated.<트리>.lock 빈 파일이 트리마다 1개씩 영구 누적(28개).

계약 (gate-isolated._sweep_old_locks):
- 트리 접미 잠금(gate-isolated.<트리>.lock)만 대상 · 기본 잠금(gate-isolated.lock)·게시 잠금(gate-publish.lock)은 건드리지 않음
- 3일 안 된 잠금 · 실행 표식(.running.json)이 남은 트리 · 다른 프로세스가 쥔 잠금 = 그대로
- 주인 없음(커널 잠금이 잡힘) + 3일 지남 = 삭제
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import proc_lock as pl  # noqa: E402

_spec = importlib.util.spec_from_file_location("gate_isolated_oldlock", KIT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)

OLD = time.time() - 4 * 86400


def _lock(state: Path, name: str, old: bool = True) -> Path:
    p = state / name
    p.write_text("", encoding="utf-8")
    if old:
        os.utime(p, (OLD, OLD))
    return p


def test_old_free_tree_lock_removed_others_kept(tmp_path):
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    gone_old = _lock(state, "gate-isolated.aaaaaaaaaaaa.lock")
    fresh = _lock(state, "gate-isolated.bbbbbbbbbbbb.lock", old=False)
    marked = _lock(state, "gate-isolated.cccccccccccc.lock")
    (state / "gate-isolated.cccccccccccc.running.json").write_text("{}", encoding="utf-8")
    base = _lock(state, "gate-isolated.lock")
    pub = _lock(state, "gate-publish.lock")
    gone = gi._sweep_old_locks(state, pl)
    assert gone == [gone_old.name]
    assert not gone_old.exists()
    assert fresh.exists() and marked.exists() and base.exists() and pub.exists()


def test_lock_held_by_other_process_kept(tmp_path):
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    held = _lock(state, "gate-isolated.dddddddddddd.lock")
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import proc_lock as pl;"
            "st,fd=pl.lock_state(sys.argv[2]);print(st,flush=True);time.sleep(30)")
    p = subprocess.Popen([sys.executable, "-c", code, str(LIB), str(held)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == pl.ACQUIRED
        assert gi._sweep_old_locks(state, pl) == []
        assert held.exists()
    finally:
        p.kill()
        p.wait(timeout=10)


def test_missing_state_dir_is_noop(tmp_path):
    assert gi._sweep_old_locks(tmp_path / "nope", pl) == []
