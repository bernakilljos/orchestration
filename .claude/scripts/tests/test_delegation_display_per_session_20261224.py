"""상태줄 위임 표시를 세션별로 분리 (12-24 임시 검토자 R1134 3번 보완 12).

종전: 표식 1개(.claude/state/delegation-display.json) 를 모든 세션 상태줄이 읽어 — A 세션이 위임을 켜면 B 세션에도 «위임 중».
지금: 표식 = 세션별 파일 delegation-display-<세션8>.json · 상태줄은 자기 세션 파일만 · 통제 줄 캐시 키도 세션별.
실패 경로: 반쯤 쓴 표식(강제 종료) = 표시 안 함 (켜짐으로 보지 않음).
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks"))
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import user_approval as ua  # noqa: E402

_spec = importlib.util.spec_from_file_location("sl_deleg_1224", KIT / ".claude" / "scripts" / "statusline_context.py")
SL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SL)

A = "aaaaaaaa-0000-0000-0000-000000000001"
B = "bbbbbbbb-0000-0000-0000-000000000002"


class _Ctx:
    def __init__(self, root, sid):
        self.project_dir, self._sid = str(root), sid

    def field(self, *names):
        return self._sid if "session_id" in names else ""


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _production_root(monkeypatch):
    """평상시 조건 = ORCHESTRATION_ROOT 없음 (conftest 가 시험마다 임시 값으로 정하므로 여기서 지움)."""
    monkeypatch.delenv("ORCHESTRATION_ROOT", raising=False)


def test_marker_follows_orchestration_root_not_project(tmp_path, monkeypatch):
    """반례(12-24 22:2x 실측): 시험이 DB 만 ORCHESTRATION_ROOT 로 돌리고 project_dir 를 실제 kit 으로 두면 운영 상태 폴더에
    시험 표식(sA·s-secret 등 8개)이 남았다 → 표식도 승인 DB·기록과 같은 루트로."""
    proj, alt = tmp_path / "proj", tmp_path / "alt"
    proj.mkdir()
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(alt))
    ua._delegation_marker(_Ctx(proj, A), True)
    name = "delegation-display-%s.json" % A[:8]
    assert (alt / ".claude" / "state" / name).is_file()
    assert not (proj / ".claude" / "state" / name).exists()


def test_write_failure_leaves_no_temp(tmp_path, monkeypatch):
    """반례(실패 경로 표 «예외» 칸): 쓰는 도중 예외 → 종전엔 <파일>.tmp<pid> 가 남고 정리 규칙(*.tmp)에도 안 걸렸다."""
    st = tmp_path / ".claude" / "state"

    def _boom(obj, f, *a, **k):
        f.write('{"on": tr')
        raise RuntimeError("disk full")

    monkeypatch.setattr(ua.json, "dump", _boom)
    ua._delegation_marker(_Ctx(tmp_path, A), True)
    assert [p.name for p in st.iterdir()] == []


def _line(root, sid):
    lg = Path(root) / ".claude" / "logs"
    lg.mkdir(parents=True, exist_ok=True)
    (lg / "approval-gate.log").touch()                  # 표시 블록은 승인 게이트 로그가 있을 때만 (종전 동작)
    return SL._control_line_raw(str(root), sid)


def test_a_on_does_not_show_in_b(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    ua._delegation_marker(_Ctx(tmp_path, A), True)
    assert (tmp_path / ".claude" / "state" / ("delegation-display-%s.json" % A[:8])).is_file()
    assert "위임 중" in _line(tmp_path, A)
    lb = _line(tmp_path, B)
    assert "위임 중" not in lb and "위임 꺼짐" not in lb           # B 는 켠 적 없음 → 표시 없음


def test_b_off_keeps_a_on(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    ua._delegation_marker(_Ctx(tmp_path, A), True)
    ua._delegation_marker(_Ctx(tmp_path, B), False)
    assert "위임 중" in _line(tmp_path, A)
    assert "위임 꺼짐" in _line(tmp_path, B)


def test_half_written_marker_is_not_on(tmp_path):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / ("delegation-display-%s.json" % A[:8])).write_text('{"on": tr', encoding="utf-8")
    assert "위임 중" not in _line(tmp_path, A)


def test_legacy_single_marker_only_for_its_session(tmp_path):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "delegation-display.json").write_text(json.dumps({"on": True, "session": A[:8], "ts": 1}), encoding="utf-8")
    assert "위임 중" in _line(tmp_path, A)
    assert "위임 중" not in _line(tmp_path, B)
