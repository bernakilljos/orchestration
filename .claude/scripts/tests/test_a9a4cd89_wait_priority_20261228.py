"""R375 a9a4cd89 (197db9a0 완료 조건) — ① 실측이 예측과 다르면 다음 예약량이 바뀐다 ② 짧은 작업이 계속 들어와도 오래 기다린 작업이 한도 안에 시작된다.
임시 장부와 주입한 메모리 값만 쓴다 (운영 장부·실제 메모리와 무관). 각 시험의 기대값은 하나."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import repair_sandbox as sb  # noqa: E402

POL = {"min_commit_free_gb": 2, "max_commit_percent": 90, "mem_constrained_percent": 80, "min_phys_free_gb": 1,
       "mem_resume_percent": 75, "agent_max_parallel": 3, "mem_constrained_parallel": 1, "estimate_margin": 1.2,
       "agent_est_gb": 1.0, "mem_wait_priority_sec": 20, "mem_wait_priority_max_sec": 600}
REAL_HOLDS = sb._holds_slot
ONE_SLOT = {"measured": True, "percent": 60, "free_gb": 3.5, "used_gb": 20.0, "limit_gb": 25.0, "phys_free_gb": 8.0}


@pytest.fixture()
def book(tmp_path, monkeypatch):
    p = tmp_path / "book.json"
    monkeypatch.setenv("ORCH_MEM_RESERVATIONS", str(p))
    monkeypatch.setattr(sb, "_admission_state_path", lambda: None)
    monkeypatch.setattr(sb, "_holds_slot", lambda live: False)       # 이 시험은 한 프로세스가 여러 작업을 흉내 냄
    clock = {"t": time.time()}
    monkeypatch.setattr(sb.time, "time", lambda: clock["t"])
    return p, clock


def _ask(wait_id=None, est=1.0, **kw):
    r = sb.reserve_memory(1, "t", est_gb=est, pol=POL, cm=dict(ONE_SLOT), wait_id=wait_id, **kw)
    return r["granted"]


def _waiting(p):
    return sorted((json.loads(p.read_text(encoding="utf-8")).get("waiting") or {}))


def _stream(clock, wait_sec=30, phase=3, limit=360):
    """10초짜리 작업이 자리가 나는 즉시 새로 온다 · 대기자는 wait_sec 마다 한 번만 확인하고 확인 시점이 반납 시점과 어긋난다(phase) → 시작한 초 (못 하면 None)."""
    held, t0 = _ask(), clock["t"]
    assert _ask("W") == []
    for step in range(1, limit + 1):
        clock["t"] = t0 + step * 5
        if step % 2 == 0 and held:
            sb.release_memory(held)
            held = []
        held = held or _ask()                      # 새로 온 짧은 작업이 항상 먼저 묻는다
        if step % (wait_sec // 5) == phase and _ask("W"):
            return step * 5
    return None


@pytest.mark.parametrize("phase", range(6))
def test_stream_of_short_jobs_does_not_starve_waiter(book, phase):
    assert (_stream(book[1], phase=phase) or 10 ** 6) <= 60


def test_stream_starves_without_priority(book, monkeypatch):
    """위 시험이 정말 우선권을 증명하는지 — 우선권을 끄면 같은 순서에서 30분 동안 시작하지 못한다."""
    monkeypatch.setattr(sb, "_yield_to", lambda *a, **k: None)
    assert _stream(book[1]) is None


def test_newcomer_allowed_before_limit(book):
    _p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 10
    sb.release_memory(held)
    assert len(_ask()) == 1


def test_older_waiter_goes_first(book):
    _p, clock = book
    held = _ask()
    _ask("OLD")
    clock["t"] += 5
    _ask("NEW")
    clock["t"] += 30
    sb.release_memory(held)
    assert (_ask("NEW"), len(_ask("OLD"))) == ([], 1)


def test_started_waiter_leaves_queue(book):
    p, clock = book
    held = _ask()
    _ask("W")
    sb.release_memory(held)
    _ask("W")
    assert _waiting(p) == []


def test_cancelled_waiter_does_not_block(book):
    p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 30
    sb.cancel_wait("W")
    sb.release_memory(held)
    assert len(_ask()) == 1


def test_dead_waiter_does_not_block(book):
    """대기 중 강제 종료된 프로세스의 줄은 무시한다 (실제 프로세스를 띄워 끝낸다)."""
    p, clock = book
    held = _ask()
    code = ("import sys; sys.path.insert(0, %r); import repair_sandbox as sb; sb._admission_state_path = lambda: None; "
            "print(sb.reserve_memory(1, 'x', est_gb=1.0, pol=%r, cm=%r, wait_id='DEAD')['granted'])" % (str(LIB), POL, ONE_SLOT))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, timeout=60, env=dict(os.environ))
    assert (r.stdout.strip(), _waiting(p)) == ("[]", ["DEAD"]), r.stderr[-500:]
    clock["t"] += 30
    sb.release_memory(held)
    assert len(_ask()) == 1


def test_silent_waiter_expires(book):
    """살아 있지만 더 이상 묻지 않는 대기자(예외로 빠져나감) = 90초 뒤 무시."""
    _p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 91
    sb.release_memory(held)
    assert len(_ask()) == 1


def test_waiter_that_can_never_fit_does_not_block(book):
    """예약이 다 풀려도 못 들어가는 30GB 대기자 — 빈 장부에서 작은 작업을 막지 않는다."""
    _p, clock = book
    _ask("BIG", est=30.0)
    clock["t"] += 25
    assert len(_ask()) == 1


def test_waiter_that_fits_after_release_still_has_priority(book):
    """지금은 못 들어가도 앞 예약이 풀리면 들어갈 수 있는 대기자는 순번을 지킨다."""
    _p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 25
    assert (_ask(), sb.release_memory(held), _ask()) == ([], True, [])


def test_waited_time_continues_after_giving_up(book):
    """run_dag 는 60초에 포기하고 보류한다 — 다시 왔을 때 기다린 시간이 이어져 뒤에 온 작업보다 먼저다."""
    _p, clock = book
    held = _ask()
    _ask("G")
    clock["t"] += 60
    _ask("G")
    sb.cancel_wait("G", keep_since=True)
    clock["t"] += 900
    _ask("G")
    sb.release_memory(held)
    assert (_ask(), len(_ask("G"))) == ([], 1)


def test_given_up_waiter_does_not_block_while_away(book):
    _p, clock = book
    held = _ask()
    _ask("G")
    clock["t"] += 60
    sb.cancel_wait("G", keep_since=True)
    sb.release_memory(held)
    assert len(_ask()) == 1


def test_holds_slot_detects_own_and_parent_process():
    """자리를 가진 프로세스와 그 자식은 양보 대상에서 빠진다 (다른 시험은 이 함수를 바꿔치기하므로 여기서 직접 확인)."""
    me, pa = os.getpid(), os.getppid()
    assert [REAL_HOLDS({"r": e}) for e in ({"pid": me}, {"pid": pa}, {"pid": 1, "pids": [{"pid": me}]}, {"pid": 1, "pids": []})] == [True, True, True, False]


def test_too_big_waiter_does_not_block_forever(book):
    """자리가 나도 못 들어가는 큰 작업은 우선권 상한 뒤 비켜 준다."""
    _p, clock = book
    for _ in range(12):
        _ask("BIG", est=30.0)
        clock["t"] += 60
    assert len(_ask()) == 1


def test_essential_is_not_held_back(book):
    _p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 30
    sb.release_memory(held)
    r = _ask(essential=True)
    sb.release_memory(r)
    assert len(r) == 1


def test_process_already_holding_slot_is_not_held_back(book, monkeypatch):
    """자리를 가진 작업이 하위 작업을 못 띄워 끝나지 못하면 서로 기다린다."""
    _p, clock = book
    held = _ask()
    _ask("W")
    clock["t"] += 30
    sb.release_memory(held)
    monkeypatch.setattr(sb, "_holds_slot", lambda live: True)
    assert len(_ask()) == 1


def test_broken_waiting_field_is_ignored(book):
    p, _clock = book
    p.write_text(json.dumps({"reservations": {}, "waiting": {"a": 1, "b": {"since": "x"}, "c": None}}), encoding="utf-8")
    assert len(_ask()) == 1


def test_release_keeps_waiting_entries(book):
    p, _clock = book
    held = _ask()
    _ask("W")
    sb.release_memory(held)
    assert _waiting(p) == ["W"]


def test_next_reservation_follows_measured_peak(book):
    """예측 1.0GB · 실측 2.0GB 가 5번 쌓이면 다음 예약이 1.2GB → 2.4GB (여유율 1.2 포함)."""
    p, _clock = book

    def booked():
        r = sb.reserve_memory(1, "t", est_gb=1.0, pol=POL, cm=dict(ONE_SLOT, free_gb=20.0), kind="k")
        gb = json.loads(p.read_text(encoding="utf-8"))["reservations"][r["granted"][0]]["gb"]
        return r["granted"], gb
    ids, before = booked()
    for _ in range(5):
        sb.release_memory(ids, observed_gb=2.0, kind="k")
        ids, after = booked()
    assert (before, after) == (1.2, 2.4)
