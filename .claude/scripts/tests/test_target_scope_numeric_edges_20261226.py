"""R1149 반례 c5 (숫자 경계: 기준값 바로 아래·같음·바로 위) — 신고함 읽기 위치·글자 상한, 알림 표식 보존 기한.

- read_reports: 위치 = 파일 끝(새 신고 없음) · 끝+1(파일이 줄었음 = 처음부터) · 끝-1(마지막 줄바꿈 바로 앞) · 마지막 줄 가운데(해시 표지)
- 신고 글자 상한 500: 499·500 은 그대로, 501 은 500 으로
- 알림 표식 7일: 7일-60초는 보존, 7일+60초는 정리
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TS = Path(os.environ.get("TS_PATH") or ROOT / ".claude" / "scripts" / "lib" / "target_scope.py")
BK = Path(os.environ.get("BKFE_PATH") or ROOT / ".claude" / "hooks" / "tool" / "block_kit_file_edit.py")


def _load(name, path, extra=()):
    sys.path[:0] = [str(x) for x in extra]
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ts = _load("ts_num", TS)


def _inbox(tmp_path, lines):
    p = tmp_path.joinpath(*ts.INBOX_REL)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines).encode("utf-8")
    p.write_bytes(data)
    return data


def test_read_position_at_end_below_and_above(tmp_path):
    data = _inbox(tmp_path, [{"at": "t1", "symptom": "첫 신고"}, {"at": "t2", "symptom": "둘째 신고"}])
    n = len(data)
    at_end, _ = ts.read_reports(tmp_path, n)                  # 끝 = 새 신고 없음
    below, _ = ts.read_reports(tmp_path, n - 1)               # 끝-1 = 마지막 줄 가운데 → 완성된 줄 없음
    above, _ = ts.read_reports(tmp_path, n + 1)               # 끝+1 = 파일이 줄었음 → 처음부터 2건
    assert ([len(at_end), len(below), len(above)]) == [0, 0, 2]


def test_read_position_mid_last_line_with_hash_marker(tmp_path):
    """48차 C5: 실제 표지(바이트:해시)로 마지막 줄 가운데에서 읽으면 조각을 신고로 내지 않고 처음부터 다시 읽는다
    (표지 해시가 맞지 않음 = 파일이 바뀐 것으로 봄)."""
    data = _inbox(tmp_path, [{"at": "t1", "symptom": "첫 신고"}, {"at": "t2", "symptom": "둘째 신고"}])
    first_end = data.index(b"\n") + 1
    _, mark = ts.read_reports(tmp_path, 0)               # 끝까지 읽은 표지
    mid = ts._mark(data, len(data) - 3)                  # 마지막 줄 가운데 위치의 정상 표지
    got_mid, _ = ts.read_reports(tmp_path, mid)
    got_end, _ = ts.read_reports(tmp_path, mark)
    assert ([x.get("raw") for x in got_mid], len(got_end), first_end > 0) == ([None] * len(got_mid), 0, True)


def test_symptom_length_cap_499_500_501(tmp_path):
    _inbox(tmp_path, [{"symptom": "가" * 499}, {"symptom": "나" * 500}, {"symptom": "다" * 501}])
    got, _ = ts.read_reports(tmp_path, 0)
    assert [len(x["symptom"]) for x in got] == [499, 500, 500]


class _Ctx:
    def __init__(self, sid):
        self.payload = {"session_id": sid}


def test_notice_keep_boundary(tmp_path, monkeypatch):
    bk = _load("bk_num", BK, (ROOT / ".claude" / "hooks" / "prompt", ROOT / ".claude" / "hooks" / "tool"))
    monkeypatch.setattr(bk, "REPO", str(tmp_path))
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    now = time.time()
    keep = bk.NOTICE_KEEP_SEC
    marks = {"under": now - keep + 60, "over": now - keep - 60}
    for k, t in marks.items():
        p = st / ("target-scope-notice-unknown-" + k)
        p.write_text("1", encoding="utf-8")
        os.utime(p, (t, t))
    assert bk._once(_Ctx("fresh"), "unknown") is True
    left = sorted(p.name.rsplit("-", 1)[1] for p in st.glob("target-scope-notice-*"))
    assert left == ["fresh", "under"]


def test_r51_half_line_then_next_report_keeps_next(tmp_path):
    """51차 #13: 쓰다 죽은 반쪽 끝줄 뒤에 다음 신고가 붙어도 다음 신고는 구조 그대로 읽힌다."""
    p = tmp_path / ".claude" / "state" / "kit-inbox.jsonl"
    p.parent.mkdir(parents=True)
    p.write_bytes(b'{"at":"1","symptom":"ok1"}\n{"at":"2","sym')
    got1, mark = ts.read_reports(tmp_path, 0)
    with open(p, "ab") as f:
        f.write(b'{"at":"3","symptom":"ok3"}\n')
    got2, _ = ts.read_reports(tmp_path, mark)
    assert ([x.get("symptom") for x in got1], got2) == (["ok1"], [{"at": "3", "symptom": "ok3"}])


def test_r51_negative_marker_reads_from_start(tmp_path):
    p = tmp_path / ".claude" / "state" / "kit-inbox.jsonl"
    p.parent.mkdir(parents=True)
    p.write_bytes(b'{"symptom":"a"}\n{"symptom":"b"}\n')
    got, _ = ts.read_reports(tmp_path, "-3")
    assert [x.get("symptom") for x in got] == ["a", "b"]


def test_r52_10_complete_report_missing_newline_then_next_keeps_both(tmp_path):
    """52차 #10: 끝 줄바꿈만 못 쓴 완전한 신고 뒤에 다음 신고가 붙으면 꼬리 1건만 살려 앞 신고를 잃었다."""
    p = tmp_path / ".claude" / "state" / "kit-inbox.jsonl"
    p.parent.mkdir(parents=True)
    p.write_bytes(b'{"at":"1","symptom":"ok1","file":""}{"at":"2","symptom":"ok2","file":""}\n')
    got, _ = ts.read_reports(tmp_path, 0)
    assert [x.get("symptom") for x in got] == ["ok1", "ok2"]
