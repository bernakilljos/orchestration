"""R375 후속 (12-27 33건 · 12-28 11건 실측): 검토 설명의 번호 줄 «1. <이미 있는 key>: 조건» 이 새 검토 항목으로 자동 등록되던 것.
이제 열려 있는 원래 항목에 추가 조건으로 붙고 새 항목은 만들지 않는다. 임시 폴더의 검토 파일로만 확인한다. 각 시험의 기대값은 하나.
역검증: ACR_SRC=<옛 ai-collab-report.py>."""
import importlib.util
import os
from pathlib import Path

import pytest

SRC = Path(os.environ.get("ACR_SRC") or Path(__file__).resolve().parents[1] / "ai-collab-report.py")
SHA = "a" * 40
KEY = "a9a4cd89c1eaf22c"


@pytest.fixture()
def acr(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("acr_dup28", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / "none.json")
    monkeypatch.setattr(m, "_full_commit", lambda c: SHA)
    monkeypatch.setattr(m, "_git", lambda *a, **k: "")
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    return m


def _state(done=(), extra=()):
    seen = {KEY: {"rid": "R375", "prio": "P1", "text": "원래 지시", "first_at": "2026-12-18T00:00:00+00:00", "owner": "claude"}}
    seen.update({k: dict(seen[KEY], rid=r) for k, r in extra})
    return {"review_items_seen": seen, "review_items_done": {k: {} for k in done}}


def _run(m, st, line, record=True):
    (m.ROOT / ".ai-collab" / "reviews" / "R375.md").write_text(
        f'---\nrequest_id: "R375"\nverdict: "changes_requested"\nreviewed_commit: "{SHA}"\n---\n\n## 검토 보충\n\n{line}\n', encoding="utf-8")
    before = set(st["review_items_seen"])
    m._review_queue(st, record=record)
    return len(set(st["review_items_seen"]) - before)


@pytest.mark.parametrize("line", ["1. a9a4cd89: 전후 값으로 보인다.", f"1. {KEY}: 전후 값으로 보인다.", "1. `a9a4cd89`: 전후 값으로 보인다.",
                                  "1. **a9a4cd89**: 전후 값으로 보인다.", "1. a9a4cd89 - 전후 값으로 보인다."])
def test_line_for_open_key_adds_no_item(acr, line):
    assert _run(acr, _state(), line) == 0


def test_condition_text_is_kept_on_original_item(acr):
    st = _state()
    _run(acr, st, "1. a9a4cd89: 전후 값으로 보인다.")
    _run(acr, st, "1. a9a4cd89: 전후 값으로 보인다.")
    assert st["review_items_seen"][KEY].get("addenda") == ["a9a4cd89: 전후 값으로 보인다."]


def test_original_item_stays_open(acr):
    st = _state()
    _run(acr, st, "1. a9a4cd89: 전후 값으로 보인다.")
    assert KEY not in st["review_items_done"]


@pytest.mark.parametrize("line", ["1. 새 지시를 등록한다.", "1. deadbeef: 처음 보는 번호의 지시.", "1. a9a4cd89 와 다른 일을 함께 한다."])
def test_real_new_instruction_is_still_registered(acr, line):
    assert _run(acr, _state(), line) == 1


def test_line_for_closed_key_is_registered(acr):
    """이미 닫힌 항목에 대한 새 지시는 묻히지 않게 새 항목으로 남긴다."""
    assert _run(acr, _state(done=[KEY]), "1. a9a4cd89: 다시 확인한다.") == 1


def test_ambiguous_prefix_is_registered(acr):
    assert _run(acr, _state(extra=[("a9a4cd8900000000", "R375")]), "1. a9a4cd89: 어느 항목인지 모른다.") == 1


def test_key_of_other_request_is_registered(acr):
    st = _state()
    st["review_items_seen"][KEY]["rid"] = "R354"
    assert _run(acr, st, "1. a9a4cd89: 다른 요청의 번호.") == 1


def test_read_only_call_changes_nothing(acr):
    st = _state()
    _run(acr, st, "1. a9a4cd89: 전후 값으로 보인다.", record=False)
    assert "addenda" not in st["review_items_seen"][KEY]
