"""12-26 결함 점검 영역4: 대상마다 생기는 잠금 빈 파일(merge-locks)을 지우는 곳이 없어 816개 누적 (등록 대상 2개).
37차 D1: 임시 대상 잠금을 임시 폴더로 옮기면 TEMP 가 다른 두 프로세스의 잠금이 갈라져 동시 전파 배제가 깨졌다 →
잠금 경로는 대상 경로만으로 정하고(종전 그대로), 오래된 주인 없는 잠금을 정리한다 (gate-isolated _sweep_old_locks 와 같은 규칙).
환경 변수 MTT_SRC 로 옛 판 지정 (역검증)."""
import importlib.util
import os
import time
from pathlib import Path

import pytest

_P = Path(os.environ.get("MTT_SRC") or Path(__file__).resolve().parents[1] / "merge-to-target.py")


@pytest.fixture
def m(tmp_path, monkeypatch):
    s = importlib.util.spec_from_file_location("mtt_lock_sweep", _P)
    mod = importlib.util.module_from_spec(s)
    s.loader.exec_module(mod)
    monkeypatch.setattr(mod, "KIT", tmp_path / "kit")
    return mod


def _lock(m, name, age_days, state=False):
    d = m.KIT / ".claude" / "state" / "merge-locks"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(b"")
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))
    if state:
        p.with_name(p.stem + ".state.json").write_text("{}", encoding="utf-8")
    return p


def test_lock_path_depends_only_on_target(m, tmp_path, monkeypatch):
    a = m._target_lock_path(tmp_path / "tgt")
    monkeypatch.setenv("TEMP", str(tmp_path / "other"))
    monkeypatch.setenv("TMP", str(tmp_path / "other"))
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", None)
    assert m._target_lock_path(tmp_path / "tgt") == a
    assert a.parent == m.KIT / ".claude" / "state" / "merge-locks"


def test_old_orphan_lock_swept(m):
    p = _lock(m, "0123456789abcdef.lock", 4)
    assert m._sweep_old_merge_locks() == [p.name]
    assert not p.exists()


def test_recent_lock_kept(m):
    p = _lock(m, "0123456789abcdee.lock", 1)
    assert m._sweep_old_merge_locks() == [] and p.exists()


def test_lock_with_state_record_kept(m):
    p = _lock(m, "0123456789abcded.lock", 10, state=True)
    assert m._sweep_old_merge_locks() == [] and p.exists()


def test_held_lock_kept(m):
    p = _lock(m, "0123456789abcdec.lock", 10)
    pl = m._proc_lock()
    st, fd = pl.lock_state(p)
    assert st == pl.ACQUIRED
    try:
        assert m._sweep_old_merge_locks() == [] and p.exists()
    finally:
        pl.release(fd)


def test_other_names_untouched(m):
    p = _lock(m, "notes.lock", 10)
    assert m._sweep_old_merge_locks() == [] and p.exists()


@pytest.mark.parametrize("apply", [False, True])
def test_round38_dry_run_keeps_locks(m, tmp_path, monkeypatch, apply):
    """38차 D11: 미리보기(--all 만)는 키트 상태를 바꾸지 않는다 · --apply 일 때만 오래된 잠금 정리."""
    reg = tmp_path / "targets.txt"
    reg.write_text("", encoding="utf-8")
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    p = _lock(m, "0123456789abcdea.lock", 4)
    m._run_all(["--apply"] if apply else [])
    assert p.exists() is (not apply)
