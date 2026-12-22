"""R375 d9a7f80d 잔여 «mtime 되돌림 변경은 30분이 지나도 다시 읽지 않음» 개발 시험 (12-22).

기존 test_d9a7f80d_residual_20261222 는 한계를 고정했다 (창 밖 수정 · 크기·mtime 같음 → 파일을 열지 않음).
여기서는 수정판 `_scan_fp_due` (주기가 지나면 크기·mtime 이 같아도 다섯 창 지문을 한 번 다시 확인) 의 계약을 고정한다:
  1. 지문 창 안 같은 크기 수정 + mtime 되돌림 → 주기 뒤 재구축 (전체 계산과 같음)
  2. 주기 안에서는 파일을 열지 않음 (렌더 비용 상한 · 옛 값 유지)
  3. 안 바뀐 파일은 주기마다 지문 1회만 (확인 시각 fpck 기록 → 다음 주기까지 다시 열지 않음)
  4. 창 밖 수정 + mtime 되돌림은 여전히 못 잡음 (남은 한계 · 기존 시험과 같은 결론)
  5. 결함 주입 역검증: 지문 비교가 항상 같다고 답하면 1 이 실패
실제 코드 호출 · mock 은 환경 격리와 호출 횟수 계수만.
"""
import json
import os
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import statusline_context as sc  # noqa: E402


def rec(i, tokens=10, model="claude-opus-5", ts="2026-12-20T00:00:00Z"):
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
    lines = [rec(i, 10) for i in range(1, n + 1)]
    p.write_text("".join(lines), encoding="utf-8")
    # 수정 시각을 2시간 전으로 — 아래 _age(최대 1801초 전 전체 읽기)가 항상 mtime 보다 뒤가 되게
    #   (전체 읽기 < mtime 이면 기존 _scan_full_due 가 재구축해 이 시험이 보려는 «mtime 되돌림» 경로를 못 본다)
    old = os.stat(p).st_mtime_ns - 7200 * 10**9
    os.utime(p, ns=(old, old))
    inc(p)
    ent = next(iter(sc._SCAN.values()))
    ent["seen"] = os.stat(p).st_mtime_ns + 3 * 10**9        # 2초 보정 장치 배제 (실제 렌더처럼 수정 뒤 충분히 지남)
    return ent, lines


def _age(ent, sec):
    """마지막 전체 읽기·지문 확인을 sec 초 전으로."""
    ent["full"] = time.time_ns() - int(sec * 10**9)
    ent.pop("fpck", None)


def _edit_restore(p, lines, idx, tokens):
    st0 = os.stat(p)
    new = rec(idx + 1, tokens)
    assert len(new) == len(lines[idx])
    lines[idx] = new
    p.write_text("".join(lines), encoding="utf-8")
    os.utime(p, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    st1 = os.stat(p)
    assert (st1.st_size, st1.st_mtime_ns) == (st0.st_size, st0.st_mtime_ns)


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


def test_in_window_edit_mtime_restored_rebuilt_after_period(scan):
    """1. 앞 4KB 창 안 같은 크기 수정 + mtime 되돌림 → 1801초 뒤 렌더에서 전체 계산과 같다 (HEAD = 옛 값 유지)."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    before = inc(p)
    _edit_restore(p, lines, 0, 77)
    _age(ent, 1801)
    after = inc(p)
    assert after == full(p)
    assert after != before


def test_in_window_edit_mtime_restored_within_period_not_opened(scan, monkeypatch):
    """2. 주기 안(1799초)에는 지문도 보지 않는다 — 파일을 열지 않아 옛 값 유지 (렌더 비용 상한 · 기존 동작 그대로)."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    before = inc(p)
    _edit_restore(p, lines, 0, 77)
    _age(ent, 1799)
    calls = []
    real = sc._scan_head
    monkeypatch.setattr(sc, "_scan_head", lambda path, off: calls.append(off) or real(path, off))
    assert inc(p) == before
    assert calls == []


def test_unchanged_file_fingerprint_once_per_period(scan, monkeypatch):
    """3. 안 바뀐 파일: 주기 뒤 첫 렌더에서 지문 1회 (fpck 기록) · 같은 주기 안 다음 렌더는 다시 열지 않음 · 값 불변."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    before = inc(p)
    _age(ent, 1801)
    calls = []
    real = sc._scan_head
    monkeypatch.setattr(sc, "_scan_head", lambda path, off: calls.append(off) or real(path, off))
    assert inc(p) == before
    assert inc(p) == before
    assert len(calls) == 1
    assert isinstance(sc._SCAN[next(iter(sc._SCAN))].get("fpck"), int)


def test_outside_window_edit_mtime_restored_still_known_limit(scan):
    """4. 남은 한계: 창 밖 같은 크기 수정 + mtime 되돌림은 지문이 같아 주기 뒤에도 옛 값 (전체 해시 없이는 못 잡음)."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    _edit_restore(p, lines, _outside_window_target(lines), 99)
    _age(ent, 1801)
    assert inc(p) != full(p)


def test_reverse_fingerprint_always_equal_misses_case1(scan, monkeypatch):
    """5. 역검증: 지문이 항상 캐시와 같다고 답하게 주입하면 1 의 사례가 옛 값으로 남는다 — 1 이 지문 비교에 의존한다는 증거."""
    p = scan / "s.jsonl"
    ent, lines = _prime(p)
    _edit_restore(p, lines, 0, 77)
    _age(ent, 1801)
    monkeypatch.setattr(sc, "_scan_head", lambda path, off: ent["head"])
    assert inc(p) != full(p)
