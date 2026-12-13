"""R375 7d3f2f6a 보완 (54dc28f8 판정 반례):
1) Windows GetVolumePathNameW 실패 뒤 splitdrive 추측 → 실제 마운트 미확인을 ok 로 만들던 것 = unknown
2) 예상 쓰기량 NaN·무한·숫자 아님 = 예외 · 음수 = 0 으로 숨김 → 그 볼륨 unknown (경로별)"""
import os
import sys
from collections import namedtuple
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import repair_sandbox as rs  # noqa: E402

GB = 1024 ** 3
_U = namedtuple("_U", "total used free")


@pytest.mark.skipif(os.name != "nt", reason="Windows API 경로")
def test_api_failure_is_unknown_not_drive_letter(tmp_path, monkeypatch):
    import ctypes
    monkeypatch.setattr(ctypes.windll.kernel32, "GetVolumePathNameW", lambda *a: 0)
    assert rs._volume_key(tmp_path) == "unknown"
    r = rs.volume_guard([tmp_path], pol={"min_free_gb": 1}, usage=lambda p: _U(100 * GB, 10 * GB, 90 * GB))
    assert r["write_ok"] is None and r["volumes"][0]["status"] == "unknown"


@pytest.mark.skipif(os.name != "nt", reason="Windows API 경로")
def test_api_exception_is_unknown(tmp_path, monkeypatch):
    import ctypes

    def boom(*a):
        raise OSError("api")
    monkeypatch.setattr(ctypes.windll.kernel32, "GetVolumePathNameW", boom)
    assert rs._volume_key(tmp_path) == "unknown"


def test_api_success_still_identifies_volume(tmp_path):
    k = rs._volume_key(tmp_path)
    assert k != "unknown"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "abc", None, -5, True])
def test_bad_expected_write_is_unknown_per_path(tmp_path, bad):
    good = tmp_path / "g"
    keys = {str(tmp_path): "VOLA", str(good): "VOLB"}
    orig = rs._volume_key
    rs._volume_key = lambda p: keys.get(str(p), "VOLX")
    try:
        r = rs.volume_guard(write_paths={str(tmp_path): bad, str(good): 1 * GB}, pol={"min_free_gb": 1},
                            usage=lambda p: _U(100 * GB, 10 * GB, 90 * GB))
    finally:
        rs._volume_key = orig
    st = {v["volume"]: v for v in r["volumes"]}
    assert st["VOLA"]["status"] == "unknown" and "형식 오류" in st["VOLA"]["why"]
    assert st["VOLB"]["status"] == "ok"
    assert r["write_ok"] is None


def test_valid_expected_write_counts(tmp_path):
    r = rs.volume_guard(write_paths={str(tmp_path): 85 * GB}, pol={"min_free_gb": 10},
                        usage=lambda p: _U(100 * GB, 10 * GB, 90 * GB))
    assert r["write_ok"] is False and r["volumes"][0]["status"] == "low"
