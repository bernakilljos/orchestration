"""12-24 게이트 e634af36: test_78e4_cold_cache_waits_for_owner_then_falls_back 가 전체 실행(커밋 메모리 84%)에서만
'mine' != 'owner' 로 실패 · 단독 통과.
원인: _cached_cmd 대기 루프가 «캐시 읽기 → 잠금 시도» 순서라, 두 동작 사이에 주인이 값을 쓰고 잠금을 풀면
대기자는 값을 못 본 채 잠금을 얻어 명령을 한 번 더 실행했다 (부하가 클수록 틈이 넓음).
이 시험은 그 순서를 결정적으로 만든다: 루프 안 첫 잠금 시도 직전에 주인이 쓰고 풀게 한다."""
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import proc_lock  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("sl_78e4_recheck", ROOT / ".claude" / "scripts" / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_owner_writes_between_read_and_lock_is_not_rerun(tmp_path, monkeypatch):
    m = _load()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    f = st / "statusline-cmd-cache.json"
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "mine", ""))
    held = proc_lock.try_lock(str(st / "statusline-cmd-k.lock"))       # 주인이 첫 렌더 실행 중
    real = proc_lock.try_lock
    n = {"c": 0}

    def racing_try_lock(p):
        n["c"] += 1
        if n["c"] == 2:   # 대기 루프 안 첫 잠금 시도 = 캐시를 이미 읽은 뒤 → 그 사이 주인이 쓰고 풂
            f.write_text(json.dumps({"k": {"ts": time.time(), "rc": 0, "out": "owner", "argv": ["c"]}}), encoding="utf-8")
            proc_lock.release(held)
        return real(p)

    monkeypatch.setattr(proc_lock, "try_lock", racing_try_lock)
    assert m._cached_cmd(str(tmp_path), "k", ["c"], 60)[:2] == (0, "owner")
    assert calls == []          # 주인 결과가 있는데 다시 실행하지 않음


def test_owner_released_without_value_still_runs_once(tmp_path, monkeypatch):
    """기존 계약 유지: 주인이 값 없이 끝나면 직접 1회 실행."""
    m = _load()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "mine", ""))
    held = proc_lock.try_lock(str(st / "statusline-cmd-k2.lock"))
    real = proc_lock.try_lock
    n = {"c": 0}

    def releasing_try_lock(p):
        n["c"] += 1
        if n["c"] == 2:
            proc_lock.release(held)
        return real(p)

    monkeypatch.setattr(proc_lock, "try_lock", releasing_try_lock)
    assert m._cached_cmd(str(tmp_path), "k2", ["c"], 60)[:2] == (0, "mine")
    assert len(calls) == 1


def test_owner_started_before_waiter_value_is_still_used(tmp_path, monkeypatch):
    """12-24 설계 검증: 실제 _cached_cmd_run 은 ts = 주인이 «시작한» 시각을 쓴다 (명령은 최대 5초).
    대기자가 주인보다 1초 넘게 늦게 왔으면 종전 조건(ts >= 대기자 now - 1)이 주인 값을 버리고 한 번 더 실행했다
    (첫 렌더 한 세션만 실행 계약 78e4 위반 · 기존 시험은 주인이 «쓴 시각» 을 넣어 이 경우를 못 봄)."""
    m = _load()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    f = st / "statusline-cmd-cache.json"
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "mine", ""))
    held = proc_lock.try_lock(str(st / "statusline-cmd-k3.lock"))
    started = time.time() - 3.0          # 주인은 3초 전에 시작
    real = proc_lock.try_lock
    n = {"c": 0}

    def owner_finishes(p):
        n["c"] += 1
        if n["c"] == 2:
            f.write_text(json.dumps({"k3": {"ts": started, "rc": 0, "out": "owner", "argv": ["c"]}}), encoding="utf-8")
            proc_lock.release(held)
        return real(p)

    monkeypatch.setattr(proc_lock, "try_lock", owner_finishes)
    assert m._cached_cmd(str(tmp_path), "k3", ["c"], 60)[:2] == (0, "owner")
    assert calls == []
