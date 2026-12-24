"""R375 aa60968e 잔여(12-22): «Chromium 실제 실행 및 빈 캐시 반례 확인».
기존 test_aa60968e_chromium_check_20261219 는 가짜 playwright 패키지로 판정식만 시험 → 여기서는 **실제 설치된 Playwright/Chromium** 을
headless 로 1회 실행하고(보이는 창 없음), 브라우저 캐시를 비운 환경(PLAYWRIGHT_BROWSERS_PATH=빈 폴더)에서 판정식·실행이 모두 실패함을 확인.
Playwright 나 Chromium 이 없는 PC 에서는 실제 실행 시험만 skip (빈 캐시 시험은 설치 여부와 무관하게 동작)."""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / "plugins/exec_orch/hooks/auto-install-deps.sh"
_TXT = HOOK.read_text(encoding="utf-8")
CHECK = os.environ.get("MUTANT_CHROMIUM_CHECK") or re.search(r'CHROMIUM_CHECK="([^"]*)"', _TXT).group(1)   # 역검증: 결함 주입 판정식
LAUNCH = re.search(r'LAUNCH_CHECK="([^"]*)"', _TXT).group(1)


@pytest.fixture
def tmp_path():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        yield Path(d)


def _py(code, env_extra=None, timeout=120):
    env = {**os.environ, **(env_extra or {})}
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _real_exe():
    r = _py("from playwright.sync_api import sync_playwright\n"
            "p=sync_playwright().start();print(p.chromium.executable_path);p.stop()")
    if r.returncode != 0:
        return None
    exe = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    return exe if exe and os.path.isfile(exe) else None


REAL = _real_exe()
needs_real = pytest.mark.skipif(REAL is None, reason="[미확인] Playwright/Chromium 미설치 — 실제 실행 시험 생략")


@needs_real
@pytest.mark.timing   # 12-23 gate119: 병렬 8개 중(시스템 CPU 중앙 93%) headless 실행이 120초 제한 초과 · 단독 19.7초 → 병렬 뒤 단독 실행
def test_real_installed_chromium_passes_check_and_headless_launch():
    assert _py(CHECK).returncode == 0                              # 실제 설치본: 판정식 통과
    r = _py(LAUNCH)                                                # 실제 headless 실행 1회 (set_content 후 텍스트 읽기)
    assert r.returncode == 0, r.stderr[-500:]


def test_empty_browser_cache_folder_fails_check_and_launch(tmp_path):
    empty = tmp_path / "ms-playwright"
    (empty / "chromium-9999").mkdir(parents=True)                  # 빈 캐시 폴더 (브라우저 파일 없음)
    env = {"PLAYWRIGHT_BROWSERS_PATH": str(empty)}
    r = _py(CHECK, env)
    if r.returncode != 0 and "No module named" in r.stderr:
        pytest.skip("[미확인] playwright 패키지 미설치")
    assert r.returncode != 0                                       # 폴더만 있고 실행 파일 없음 = 미설치 판정
    if REAL is not None:
        assert _py(LAUNCH, env).returncode != 0                    # 실제 실행도 실패 (캐시 비어 있음)


def test_nonexistent_browser_cache_path_fails_check(tmp_path):
    r = _py(CHECK, {"PLAYWRIGHT_BROWSERS_PATH": str(tmp_path / "does-not-exist")})
    if "No module named" in r.stderr:
        pytest.skip("[미확인] playwright 패키지 미설치")
    assert r.returncode != 0

