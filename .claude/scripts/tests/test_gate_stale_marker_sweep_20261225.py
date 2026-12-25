"""12-25 영역 4: 주인 없는 게이트 실행 표식 정리 (gate-isolated._sweep_stale_markers).

실측: state/gate-isolated.<트리>.running.json 18개 중 주인 살아 있는 것 1개 · 같은 트리로 다시 돌 때만 치워 다른 트리 표식이 쌓임.
계약: 판정 = 그 트리 커널 잠금 — 잡히면(주인 없음) 중단 기록 뒤 삭제 · 다른 프로세스가 쥐고 있으면 그대로 · 10분 안 된 표식·자기 표식은 그대로 ·
잠금 파일은 지우지 않음 · 깨진 json 이라도 주인 없고 오래됐으면 삭제.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import proc_lock as pl  # noqa: E402

_spec = importlib.util.spec_from_file_location("gate_isolated_sweep", KIT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)

OLD = time.time() - 3600


def _marker(state: Path, tree: str, pid: int = 999999, age_old: bool = True, raw: str | None = None) -> Path:
    m = state / f"gate-isolated.{tree}.running.json"
    m.write_text(raw if raw is not None else json.dumps({"tree": tree, "pid": pid, "started": int(OLD)}), encoding="utf-8")
    if age_old:
        os.utime(m, (OLD, OLD))
    return m


def test_sweep_cases(tmp_path):
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    own = _marker(state, "aaaaaaaaaaaa", pid=os.getpid())
    dead = _marker(state, "bbbbbbbbbbbb")
    fresh = _marker(state, "cccccccccccc", age_old=False)
    broken = _marker(state, "dddddddddddd", raw="{반쯤")
    held = _marker(state, "eeeeeeeeeeee")
    held_lock = state / "gate-isolated.eeeeeeeeeeee.lock"
    holder = subprocess.Popen([sys.executable, "-c", (
        "import sys,time;sys.path.insert(0,%r);import proc_lock as pl;st,fd=pl.lock_state(%r);"
        "print(st==pl.ACQUIRED,flush=True);time.sleep(60)") % (str(LIB), str(held_lock))], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "True"
        gone = gi._sweep_stale_markers(state, own, pl, tmp_path)
    finally:
        holder.kill()
        holder.wait()
    assert sorted(gone) == sorted([dead.name, broken.name])
    assert own.exists() and fresh.exists() and held.exists()
    assert not dead.exists() and not broken.exists()
    assert (state / "gate-isolated.bbbbbbbbbbbb.lock").exists()        # 잠금 파일은 남긴다
    log = (tmp_path / gi.GATE_RUNS_LOG).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["tree"] for x in log] == ["bbbbbbbbbbbb"]      # 중단 기록 = 읽을 수 있는 표식만


def test_sweep_releases_lock(tmp_path):
    """판정 뒤 잠금을 놓는다 — 다음 게이트가 그 트리 잠금을 바로 잡을 수 있어야 함."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    own = _marker(state, "aaaaaaaaaaaa", pid=os.getpid())
    _marker(state, "bbbbbbbbbbbb")
    gi._sweep_stale_markers(state, own, pl, tmp_path)
    st, fd = pl.lock_state(state / "gate-isolated.bbbbbbbbbbbb.lock")
    try:
        assert st == pl.ACQUIRED
    finally:
        pl.release(fd)
