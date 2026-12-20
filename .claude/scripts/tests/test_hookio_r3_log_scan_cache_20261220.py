"""R375 훅 I/O 조사 R3 (12-20): surface_log_errors 가 매 프롬프트 모든 로그 끝 500줄을 다시 읽고 정규식을 돌리던 것
(64~75ms · 합계 373초) → 파일별 파싱 결과를 (mtime_ns, size) 키로 캐시.

계약: 캐시를 쓴 결과 == 캐시 없이 읽은 결과 (늘어남·같은 크기 수정·시간 경과로 24h 창 이동·해소 표시·캐시 손상).
  바뀌지 않은 로그는 다시 읽지 않는다.
"""
import importlib.util
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

PROMPT_DIR = Path(__file__).resolve().parents[2] / "hooks" / "prompt"


@pytest.fixture
def sle():
    if str(PROMPT_DIR) not in sys.path:
        sys.path.insert(0, str(PROMPT_DIR))
    sp = importlib.util.spec_from_file_location("sle_r3_test", PROMPT_DIR / "surface_log_errors.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def _ts(sec_ago: float) -> str:
    return datetime.fromtimestamp(time.time() - sec_ago).strftime("%Y-%m-%d %H:%M:%S")


def _both(sle, d, cache):
    a = sle._scan(str(d), str(cache))
    b = sle._scan(str(d))
    assert a == b
    return a


def test_cache_matches_uncached_through_changes(sle, tmp_path, monkeypatch):
    d = tmp_path / "logs"
    d.mkdir()
    cache = tmp_path / "state" / "cache.json"
    a = d / "a.log"
    a.write_text(f"[{_ts(100)}] [ERROR] 큐 저장 작업 실패 — x\n[{_ts(90)}] WARN 느림\n[{_ts(200000)}] [ERROR] 아주 옛날\n",
                 encoding="utf-8")
    (d / "b.log").write_text(f"[{_ts(50)}] Traceback 1\n", encoding="utf-8")
    (d / "bash_commands.log").write_text(f"[{_ts(10)}] ERROR 제외 대상\n", encoding="utf-8")
    r = _both(sle, d, cache)
    assert len(r) == 3 and all("옛날" not in v["sample"] for v in r.values())
    assert cache.is_file()
    with open(a, "a", encoding="utf-8") as f:                       # 늘어남
        f.write(f"[{_ts(5)}] [ERROR] 큐 저장 작업 실패 — x\n")
    assert sum(v["n"] for v in _both(sle, d, cache).values()) == 4
    with open(a, "a", encoding="utf-8") as f:                       # 해소 표시 → 앞선 같은 머리 오류 숨김
        f.write(f"[{_ts(1)}] [RESOLVED] 큐 저장 작업 실패 — 복구\n")
    assert not any("큐 저장 작업 실패" in v["sample"] for v in _both(sle, d, cache).values())
    # 같은 크기 내용 변경 (mtime 만 다름)
    b = d / "b.log"
    b.write_text(f"[{_ts(50)}] Traceback 2\n", encoding="utf-8")
    os.utime(b, ns=(time.time_ns() + 10_000_000_000,) * 2)
    assert any("Traceback 2" in v["sample"] for v in _both(sle, d, cache).values())
    # 시간 경과: 로그는 그대로인데 25시간 뒤 → 모든 오류가 창 밖 (캐시가 옛 판정을 돌려주면 안 됨)
    real = time.time
    monkeypatch.setattr(sle.time, "time", lambda: real() + 25 * 3600)
    for p in d.glob("*.log"):
        os.utime(p, (real() + 25 * 3600,) * 2)                      # 파일 mtime 창 안 · 줄 시각만 창 밖
    assert _both(sle, d, cache) == {}


def test_unchanged_logs_are_not_reread_and_corrupt_cache_recovers(sle, tmp_path, monkeypatch):
    d = tmp_path / "logs"
    d.mkdir()
    cache = tmp_path / "cache.json"
    (d / "a.log").write_text("".join(f"[{_ts(i + 1)}] [ERROR] 오류 {i}\n" for i in range(300)), encoding="utf-8")
    first = sle._scan(str(d), str(cache))
    reads = []
    real = sle._tail_lines
    monkeypatch.setattr(sle, "_tail_lines", lambda p, n: (reads.append(p), real(p, n))[1])
    assert sle._scan(str(d), str(cache)) == first and reads == []    # 변화 없음 = 다시 읽지 않음
    cache.write_text("{깨짐", encoding="utf-8")
    assert sle._scan(str(d), str(cache)) == first and len(reads) == 1  # 손상 = 다시 읽고 복구
