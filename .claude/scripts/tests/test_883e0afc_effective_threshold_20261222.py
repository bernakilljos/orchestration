"""R375 883e0afc — 메모리 보류 문구에 실효 기준(최소 여유 + 작업당 예약 · 실효 상한 %) 표시.

12-22 실측: 10분 루프 «시작 보류» 247건 중 110건이 commit 85~90%·여유 2GB 이상인데도 blocked —
판정은 여유 < 최소 2.0 + 작업당 1.2(task_est 1.0 × margin 1.2) = 3.2GB (25.69GB 한도에서 87.5%) 로 정상 보호였지만,
문구가 «최소 2.0GB·상한 90%» 만 보여 과잉 차단처럼 읽혔다. 판정(blocked/통과)은 바꾸지 않는다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import repair_sandbox as rs  # noqa: E402

_POL = {}


def _cm(pct, free, limit=25.69):
    return {"percent": pct, "free_gb": free, "used_gb": round(limit - free, 2), "limit_gb": limit,
            "phys_percent": 60.0, "phys_free_gb": 6.0}


def test_reason_shows_effective_threshold_at_88pct():
    r = rs.memory_gate(cm=_cm(89.0, 2.83))
    assert r and r["ok"] is False                       # 보호 판정 그대로
    assert "여유 3.2GB 미만(최소 2.0+작업당 1.2)" in r["reason"]
    assert "실효 상한 87.5%" in r["reason"]


def test_explicit_est_changes_reservation():
    r = rs.memory_gate(cm=_cm(80.0, 4.0), est_gb=2.0)   # 2.0×1.2 = 2.4 → 4.4GB 필요
    assert r and "여유 4.4GB 미만(최소 2.0+작업당 2.4)" in r["reason"]


def test_not_blocked_unchanged():
    assert rs.memory_gate(cm=_cm(60.0, 10.0)) is None


def test_missing_limit_keeps_message():
    cm = _cm(89.0, 2.83)
    cm["limit_gb"] = None
    r = rs.memory_gate(cm=cm)
    if r:                                               # 측정 불완전 경로에서도 문구 생성이 예외 없이
        assert "실효 상한" not in r["reason"]
