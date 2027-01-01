"""R375@4b430013 · R375@d9a7f80d 남은 조건 — 꼬리·증분 읽기 반례 시험 (생산 코드 수정 없음 · tmp_path 만 사용).

대상:
  1. statusline_context._tail_n_lines   (끝에서 거꾸로 N줄)
  2. statusline_context._scan_jsonl     (크기·오프셋 캐시로 늘어난 뒷부분만 읽는 증분 집계)
  3. ai-collab-report._read_timeline    (끝 스냅샷 · 바이트·줄 상한 꼬리 읽기)
결함으로 확인된 반례는 xfail(strict=True) 로 고정한다 (고쳐지면 XPASS 로 실패 → 표시 제거 신호).
"""
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import statusline_context as sc  # noqa: E402

REPL = chr(0xFFFD)


def _load_acr():
    spec = importlib.util.spec_from_file_location("acr_4b43_test", SCRIPTS / "ai-collab-report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- 공통
def rec(i, tokens=10, model="claude-opus-5", ts="2026-12-20T00:00:00Z"):
    return json.dumps({"type": "assistant", "timestamp": ts,
                       "message": {"id": f"m{i}", "model": model,
                                   "usage": {"input_tokens": tokens, "output_tokens": 1,
                                             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}},
                      ensure_ascii=False) + "\n"


@pytest.fixture
def scan(tmp_path, monkeypatch):
    """스캔 캐시를 tmp 로 격리 (운영 state/jsonl-scan-cache.json 을 건드리지 않는다 · atexit 저장도 dirty=False 로 복원)."""
    monkeypatch.setattr(sc, "_SCAN_PATH", str(tmp_path / "cache" / "jsonl-scan-cache.json"))
    monkeypatch.setattr(sc, "_SCAN", {})
    monkeypatch.setattr(sc, "_SCAN_DIRTY", False)
    return tmp_path


def full(path):
    """증분 캐시 없이 처음부터 계산한 기준값 (새 캐시)."""
    saved, saved_dirty = sc._SCAN, sc._SCAN_DIRTY
    sc._SCAN = {}
    try:
        return sc._scan_jsonl(str(path), "claude-opus-5")
    finally:
        sc._SCAN, sc._SCAN_DIRTY = saved, saved_dirty


def inc(path):
    return sc._scan_jsonl(str(path), "claude-opus-5")


# =========================================================================== 1. _tail_n_lines
def _ref_tail(path, n):
    with open(path, encoding="utf-8", errors="replace", newline=None) as f:
        return f.readlines()[-n:]


@pytest.mark.parametrize("data", [
    b"",                                           # 빈 파일
    b"a\nb\nc\n",
    b"a\nb\nc",                                    # 마지막 줄 개행 없음 (부분 줄)
    b"a\r\nb\r\nc\r\n",                            # CRLF
    "가나다\n라마바\n사아자".encode("utf-8"),        # 다바이트
    b"\n\n\n",                                     # 빈 줄만
])
@pytest.mark.parametrize("n", [1, 2, 5, 500])
def test_tail_matches_readlines(tmp_path, data, n):
    p = tmp_path / "t.log"
    p.write_bytes(data)
    assert sc._tail_n_lines(str(p), n) == _ref_tail(p, n)


@pytest.mark.parametrize("chunk", [1, 2, 3, 4, 5, 7])
def test_tail_multibyte_split_at_chunk_boundary(tmp_path, chunk):
    """UTF-8 3바이트 문자가 청크 경계에서 잘려도 (버퍼는 앞에 이어 붙이므로) 글자 손상·누락 0."""
    p = tmp_path / "t.log"
    lines = [f"줄{i}-가나다라마\n" for i in range(40)]
    p.write_bytes("".join(lines).encode("utf-8"))
    got = sc._tail_n_lines(str(p), 7, chunk=chunk)
    assert got == lines[-7:]
    assert not any(REPL in s for s in got)


def test_tail_truncate_then_read(tmp_path):
    """파일이 작아진 뒤 다시 읽어도 (상태 없는 함수) 현재 내용 그대로."""
    p = tmp_path / "t.log"
    p.write_text("".join(f"old{i}\n" for i in range(1000)), encoding="utf-8")
    assert sc._tail_n_lines(str(p), 3)[-1] == "old999\n"
    p.write_text("new0\nnew1\n", encoding="utf-8")
    assert sc._tail_n_lines(str(p), 3) == ["new0\n", "new1\n"]


def test_tail_replace_and_rename(tmp_path):
    p = tmp_path / "t.log"
    p.write_text("a\nb\n", encoding="utf-8")
    os.replace(p, tmp_path / "t.log.1")
    p.write_text("x\ny\nz\n", encoding="utf-8")
    assert sc._tail_n_lines(str(p), 2) == ["y\n", "z\n"]


def test_tail_line_count_at_chunk_and_n_boundaries(tmp_path):
    """청크 경계·n 경계에서 줄 수가 모자라지 않는다."""
    p = tmp_path / "t.log"
    lines = [f"{i}\n" for i in range(100)]
    p.write_text("".join(lines), encoding="utf-8")
    for chunk in (1, 3, 16):
        for n in (1, 10, 99, 100, 101):
            assert sc._tail_n_lines(str(p), n, chunk=chunk) == lines[-n:]


def test_tail_while_other_process_appends(tmp_path):
    """다른 프로세스가 append 하는 동안 읽어도 «완결된 앞 줄 + 마지막 줄(부분 가능)» — 줄 중간 손상·예외 0."""
    p = tmp_path / "t.log"
    p.write_text("seed\n", encoding="utf-8")
    code = textwrap.dedent("""
        import sys
        with open(sys.argv[1], 'ab') as f:
            for i in range(300):
                f.write(('line-%04d-가나다\\n' % i).encode('utf-8')); f.flush()
    """)
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(p)])
    try:
        while proc.poll() is None:
            got = sc._tail_n_lines(str(p), 5, chunk=16)
            for s in got[:-1]:
                assert s.endswith("\n")
                assert s == "seed\n" or (s.startswith("line-") and "가나다" in s)
    finally:
        proc.wait(timeout=60)
    assert sc._tail_n_lines(str(p), 1) == ["line-0299-가나다\n"]


def test_tail_lone_cr_lines(tmp_path):
    """개행 없는 '\\r' 단독 줄바꿈 — 종료 조건이 b"\\n" 만 세므로 n 줄 확보 여부 확인 (결과는 readlines 와 같아야)."""
    p = tmp_path / "t.log"
    p.write_bytes(b"".join(f"r{i}\r".encode() for i in range(50)))
    assert sc._tail_n_lines(str(p), 3, chunk=4) == _ref_tail(p, 3)


# =========================================================================== 2. _scan_jsonl
def test_scan_incremental_equals_full_on_append(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    inc(p)
    with open(p, "a", encoding="utf-8") as f:
        f.write(rec(3, 30))
    assert inc(p) == full(p)
    with open(p, "a", encoding="utf-8") as f:
        f.write(rec(4, 40) + rec(5, 50))
    assert inc(p) == full(p)


def test_scan_no_duplicate_when_unchanged(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    a = inc(p)
    assert inc(p) == a == inc(p)


def test_scan_partial_last_line_counted_once(scan):
    """개행 없는 부분 줄은 보류 → 완성되면 정확히 1번 (중복·누락 0)."""
    p = scan / "s.jsonl"
    whole = rec(2, 20)
    p.write_text(rec(1), encoding="utf-8")
    inc(p)
    with open(p, "ab") as f:
        f.write(whole.encode()[:25])               # 부분 줄
    assert inc(p)[1] == 10                          # 부분 줄은 아직 안 셈
    with open(p, "ab") as f:
        f.write(whole.encode()[25:])
    assert inc(p) == full(p)
    assert inc(p)[1] == 30


def test_scan_multibyte_split_at_read_boundary(scan):
    """다바이트 문자 중간까지만 쓰여 있다가 이어 쓰기 — 개행 기준으로 자르므로 손상 없이 1번."""
    p = scan / "s.jsonl"
    raw_kor = json.dumps({"type": "assistant", "timestamp": "2026-12-20", "note": "가나다라",
                          "message": {"id": "k1", "model": "claude-opus-5",
                                      "usage": {"input_tokens": 5}}}, ensure_ascii=False).encode("utf-8") + b"\n"
    cut = raw_kor.index("나".encode("utf-8")) + 1   # 3바이트 문자 중간
    p.write_bytes(rec(1, 7).encode("utf-8"))
    inc(p)
    with open(p, "ab") as f:
        f.write(raw_kor[:cut])
    inc(p)
    with open(p, "ab") as f:
        f.write(raw_kor[cut:])
    assert inc(p) == full(p)
    assert inc(p)[1] == 12


def test_scan_empty_file(scan):
    p = scan / "s.jsonl"
    p.write_bytes(b"")
    assert inc(p) == (0.0, 0, 0, 0)
    with open(p, "a", encoding="utf-8") as f:
        f.write(rec(1))
    assert inc(p) == full(p)


def test_scan_missing_file(scan):
    assert inc(scan / "nope.jsonl") == (0.0, 0, 0, 0)


def test_scan_truncate_restarts(scan):
    """크기 감소 = 처음부터 다시: 옛 id 가 남지 않는다."""
    p = scan / "s.jsonl"
    p.write_text("".join(rec(i, 10) for i in range(1, 8)), encoding="utf-8")
    assert inc(p)[1] == 70
    p.write_text(rec(100, 3), encoding="utf-8")
    assert inc(p) == full(p)
    assert inc(p)[1] == 3


def test_scan_truncate_to_zero_then_regrow_smaller(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2) + rec(3), encoding="utf-8")
    inc(p)
    p.write_bytes(b"")
    assert inc(p) == (0.0, 0, 0, 0)
    p.write_text(rec(9, 4), encoding="utf-8")
    assert inc(p) == full(p)


# R375 4b430013·d9a7f80d 12-20 수정 완료 — 종전 xfail(strict) 사유: "결함: 같은 크기로 내용 교체 시 size 만 비교 → 캐시(옛 내용) 그대로 반환 "                                        "(statusline_context.py:1172-1174 · mtime·앞부분 지문 없음)"
def test_scan_same_size_replace_detected(scan):
    p = scan / "s.jsonl"
    a, b = rec(1, 11), rec(2, 22)
    assert len(a) == len(b)
    p.write_text(a, encoding="utf-8")
    assert inc(p)[1] == 11
    p.write_text(b, encoding="utf-8")
    assert inc(p)[1] == 22


# R375 4b430013·d9a7f80d 12-20 수정 완료 — 종전 xfail(strict) 사유: "결함: 파일이 교체(rename·재생성)돼 이전보다 커지면 size 감소 판정에 안 걸려 "                                        "옛 off 부터 읽음 → 새 파일 앞부분 누락 (statusline_context.py:1172·1177)"
def test_scan_rename_then_new_larger_file(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1, 10) + rec(2, 10), encoding="utf-8")
    inc(p)
    os.replace(p, scan / "s.jsonl.old")
    p.write_text("".join(rec(i, 5) for i in range(10, 20)), encoding="utf-8")   # 더 큰 새 파일
    assert inc(p) == full(p)


# R375 4b430013·d9a7f80d 12-20 수정 완료 — 종전 xfail(strict) 사유: "결함: 렌더 사이에 truncate 후 옛 크기보다 크게 다시 자라면 감지 못 함 "                                        "(같은 원인 · statusline_context.py:1172)"
def test_scan_truncate_regrow_past_old_size_between_renders(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1, 10) + rec(2, 10), encoding="utf-8")
    inc(p)
    p.write_text("".join(rec(i, 3) for i in range(50, 60)), encoding="utf-8")
    assert inc(p) == full(p)


def test_scan_corrupt_cache_file_rebuilds(scan):
    """캐시 파일이 깨진 JSON → 빈 캐시로 시작해 전체 재읽기 (결과 동일)."""
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    cache = Path(sc._SCAN_PATH)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(b'{"broken": [1, 2,')
    sc._SCAN = None                                  # 디스크에서 다시 로드
    assert inc(p) == full(p)


def test_scan_roundtrip_through_saved_cache(scan):
    """저장 → 재로드 → 이어 읽기 = 전체 재계산 (중복 0)."""
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    inc(p)
    sc._scan_save()
    assert Path(sc._SCAN_PATH).exists()
    sc._SCAN = None
    sc._SCAN_DIRTY = False
    with open(p, "a", encoding="utf-8") as f:
        f.write(rec(3))
    assert inc(p) == full(p)


# R375 4b430013·d9a7f80d 12-20 수정 완료 — 종전 xfail(strict) 사유: "결함: 캐시 항목 구조 손상(off 누락 등)이면 예외를 삼키고 (0,0,0,0) 반환 — "                                        "안전 재구축 아님 (statusline_context.py:1175-1202)"
def test_scan_corrupt_cache_entry_shape_rebuilds(scan):
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    key = os.path.abspath(str(p)) + "|claude-opus-5|v3"
    sc._SCAN = {key: {"size": 1}}                      # off·ids 없음
    assert inc(p) == full(p)


def _mid_edit_outside_windows(p):
    """지문 다섯 창(앞·1/4·1/2·3/4·끝 4KB) 어디에도 걸리지 않는 레코드 하나를 같은 길이로 바꾼 뒤 1줄 이어 쓴다."""
    import time as _t
    lines = [rec(i, 10) for i in range(1, 301)]
    p.write_text("".join(lines), encoding="utf-8")
    inc(p)
    off = p.stat().st_size
    wins = [(s, s + sc._SCAN_HEAD) for s in {0, off // 4, off // 2, (off * 3) // 4, max(0, off - sc._SCAN_HEAD)}]
    pos, target = 0, None
    for i, ln in enumerate(lines):
        b = len(ln.encode("utf-8"))
        if all(pos + b <= s or pos >= e for s, e in wins):
            target = i
            break
        pos += b
    assert target is not None
    new = rec(target + 1, 99)
    assert len(new) == len(lines[target])
    lines[target] = new
    _t.sleep(0.05)                               # 전체 읽기 시각보다 뒤의 수정 시각
    p.write_text("".join(lines) + rec(999, 10), encoding="utf-8")


def test_scan_mid_edit_outside_windows_is_known_limit_within_period(scan, monkeypatch):
    """반례 고정: 주기 안에서는 창 밖 중간 수정을 증분이 못 잡는다 (append-only 계약 밖 · 검토 지적 그대로 재현)."""
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "86400")
    p = scan / "s.jsonl"
    _mid_edit_outside_windows(p)
    assert inc(p) != full(p)


def test_scan_mid_edit_outside_windows_rebuilt_after_period(scan, monkeypatch):
    """안전 재구축: 마지막 전체 읽기 뒤 바뀐 파일은 주기가 지나면 처음부터 다시 읽어 전체 계산과 같아진다."""
    import time as _t
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "86400")
    p = scan / "s.jsonl"
    _mid_edit_outside_windows(p)
    assert inc(p) != full(p)                     # 주기 안 = 틀린 값 (위 반례)
    ent = next(iter(sc._SCAN.values()))
    ent["seen"] = os.stat(p).st_mtime_ns + 3_000_000_000   # 실제 렌더처럼 수정 2초+ 뒤 확인 (mtime 같은 값 보정 장치 배제)
    assert inc(p) != full(p)                     # 변경 없는 렌더도 주기 안이면 틀린 값 그대로
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "0.01")
    _t.sleep(0.05)
    assert inc(p) == full(p)                     # 주기 지남 + 전체 읽기 뒤 수정 = 재구축


def test_scan_full_due_skips_unchanged_file(scan, monkeypatch):
    """바뀌지 않은 파일(끝난 세션)은 주기가 지나도 다시 읽지 않는다 (비용 상한)."""
    import time as _t
    p = scan / "s.jsonl"
    p.write_text(rec(1) + rec(2), encoding="utf-8")
    _t.sleep(0.05)
    inc(p)
    ent = next(iter(sc._SCAN.values()))
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", "0.01")
    _t.sleep(0.05)
    assert sc._scan_full_due(os.stat(p), ent, _t.time_ns()) is False


@pytest.mark.parametrize("val,exp", [("", 1800.0), ("abc", 1800.0), ("0", 1800.0), ("-5", 1800.0), ("60", 60.0)])
def test_scan_full_sec_env(monkeypatch, val, exp):
    monkeypatch.setenv("ORCH_SCAN_FULL_SEC", val)
    assert sc._scan_full_sec() == exp


def test_scan_full_due_old_entry_without_stamp(scan):
    """full 기록이 없는 옛 캐시 항목 = 한 번 전체 재검증."""
    p = scan / "s.jsonl"
    p.write_text(rec(1), encoding="utf-8")
    assert sc._scan_full_due(os.stat(p), {"size": 1, "off": 1, "ids": {}}, 0) is True


def test_scan_concurrent_append_by_other_process(scan):
    """다른 프로세스가 append 하는 동안 반복 증분 읽기 → 끝난 뒤 전체 재계산과 같고 중복 0."""
    p = scan / "s.jsonl"
    p.write_text("", encoding="utf-8")
    code = textwrap.dedent("""
        import sys, json
        with open(sys.argv[1], 'ab') as f:
            for i in range(400):
                r = {"type":"assistant","timestamp":"2026-12-20","message":{"id":"c%d" % i,"model":"claude-opus-5",
                     "usage":{"input_tokens":1}}, "pad":"가나다" * (i % 7)}
                f.write((json.dumps(r, ensure_ascii=False) + "\\n").encode("utf-8")); f.flush()
    """)
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(p)])
    try:
        last = 0
        while proc.poll() is None:
            cur = inc(p)[1]
            assert last <= cur <= 400                # 감소·초과(중복) 없음
            last = cur
    finally:
        proc.wait(timeout=60)
    assert inc(p)[1] == 400 == full(p)[1]


def test_scan_missing_id_records_not_duplicated_on_reread(scan):
    """id 없는 줄은 오프셋 기반 키 — 증분 읽기에서 한 번씩만."""
    p = scan / "s.jsonl"
    line = json.dumps({"type": "assistant", "timestamp": "2026-12-20",
                       "message": {"model": "claude-opus-5", "usage": {"input_tokens": 2}}}) + "\n"
    p.write_text(line * 3, encoding="utf-8")
    assert inc(p)[1] == 6
    with open(p, "a", encoding="utf-8") as f:
        f.write(line * 2)
    assert inc(p)[1] == 10 == full(p)[1]


def test_reverse_check_scan_truncate_restart_condition_matters(scan):
    """역검증: 소스 사본에서 크기 감소 재시작 조건을 제거 → 같은 truncate 시나리오가 틀린 값이 되어야 (시험 민감도)."""
    src = inspect.getsource(sc._scan_jsonl)
    needle = 'if not _scan_entry_ok(ent) or ent["size"] > size or not _scan_same_file(jsonl_path, st, ent):'
    assert needle in src
    ns = dict(sc.__dict__)
    exec(compile(src.replace(needle, "if not ent:"), "broken_scan", "exec"), ns)
    broken = ns["_scan_jsonl"]

    p = scan / "s.jsonl"
    p.write_text("".join(rec(i, 10) for i in range(1, 8)), encoding="utf-8")
    broken(str(p), "claude-opus-5")
    p.write_text(rec(100, 3), encoding="utf-8")
    assert broken(str(p), "claude-opus-5")[1] != 3      # 깨지면 옛 id 가 남아 틀림

    sc._SCAN = {}                                        # 원본은 같은 시나리오에서 3
    p.write_text("".join(rec(i, 10) for i in range(1, 8)), encoding="utf-8")
    inc(p)
    p.write_text(rec(100, 3), encoding="utf-8")
    assert inc(p)[1] == 3


# =========================================================================== 3. _read_timeline
@pytest.fixture
def tl(tmp_path, monkeypatch):
    acr = _load_acr()
    path = tmp_path / "ai-collab-timeline.jsonl"
    monkeypatch.setattr(acr, "_timeline_path", lambda: path)
    return acr, path


def trow(i):
    return json.dumps({"i": i, "t": "가나다"}, ensure_ascii=False) + "\n"


def test_timeline_empty_and_missing(tl):
    acr, path = tl
    assert acr._read_timeline()[0] == []           # 없는 파일
    path.write_bytes(b"")
    rows, info = acr._read_timeline()
    assert rows == [] and info["bad"] == 0 and not info["truncated"]


def test_timeline_all_rows_when_small(tl):
    acr, path = tl
    path.write_text("".join(trow(i) for i in range(20)), encoding="utf-8")
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == list(range(20))
    assert info["bad"] == 0 and not info["truncated"]


def test_timeline_last_line_without_newline_complete_json_is_read(tl):
    acr, path = tl
    path.write_bytes((trow(1) + trow(2)).encode("utf-8") + trow(3).rstrip("\n").encode("utf-8"))
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == [1, 2, 3] and info["bad"] == 0


def test_timeline_partial_last_line_counted_bad_not_row(tl):
    """append 도중 잘린 마지막 줄 → 행으로 세지 않고 bad 1 (누락 숨김 X)."""
    acr, path = tl
    path.write_bytes((trow(1) + trow(2)).encode("utf-8") + trow(3).encode("utf-8")[:9])
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == [1, 2] and info["bad"] == 1


def test_timeline_tail_window_drops_first_partial_and_never_splits_multibyte(tl):
    """바이트 상한(최소 1024)으로 앞이 잘려도 첫 조각 줄은 버리고 나머지는 연속 · 다바이트 중간 경계 포함."""
    acr, path = tl
    n = 400
    path.write_text("".join(trow(i) for i in range(n)), encoding="utf-8")
    for mb in (1024, 1025, 1031, 2047):
        rows, info = acr._read_timeline(max_bytes=mb)
        ids = [r["i"] for r in rows]
        assert info["truncated"] and info["first_line_dropped"]
        assert ids == list(range(n - len(ids), n)), mb      # 꼬리 연속 · 중복·구멍 0
        assert info["bad"] == 0, mb


def test_timeline_long_line_is_bad_and_neighbours_survive(tl):
    acr, path = tl
    long = json.dumps({"x": "a" * (acr._TL_MAX_LINE + 10)}) + "\n"
    path.write_text(trow(1) + long + trow(2), encoding="utf-8")
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == [1, 2] and info["bad"] == 1


def test_timeline_max_lines_cap(tl):
    acr, path = tl
    path.write_text("".join(trow(i) for i in range(50)), encoding="utf-8")
    rows, info = acr._read_timeline(max_lines=10)
    assert len(rows) == 10 and info["lines_capped"]


def test_timeline_truncate_between_calls_is_stateless(tl):
    acr, path = tl
    path.write_text("".join(trow(i) for i in range(100)), encoding="utf-8")
    assert len(acr._read_timeline()[0]) == 100
    path.write_text(trow(7), encoding="utf-8")
    assert [r["i"] for r in acr._read_timeline()[0]] == [7]


def test_timeline_replace_same_size_reflects_new_content(tl):
    acr, path = tl
    a, b = trow(1), trow(2)
    assert len(a) == len(b)
    path.write_text(a, encoding="utf-8")
    assert acr._read_timeline()[0][0]["i"] == 1
    path.write_text(b, encoding="utf-8")
    assert acr._read_timeline()[0][0]["i"] == 2


def test_timeline_rename_then_new_file(tl):
    acr, path = tl
    path.write_text(trow(1) + trow(2), encoding="utf-8")
    os.replace(path, path.with_suffix(".old"))
    path.write_text(trow(9), encoding="utf-8")
    assert [r["i"] for r in acr._read_timeline()[0]] == [9]


def test_timeline_invalid_utf8_row_counted_bad(tl):
    acr, path = tl
    path.write_bytes(trow(1).encode() + b'{"i": 2, "t": "\xff\xfe"}\n' + trow(3).encode())
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == [1, 3] and info["bad"] == 1


def test_timeline_concurrent_append_snapshot_no_dup_no_gap(tl):
    """다른 프로세스가 append 하는 동안 읽기 — 행은 항상 0..k 연속 (중복·구멍 0) · 마지막 부분 줄만 bad."""
    acr, path = tl
    path.write_text("", encoding="utf-8")
    code = textwrap.dedent("""
        import sys, json
        with open(sys.argv[1], 'ab') as f:
            for i in range(500):
                f.write((json.dumps({"i": i, "t": "가나다"}, ensure_ascii=False) + "\\n").encode("utf-8")); f.flush()
    """)
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(path)])
    try:
        while proc.poll() is None:
            rows, info = acr._read_timeline()
            ids = [r["i"] for r in rows]
            assert ids == list(range(len(ids)))
            assert info["bad"] <= 1
    finally:
        proc.wait(timeout=60)
    rows, info = acr._read_timeline()
    assert [r["i"] for r in rows] == list(range(500)) and info["bad"] == 0


def test_reverse_check_timeline_first_line_drop_matters(tl):
    """역검증: 첫 조각 버림 분기를 끄면 잘린 조각이 bad 로 남아 «bad == 0» 계약이 깨진다."""
    acr, path = tl
    src = inspect.getsource(acr._read_timeline)
    needle = "if start > 0:"
    assert needle in src
    ns = dict(acr.__dict__)
    exec(compile(src.replace(needle, "if False:"), "broken_tl", "exec"), ns)
    path.write_text("".join(trow(i) for i in range(400)), encoding="utf-8")
    assert ns["_read_timeline"](max_bytes=1031)[1]["bad"] >= 1
    assert acr._read_timeline(max_bytes=1031)[1]["bad"] == 0


# =========================================================================== d9a7f80d 검토 반례 (12-20 · 앞 4KB 같음)
def _big(n0, n1, tokens=10):
    return "".join(rec(i, tokens) for i in range(n0, n1))


def test_d9a7_middle_edit_with_same_head_then_append(scan):
    """앞 4KB 는 그대로 두고 1/2 지점 기록을 고친 뒤 이어 쓰면 → 처음부터 다시 (옛 오프셋 신뢰 X)."""
    p = scan / "s.jsonl"
    body = _big(0, 200)
    p.write_bytes(body.encode("utf-8"))
    inc(p)
    lines = body.splitlines(keepends=True)
    lines[100] = rec(100, 99)                       # 같은 글자 수 ("10" → "99") · 앞 4KB 밖
    p.write_bytes(("".join(lines) + rec(500, 7)).encode("utf-8"))
    assert inc(p) == full(p)


def test_d9a7_truncate_keep_head_regrow_past_old_size(scan):
    """앞 4KB 를 남기고 잘린 뒤 다른 내용으로 옛 크기보다 커지면 → 처음부터 다시 (끝 창 지문 불일치)."""
    p = scan / "s.jsonl"
    p.write_bytes(_big(0, 120).encode("utf-8"))
    inc(p)
    head = _big(0, 30)                              # 앞부분은 같은 바이트
    p.write_bytes((head + _big(1000, 1200, tokens=55)).encode("utf-8"))
    assert inc(p) == full(p)


def test_d9a7_reverse_check_head_only_fingerprint_misses(scan, monkeypatch):
    """역검증 — 지문을 종전처럼 앞 4KB 만 보면 위 반례가 실제로 틀린다 (반례가 의미 있음을 증명)."""
    import hashlib

    def head_only(path, off):
        with open(path, "rb") as f:
            return hashlib.sha1(f.read(min(off, sc._SCAN_HEAD))).hexdigest()
    monkeypatch.setattr(sc, "_scan_head", head_only)
    p = scan / "s.jsonl"
    p.write_bytes(_big(0, 120).encode("utf-8"))
    inc(p)
    p.write_bytes((_big(0, 30) + _big(1000, 1200, tokens=55)).encode("utf-8"))
    assert inc(p) != full(p)


# ── 2027-01-01: 게이트가 메모리 부족으로 두 번 끊긴 날, 상태줄 렌더 1회가 1,153MB 를 썼다 ──
def _sl_fresh():
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "statusline_context.py"
    sp = importlib.util.spec_from_file_location("sl_mem_20270101", p)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def test_busy_cache_file_is_not_treated_as_empty(tmp_path, monkeypatch):
    """다른 렌더가 바꿔 쓰는 순간의 열기 실패 1회를 «캐시 없음» 으로 보면 모든 기록을 처음부터 다시 읽는다."""
    import builtins
    m = _sl_fresh()
    c = tmp_path / "scan.json"
    c.write_text('{"k": {"size": 1}}', encoding="utf-8")
    monkeypatch.setattr(m, "_SCAN_PATH", str(c))
    monkeypatch.setattr(m, "_SCAN", None)
    real, left = builtins.open, [1]

    def busy(f, *a, **k):
        if str(f) == str(c) and left[0]:
            left[0] -= 1
            raise PermissionError(13, "busy")
        return real(f, *a, **k)
    monkeypatch.setattr(builtins, "open", busy)
    assert m._scan_load() == {"k": {"size": 1}}


def test_large_record_is_not_loaded_whole(tmp_path, monkeypatch):
    """큰 기록을 통째로 올리지 않는다 — 읽는 동안 파이썬 할당 최대값이 파일 크기의 절반보다 작다."""
    import json
    import tracemalloc
    m = _sl_fresh()
    f = tmp_path / "big.jsonl"
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        for i in range(2000):
            fh.write(json.dumps({"type": "user", "p": "x" * 8000}) + "\n")
        fh.write(json.dumps({"type": "assistant", "message": {"id": "a", "model": "claude-opus-5-5", "usage": {"input_tokens": 3}}}) + "\n")
        fh.write('{"type":"assistant","message":{"id":"half"')
    monkeypatch.setattr(m, "_SCAN_PATH", str(tmp_path / "scan.json"))
    monkeypatch.setattr(m, "_SCAN", {})
    tracemalloc.start()
    try:
        got = m._scan_jsonl(str(f))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    m._SCAN_DIRTY = False
    assert got[1] == 3 and peak < f.stat().st_size / 2, (got, peak, f.stat().st_size)


def test_line_appended_while_reading_waits_for_next_scan(tmp_path, monkeypatch):
    """읽는 도중 덧붙은 줄까지 세면 off > size 로 저장돼 다음 렌더가 항목을 손상으로 보고 전체를 다시 읽는다."""
    m = _sl_fresh()
    f = tmp_path / "grow.jsonl"
    f.write_text("".join(rec(i) for i in range(2000)), encoding="utf-8", newline="\n")
    monkeypatch.setattr(m, "_SCAN_PATH", str(tmp_path / "scan.json"))
    monkeypatch.setattr(m, "_SCAN", {})
    real, left = m.pick_rate, [1]

    def grow(model):
        if left[0]:
            left[0] -= 1
            with open(f, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(rec(99999))
        return real(model)
    monkeypatch.setattr(m, "pick_rate", grow)
    m._scan_jsonl(str(f))
    ent = next(iter(m._SCAN.values()))
    ok = m._scan_entry_ok(ent)
    total = m._scan_jsonl(str(f))[1]
    m._SCAN_DIRTY = False
    assert ok and total == 20010, (ent["off"], ent["size"], total)


@pytest.mark.parametrize("fails", [1, 999])
def test_busy_cost_ledger_is_not_overwritten(tmp_path, monkeypatch, fails):
    """장부 열기 실패(1회 · 계속)를 «장부 없음» 으로 보면 대화 기록이 지워진 날의 비용이 영영 사라진다."""
    import builtins
    m = _sl_fresh()
    proj = tmp_path / "proj"
    proj.mkdir()
    led = tmp_path / "cost-daily.json"
    led.write_text(json.dumps({"v": 1, "project": "proj", "days": {"2026-05-01": 100.0}}), encoding="utf-8")
    (proj / "a.jsonl").write_text(json.dumps({
        "type": "assistant", "timestamp": "2026-12-01T01:00:00Z",
        "message": {"id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 1000000, "output_tokens": 0}}}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr(m, "cwd_to_proj_dir", lambda cwd: str(proj))
    monkeypatch.setattr(m, "_COST_DAILY_PATH", str(led))
    monkeypatch.setattr(m, "_SCAN_PATH", str(tmp_path / "scan.json"))
    monkeypatch.setattr(m, "_SCAN", {})
    real, left = builtins.open, [fails]

    def busy(f, *a, **k):
        if str(f) == str(led) and left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use")
        return real(f, *a, **k)
    monkeypatch.setattr(builtins, "open", busy)
    m._cost_daily_ledger_raw(str(tmp_path), "claude-opus-5-5")
    monkeypatch.setattr(builtins, "open", real)
    assert json.loads(led.read_text(encoding="utf-8"))["days"].get("2026-05-01") == 100.0
