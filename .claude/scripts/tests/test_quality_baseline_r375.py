"""R375 62차: quality-baseline 측정 결함 — M06 중복 검출(같은 hook 2회 fixture) · M05 요청 단위 중복 제거·usage 누락·잘못된 시각.
격리: 시험용 sqlite(메모리)·tmp 기록 파일만 (운영 sessions.db·로그 미접촉)."""
import importlib.util
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("qb_t", ROOT / ".claude" / "scripts" / "quality-baseline.py")
qb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qb)
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE turns (uuid TEXT, session_id TEXT, ts TEXT, model TEXT, request_id TEXT, input_tokens INT, "
              "output_tokens INT, cache_read INT, cache_create INT, agent_id TEXT)")
    c.execute("CREATE TABLE prompts (session_id TEXT, ts TEXT, source TEXT)")
    c.execute("CREATE TABLE hook_events (ts TEXT, hook_name TEXT, status TEXT)")
    return c


def _ts(h):
    return (NOW - timedelta(hours=h)).isoformat()


def test_m05_dedupes_request_records_and_separates_missing_and_bad_ts():
    c = _db()
    rows = [("u1", "s", _ts(1), "m", "req_REQ00001", 10, 5, 100, 0, None),
            ("u2", "s", _ts(1), "m", "req_REQ00001", 10, 5, 100, 0, None),      # 같은 요청 반복 기록
            ("u3", "s", _ts(2), "m", "req_REQ00002", 1, 1, 1, 1, "agentX"),     # 서브에이전트
            ("u4", "s", _ts(3), "m", "req_REQ00003", None, None, None, None, None),  # usage 누락
            ("u5", "s", "not-a-time", "m", "req_REQ00004", 9, 9, 9, 9, None)]   # 잘못된 시각
    c.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    r = qb.m05(days=7, conn=c, now=NOW)
    assert r["raw_records"] == 4 and r["duplicate_request_records"] == 1 and r["turns"] == 3
    assert r["usage_missing"] == 1 and r["bad_ts_excluded"] == 1 and r["subagent_requests"] == 1
    assert r["totals"]["cache_read"] == 101                              # 중복·누락·잘못된 시각 제외
    assert r["turns_with_zero_usage"] == 0                               # 누락은 0 으로 세지 않음


def _res(tmp_path, rows):
    p = tmp_path / "hook-resource.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return p


def test_m06_detects_same_hook_twice_in_one_dispatch(tmp_path, monkeypatch):
    """62차: 종전 dict 키 비교는 늘 유일 → 같은 hook 2회를 못 잡음 (nodup 늘 1)."""
    monkeypatch.setenv("QUALITY_M06_MIN_CALL_ROWS", "1")
    at = NOW.timestamp() - 60
    rows = [{"at": at, "event": "pre", "total_ms": 100, "cid": "t1",
             "calls": [{"seq": 0, "name": "a", "outcome": "ok"}, {"seq": 1, "name": "a", "outcome": "ok"}]},
            {"at": at, "event": "pre", "total_ms": 100, "cid": "t2",
             "calls": [{"seq": 0, "name": "a", "outcome": "ok"}, {"seq": 1, "name": "b", "outcome": "block"},
                       {"seq": 2, "name": "b[spawn]", "outcome": "ok"}]}]
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["dispatcher_dup_events"] == 1 and r["nodup_ratio"] == 0.5        # 같은 이벤트 안 a 2회 = 중복 · [spawn] 은 제외
    assert r["dispatcher_call_outcomes"] == {"ok": 4, "block": 1}              # 정책 차단과 실행 오류 구분


def test_m06_old_format_or_small_sample_is_unknown(tmp_path, monkeypatch):
    monkeypatch.delenv("QUALITY_M06_MIN_CALL_ROWS", raising=False)
    at = NOW.timestamp() - 60
    rows = [{"at": at, "event": "pre", "total_ms": 100, "hooks": {"a": [1, 1]}}]   # 호출 단위 기록 없음
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["nodup_ratio"] is None and r["score"] == "UNKNOWN"


import pytest  # noqa: E402


@pytest.fixture
def evid(tmp_path, monkeypatch):
    monkeypatch.setattr(qb, "EVID", tmp_path / "evidence")
    monkeypatch.setattr(qb, "_code_state", lambda: {"head": "x"})
    monkeypatch.setattr(qb, "_env", lambda: {})
    monkeypatch.setattr(qb, "_sha", lambda: "x")
    monkeypatch.delenv("QUALITY_RUN_REQUEST", raising=False)
    return tmp_path / "evidence"


def test_63_save_same_second_runs_never_overwrite_and_keep_previous(evid):
    for i in range(5):                                             # 같은 초 안 5회
        qb._save("M01", {"score": i})
    runs = sorted((evid / "R375" / "runs").glob("*-M01.json"))
    assert len(runs) == 5                                          # 실행마다 고유 사본 (초 단위 tag 충돌 덮어쓰기 X)
    assert json.loads((evid / "R375-M01.json").read_text(encoding="utf-8"))["score"] == 4


def test_63_damaged_previous_latest_preserved_bytes(evid):
    (evid).mkdir(parents=True)
    (evid / "R375-M05.json").write_bytes(b"{not json")
    qb._save("M05", {"score": 1})
    kept = list((evid / "R375" / "runs").glob("damaged-M05-prev-*.json"))
    assert kept and kept[0].read_bytes() == b"{not json"           # 손상본도 바이트 그대로 보존


def test_63_other_request_isolated_and_bad_ids_rejected(evid, monkeypatch):
    monkeypatch.setenv("QUALITY_RUN_REQUEST", "R999")
    qb._save("M01", {"score": 7})
    assert (evid / "R999-M01.json").is_file() and not (evid / "R375-M01.json").exists()
    for bad in ("../x", "R1/../../y", "", "R375x"):
        monkeypatch.setenv("QUALITY_RUN_REQUEST", bad)
        with pytest.raises(qb.EvidenceError):
            qb._save("M01", {})
    monkeypatch.setenv("QUALITY_RUN_REQUEST", "R375")
    with pytest.raises(qb.EvidenceError):
        qb._save("../M01", {})


def test_63_preserve_failure_stops_without_overwriting_latest(evid, monkeypatch):
    qb._save("M06", {"score": 1})
    before = (evid / "R375-M06.json").read_bytes()
    (evid / "R375-M06.json").write_bytes(before.replace(b'"score": 1', b'"score": 2'))   # 보존 안 된 새 내용
    real = qb._exclusive_write

    def boom(path, data):
        if "-prev-" in path.name:
            raise OSError("disk full")
        return real(path, data)
    monkeypatch.setattr(qb, "_exclusive_write", boom)
    cur = (evid / "R375-M06.json").read_bytes()
    with pytest.raises(qb.EvidenceError):
        qb._save("M06", {"score": 3})
    assert (evid / "R375-M06.json").read_bytes() == cur            # 최신판 그대로 (덮어쓰기 X)


def test_63_concurrent_saves_all_kept(evid):
    import threading
    errs = []

    def run(i):
        try:
            qb._save("M03", {"score": i})
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ths = [threading.Thread(target=run, args=(i,)) for i in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert errs == []                                              # 동시 실행에도 오류 없음
    assert len(list((evid / "R375" / "runs").glob("*-M03.json"))) == 6
    json.loads((evid / "R375-M03.json").read_text(encoding="utf-8"))   # 최신판 = 완전한 JSON (반쯤 쓴 파일 X)


def test_63_m05_groups_request_and_picks_complete_usage_or_flags_conflict():
    c = _db()
    rows = [("a1", "s", _ts(1), "m", "req_AAAAAAAA1", None, None, None, None, None),   # NULL 먼저
            ("a2", "s", _ts(1), "m", "req_AAAAAAAA1", 3, 4, 50, 0, None),               # 유효 usage 나중
            ("b1", "s", _ts(2), "m", "req_BBBBBBBB2", 1, 1, 10, 0, None),
            ("b2", "s", _ts(2), "m", "req_BBBBBBBB2", 1, 1, 99, 0, None),               # 같은 요청 값 충돌
            ("c1", "s", _ts(3), "m", "req_CCCCCCCC3", 2, None, None, None, None),       # 부분 NULL
            ("d1", "s", (NOW + timedelta(days=1)).isoformat(), "m", "req_DDDDDDDD4", 9, 9, 9, 9, None),  # 미래
            ("e1", "s", _ts(4), "m", "bogus", 1, 1, 1, 1, None)]                       # 형식 아님
    c.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    r = qb.m05(days=7, conn=c, now=NOW)
    assert r["usage_conflict_requests"] == 1 and r["totals_complete"] is False
    assert r["usage_partial_requests"] == 1 and r["future_ts_excluded"] == 1 and r["invalid_request_id_records"] == 1
    assert r["totals"]["cache_read"] == 50 + 1                          # NULL 먼저여도 유효 usage 선택 · 충돌 요청 제외
    rev = _db()                                                         # 순서 뒤집기 = 같은 결과
    rev.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", list(reversed(rows)))
    assert qb.m05(days=7, conn=rev, now=NOW)["totals"] == r["totals"]


def test_63_m06_same_cid_two_rows_is_duplicate_retry_and_pre_post_are_not(tmp_path, monkeypatch):
    monkeypatch.setenv("QUALITY_M06_MIN_CALL_ROWS", "1")
    at = NOW.timestamp() - 60
    one = [{"seq": 0, "name": "a", "outcome": "ok"}]
    rows = [{"at": at, "event": "pre", "total_ms": 1, "cid": "t1", "calls": one},
            {"at": at, "event": "pre", "total_ms": 1, "cid": "t1", "calls": one},      # 같은 도구 호출에 디스패처 2회 = 중복
            {"at": at, "event": "post", "total_ms": 1, "cid": "t1", "calls": one},     # pre/post = 다른 이벤트 (정상)
            {"at": at, "event": "pre", "total_ms": 1, "cid": "t2", "calls": one},      # 다른 도구 호출(재시도) = 정상
            {"at": at, "event": "pre", "total_ms": 1, "cid": "", "calls": one},        # cid 없음 = 미검증
            {"at": at, "event": "pre", "total_ms": 1, "cid": "t3", "calls": []}]       # 빈 calls = 미검증
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["cross_row_dup_events"] == 1 and r["dispatcher_dup_events"] == 1
    assert r["unverified_rows"] == 2 and r["dispatcher_events_with_calls"] == 4


def test_64_previous_bytes_preserved_exactly_including_crlf(evid):
    evid.mkdir(parents=True)
    orig = b'{"a": 1}\r\n{broken\r\n'
    (evid / "R375-M07.json").write_bytes(orig)
    qb._save("M07", {"score": 1})
    kept = list((evid / "R375" / "runs").glob("*-M07-prev-*.json"))
    import hashlib
    assert kept and kept[0].read_bytes() == orig                    # 줄바꿈 변환 없이 원본 그대로
    assert hashlib.sha256(orig).hexdigest()[:12] in kept[0].name


def test_64_partial_write_failure_leaves_no_evidence_file(evid, monkeypatch):
    evid.mkdir(parents=True)
    target = evid / "x.json"
    real_fsync = os.fsync

    def bad_fsync(fd):
        raise OSError("disk error")
    monkeypatch.setattr(os, "fsync", bad_fsync)
    with pytest.raises(OSError):
        qb._exclusive_write(target, b"data")
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert not target.exists()                                      # 부분 파일이 증거 이름으로 남지 않음
    assert not list(evid.glob("*.part"))                            # 임시 파일도 정리


@pytest.mark.skipif(os.name != "nt", reason="Windows 정션 시험")
def test_64_junction_request_dir_rejected(evid, tmp_path, monkeypatch):
    import subprocess
    evid.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(evid / "R777"), str(outside)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("정션 생성 불가")
    monkeypatch.setenv("QUALITY_RUN_REQUEST", "R777")
    with pytest.raises(qb.EvidenceError):
        qb._save("M01", {"score": 1})
    assert not list(outside.rglob("*"))                             # 정션 너머에 아무것도 안 씀


def test_64_m05_totals_complete_false_on_partial_missing_invalid_and_lower_bound():
    c = _db()
    rows = [("a", "s", _ts(1), "m", "req_AAAAAAAA1", 1, 1, 10, 0, None),               # 완전
            ("b", "s", _ts(1), "m", "req_BBBBBBBB2", 5, None, None, None, None),        # 부분 (5 만 있음)
            ("c", "s", _ts(1), "m", "req_CCCCCCCC3", -3, 1, 1, 1, None),                # 음수 = 잘못된 값
            ("d", "s", _ts(1), "m", None, None, None, None, None, None)]                # 누락
    c.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    c.executemany("INSERT INTO prompts VALUES (?,?,?)", [("s", _ts(2), "typed"), ("s", "bad", "typed"),
                                                         ("s", (NOW + timedelta(days=2)).isoformat(), "typed"),
                                                         ("s", (NOW - timedelta(days=30)).isoformat(), "typed")])
    r = qb.m05(days=7, conn=c, now=NOW)
    assert r["totals_complete"] is False
    assert r["totals"]["input_tokens"] == 1                              # 완전 합계 = 완전한 요청만
    assert r["totals_observed_lower_bound"]["input_tokens"] == 6         # 관측 하한 = 부분 값 더함
    assert r["usage_invalid_value_requests"] == 1 and r["usage_missing"] == 1
    assert r["typed_prompts"] == 1                                       # 같은 기간만 (잘못된 시각·미래·기간 밖 제외)


def test_64_m05_partial_conflict_and_tie_order_independent():
    c = _db()
    rows = [("x2", "s", _ts(1), "m", "req_PPPPPPPP1", 5, None, None, None, None),
            ("x1", "s", _ts(1), "m", "req_PPPPPPPP1", 6, None, None, None, None),       # 부분끼리 값 충돌
            ("y2", "s", _ts(1), "m", "req_TTTTTTTT1", 1, 1, 1, 1, None),
            ("y1", "s", _ts(1), "m", "req_TTTTTTTT1", 1, 1, 1, 1, None)]                # 동률 (같은 값)
    c.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    r = qb.m05(days=7, conn=c, now=NOW)
    assert r["usage_conflict_requests"] == 1
    rev = _db()
    rev.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", list(reversed(rows)))
    r2 = qb.m05(days=7, conn=rev, now=NOW)
    assert r2["totals"] == r["totals"] and r2["usage_conflict_requests"] == 1


def test_64_m06_dup_counted_once_per_row_and_score_in_range(tmp_path, monkeypatch):
    """64차: 같은 행에서 행 간·행 내 중복이 겹치면 dup_events 가 두 번 더해져 분모 초과 가능 → 행당 1번."""
    monkeypatch.setenv("QUALITY_M06_MIN_CALL_ROWS", "1")
    at = NOW.timestamp() - 60
    two = [{"seq": 0, "name": "a", "outcome": "ok"}, {"seq": 1, "name": "a", "outcome": "ok"}]
    rows = [{"at": at, "event": "pre", "total_ms": 1, "cid": "t1", "calls": two},
            {"at": at, "event": "pre", "total_ms": 1, "cid": "t1", "calls": two},        # 행 간 + 행 내 동시
            {"at": at, "event": "pre", "total_ms": 1, "hooks": {"a": [1, 1]}}]          # 옛 형식 = 미검증 공개
    r = qb.m06(days=7, conn=_db(), now=NOW, res_path=_res(tmp_path, rows), pre_budget_ms=600)
    assert r["dispatcher_dup_events"] == 2 and r["dispatcher_events_with_calls"] == 2  # 분모 초과 X
    assert 0.0 <= r["nodup_ratio"] <= 1.0
    assert r["unverified_rows"] >= 1                                     # calls 없는 옛 행도 미검증으로 공개
