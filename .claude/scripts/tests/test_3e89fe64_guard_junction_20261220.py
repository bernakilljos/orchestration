"""R375 3e89fe64 (12-20): 시험 중 운영 쓰기 가드(request-ledger._guard_operational · _under_tmp)의 경로 탈출 반례 —
임시 폴더 안 junction·symlink·«..» 로 임시 폴더 밖을 가리키면 쓰기 거부. 격리: TEMP 기준을 tmp_path/T 로 바꿔 실제 폴더 무관."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "request-ledger.py"


@pytest.fixture
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("request_ledger_guard_jx", _P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fake_tmp, outside = tmp_path / "T", tmp_path / "out"
    fake_tmp.mkdir()
    outside.mkdir()
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_tmp))
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "x")
    monkeypatch.delenv("LEDGER_ALLOW_OPERATIONAL_WRITE", raising=False)
    return m, fake_tmp, outside


def _junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode == 0 and link.exists()


def test_inside_fake_temp_allowed(rl):
    m, t, _ = rl
    (t / "real").mkdir()
    m._guard_operational(t / "real" / "request-ledger.json")      # 예외 없음


def test_dotdot_escape_refused(rl):
    m, t, _ = rl
    with pytest.raises(m.LedgerError):
        m._guard_operational(t / ".." / "out" / "request-ledger.json")


def test_junction_escape_refused(rl):
    m, t, out = rl
    link = t / "jx"
    if not _junction(link, out):
        pytest.skip("junction 생성 불가 환경")
    try:
        with pytest.raises(m.LedgerError):
            m._guard_operational(link / "request-ledger.json")
        assert not (out / "request-ledger.json").exists()
    finally:
        os.rmdir(link)                                         # junction 자체만 제거 (대상 폴더 내용은 그대로)


def test_symlink_escape_refused(rl):
    m, t, out = rl
    link = t / "sl"
    try:
        os.symlink(out, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink 권한 없음")
    try:
        with pytest.raises(m.LedgerError):
            m._guard_operational(link / "dispatch-log.jsonl")
    finally:
        os.unlink(link) if os.name != "nt" else os.rmdir(link)


def test_junction_pointing_inside_temp_allowed(rl):
    m, t, _ = rl
    inner = t / "inner"
    inner.mkdir()
    link = t / "jin"
    if not _junction(link, inner):
        pytest.skip("junction 생성 불가 환경")
    try:
        m._guard_operational(link / "request-ledger.json")    # 가리키는 곳이 임시 폴더 안 = 허용
    finally:
        os.rmdir(link)


def test_reverse_check_unresolved_path_would_miss_junction(rl):
    """역검증: resolve() 없이 문자열 경로만 비교하면 junction 탈출을 놓친다 (가드가 resolve 에 의존함을 고정)."""
    m, t, out = rl
    link = t / "jx2"
    if not _junction(link, out):
        pytest.skip("junction 생성 불가 환경")
    try:
        naive = (link / "x.json").absolute().is_relative_to(t.absolute())
        assert naive is True and m._under_tmp(link / "x.json") is False
    finally:
        os.rmdir(link)
