"""R375 8701ada5 판정 보완 반례 (GPU·볼륨·DB 동기화 기록):
GPU — 음수·NaN·무한 추정 VRAM 거부 · util 0~100 밖·used>total·비유한 = 미측정 · CIM(미측정)만 = unknown(constrained 아님)
볼륨 — float 변환 OverflowError(거대 정수) = 그 볼륨 unknown
DB — import 수신 없음 = ok 이지만 latest False · last_success 갱신 안 함."""
import json
import sys
from collections import namedtuple
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import improvement_db as idb  # noqa: E402
import repair_sandbox as rs  # noqa: E402

POL = {"gpu_vram_max_pct": 80, "gpu_util_target_pct": 80}


def _st(**dev):
    d = {"name": "G", "vendor": "nvidia", "total_mb": 8192, "used_mb": 500, "util_pct": 5, "source": "nvidia-smi"}
    d.update(dev)
    return {"status": "ok", "devices": [d]}


@pytest.mark.parametrize("est", [-1, float("nan"), float("inf"), "abc", None])
def test_gpu_bad_estimate_rejected(est):
    r = rs.gpu_admission(est, POL, _st())
    assert r["allowed"] is False and r["level"] == "unknown"


@pytest.mark.parametrize("dev", [{"util_pct": 150}, {"util_pct": -0.5}, {"used_mb": 9000}, {"used_mb": float("nan")},
                                 {"total_mb": float("inf")}])
def test_gpu_abnormal_readings_are_unmeasured_not_allowed(dev):
    r = rs.gpu_admission(1000, POL, _st(**dev))
    assert r["allowed"] is False and r["level"] == "unknown"


def test_gpu_cim_only_is_unknown_not_constrained():
    r = rs.gpu_admission(1000, POL, _st(used_mb=-1, util_pct=-1, source="cim"))
    assert r["level"] == "unknown"


def test_gpu_normal_still_allowed_and_busy_constrained():
    assert rs.gpu_admission(2048, POL, _st())["allowed"] is True
    assert rs.gpu_admission(2048, POL, _st(util_pct=95))["level"] == "constrained"


def test_volume_overflow_estimate_is_unknown(tmp_path):
    U = namedtuple("U", "total used free")
    r = rs.volume_guard(write_paths={str(tmp_path): 10 ** 400}, pol={"min_free_gb": 1},
                        usage=lambda p: U(100 * 1024 ** 3, 0, 100 * 1024 ** 3))
    assert r["write_ok"] is None and "형식 오류" in r["volumes"][0]["why"]


def test_sync_record_no_incoming_not_latest(tmp_path, monkeypatch):
    f = tmp_path / "sync-status.json"
    monkeypatch.setattr(idb, "sync_status_path", lambda: f)
    idb._sync_record("import", {"imported": 3})
    first = json.loads(f.read_text(encoding="utf-8"))["import"]
    assert first["latest"] is True and first["last_success"]
    idb._sync_record("import", {"imported": 0, "latest": False, "note": "최신 아님"})
    d = json.loads(f.read_text(encoding="utf-8"))["import"]
    assert d["ok"] is True and d["latest"] is False and d["last_success"] == first["last_success"]


def test_42bf_numeric_strings_use_validated_values_and_bool_rejected():
    """42bff423 판정: 숫자 문자열 장치 값도 검증한 float 로 산술 (TypeError X) · bool 추정·장치 값 거부."""
    r = rs.gpu_admission(2048, POL, _st(used_mb="500", util_pct="5", total_mb="8192"))
    assert r["allowed"] is True and r["used_mb"] == 500.0
    assert rs.gpu_admission(True, POL, _st())["level"] == "unknown"
    assert rs.gpu_admission(2048, POL, _st(util_pct=True))["level"] == "unknown"
