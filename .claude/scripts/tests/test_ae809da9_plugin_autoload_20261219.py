"""R375 ae809da9 (12-19): langsmith pytest 플러그인 자동 로딩 = pytest 1회당 약 0.9초 → 두 pytest.ini 모두 차단 유지 (게이트 일꾼·중첩 pytest 공통)."""
import configparser
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_both_ini_block_langsmith_plugin():
    for ini in (ROOT / "pytest.ini", ROOT / ".claude" / "scripts" / "pytest.ini"):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(ini, encoding="utf-8")
        assert "-p no:langsmith_plugin" in " ".join(cp["pytest"]["addopts"].split()), ini


def test_blocked_plugin_not_loaded_in_real_pytest():
    out = subprocess.run([sys.executable, "-m", "pytest", "--co", "-q", "-VV", "-p", "no:cacheprovider",
                          str(Path(__file__))], cwd=ROOT / ".claude" / "scripts", capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=120)
    assert out.returncode == 0, out.stdout[-500:] + out.stderr[-500:]
    assert "langsmith" not in out.stdout.lower()
