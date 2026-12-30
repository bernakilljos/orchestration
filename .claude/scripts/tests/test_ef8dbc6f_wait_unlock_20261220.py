"""R375 ef8dbc6f (12-20): 공용 잠금 대기 wait_unlock 의 유형 혼동·원본 이름 소실 반례.
재현(수정 전): 없는 파일 4초 대기 후 False · 원복 rename 실패 시 원본이 x.txt.lock-test 로 남고 False."""
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import file_lock_poller as flp  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-22: ["bash",…] 는 Windows CI 에서 System32 WSL 실행기가 먼저 잡혀 실패(CI 50813415981)
BASH = bash_exe()


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_missing_file_is_not_locked_and_returns_fast(tmp_path):
    t = time.monotonic()
    assert flp.wait_unlock(tmp_path / "none.txt", max_sec=4, interval=1) is True
    assert time.monotonic() - t < 1.0


def test_restore_failure_retries_and_keeps_original(tmp_path, monkeypatch):
    q = tmp_path / "x.txt"
    q.write_text("data", encoding="utf-8")
    orig = Path.rename
    n = {"c": 0}

    def flaky(self, target):
        n["c"] += 1
        if n["c"] in (2, 3):              # 원복 rename 이 두 번 공유 위반
            raise PermissionError("sharing violation")
        return orig(self, target)
    monkeypatch.setattr(Path, "rename", flaky)
    monkeypatch.setattr(flp.time, "sleep", lambda s: None)
    assert flp.wait_unlock(q, max_sec=3, interval=1) is True
    assert q.read_text(encoding="utf-8") == "data"
    assert not (tmp_path / "x.txt.lock-test").exists()


def test_restore_never_possible_reports_leftover_path(tmp_path, monkeypatch, capsys):
    q = tmp_path / "x.txt"
    q.write_text("data", encoding="utf-8")
    orig = Path.rename
    n = {"c": 0}

    def stuck(self, target):
        n["c"] += 1
        if n["c"] >= 2:
            raise PermissionError("held")
        return orig(self, target)
    monkeypatch.setattr(Path, "rename", stuck)
    monkeypatch.setattr(flp.time, "sleep", lambda s: None)
    assert flp.wait_unlock(q, max_sec=3, interval=1) is False
    assert "x.txt.lock-test" in capsys.readouterr().err   # 남은 경로를 숨기지 않음


def test_leftover_from_earlier_crash_is_restored_first(tmp_path):
    left = tmp_path / "x.txt.lock-test"
    left.write_text("data", encoding="utf-8")
    assert flp.wait_unlock(tmp_path / "x.txt", max_sec=2, interval=1) is True
    assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "data" and not left.exists()


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_non_sharing_oserror_fails_fast(tmp_path, monkeypatch):
    q = tmp_path / "x.txt"
    q.write_text("d", encoding="utf-8")

    def boom(self, target):
        raise OSError(22, "invalid")
    monkeypatch.setattr(Path, "rename", boom)
    t = time.monotonic()
    assert flp.wait_unlock(q, max_sec=4, interval=1) is False
    assert time.monotonic() - t < 1.0 and q.exists()


def test_sharing_violation_still_waits_then_succeeds(tmp_path, monkeypatch):
    q = tmp_path / "x.txt"
    q.write_text("d", encoding="utf-8")
    orig = Path.rename
    n = {"c": 0}

    def locked_twice(self, target):
        n["c"] += 1
        if n["c"] <= 2:
            raise PermissionError("locked")
        return orig(self, target)
    slept = []
    monkeypatch.setattr(Path, "rename", locked_twice)
    me, real_sleep = threading.get_ident(), flp.time.sleep      # 이 시험 스레드의 sleep 만 — 앞 시험이 남긴 배경 스레드(web-control 5초 주기)까지 가로채면 기록이 섞인다
    monkeypatch.setattr(flp.time, "sleep", lambda s: slept.append(s) if threading.get_ident() == me else real_sleep(s))
    assert flp.wait_unlock(q, max_sec=10, interval=2) is True
    assert slept[:2] == [2, 2] and q.exists()


def test_build_arch_copy_delegates_to_lib():
    src = (LIB.parent / "build-arch-lecture-doc.py").read_text(encoding="utf-8")
    body = src.split("def _wait_unlock", 1)[1].split("\ndef ", 1)[0].split("\nif ", 1)[0]
    assert "from file_lock_poller import wait_unlock" in body and ".rename(" not in body


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_shell_version_missing_file_and_restore(tmp_path):
    sh = (LIB / "file_lock_poller.sh").as_posix()
    f = tmp_path / "y.txt"
    f.write_text("d", encoding="utf-8")
    r = subprocess.run([BASH, "-c", f'. "{sh}"; wait_unlock "$1" 2 1; echo rc=$?', "_", (tmp_path / "none").as_posix()],
                       capture_output=True, text=True, timeout=30)
    assert "rc=0" in r.stdout
    r = subprocess.run([BASH, "-c", f'. "{sh}"; wait_unlock "$1" 2 1; echo rc=$?', "_", f.as_posix()],
                       capture_output=True, text=True, timeout=30)
    assert "rc=0" in r.stdout and f.exists()
