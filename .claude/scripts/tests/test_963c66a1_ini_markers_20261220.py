"""R375 963c66a1·8ff3930c (12-20 계층 매핑 중 발견): 루트 pytest.ini 에 timing·fixtures 마커가 없어 --strict-markers 로
루트에서 인자 없이 수집하면 19 errors (3,673 수집 후 중단 · 재현) — scripts 쪽 ini 에만 등록돼 있었다.
계약: 시험 파일이 쓰는 사용자 정의 마커는 두 ini(루트·.claude/scripts) 모두에 등록."""
import configparser
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = Path(__file__).resolve().parent
BUILTIN = {"parametrize", "skip", "skipif", "xfail", "usefixtures", "filterwarnings", "timeout"}


def _markers(ini: Path) -> set:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(ini, encoding="utf-8")
    raw = cp.get("pytest", "markers", fallback="")
    return {ln.split(":")[0].strip() for ln in raw.splitlines() if ln.strip()}


def _used() -> set:
    rx = re.compile(r"pytest\.mark\.([A-Za-z_][A-Za-z0-9_]*)")
    out = set()
    for p in TESTS.glob("*.py"):
        out |= set(rx.findall(p.read_text(encoding="utf-8", errors="replace")))
    return out - BUILTIN


def test_both_ini_register_every_used_marker():
    used = _used()
    assert "timing" in used                                   # 표본이 실제로 쓰임 (빈 검사 통과 방지)
    for ini in (ROOT / "pytest.ini", TESTS.parent / "pytest.ini"):
        missing = used - _markers(ini)
        assert not missing, f"{ini.relative_to(ROOT)} 미등록 마커: {sorted(missing)}"


def test_detector_catches_missing_marker(tmp_path):
    ini = tmp_path / "pytest.ini"
    ini.write_text("[pytest]\nmarkers =\n    slow: s\n", encoding="utf-8")
    assert {"timing"} - _markers(ini) == {"timing"}
