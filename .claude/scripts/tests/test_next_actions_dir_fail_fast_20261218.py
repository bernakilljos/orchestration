"""next-actions 자리에 폴더가 있으면 재시도 없이 바로 실패한다 · 파일 공유 위반은 계속 재시도한다 (2026-12-18)."""
import importlib.util
import threading
import time
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "auto-save-next-actions.py"


@pytest.fixture
def na(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("na_dir_fail", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    naps = []
    me, real_sleep = threading.get_ident(), time.sleep      # 이 시험 스레드의 sleep 만 — 앞 시험이 남긴 배경 스레드(5초 주기)까지 가로채면 기록이 섞인다
    monkeypatch.setattr(mod.time, "sleep", lambda s: naps.append(s) if threading.get_ident() == me else real_sleep(s))
    mod.naps = naps
    return mod


def test_directory_fails_without_retry(na, tmp_path):
    d = tmp_path / "next-actions.md"
    d.mkdir()
    with pytest.raises(na._ReadFail):
        na._read_bytes_retry(d)
    assert na.naps == []


def test_sharing_violation_still_retries_and_recovers(na, tmp_path, monkeypatch):
    f = tmp_path / "next-actions.md"
    f.write_bytes("지시".encode("utf-8"))
    real, left = Path.read_bytes, [3]

    def busy(self):
        if self == f and left[0]:
            left[0] -= 1
            raise PermissionError(13, "사용 중")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", busy)
    assert na._read_bytes_retry(f).decode("utf-8") == "지시"
    assert len(na.naps) == 3


def test_sharing_violation_that_never_clears_still_uses_all_tries(na, tmp_path, monkeypatch):
    f = tmp_path / "next-actions.md"
    f.write_bytes(b"x")

    def busy(self):
        raise PermissionError(13, "사용 중")

    monkeypatch.setattr(Path, "read_bytes", busy)
    with pytest.raises(na._ReadFail):
        na._read_bytes_retry(f, tries=5)
    assert len(na.naps) == 5
