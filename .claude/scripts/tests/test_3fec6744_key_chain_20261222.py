"""R375 3fec6744 (12-22): 웹 관제 key 단계 연결 — 지시 → ACK → 실행 → 검증 → 보고 → 독립 판정 → 완료 (기존 원장·로그만 읽음).
근거 없는 단계 = 미측정/대기(정상으로 꾸미지 않음) · 원장 손상 = UNKNOWN · key 형식 검사 · 화면 문구 비밀값 가림."""
import importlib.util
import json
from pathlib import Path

_P = Path(__file__).resolve().parents[1] / "web-control.py"
K = "0123456789abcdef"


def _m():
    spec = importlib.util.spec_from_file_location("web_control_kc", _P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _root(tmp_path, *, crit=None, done=None, dispatch=None, report=True, verdict=None):
    r = tmp_path / "r"
    (r / ".ai-collab" / "reports").mkdir(parents=True)
    (r / ".ai-collab" / "reviews").mkdir(parents=True)
    (r / ".claude" / "state").mkdir(parents=True)
    st = {"review_items_seen": {K: {"rid": "R9", "prio": "P1", "text": "지시 본문 sk-ant-api03-" + "A" * 40, "first_at": "2026-12-01T00:00:00+00:00"}},
          "review_items_criteria": {K: crit} if crit else {}, "review_items_done": {K: done} if done else {},
          "acked": {".ai-collab/reviews/R9.md": {"blob": "b" * 40, "at": "2026-12-02T00:00:00+00:00"}}}
    (r / ".ai-collab" / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    if dispatch is not None:
        (r / ".claude" / "state" / "dispatch-log.jsonl").write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in dispatch) + "\n", encoding="utf-8")
    if report:
        (r / ".ai-collab" / "reports" / "R9.md").write_text(f"| {K} | P1 | 종결해 주세요 |\n", encoding="utf-8")
    rv = f'{{"request_id":"R9","key":"{K}","verdict":"{verdict}"}}\n' if verdict else "없음\n"
    (r / ".ai-collab" / "reviews" / "R9.md").write_text(rv, encoding="utf-8")
    return r


def _st(out):
    return {s["stage"]: s["state"] for s in out["stages"]}


def test_full_chain_states(tmp_path):
    m = _m()
    r = _root(tmp_path, crit={"a": {"state": "verified"}, "b": {"state": "pending"}},
              dispatch=[{"cid": "R9@" + K, "event": "start"}, {"cid": "R9@" + K, "event": "end", "result": "done", "evidence": "x"},
                        {"cid": "R9@ffffffffffffffff", "event": "start"}], verdict="partial")
    out = m.key_chain(K, r)
    s = _st(out)
    assert s == {"지시": m.DONE, "ACK": m.DONE, "실행": m.DONE, "검증": m.RUN, "보고": m.DONE, "독립 판정": m.RUN, "완료": m.WAIT}
    ex = next(x for x in out["stages"] if x["stage"] == "실행")
    assert ex["events"] == 2                                   # 다른 key 배정은 섞지 않음
    assert "AAAAAAAAAAAAAAAAAAAA" not in json.dumps(out, ensure_ascii=False)   # 비밀값 가림


def test_missing_sources_are_wait_or_unknown_not_done(tmp_path):
    m = _m()
    r = _root(tmp_path, report=False)
    s = _st(m.key_chain(K, r))
    assert s["실행"] == m.UNK and s["검증"] == m.UNK and s["보고"] == m.UNK and s["독립 판정"] == m.WAIT and s["완료"] == m.WAIT


def test_approved_and_done(tmp_path):
    m = _m()
    r = _root(tmp_path, crit={"a": {"state": "verified"}}, done={"at": "x"}, dispatch=[], verdict="approved")
    s = _st(m.key_chain(K, r))
    assert s["검증"] == m.DONE and s["독립 판정"] == m.DONE and s["완료"] == m.DONE and s["실행"] == m.WAIT


def test_bad_key_and_corrupt_state(tmp_path):
    m = _m()
    assert "error" in m.key_chain("../../etc", tmp_path)
    assert "error" in m.key_chain("ABCDEF0123456789", tmp_path)
    r = _root(tmp_path)
    (r / ".ai-collab" / "state.json").write_text("{깨짐", encoding="utf-8")
    assert "UNKNOWN" in m.key_chain(K, r)["error"]
    assert m.key_chain("fedcba9876543210", _root(tmp_path / "x"))["error"] == "원장에 없는 key"


def test_user_accepted_criteria_are_shown_apart(tmp_path):
    """12-29: 사용자 결정으로 닫은 기준이 «미충족» 으로 보여 끝난 key 가 계속 진행 중이던 것 — 닫힘으로 보되 증거 충족과 따로 센다."""
    m = _m()
    got = [s for s in m.key_chain(K, _root(tmp_path, crit={"a": {"state": "verified"}, "b": {"state": "user_accepted"}}))["stages"] if s["stage"] == "검증"][0]
    assert (got["state"], got["detail"], got["user_accepted"]) == (m.DONE, "기준 1/2 충족 · 사용자 결정으로 닫음 1", 1)
    (tmp_path / "p").mkdir()
    got = [s for s in m.key_chain(K, _root(tmp_path / "p", crit={"a": {"state": "pending"}, "b": {"state": "user_accepted"}}))["stages"] if s["stage"] == "검증"][0]
    assert (got["state"], got["user_accepted"]) == (m.RUN, 1)


def test_user_accepted_count_reaches_the_screen_and_text_view(tmp_path, monkeypatch):
    """key 조회 API 에만 있고 화면에는 없던 것 — 화면 자료(_collab)와 표 스크립트, 텍스트 보기를 함께 본다."""
    import importlib.util as ilu
    import json as _json
    from pathlib import Path as _P
    src = _P(__file__).resolve().parents[1] / "web-control.py"
    spec = ilu.spec_from_file_location("wc_screen", src)
    m = ilu.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    (tmp_path / ".ai-collab").mkdir()
    st = {"requests": {"R1": {"answered": {".ai-collab/reviews/R1.md": "b"}, "status": "PARTIAL"}}, "review_items_seen": {"k": {"rid": "R1"}},
          "review_items_criteria": {"k": {"가": {"state": "verified"}, "나": {"state": "user_accepted"}, "다": {"state": "pending"}}}}
    (tmp_path / ".ai-collab" / "state.json").write_text(_json.dumps(st), encoding="utf-8")
    row = m._collab(lambda *a: "")[0]
    page = src.read_text(encoding="utf-8")
    assert (row["criteria"], "사용자 결정으로 닫음 '+esc(String(c.criteria.user))" in page) == ({"met": 1, "user": 1, "total": 3}, True)
