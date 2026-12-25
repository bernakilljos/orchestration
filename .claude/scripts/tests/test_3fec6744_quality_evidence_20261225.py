"""3fec6744 #15 (12-25): 웹 관제 «품질 근거» — 마지막 회귀 게이트 판정의 근거(시험 수 요약 · 결과 파일 이름)를 그대로 보인다.
요약 없음 = 미측정 (만들어 내지 않음) · 긴 요약은 가림·자르기 정본(_short) 통과 · 결과 파일은 kit 안 상대 경로만."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("wc_3fec_quality", ROOT / ".claude" / "scripts" / "web-control.py")
wc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wc)


def _state(tmp_path, monkeypatch, last):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    if last is not None:
        (st / "regression-gate.json").write_text(json.dumps(last), encoding="utf-8")
    monkeypatch.setattr(wc, "STATE", st)
    monkeypatch.setattr(wc, "ROOT", tmp_path)
    return st


def test_no_result_is_unmeasured(tmp_path, monkeypatch):
    _state(tmp_path, monkeypatch, None)
    g = wc._gate()
    assert g["last_summary"] == wc.UNK and g["last_file"] is None


def test_summary_and_file_shown(tmp_path, monkeypatch):
    _state(tmp_path, monkeypatch, {"status": "preexisting", "tree": "87fd984e06b1aaaa",
                                    "summary": "3 failed, 6253 passed, 21 skipped"})
    g = wc._gate()
    assert g["last_summary"] == "3 failed, 6253 passed, 21 skipped"
    assert g["last_file"] == ".claude/state/regression-gate.87fd984e06b1.json"


def test_missing_summary_not_invented(tmp_path, monkeypatch):
    _state(tmp_path, monkeypatch, {"status": "incomplete_staging", "tree": "cb05dd1cb34c", "summary": None})
    assert wc._gate()["last_summary"] == wc.UNK


def test_long_summary_goes_through_short(tmp_path, monkeypatch):
    _state(tmp_path, monkeypatch, {"status": "pass", "tree": "abc", "summary": "x" * 500})
    assert len(wc._gate()["last_summary"]) <= wc.DESC_MAX + 1


def test_tree_with_path_chars_gives_no_file(tmp_path, monkeypatch):
    _state(tmp_path, monkeypatch, {"status": "pass", "tree": "../../etc", "summary": "1 passed"})
    assert wc._gate()["last_file"] is None
