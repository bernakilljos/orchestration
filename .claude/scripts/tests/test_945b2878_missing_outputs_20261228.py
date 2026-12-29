"""R375 945b2878 이관 ①② — 처음 보는 R 번호 원장 주입 · 근거로 적은 outputs/ 산출물 누락 거부.
실제 원장 CLI 를 임시 폴더에서 실행한다 (RL_PATH=<옛 판> 이면 누락 시험이 실패한다). ③ 설치본 단일 흐름은 test_install_continuity_e2e_20261218.py."""
import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import LEDGER_PY, _cli, _reqs  # noqa: E402


def _seed(tmp, rid, **kw):
    p = tmp / ".claude" / "state" / "request-ledger.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"requests": [{"id": rid, "desc": "보고서 작성", "status": "pending", "session_id": "s", **kw}]}, ensure_ascii=False),
                 encoding="utf-8")


def _done(tmp, rid, evidence, *extra):
    return _cli(tmp, LEDGER_PY, "complete", rid, "--verification", "PASS", "--evidence", evidence, *extra).returncode


def _status(tmp, rid):
    return next(r["status"] for r in _reqs(tmp) if r["id"] == rid)


# ① 처음 보는 R 번호 (매번 다른 값 — 특정 번호를 아는 코드로는 통과하지 못한다)
def test_unseen_request_number_is_processed(tmp_path):
    n = random.randint(20_000, 900_000)
    _seed(tmp_path, f"R{n}")
    assert _done(tmp_path, f"R{n}", "임시 폴더 시험 통과") == 0
    assert _status(tmp_path, f"R{n}") == "completed"


def test_next_number_follows_unseen_number(tmp_path):
    n = random.randint(20_000, 900_000)
    _seed(tmp_path, f"R{n}")
    _cli(tmp_path, LEDGER_PY, "add", "다른 일 해줘")
    assert [r["id"] for r in _reqs(tmp_path)] == [f"R{n}", f"R{n + 1}"]


# ② 산출물 누락
@pytest.mark.parametrize("ev", ["outputs/a.docx 생성", "생성: `outputs/sub/a.docx`", "./outputs/a.docx 확인", "outputs\\a.docx 생성",
                                "outputs/a.docx, 시험 통과", "결과(outputs/a.docx) 확인", "outputs/a.docx를 생성함", "outputs/보고서.docx로 저장",
                                "outputs/a.docx에 결과 기록", "outputs/a.docx는 완성"])
def test_missing_output_refuses_pass(tmp_path, ev):
    _seed(tmp_path, "R1")
    assert (_done(tmp_path, "R1", ev), _status(tmp_path, "R1")) == (2, "pending")


def test_empty_output_refuses_pass(tmp_path):
    _seed(tmp_path, "R1")
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "a.docx").touch()
    assert _done(tmp_path, "R1", "outputs/a.docx 생성") == 2


def test_one_of_two_missing_refuses_pass(tmp_path):
    _seed(tmp_path, "R1")
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "a.docx").write_text("x")
    assert _done(tmp_path, "R1", "outputs/a.docx outputs/b.docx 생성") == 2


def test_existing_output_passes(tmp_path):
    _seed(tmp_path, "R1")
    (tmp_path / "outputs").mkdir()
    (tmp_path / "outputs" / "보고서.docx").write_text("x")
    assert _done(tmp_path, "R1", "outputs/보고서.docx 생성") == 0


@pytest.mark.parametrize("ev", ["삭제: outputs/tmp.log", "outputs/tmp.log 를 지웠음", "임시 outputs/tmp.log 없앰", "outputs/a.docx 는 만들지 않기로 결정",
                                "outputs/a.docx 삭제 확인", "outputs/ 폴더 정리", "outputs/*.docx 규칙 확인", "https://x.test/outputs/a.html 확인",
                                "C:/other/outputs/a.docx 확인", "시험 5건 통과"])
def test_not_a_produced_file_claim_passes(tmp_path, ev):
    _seed(tmp_path, "R1")
    assert _done(tmp_path, "R1", ev) == 0


def test_partial_is_still_recorded(tmp_path):
    _seed(tmp_path, "R1")
    _cli(tmp_path, LEDGER_PY, "complete", "R1", "--verification", "PARTIAL", "--evidence", "outputs/a.docx 아직 없음")
    assert _status(tmp_path, "R1") == "verified"


def test_missing_output_refuses_item_done(tmp_path):
    _seed(tmp_path, "R1", items=[{"i": 1, "text": "문서", "state": "open"}])
    assert _cli(tmp_path, LEDGER_PY, "item", "R1", "1", "done", "--evidence", "outputs/a.docx 생성").returncode == 2
