"""12-26 결함 점검 영역2 #1: 응답마다 뜨는 stop-async 실행기가 겹쳐(133회 중 99회 · 최대 5개 동시) 훅이 시간 초과·로그 덧쓰기 손상.
한 번에 하나만 · 돌고 있으면 최신 입력만 대기 파일에 남기고 끝냄 · 돌던 쪽이 끝난 뒤 최신 입력으로 1회 더.
45차: 대기 입력은 세션별 · 다른 세션 것은 버리지 않음 · 고아 .take 처리 · BUSY 뒤 재시도 · 상한 뒤 남은 입력은 다음 실행이.
옛 판 지정: TD_SRC (tool-dispatch.py 경로)."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TD = Path(os.environ.get("TD_SRC") or ROOT / ".claude" / "hooks" / "tool-dispatch.py")
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import proc_lock  # noqa: E402


@pytest.fixture
def td(tmp_path, monkeypatch):
    sys.path[:0] = [str(ROOT / ".claude" / "hooks"), str(ROOT / ".claude" / "hooks" / "prompt")]
    spec = importlib.util.spec_from_file_location("tool_dispatch_sf", TD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert hasattr(m, "_stop_async_single"), "stop-async 단일 실행 없음 (옛 판)"
    monkeypatch.setattr(m, "STOP_ASYNC_LOCK", str(tmp_path / "stop-async.lock"))
    monkeypatch.setattr(m, "STOP_ASYNC_PENDING", str(tmp_path / "stop-async.pending"))
    runs = []
    m._runs = runs
    m._hook = None

    def fake_run(_hooks, raw):
        runs.append(raw)
        if m._hook:
            m._hook(raw)
        return [], [], []
    monkeypatch.setattr(m, "_stop_run", fake_run)
    m._log = str(tmp_path / "td.log")
    return m


import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402


def _in(sid, tag):
    return json.dumps({"session_id": sid, "tag": tag}).encode()


def _tags(td):
    return [json.loads(r)["tag"] if r.startswith(b"{") else r.decode() for r in td._runs]


def _pending(td):
    d = Path(td.STOP_ASYNC_PENDING).parent
    return sorted(x.name for x in d.iterdir() if x.name.startswith("stop-async.pending."))


def test_busy_leaves_pending_and_does_not_run(td):
    st, fd = proc_lock.lock_state(td.STOP_ASYNC_LOCK)
    assert st == proc_lock.ACQUIRED
    try:
        assert td._stop_async_single(_in("S1", "A"), td._log, 0.0) == 0
    finally:
        proc_lock.release(fd)
    assert td._runs == []
    assert Path(td._stop_async_pending_path(td._stop_async_key(_in("S1", "x")))).read_bytes() == _in("S1", "A")


def test_same_session_stale_pending_before_acquire_is_dropped(td):
    td._stop_async_put_pending(_in("S1", "OLD"))
    td._stop_async_single(_in("S1", "NEW"), td._log, 0.0)
    assert _tags(td) == ["NEW"]
    assert _pending(td) == []


def test_pending_written_while_running_runs_once_more(td):
    def during(raw):
        if b'"A"' in raw:
            td._stop_async_put_pending(_in("S1", "C1"))
            td._stop_async_put_pending(_in("S1", "C2"))      # 같은 세션 중간 응답은 덮임 = 최신만
    td._hook = during
    td._stop_async_single(_in("S1", "A"), td._log, 0.0)
    assert _tags(td) == ["A", "C2"]
    assert _pending(td) == []


def test_other_session_pending_is_not_lost(td):
    """45차 D1: 다른 세션 입력이 덮이거나 «오래된 것»으로 버려지면 그 세션 요약이 빠진다."""
    td._stop_async_put_pending(_in("S1", "S1"))

    def during(raw):
        if b'"S0"' in raw:
            td._stop_async_put_pending(_in("S2", "S2"))
    td._hook = during
    td._stop_async_single(_in("S0", "S0"), td._log, 0.0)
    assert sorted(_tags(td)) == ["S0", "S1", "S2"]


def test_busy_writer_retries_after_holder_released(td, monkeypatch):
    """45차 D2: BUSY 를 본 뒤 대기 파일을 쓰는 사이 주인이 놓고 확인을 지나치면 그 입력은 고아가 됐다 → 쓴 뒤 다시 잡아 본다."""
    st, fd = proc_lock.lock_state(td.STOP_ASYNC_LOCK)
    assert st == proc_lock.ACQUIRED
    real_put = td._stop_async_put_pending

    def put_then_holder_leaves(raw):
        real_put(raw)
        proc_lock.release(fd)                  # 주인은 이미 대기 파일 확인을 끝내고 떠났다
    monkeypatch.setattr(td, "_stop_async_put_pending", put_then_holder_leaves)
    td._stop_async_single(_in("S1", "B"), td._log, 0.0)
    assert _tags(td) == ["B"]
    assert _pending(td) == []


def test_rerun_cap_leaves_input_for_next_run(td):
    """45차 D3: 상한 뒤 남은 입력은 버리지 않는다 — 다음 실행(다른 세션이어도)이 처리."""
    n = {"k": 0}

    def during(raw):
        n["k"] += 1
        if n["k"] <= td.STOP_ASYNC_RERUN_MAX:
            td._stop_async_put_pending(_in("S1", f"X{n['k']}"))
    td._hook = during
    td._stop_async_single(_in("S1", "X0"), td._log, 0.0)
    assert len(td._runs) == td.STOP_ASYNC_RERUN_MAX
    td._runs.clear()
    td._hook = None
    td._stop_async_single(_in("S9", "next"), td._log, 0.0)
    assert _tags(td) == ["next", f"X{td.STOP_ASYNC_RERUN_MAX}"]


def test_orphan_take_is_processed_and_removed(td):
    """45차 D4: 가져오기 이름 바꾼 뒤 주인이 죽어 남은 .take 는 다음 주인이 처리하고 지운다."""
    Path(td.STOP_ASYNC_PENDING + ".abc.4242.take").write_bytes(_in("S1", "ORPHAN"))
    td._stop_async_single(_in("S2", "A"), td._log, 0.0)
    assert sorted(_tags(td)) == ["A", "ORPHAN"]
    assert _pending(td) == []


def test_half_written_pending_tmp_is_not_read(td):
    Path(td.STOP_ASYNC_PENDING + ".abc.999.tmp").write_bytes(b"HALF")
    td._stop_async_single(_in("S1", "A"), td._log, 0.0)
    assert _tags(td) == ["A"]


def test_four_threads_never_overlap_and_none_lost(td):
    live, peak = [0], [0]
    lk = threading.Lock()

    def during(_raw):
        with lk:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lk:
            live[0] -= 1
    td._hook = during
    ths = [threading.Thread(target=td._stop_async_single, args=(_in(f"S{k}", f"T{k}"), td._log, 0.0)) for k in range(4)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert (peak[0], sorted(_tags(td))) == (1, ["T0", "T1", "T2", "T3"])
