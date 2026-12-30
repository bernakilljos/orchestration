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


# ── 47차 설계 검증(보고 S1·S2·S3·S6·R4·R5) ──────────────────────────────────────────

def test_r47_s1_newer_same_session_input_written_before_lock_is_kept(td):
    """S1: 잡기 직전 같은 세션이 더 새 입력을 남기면 그것이 실행된다 (종전: «내 것보다 오래됨» 으로 지워 최신 입력 유실)."""
    real = td._stop_async_pending_path
    fired = []

    def pp(key):
        if not fired:
            fired.append(1)
            time.sleep(0.02)
            td._stop_async_put_pending(_in("S", "NEWER"))
        return real(key)
    td._stop_async_pending_path = pp
    td._stop_async_single(_in("S", "OLDER"), td._log, 0.0)
    assert (_tags(td), _pending(td)) == (["NEWER"], [])


def test_r47_s2_cap_is_per_session_not_total(td):
    """S2: 서로 다른 세션 입력 12개는 상한(세션마다 10) 때문에 남지 않는다."""
    for i in range(12):
        td._stop_async_put_pending(_in("S%02d" % i, "p%02d" % i))
    td._stop_async_single(_in("Z", "own"), td._log, 0.0)
    assert (len(td._runs), _pending(td)) == (13, [])


def test_r47_s3_kill_during_pending_run_keeps_input(td):
    """S3: 대기 입력 처리 중 강제 종료되면 그 입력은 .take 로 남아 다음 실행이 처리 (종전: 읽자마자 지워 유실)."""
    td._stop_async_put_pending(_in("S1", "LAST"))

    def boom(raw):
        if b"LAST" in raw:
            raise KeyboardInterrupt("simulated kill")
    td._hook = boom
    with pytest.raises(KeyboardInterrupt):
        td._stop_async_single(None, td._log, 0.0)
    td._hook = None
    td._stop_async_single(None, td._log, 0.0)
    assert (_tags(td), _pending(td)) == (["LAST", "LAST"], [])


def test_r47_s6_put_failure_runs_directly(td, monkeypatch):
    """S6: 대기 파일을 못 쓰면 입력을 버리지 않고 직접 실행 (종전: 실패해도 «대기 입력으로 남김» 기록 · 유실)."""
    st, fd = proc_lock.lock_state(td.STOP_ASYNC_LOCK)
    real = os.replace

    def bad(a, b, *k, **kw):
        if str(b).endswith(".in"):
            raise PermissionError(13, "simulated sharing violation")
        return real(a, b, *k, **kw)
    monkeypatch.setattr(os, "replace", bad)
    try:
        td._stop_async_single(_in("S", "X"), td._log, 0.0)
    finally:
        monkeypatch.setattr(os, "replace", real)
        proc_lock.release(fd)
    assert (_tags(td), _pending(td)) == (["X"], [])


def test_r47_r4_truncated_pending_not_passed_to_hooks(td):
    """R4: 잘린 대기 파일(JSON 아님)은 훅에 넘기지 않고 지운다."""
    Path(td._stop_async_pending_path("deadbeef0000")).write_bytes(b'{"session_id": "S9", "tr')
    td._stop_async_single(None, td._log, 0.0)
    assert (td._runs, _pending(td)) == ([], [])


def test_r47_r5_old_tmp_swept_fresh_tmp_kept(td):
    """R5: 쓰다 죽은 임시 파일은 1시간 지나면 정리 · 지금 쓰는 중인 것은 둠."""
    old = Path(td.STOP_ASYNC_PENDING + ".aaa.1.tmp")
    new = Path(td.STOP_ASYNC_PENDING + ".bbb.2.tmp")
    for p in (old, new):
        p.write_bytes(b"x")
    t = time.time() - td.STOP_ASYNC_TMP_KEEP_SEC - 60
    os.utime(old, (t, t))
    td._stop_async_single(None, td._log, 0.0)
    assert _pending(td) == [new.name]


def test_r49_a2_pending_time_after_arrival_always_newer(td):
    """49차 A2: 파일 시스템이 찍는 시각은 time.time() 보다 최대 12ms 이르게 나와 새 입력을 «오래됨» 으로 버렸다 →
    쓰는 쪽이 time_ns 로 파일 시각을 직접 찍는다. 입력 시각 뒤에 쓴 대기 파일은 300번 모두 더 새것으로 보여야 한다."""
    older = 0
    for i in range(300):
        t_in = time.time_ns()
        assert td._stop_async_put_pending(_in("S", "N%d" % i)) is True
        p = td._stop_async_pending_path(td._stop_async_key(_in("S", "")))
        if os.stat(p).st_mtime_ns <= t_in:
            older += 1
    assert older == 0


def test_r49_a3_unclaimable_pending_does_not_loop_forever(td, monkeypatch):
    """49차 A3: 대기 파일 이름 바꾸기가 계속 실패하면 잡기·놓기를 끝없이 되풀이했다 → 이번 실행에서 제외하고 끝남 (파일은 남김)."""
    td._stop_async_put_pending(_in("S2", "STUCK"))
    real = os.replace
    calls = []

    def bad(a, b, *k, **kw):
        if str(a).endswith(".in"):
            calls.append(1)
            if len(calls) > 200:
                raise RuntimeError("끝없는 반복")
            raise PermissionError(13, "simulated lock by antivirus")
        return real(a, b, *k, **kw)
    monkeypatch.setattr(os, "replace", bad)
    td._stop_async_single(_in("S1", "MINE"), td._log, 0.0)
    monkeypatch.setattr(os, "replace", real)
    assert (_tags(td), len(_pending(td)), len(calls) <= 2) == (["MINE"], 1, True)


def test_r49_a4_older_orphan_of_same_session_not_run_after_newer(td):
    """49차 A4: 같은 세션의 더 오래된 고아 .take 가 새 입력 뒤에 실행돼 «최신 입력으로 1회» 와 어긋났다 → 버림."""
    orphan = Path(td.STOP_ASYNC_PENDING + "." + td._stop_async_key(_in("S", "")) + ".99999.take")
    orphan.write_bytes(_in("S", "OLD_ORPHAN"))
    t = time.time() - 60
    os.utime(orphan, (t, t))
    td._stop_async_single(_in("S", "NEW"), td._log, 0.0)
    assert (_tags(td), _pending(td)) == (["NEW"], [])


def test_r51_8_newer_pending_in_same_100ns_slot_runs(td, monkeypatch):
    """51차 #8: NTFS 가 시각을 100ns 로 잘라 t_in 뒤에 쓴 같은 세션 입력(…070 → …000)을 «오래됨» 으로 버렸다."""
    p = td._stop_async_pending_path(td._stop_async_key(_in("S", "")))
    Path(p).write_bytes(_in("S", "NEWER"))
    os.utime(p, ns=(1_700_000_000_000_000_070,) * 2)
    monkeypatch.setattr(td.time, "time_ns", lambda: 1_700_000_000_000_000_030)
    td._stop_async_single(_in("S", "OLDER"), td._log, 0.0)
    assert _tags(td) == ["NEWER"]


def test_r51_9_processed_take_not_rerun_when_unlink_fails(td, monkeypatch):
    """51차 #9: 처리 끝난 .take 를 못 지우면 다음 프로세스가 고아로 보고 같은 입력을 다시 실행했다."""
    td._stop_async_put_pending(_in("S1", "DONE"))
    real = td._stop_async_drop
    monkeypatch.setattr(td, "_stop_async_drop", lambda fp: False if fp.endswith(".take") else real(fp))
    td._stop_async_single(None, td._log, 0.0)
    monkeypatch.setattr(td, "_stop_async_drop", real)
    td._stop_async_single(_in("S2", "OTHER"), td._log, 0.0)
    assert (_tags(td).count("DONE"), _pending(td)) == (1, [])


def test_r51_10_kill_during_own_run_keeps_older_input(td):
    """51차 #10: 같은 세션 옛 대기 입력을 먼저 지우고 자기 입력 실행 중 강제 종료되면 디스크에 입력이 0개였다."""
    td._stop_async_put_pending(_in("S", "OLD"))

    def boom(raw):
        if b"NEW" in raw:
            raise KeyboardInterrupt
    td._hook = boom
    with pytest.raises(KeyboardInterrupt):
        td._stop_async_single(_in("S", "NEW"), td._log, 0.0)
    assert len(_pending(td)) == 1


def test_r52_7_stale_done_marker_does_not_delete_claimed_input(td):
    """52차 #7: 예전 같은 pid 의 .take.done 표식이 남아 있으면 새로 가져온 .take 를 «처리 끝» 으로 보고 지웠다
    → 가져오기마다 다른 이름이라 표식이 붙지 않음 · 강제 종료 뒤 다음 실행이 최신 입력을 처리."""
    key = td._stop_async_key(_in("S", ""))
    Path(f"{td.STOP_ASYNC_PENDING}.{key}.{os.getpid()}.take.done").write_bytes(b"")
    td._stop_async_put_pending(_in("S", "OLD"))

    def boom(raw):
        if b"NEW" in raw:
            raise KeyboardInterrupt
    td._hook = boom
    with pytest.raises(KeyboardInterrupt):
        td._stop_async_single(_in("S", "NEW"), td._log, 0.0)
    td._hook = None
    td._runs.clear()
    td._stop_async_single(None, td._log, 0.0)
    assert _tags(td) == ["NEW"]


def test_r52_8_kill_during_own_run_reruns_newest_not_older(td):
    """52차 #8: 내 입력 실행 중 강제 종료되면 옛 입력만 남아 다음 실행이 NEW 뒤에 OLD 를 돌렸다 (순서 역전·최신 유실)."""
    td._stop_async_put_pending(_in("S", "OLD"))

    def boom(raw):
        if b"NEW" in raw:
            raise KeyboardInterrupt
    td._hook = boom
    with pytest.raises(KeyboardInterrupt):
        td._stop_async_single(_in("S", "NEW"), td._log, 0.0)
    td._hook = None
    td._stop_async_single(None, td._log, 0.0)
    assert _tags(td) == ["NEW", "NEW"]


def test_r52_9_run_compare_uses_same_100ns_slot(td, monkeypatch):
    """52차 #9: 실행 중 쓴 같은 100ns 칸 새 입력(…070 → 파일 시각 …000)이 t_in(…030)보다 «오래됨» 으로 버려졌다."""
    clock = {"t": 1_700_000_000_000_000_030}
    monkeypatch.setattr(td.time, "time_ns", lambda: clock["t"])

    def hook(raw):
        if b"MINE" in raw:
            clock["t"] = 1_700_000_000_000_000_070
            td._stop_async_put_pending(_in("S", "NEWER"))
    td._hook = hook
    td._stop_async_single(_in("S", "MINE"), td._log, 0.0)
    assert _tags(td) == ["MINE", "NEWER"]


def test_area0_5_legacy_pending_file_swept_after_keep(td):
    """영역0 #5: 접미사 없는 옛 형식 stop-async.pending 은 지금 코드가 읽지 않아 영원히 남았다 → 보존 시간 지나면 정리 (새 것은 둠)."""
    legacy = Path(td.STOP_ASYNC_PENDING)
    legacy.write_bytes(_in("S", "LEGACY"))
    td._stop_async_pending_files()
    assert legacy.exists()
    old = time.time() - td.STOP_ASYNC_TMP_KEEP_SEC - 10
    os.utime(legacy, (old, old))
    td._stop_async_pending_files()
    assert not legacy.exists()


def test_missing_required_stop_check_counts_as_no_verdict(td, tmp_path, monkeypatch):
    """필수 검사 파일이 사라지면 «해당 없음» 이 아니라 «판정 없음» 으로 남아야 한 번 막는다 (보조 훅은 종전대로 조용히 건너뜀)."""
    spec = importlib.util.spec_from_file_location("tool_dispatch_missing", TD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    gate = next(iter(m.REQUIRED_STOP))
    results, _, problems = m._stop_run([(gate, "bash", "none/a.sh", [], 5, None), ("aux", "bash", "none/b.sh", [], 5, None)], b"{}")
    assert results == [(gate, None), ("aux", None)]
    assert problems == [gate + ": 파일 없음"]
