"""R375 aa60968e 부분 판정 보완 (12-19): auto-install-deps.sh CHROMIUM_CHECK.

종전: any(Path(p).rglob('chrome.exe') or ...) — rglob 은 반복자라 항상 참 → ms-playwright 캐시 «폴더만» 있어도 설치됨으로 판정.
지금: 설치된 playwright 판의 chromium.executable_path 가 실행 가능한 파일일 때만 0.
시험은 가짜 playwright 패키지(PYTHONPATH)와 가짜 HOME 으로 격리 — 실제 브라우저·pip 설치 없음.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = [ROOT / "plugins/exec_orch/hooks/auto-install-deps.sh", ROOT / ".claude/hooks/auto-install-deps.sh"]

FAKE_SYNC_API = '''import os
class _B:
    @property
    def executable_path(self):
        return os.environ.get("FAKE_EXE", "")
class _P:
    chromium = _B()
    def stop(self):
        pass
class _S:
    def start(self):
        return _P()
def sync_playwright():
    return _S()
'''


def _check(hook: Path) -> str:
    return re.search(r'CHROMIUM_CHECK="([^"]*)"', hook.read_text(encoding="utf-8")).group(1)


def _run(check: str, tmp: Path, exe: str = "", cache_dir: bool = True) -> int:
    pkg = tmp / "fakepkg" / "playwright"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "sync_api.py").write_text(FAKE_SYNC_API, encoding="utf-8")
    home = tmp / "home"
    if cache_dir:                                                    # 빈 캐시 폴더 (브라우저 파일 없음)
        (home / "AppData/Local/ms-playwright/chromium-1").mkdir(parents=True, exist_ok=True)
        (home / ".cache/ms-playwright/chromium-1").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(tmp / "fakepkg"), "HOME": str(home), "USERPROFILE": str(home), "FAKE_EXE": exe}
    return subprocess.run([sys.executable, "-c", check], env=env, capture_output=True, timeout=60).returncode


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude"])
def test_empty_cache_dir_is_not_installed(tmp_path, hook):
    assert _run(_check(hook), tmp_path, exe=str(tmp_path / "nope" / "chrome.exe")) != 0


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude"])
def test_existing_executable_is_installed(tmp_path, hook):
    exe = tmp_path / "chrome-win64" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    if sys.platform != "win32":
        exe.chmod(0o755)
    assert _run(_check(hook), tmp_path, exe=str(exe)) == 0


def test_empty_executable_path_is_not_installed(tmp_path):
    assert _run(_check(HOOKS[0]), tmp_path, exe="") != 0


def test_copies_identical():
    assert HOOKS[0].read_bytes() == HOOKS[1].read_bytes()
