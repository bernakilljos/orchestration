"""R375@87855695 남은 것 (12-25): 제출마다 사례 검색(case_search)을 썼는지 기록이 없어 «검색 활용 여부 UNKNOWN».

고침: save_solution.py search 가 검색마다 사용 기록 한 줄(질의 안 리뷰 key 포함)을 남기고,
review_first_pass_since 가 key 별 «첫 판정 전 사용 / 미사용 / 미연결 기록» 을 센다.
반례: 기록 쓰기 실패 · 반쯤 쓴 줄 · key 없는 질의 · 판정 뒤에 한 검색.
옛 판 역검증: SAVE_SOLUTION_PATH 로 옛 판 파일을 가리킨다.
"""
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("SAVE_SOLUTION_PATH") or (ROOT / ".claude" / "scripts" / "save_solution.py"))


def _load():
    spec = importlib.util.spec_from_file_location("_ss_8785_usage", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_record_writes_one_line_with_keys(tmp_path, monkeypatch):
    ss = _load()
    log = tmp_path / "u.jsonl"
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    assert ss.record_case_usage("abcdef0123456789 승인 게이트 재현", ["M02-3"], [7]) is True
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["keys"] == ["abcdef0123456789"] and rec["cases"] == ["M02-3"] and rec["solutions"] == ["7"]


def test_record_failure_does_not_raise(tmp_path, monkeypatch):
    ss = _load()
    d = tmp_path / "is_dir"
    d.mkdir()
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(d))          # 폴더라서 열 수 없음
    assert ss.record_case_usage("질의 낱말", [], []) is False


def test_load_skips_half_written_lines(tmp_path, monkeypatch):
    ss = _load()
    log = tmp_path / "u.jsonl"
    log.write_text('{"at": "2026-12-25T00:00:00+00:00", "keys": ["aaaaaaaa"]}\n{"at": "2026-12-2\n\n', encoding="utf-8")
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    recs, bad = ss.load_case_usage()
    assert len(recs) == 1 and bad == 1


def _state(root, approvals):
    (root / ".ai-collab").mkdir(parents=True)
    seen = {k: {"rid": "R1", "text": "t"} for k in ("aaaaaaaa11111111", "bbbbbbbb22222222", "cccccccc33333333")}
    (root / ".ai-collab" / "state.json").write_text(json.dumps({"review_items_seen": seen,
                                                                "review_approvals": approvals}), encoding="utf-8")


def test_search_used_counts_only_before_first_verdict(tmp_path, monkeypatch):
    ss = _load()
    root = tmp_path / "repo"
    _state(root, [{"rid": "R1", "key": "aaaaaaaa11111111", "at": "2026-12-25T10:00:00+00:00"},
                  {"rid": "R1", "key": "bbbbbbbb22222222", "at": "2026-12-25T10:00:00+00:00"}])
    log = tmp_path / "u.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in [
        {"at": "2026-12-25T09:00:00+00:00", "keys": ["aaaaaaaa"]},            # a: 판정 전 사용
        {"at": "2026-12-25T11:00:00+00:00", "keys": ["bbbbbbbb22222222"]},    # b: 판정 뒤 = 미사용
        {"at": "2026-12-25T09:30:00+00:00", "keys": []},                      # key 없는 질의 = 미연결
    ]) + "\n{broken\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    r = ss.review_first_pass_since(root, "R1", "2026-12-25T00:00:00+00:00")
    su = r["search_used"]
    assert isinstance(su, dict), r
    assert su["used_before_first_verdict"] == 1 and su["not_used"] == 1, su
    assert su["unlinked_records"] == 1 and su["records"] == 3 and su["bad_lines"] == 1, su
    assert r["decided"] == 2 and r["unobserved"] == 1, r


def test_no_log_keeps_unknown(tmp_path, monkeypatch):
    ss = _load()
    root = tmp_path / "repo"
    _state(root, [{"rid": "R1", "key": "aaaaaaaa11111111", "at": "2026-12-25T10:00:00+00:00"}])
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(tmp_path / "none.jsonl"))
    r = ss.review_first_pass_since(root, "R1", "2026-12-25T00:00:00+00:00")
    assert str(r["search_used"]).startswith("UNKNOWN"), r


def test_half_line_does_not_swallow_next_record(tmp_path, monkeypatch):
    """12-25 설계 검증 U1: 강제 종료로 남은 반쪽 줄 뒤 정상 기록이 같은 줄에 붙어 함께 버려졌다 ((기록 0, 깨짐 1))."""
    ss = _load()
    log = tmp_path / "u.jsonl"
    log.write_text('{"at": "2026-12-25T00:00:00+00:00", "ke', encoding="utf-8")
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    assert ss.record_case_usage("abcdef01 검색", [], []) is True
    recs, bad = ss.load_case_usage()
    assert len(recs) == 1 and bad == 1, (recs, bad)


def test_uppercase_key_recorded(tmp_path, monkeypatch):
    """U2: 대문자 key 를 못 잡았다."""
    ss = _load()
    log = tmp_path / "u.jsonl"
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    ss.record_case_usage("3E89FE64 누출 설계", [], [])
    assert json.loads(log.read_text(encoding="utf-8").splitlines()[0])["keys"] == ["3e89fe64"]


def test_log_trimmed_when_over_limit(tmp_path, monkeypatch):
    """U2: 보존 규칙 없이 무한히 커졌다 → 상한을 넘으면 최근 줄만 (임시 파일 → 이름 바꾸기)."""
    ss = _load()
    log = tmp_path / "u.jsonl"
    monkeypatch.setenv("ORCH_CASE_USAGE_LOG", str(log))
    monkeypatch.setattr(ss, "CASE_USAGE_MAX_BYTES", 2000)
    monkeypatch.setattr(ss, "CASE_USAGE_KEEP_LINES", 3)
    for i in range(40):
        ss.record_case_usage(f"질의 {i}", [], [])
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 40 and json.loads(lines[-1])["q"] == "질의 39"
    assert log.stat().st_size <= 2000 + 400
    assert not list(tmp_path.glob("*.tmp"))


# 12-25 설계 검증 #3·#4 반례 (옛 판 실패 → 새 판 통과)
def test_dv_trim_brings_size_under_limit(tmp_path, monkeypatch):
    """#3 줄인 뒤 크기가 상한 아래 — 기록마다 전체를 다시 쓰지 않는다."""
    ss = _load()
    p = tmp_path / "u.jsonl"
    monkeypatch.setenv(ss.CASE_USAGE_ENV, str(p))
    line = json.dumps({"q": "가" * 80, "cases": ["c%03d" % i for i in range(10)], "session": "x" * 36},
                      ensure_ascii=False) + "\n"
    p.write_text(line * 6000, encoding="utf-8")
    ss.record_case_usage("q", [])
    assert p.stat().st_size <= ss.CASE_USAGE_MAX_BYTES


def test_dv_key_with_korean_particle(tmp_path, monkeypatch):
    """#4 «3e89fe64의» 처럼 조사가 바로 붙어도 key."""
    ss = _load()
    p = tmp_path / "u.jsonl"
    monkeypatch.setenv(ss.CASE_USAGE_ENV, str(p))
    ss.record_case_usage("3e89fe64의 사례 검색", [])
    assert json.loads(p.read_text(encoding="utf-8").splitlines()[-1])["keys"] == ["3e89fe64"]


def test_dv_date_is_not_key(tmp_path, monkeypatch):
    """#4 숫자만(날짜 20261225)은 key 아님."""
    ss = _load()
    p = tmp_path / "u.jsonl"
    monkeypatch.setenv(ss.CASE_USAGE_ENV, str(p))
    ss.record_case_usage("R375 20261225 회귀", [])
    assert json.loads(p.read_text(encoding="utf-8").splitlines()[-1])["keys"] == []
