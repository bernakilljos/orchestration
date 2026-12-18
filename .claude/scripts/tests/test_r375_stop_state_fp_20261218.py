"""R375 STOP-REENTRY 12-18: 계약 차단과 병렬 안내가 같은 상태에서 번갈아 모델을 깨우지 않는다 (상태 지문 · 세션별).
운영 원장·state 는 건드리지 않는다 (경로 전부 tmp 로 주입)."""
import importlib.util
import json
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SID = "s-fp-a"
GATE = [{"status": "running", "id": "bg1", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]


def _load(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture()
def env(tmp_path, monkeypatch):
    t = tmp_path / ".claude" / "scripts" / "tests"
    t.mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".claude" / "scripts" / "widget_core.py").write_text("x = 1\n", encoding="utf-8")
    (t / "test_widget.py").write_text("import widget_core\n", encoding="utf-8")
    rl = _load("rl_fp", ".claude/scripts/request-ledger.py")
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_gate_loop_file", lambda sid: tmp_path / f"loop-{sid}.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setattr(rl, "_memory_blocked", lambda: False)
    monkeypatch.setattr(rl, "_usage_exhausted", lambda: False)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    ct = _load("ct_fp", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(tmp_path, SID, str(tmp_path / ".claude/scripts/widget_core.py"))
    return rl, ct, tmp_path


def _cand(tmp_path, on=True):
    st = {"runnable": [{"id": "R375@aaaaaaaaaaaaaaaa", "text": "독립 개발 후보 A"}] if on else [],
          "review_items_criteria": {}, "review_items_required": {}}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def _stops(rl, n, sid=SID, gate=True, first_fresh=True):
    """Stop n 회 — 첫 회는 stop_hook_active 없음, 이후는 true. 반환 = 차단(rc 2) 횟수와 stderr 목록."""
    rcs, errs = [], []
    import contextlib
    import io
    for i in range(n):
        rl._STOP_PAYLOAD = {"session_id": sid, "hook_event_name": "Stop", **({"stop_hook_active": True} if i or not first_fresh else {}),
                            **({"background_tasks": GATE} if gate else {})}
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            rcs.append(rl.cmd_gate())
        errs.append(buf.getvalue())
    return rcs, errs


def test_seven_stops_same_state_block_total_one_and_candidate_in_first(env):
    rl, ct, tmp = env
    _cand(tmp)
    rcs, errs = _stops(rl, 7)
    assert rcs.count(2) == 1 and rcs[0] == 2                       # 계약 차단 + 병렬 안내 합계 1회
    assert "test_widget.py" in errs[0] and "독립 개발 후보 A" in errs[0]   # 후보는 첫 차단 문구에 함께
    assert ct.pending(tmp, SID)                                    # 계약 미완료 기록은 유지


def test_no_candidate_also_total_one(env):
    rl, ct, tmp = env
    _cand(tmp, on=False)
    rcs, _ = _stops(rl, 7)
    assert rcs.count(2) == 1


def test_same_count_but_replaced_test_file_reblocks_once(env):
    rl, ct, tmp = env
    _cand(tmp)
    assert _stops(rl, 4)[0].count(2) == 1
    (tmp / ".claude/scripts/tests/test_widget.py").write_text("import widget_core\nassert True\n", encoding="utf-8")   # 개수 동일 · 내용 교체
    assert _stops(rl, 4, first_fresh=False)[0].count(2) == 1


def test_failed_result_recorded_reevaluates(env):
    rl, ct, tmp = env
    _cand(tmp)
    assert _stops(rl, 3)[0].count(2) == 1
    d = ct._load(tmp, SID)
    d["runs"] = [{"at": time.time() + 5, "ok": False, "targets": [".claude/scripts/tests/test_widget.py"]}]
    ct._save(tmp, SID, d)
    assert _stops(rl, 3, first_fresh=False)[0].count(2) == 1          # 실패 결과 = 의미 있는 변화 → 다시 1회


def test_other_session_is_independent(env):
    rl, ct, tmp = env
    _cand(tmp)
    ct.record_edit(tmp, "s-fp-b", str(tmp / ".claude/scripts/widget_core.py"))
    assert _stops(rl, 3)[0].count(2) == 1
    assert _stops(rl, 3, sid="s-fp-b")[0].count(2) == 1


def test_gate_transition_reevaluates(env):
    rl, ct, tmp = env
    _cand(tmp)
    assert _stops(rl, 3)[0].count(2) == 1
    assert _stops(rl, 3, gate=False, first_fresh=False)[0].count(2) == 1   # 게이트 종료 = 다른 상태
    assert _stops(rl, 3, gate=False, first_fresh=False)[0].count(2) == 0   # 같은 상태 반복은 0


def test_fingerprint_ignores_mtime_only_change(env):
    rl, ct, tmp = env
    _cand(tmp)
    assert _stops(rl, 2)[0].count(2) == 1
    p = tmp / ".claude/scripts/tests/test_widget.py"
    t = time.time() + 100
    import os
    os.utime(p, (t, t))                                              # 시각만 변경 · 내용 동일
    assert _stops(rl, 3, first_fresh=False)[0].count(2) == 0
