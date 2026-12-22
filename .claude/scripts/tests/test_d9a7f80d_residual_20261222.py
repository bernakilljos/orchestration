"""R375 d9a7f80d 잔여 «mtime 보존 변경 및 30분 허용 계약 확인» 보완 (12-22).

기존 test_4b430013_incremental_read_20261220 (77 passed) 는 주기 안(86400초)·주기 뒤(0.01초) 두 극단과 환경변수를 확인했다.
여기서는 (1) 내용 변경 뒤 os.utime 으로 mtime 을 되돌린 경우 (2) 기본 주기 1800초 경계(1799초 안 · 1801초 뒤 · 정확히 1800초)
(3) 상수·분기 일치 를 실제 코드 호출로 고정한다. 전부 실제 실행 (mock 은 환경 격리 monkeypatch 만, 결함 주입 역검증 1건 포함).
"""
import os
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import statusline_context as sc  # noqa: E402

PERIOD_NS = 1800 * 10**9


def rec(i, tokens=10, model="claude-opus-5", ts="2026-12-20T00:00:00Z"):
    import json
    return json.dumps({"type": "assistant", "timestamp": ts,
                       "message": {"id": f"m{i}", "model": model,
                                   "usage": {"input_tokens": tokens, "output_tokens": 1,
                                             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}},
                      ensure_ascii=False) + "\n"


@pytest.fixture
def scan(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "_SCAN_PATH", str(tmp_path / "cache" / "jsonl-scan-cache.json"))
    monkeypatch.setattr(sc, "_SCAN", {})
    monkeypatch.setattr(sc, "_SCAN_DIRTY", False)
    monkeypatch.delenv("ORCH_SCAN_FULL_SEC", raising=False)
    return tmp_path


def full(path):
    saved, d = sc._SCAN, sc._SCAN_DIRTY
    sc._SCAN = {}
    try:
        return sc._scan_jsonl(str(path), "claude-opus-5")
    finally:
        sc._SCAN, sc._SCAN_DIRTY = saved, d


def inc(path):
    return sc._scan_jsonl(str(path), "claude-opus-5")


def _prime(p, n=300):
    """n 개 레코드 파일을 만들고 증분 캐시를 채운 뒤 (엔트리, 줄 목록) 반환 · 마지막 수정 후 3초 지난 것으로 보정(2초 보정 장치 배제)."""
    lines = [rec(i, 10) for i in range(1, n + 1)]
    p.write_text("".join(lines), encoding="utf-8")
    old = os.stat(p).st_mtime_ns - 5 * 10**9
    os.utime(p, ns=(old, old))
    inc(p)
    ent = next(iter(sc._SCAN.values()))
    ent["seen"] = os.stat(p).st_mtime_ns + 3 * 10**9
    return ent, lines


def _outside_window_target(lines):
    off = sum(len(l.encode()) for l in lines)
    wins = [(s, s + sc._SCAN_HEAD) for s in {0, off // 4, off // 2, (off * 3) // 4, max(0, off - sc._SCAN_HEAD)}]
    pos = 0
    for i, ln in enumerate(lines):
        b = len(ln.encode())
        if all(pos + b <= s or pos >= e for s, e in wins):
            return i
        pos += b
    raise AssertionError("창 밖 레코드 없음")


# ---- 1. 내용 변경 + mtime 되돌림 -------------------------------------------------------------------
def test_same_size_edit_with_mtime_restored_is_not_detected_even_after_period(scan, monkeypatch):
    """[한계 고정] 같은 크기 내용 변경 뒤 os.utime 으로 mtime 을 원래대로 되돌리면 증분은 «바뀐 것 없음» 으로 믿는다 —
    주기가 지나도 재구축 조건(mtime > 마지막 전체 읽기)이 거짓이라 다시 읽지 않는다. 쓰기 주체(Claude Code)는 mtime 을 갱신하므로
    계약 밖(시각 위조) 사례 · 표시 전용 지표."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    st0 = os.stat(p)
    t = _outside_window_target(lines)
    lines[t] = rec(t + 1, 99)
    assert len(lines[t]) == len(rec(t + 1, 10))
    p.write_text("".join(lines), encoding="utf-8")
    os.utime(p, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    assert os.stat(p).st_size == st0.st_size and os.stat(p).st_mtime_ns == st0.st_mtime_ns
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "0.001")           # 주기 지남
    time.sleep(0.01)
    assert inc(p) != full(p)                                    # 옛 값 유지 (한계)
    assert not sc._scan_full_due(os.stat(p), ent, time.time_ns())


def test_same_size_edit_with_mtime_changed_is_detected(scan):
    """대조: 같은 크기 내용 변경 + mtime 이 바뀌면 즉시 처음부터 읽어 전체 계산과 같다 (실제 쓰기 경로)."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    t = _outside_window_target(lines)
    lines[t] = rec(t + 1, 99)
    p.write_text("".join(lines), encoding="utf-8")
    new = os.stat(p).st_mtime_ns + 7 * 10**9
    os.utime(p, ns=(new, new))
    assert inc(p) == full(p)


def test_append_after_outside_window_edit_with_mtime_restored_never_rebuilt(scan, monkeypatch):
    """[한계 고정] 창 밖 중간 수정 + 이어 쓰기 + mtime 을 옛 값으로 되돌림 → 크기 증가·지문 통과·mtime ≤ 전체 읽기 → 주기가 지나도 재구축 안 됨.
    (되돌리지 않은 같은 사례는 기존 시험 `rebuilt_after_period` 가 재구축을 증명.)"""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    st0 = os.stat(p)
    t = _outside_window_target(lines)
    lines[t] = rec(t + 1, 99)
    p.write_text("".join(lines) + rec(999, 10), encoding="utf-8")
    os.utime(p, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "0.001")
    time.sleep(0.01)
    assert inc(p) != full(p)


def test_edit_inside_window_with_size_growth_detected_even_if_mtime_restored(scan):
    """대조: 지문 창 안(앞 4KB) 수정 + 이어 쓰기는 mtime 을 되돌려도 지문 불일치로 처음부터 읽어 전체 계산과 같다."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    st0 = os.stat(p)
    lines[0] = rec(1, 77)
    assert len(lines[0]) == len(rec(1, 10))
    p.write_text("".join(lines) + rec(999, 10), encoding="utf-8")
    os.utime(p, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    assert inc(p) == full(p)


# ---- 2. 30분 계약 (코드 상수·분기) --------------------------------------------------------------
def test_default_period_constant_is_1800_seconds(scan):
    assert sc._scan_full_sec() == 1800.0


def test_full_due_boundary_exactly_1800s_and_just_over(scan):
    """분기 `now - full > period`: 정확히 1800초 = 재구축 안 함(허용 경계 포함) · 1나노초 초과 = 재구축. mtime 은 full 보다 뒤여야 함."""
    full_ns = 10**18
    st = type("S", (), {"st_mtime_ns": full_ns + 1})()
    ent = {"full": full_ns}
    assert sc._scan_full_due(st, ent, full_ns + PERIOD_NS) is False
    assert sc._scan_full_due(st, ent, full_ns + PERIOD_NS + 1) is True
    assert sc._scan_full_due(st, ent, full_ns + PERIOD_NS - 10**9) is False       # 1799초
    same = type("S", (), {"st_mtime_ns": full_ns})()                              # 수정 시각 == 전체 읽기 시각 → 바뀐 것 없음
    assert sc._scan_full_due(same, ent, full_ns + 2 * PERIOD_NS) is False


def _stale_full(ent, age_s):
    ent["full"] = time.time_ns() - int(age_s * 10**9)


def test_real_scan_1799s_stale_keeps_known_limit_1801s_rebuilds(scan):
    """실제 _scan_jsonl 경로: 마지막 전체 읽기가 1799초 전 = 창 밖 중간 수정이 틀린 값으로 남음(알려진 한계) · 1801초 전 = 전체 계산과 일치."""
    for age, ok in ((1799, False), (1801, True)):
        sc._SCAN.clear()                                          # _prime 은 캐시의 첫 항목을 쓰므로 반복마다 비움
        p = scan / f"s{age}.jsonl"
        ent, lines = _prime(p)
        t = _outside_window_target(lines)
        lines[t] = rec(t + 1, 99)
        p.write_text("".join(lines) + rec(999, 10), encoding="utf-8")
        _stale_full(ent, age)
        assert (inc(p) == full(p)) is ok, age


def test_reverse_mutation_never_rebuild_fails_the_1801s_case(scan, monkeypatch):
    """역검증(결함 주입): _scan_full_due 가 항상 False 면 1801초 사례가 전체 계산과 달라진다 — 위 시험이 이 결함을 잡는다는 증거."""
    monkeypatch.setattr(sc, "_scan_full_due", lambda st, ent, now_ns: False)
    p = scan / "m.jsonl"
    ent, lines = _prime(p)
    t = _outside_window_target(lines)
    lines[t] = rec(t + 1, 99)
    p.write_text("".join(lines) + rec(999, 10), encoding="utf-8")
    _stale_full(ent, 1801)
    assert inc(p) != full(p)
