"""R375 711faa90 잔여 «worker ID별 collection duration/완료 timestamp 보존 · latest/전체 wall 분리 · 수집 누락·재시작·중복 반례» (12-23).

종전 worker_collection_sec 는 {일꾼 id: 세션 시작부터 수집 완료까지 초} 사전 하나라
 ① 같은 id 가 두 번 보고하면(재시작·id 없음 «?») 앞 값이 덮였고 ② 일꾼 기동 시간과 수집 시간이 섞였고
 ③ 준비만 되고 수집을 못 끝낸 일꾼(누락)을 기록으로 알 수 없었다.
→ 결과 플러그인이 일꾼 준비(worker_ready)·수집 완료(worker_collections)를 «줄 단위로 덧붙여» 남긴다 (기존 키 불변).
역검증: IV_SRC=<수정 전 판 independent_verifier.py> 이면 새 줄 기록 시험이 실패해야 한다 (기존 사전 시험은 통과).
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_711faa90", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)


class _Node:
    def __init__(self, gw):
        self.gateway = types.SimpleNamespace(id=gw) if gw is not None else None


def _plugin(tmp_path, monkeypatch):
    """결과 플러그인 원문을 컨트롤러 역할로 불러온다 (기록 파일 = tmp_path · 운영 파일 미접촉)."""
    status = tmp_path / "session.json"
    monkeypatch.setenv("ORCH_BATCH_STATUS", str(status))
    monkeypatch.delenv("ORCH_BATCH_OUTCOMES", raising=False)
    monkeypatch.delenv("ORCH_BATCH_PLANNED", raising=False)
    monkeypatch.delenv("ORCH_GATE_FILE_ORDER", raising=False)
    for k in ("ORCH_BATCH_OWNER_OUTCOMES", "ORCH_BATCH_OWNER_PLANNED", "ORCH_BATCH_OWNER_STATUS"):
        monkeypatch.setenv(k, "-")          # 플러그인이 직접 바꾸는 값 → 시험 뒤 원복되게 먼저 등록
    mod = types.ModuleType("orch_batch_plugin_711faa90")
    exec(compile(iv._BATCH_PLUGIN, "orch_batch_plugin", "exec"), mod.__dict__)
    return mod, status


def _finish(mod, status):
    mod.pytest_sessionfinish(None, 0)
    return json.loads(status.read_text(encoding="utf-8"))


def test_existing_dict_kept(tmp_path, monkeypatch):
    """정상 입력 (옛 판에서도 통과): 일꾼 2개 각각의 사전 값 · collection_sec = 마지막 일꾼."""
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t"])
    mod.pytest_xdist_node_collection_finished(_Node("gw1"), ["a::t"])
    st = _finish(mod, status)
    assert set(st["worker_collection_sec"]) == {"gw0", "gw1"}
    assert st["collection_sec"] == pytest.approx(max(st["worker_collection_sec"].values()), abs=0.05)


def test_rows_survive_duplicate_restart_and_missing_id(tmp_path, monkeypatch):
    mod, status = _plugin(tmp_path, monkeypatch)
    assert hasattr(mod, "pytest_testnodeready"), "일꾼 준비 시각 기록 없음 (수집 시간 = 기동 시간과 분리 불가)"
    mod.pytest_sessionstart(None)
    for gw in ("gw0", "gw1", "gw3"):            # gw3 = 준비만 되고 수집 완료 보고 없음 (누락 반례)
        mod.pytest_testnodeready(_Node(gw))
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t1", "a::t2"])
    mod.pytest_xdist_node_collection_finished(_Node("gw1"), ["a::t1", "a::t2"])
    mod.pytest_testnodeready(_Node("gw0"))      # 같은 id 가 다시 준비·수집 (재시작·중복 반례)
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t1"])
    mod.pytest_xdist_node_collection_finished(_Node(None), ["a::t1"])   # id 없는 일꾼 2개 → 종전 «?» 한 칸에 덮임
    mod.pytest_xdist_node_collection_finished(_Node(None), ["a::t1"])
    st = _finish(mod, status)
    rows = st["worker_collections"]
    assert [r["worker"] for r in rows] == ["gw0", "gw1", "gw0", "?", "?"], rows      # 5번 보고 = 5줄 (덮어쓰기 없음)
    assert [r["seq"] for r in rows] == [1, 2, 3, 4, 5]
    assert [r["ids"] for r in rows] == [2, 2, 1, 1, 1]
    for r in rows:
        assert r["finished_at"] and isinstance(r["finished_sec"], (int, float))
    for r in rows[:3]:                           # 준비 기록이 있는 일꾼 = 수집 시간(준비→완료)이 따로
        assert isinstance(r["ready_sec"], (int, float)) and 0 <= r["duration_sec"] <= r["finished_sec"]
        assert r["duration_sec"] == pytest.approx(r["finished_sec"] - r["ready_sec"], abs=0.002)
    assert rows[3]["ready_sec"] is None and rows[3]["duration_sec"] is None      # 준비 기록 없음 = 미측정 (0 으로 채우지 않음)
    assert rows[2]["ready_sec"] >= rows[0]["finished_sec"] - 0.002               # 재시작 줄은 두 번째 준비 시각을 쓴다
    ready = [r["worker"] for r in st["worker_ready"]]
    assert ready == ["gw0", "gw1", "gw3", "gw0"]
    assert sorted(set(ready) - {r["worker"] for r in rows}) == ["gw3"]           # 누락 = 준비 − 수집 완료
    # 전체 wall(마지막 일꾼 완료 · 기존 collection_sec)과 가장 이른 완료를 구분
    assert st["collection_scope"] == "last_worker_finished_since_session_start"
    assert st["collection_first_sec"] == pytest.approx(rows[0]["finished_sec"], abs=0.002)
    assert st["collection_sec"] == pytest.approx(rows[-1]["finished_sec"], abs=0.002)
    assert st["collection_first_sec"] <= st["collection_sec"]


def test_first_finish_never_exceeds_last_finish(tmp_path, monkeypatch):
    """12-29 게이트: 1ms 보다 짧으면 한쪽만 3자리로 반올림돼 collection_first_sec 0.001 > collection_sec 0.000809 가 됐다."""
    mod, status = _plugin(tmp_path, monkeypatch)
    now = [100.0]
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(monotonic=lambda: now[0], process_time=lambda: 0.0, time=lambda: now[0]))
    mod.pytest_sessionstart(None)
    for at, gw in ((100.0001, "gw0"), (100.0006, "gw1"), (100.000809, "gw2")):
        now[0] = at - 0.00005
        mod.pytest_testnodeready(_Node(gw))
        now[0] = at
        mod.pytest_xdist_node_collection_finished(_Node(gw), ["a::t"])
    st = _finish(mod, status)
    assert (st["collection_first_sec"], st["collection_sec"]) == (0.0001, 0.000809)
    assert [r["duration_sec"] for r in st["worker_collections"]] == [0.00005] * 3


def test_serial_has_no_worker_rows(tmp_path, monkeypatch):
    mod, status = _plugin(tmp_path, monkeypatch)
    if not hasattr(mod, "pytest_testnodeready"):
        pytest.fail("수정 전 판: 새 기록 없음")
    mod.pytest_sessionstart(None)
    session = types.SimpleNamespace(items=[], config=types.SimpleNamespace(option=types.SimpleNamespace(numprocesses=None)))
    mod.pytest_collection_finish(session)
    st = _finish(mod, status)
    assert st["worker_collections"] == [] and st["worker_ready"] == []
    assert st["collection_scope"] == "controller_collection" and st["collection_first_sec"] is None


def test_gate_run_event_carries_rows(tmp_path, monkeypatch):
    """실제 xdist 2 일꾼 자식 pytest → 게이트 실행 기록(run event)까지 전달."""
    pytest.importorskip("xdist")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "test_a.py").write_text("def test_a1(): pass\ndef test_a2(): pass\n", encoding="utf-8")
    (proj / "test_b.py").write_text("def test_b1(): pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "_gate_file_order", lambda: None)
    monkeypatch.setattr(iv, "_gate_worker_peak_record", lambda *a, **k: None)
    failed, summary, rc = iv._pytest_run(proj, ["test_a.py", "test_b.py"], 240)
    ev = iv._GATE_RUN_EVENTS[-1]
    assert rc == 0, summary
    assert set(ev["worker_collection_sec"]) == {r["worker"] for r in ev["worker_collections"]}
    assert len(ev["worker_collections"]) == 2 and len(ev["worker_ready"]) == 2
    for r in ev["worker_collections"]:
        assert r["ids"] == 3 and 0 <= r["duration_sec"] <= r["finished_sec"] <= ev["session_sec"]
        assert r["finished_sec"] == pytest.approx(ev["worker_collection_sec"][r["worker"]], abs=0.01)


def test_restart_makes_test_wall_unmeasured(tmp_path, monkeypatch):
    """12-24 검토 B1: 대체 일꾼 수집 완료가 시험 도중에 오면 collection_finished 가 밀려 test_wall_sec 가 실제보다 작아진다
    → 재시작(같은 id 재보고)이 있으면 test_wall_sec 미측정(None) + 사유 · collection_sec 계약은 그대로."""
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    mod.pytest_testnodeready(_Node("gw0"))
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t1", "a::t2"])
    mod.pytest_testnodeready(_Node("gw0"))
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t2"])
    st = _finish(mod, status)
    assert st["test_wall_sec"] is None
    assert st.get("test_wall_unmeasured_reason") == "worker_restart"
    assert st["collection_sec"] == pytest.approx(st["worker_collections"][-1]["finished_sec"], abs=0.002)


def test_no_restart_keeps_test_wall(tmp_path, monkeypatch):
    mod, status = _plugin(tmp_path, monkeypatch)
    mod.pytest_sessionstart(None)
    mod.pytest_xdist_node_collection_finished(_Node("gw0"), ["a::t"])
    mod.pytest_xdist_node_collection_finished(_Node("gw1"), ["a::t"])
    st = _finish(mod, status)
    assert isinstance(st["test_wall_sec"], (int, float))
