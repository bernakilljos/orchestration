"""12-25 임시 검토자 보완 e — PARTIAL 요청(증거 있는 정직한 미완료)이 남았는데 업데이트 알림이 «미완료 원장 0건» 으로 보이던 것.
원인: _work_state 가 Stop 을 막는 것(is_blocking)만 셈. 옛 판 0 (fail) · 새 판 (막는 것 + 부분·막힘, 그중 부분·막힘) = (2, 1).
가짜 원장 모듈 주입 · git 조회는 tmp 폴더(저장소 아님 → 판정 불가 None) · 운영 원장 읽기 없음."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

KIT = Path(__file__).resolve().parents[3]


def _load():
    spec = importlib.util.spec_from_file_location("upd_notice_partial_t", KIT / ".claude" / "hooks" / "prompt" / "update_notice.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_partial_is_counted_as_unfinished(tmp_path, monkeypatch):
    m = _load()
    reqs = [{"id": "R1", "session_id": "s1", "status": "verified", "verification": "PARTIAL"},
            {"id": "R2", "session_id": "s1", "status": "pending"},
            {"id": "R3", "session_id": "s1", "status": "completed", "verification": "PASS"},
            {"id": "R4", "session_id": "other", "status": "pending"}]
    fake = SimpleNamespace(stop_background_tasks=lambda p: [], _load=lambda: {"requests": reqs},
                           is_blocking=lambda r: r["status"] == "pending",
                           _honest_open=lambda r: r.get("verification") in ("PARTIAL", "BLOCKED"))
    monkeypatch.setattr(m, "_ledger_mod", lambda root: fake)
    bg, open_n, _ = m._work_state({}, tmp_path, "s1")
    assert bg == [] and open_n == (2, 1)
