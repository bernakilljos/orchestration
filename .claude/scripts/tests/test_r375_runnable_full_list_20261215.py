"""R375 128b0e41 병목 1 (12-15 부록 C): 선택기는 원장 전체 후보(실측 42건)를 평가하지만 state.json runnable 에 12건만 잘라 저장 →
앞 12건이 모두 보류·실행·판정 대기면 Stop·대기 판정(independent_next)이 «후보 0» 으로 멈춤 허용 (목록 밖 종결 후보 6건 미발견).
수정: 저장을 전체 순서 그대로 (상한 숫자 없음). 실제 CLI(hold-next · dispatch-start · gate) 경로로 확인 · 운영 state 무수정 (tmp)."""
import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import LEDGER_PY, _cli, _prompt  # noqa: E402

REPORT_PY = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
SID = "s1215b"
GATE_BG = [{"id": "g1", "type": "shell", "status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]
IDS = [f"R9@{i:016x}" for i in range(1, 21)]          # 20 후보 (종전 저장 상한 12 보다 많게)


@pytest.fixture(autouse=True)
def _no_real_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("USAGE_RATE_CACHE", str(tmp_path / "rate.json"))
    monkeypatch.setenv("ORCH_MAX_COMMIT_PERCENT", "100")
    monkeypatch.setenv("ORCH_MIN_COMMIT_FREE_GB", "0")
    monkeypatch.setenv("ORCH_MIN_PHYS_FREE_GB", "0")
    monkeypatch.setenv("ORCH_TASK_EST_GB", "0")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)


def _report_mod():
    spec = importlib.util.spec_from_file_location("acr_full_list", REPORT_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _planned_state(monkeypatch) -> dict:
    """실제 _plan_next 로 runnable 을 만든다 (후보 평가 결과만 20건으로 주입)."""
    m = _report_mod()
    cands = [((1, f"2026-12-0{1 + i % 9}", 1, False), cid, f"{cid} (검토 P1) 작업 {i + 1}") for i, cid in enumerate(IDS)]
    monkeypatch.setattr(m, "_candidates", lambda q, rq: cands)
    monkeypatch.setattr(m, "_save_state_quiet", lambda st, why: None)
    st: dict = {}
    m._plan_next(st, [], [], True)
    return st


def test_plan_next_stores_every_open_candidate(monkeypatch):
    """수정 전: 12건만 저장 (13~20번 후보는 판정 경로에서 보이지 않음). 수정 후: 20건 전부 · 순서 유지."""
    st = _planned_state(monkeypatch)
    assert [c["id"] for c in st["runnable"]] == IDS


def _write_state(tmp, st):
    d = tmp / ".ai-collab"
    d.mkdir(exist_ok=True)
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def _stop(tmp, active=False):
    return _cli(tmp, LEDGER_PY, "gate", stdin=json.dumps({"session_id": SID, "hook_event_name": "Stop",
                                                          "stop_hook_active": active, "background_tasks": GATE_BG}))


def test_front_candidates_held_picks_later_one_then_waits_only_when_none(tmp_path, monkeypatch):
    """선택기 → state → Stop 게이트 경로: 앞 12건 보류 → 13번째 안내 · 13번째 배정(실행 중) → 같은 후보 중복 배정 거부 ·
    나머지 전부 보류·실행 중일 때만 대기 허용 · 보류 기한이 지나면 다시 후보로."""
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _write_state(tmp_path, _planned_state(monkeypatch))
    for cid in IDS[:12]:
        assert _cli(tmp_path, LEDGER_PY, "hold-next", cid, "--reason", "외부 조건: 다른 PC 실측 증거 도착 전 · 개발 단계 불가: 외부 PC 필요").returncode == 0   # 12-24: 대상 없는 «앞 작업» = 거부
    g = _stop(tmp_path)
    assert g.returncode == 2 and IDS[12] in g.stderr, g.stderr[-400:]          # 목록 13번째(종전 저장 밖) 발견
    assert _cli(tmp_path, LEDGER_PY, "dispatch-start", IDS[12], "--agent", "main", "--lane", "read").returncode == 0
    assert _cli(tmp_path, LEDGER_PY, "dispatch-start", IDS[12], "--agent", "other", "--lane", "read").returncode == 3   # 중복 배정 X
    for cid in IDS[13:]:
        assert _cli(tmp_path, LEDGER_PY, "hold-next", cid, "--reason", "외부 조건: 다른 PC 실측 증거 도착 전 · 개발 단계 불가: 외부 PC 필요").returncode == 0   # 12-24: 대상 없는 «앞 작업» = 거부
    assert _stop(tmp_path, active=True).returncode == 0                       # 실행 가능 후보가 정말 없을 때만 대기
    f = next((tmp_path / ".claude" / "state").glob("auto-continue-*.json"))
    d = json.loads(f.read_text(encoding="utf-8"))
    d["held"][IDS[0]]["at"] = time.time() - 24 * 3600                          # 보류 기한 지남 → 재평가
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    g = _stop(tmp_path)
    assert g.returncode == 2 and IDS[0] in g.stderr
