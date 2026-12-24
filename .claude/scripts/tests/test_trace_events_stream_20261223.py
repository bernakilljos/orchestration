"""12-23 R375 7925b714 부수 발견 → 실측: 매 사용자 프롬프트(ledger_auto_register)·세션 시작(resume-last-24h)이 부르는
trace.events() 가 logs/trace-events.jsonl 전체를 read_text 로 한 번에 읽었다 (실측 35.9MB·60,689줄 → 약 450ms · 메모리 peak 294MB).
→ 줄 단위로 읽고 추적번호 바이트가 든 줄만 해석 (결과 동일). 임시 저장소.
회귀 단계 = core (호출 경로 request-ledger 원장 자동 등록 → trace.events() · sandbox-policy regression_stages 분류 근거)."""
import importlib.util
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def _tm(tmp_path, monkeypatch):
    s = importlib.util.spec_from_file_location("trace_stream_t", SCRIPTS / "lib" / "trace.py")
    tm = importlib.util.module_from_spec(s)
    s.loader.exec_module(tm)
    monkeypatch.setattr(tm, "_root", lambda: tmp_path)
    monkeypatch.setattr(tm, "_db_has_table", lambda db: False)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    return tm, tmp_path / ".claude" / "logs" / "trace-events.jsonl"


def _write(p, rows, extra=b""):
    with open(p, "wb") as f:
        for r in rows:
            f.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
        f.write(extra)


def test_events_does_not_read_whole_file(tmp_path, monkeypatch):
    tm, p = _tm(tmp_path, monkeypatch)
    _write(p, [{"trace_id": "aaa", "ts": 2, "kind": "tool"}, {"trace_id": "bbb", "ts": 1}])
    orig = Path.read_text

    def guard(self, *a, **k):
        if self.name == "trace-events.jsonl":
            raise AssertionError("trace-events.jsonl 전체 read_text 금지 (줄 단위로)")
        return orig(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", guard)
    assert [e["kind"] for e in tm.events("aaa")] == ["tool"]


def test_events_same_result_filtering_and_bad_lines(tmp_path, monkeypatch):
    tm, p = _tm(tmp_path, monkeypatch)
    rows = [{"trace_id": "aaa", "ts": 3, "step": "c"},
            {"trace_id": "zzz", "ts": 1, "note": "mentions aaa in text"},       # 선필터는 걸리나 정확 일치 아님 → 제외
            {"trace_id": "aaa", "ts": 1, "step": "a", "what": "한글 값"},
            {"trace_id": "aaa", "ts": 2, "step": "b"}]
    _write(p, rows, extra=b'{"trace_id": "aaa", broken\n\xff\xfe aaa garbage\n')   # 깨진 JSON·잘못된 UTF-8 = 건너뜀
    ev = tm.events("aaa")
    assert [e["step"] for e in ev] == ["a", "b", "c"]                          # ts 정렬 유지
    assert ev[0]["what"] == "한글 값"
    assert tm.events("nope") == []


def test_events_missing_file(tmp_path, monkeypatch):
    tm, p = _tm(tmp_path, monkeypatch)
    assert tm.events("aaa") == []


def test_lines_containing_chunk_boundaries(tmp_path, monkeypatch):
    """덩어리 경계에 걸친 줄 · 마지막 줄 줄바꿈 없음 · CRLF · 한 줄에 두 번 · 줄 없는 덩어리 — 작은 덩어리로 강제."""
    tm, p = _tm(tmp_path, monkeypatch)
    lines = [b'{"trace_id": "aaa", "ts": 1, "x": "' + b"y" * 50 + b'"}',
             b'{"trace_id": "bbb", "ts": 2}',
             b'{"trace_id": "aaa", "ts": 3, "ref": "aaa"}',   # 한 줄에 두 번 = 1회만
             b'{"trace_id": "aaa", "ts": 4}']
    p.write_bytes(b"\r\n".join(lines[:3]) + b"\r\n" + lines[3])   # CRLF · 마지막 줄 줄바꿈 없음
    want = [ln for ln in lines if b"aaa" in ln]
    for chunk in (1, 7, 16, 64, 1 << 22):
        assert list(tm._lines_containing(p, b"aaa", chunk)) == want, chunk
    assert list(tm._lines_containing(p, b"", 8)) == []
    assert [e["ts"] for e in tm.events("aaa")] == [1, 3, 4]
