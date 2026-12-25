"""12-25 임시 검토자 보완 b — 남은 개발 목록(_dev_backlog)의 «해결·제약» 판정은 줄이 아니라 « · »·«;» 조각마다 ·
«[해결 필요]»·«(해결 안 됨)» 은 해결 아님. 옛 판은 4줄 모두 빠져 [] (fail) · 새 판은 B·C·D 가 남고 E(제약)만 빠짐."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("rl_backlog_seg", ROOT / ".claude" / "scripts" / "request-ledger.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


def _backlog(tmp_path, monkeypatch, text):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "state" / "next-actions.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    return rl._dev_backlog(10)


def test_settled_segment_does_not_hide_sibling_segment(tmp_path, monkeypatch):
    assert _backlog(tmp_path, monkeypatch, "- A (해결) · B 미착수\n") == ["B 미착수"]


def test_unsettled_wording_is_not_settled(tmp_path, monkeypatch):
    got = _backlog(tmp_path, monkeypatch, "- C 미착수 [해결 필요]\n- D 미착수 (해결 안 됨)\n- E 미착수 [제약: 장비]\n- F 미착수; G (해결)\n")
    assert got == ["C 미착수 [해결 필요]", "D 미착수 (해결 안 됨)", "F 미착수"]


def test_constraint_segment_attaches_to_previous_item(tmp_path, monkeypatch):
    """검토자 회신 4: «제약:» 조각은 바로 앞 항목에 붙음 — E 는 다시 안내하지 않고 다른 줄의 B 는 남음."""
    assert _backlog(tmp_path, monkeypatch, "- E 미착수 · 제약: 승인 대기\n- A (해결) · B 미착수\n") == ["B 미착수"]


def test_constraint_text_with_unsettled_word_still_constraint(tmp_path, monkeypatch):
    """설계 검증 반례 H: 제약 내용에 «해결 필요» 가 있어도 «제약:» 조각이면 앞 항목을 다시 안내하지 않음."""
    assert _backlog(tmp_path, monkeypatch, "- H 미착수 · 제약: 해결 필요한 승인\n") == []


def test_constraint_on_later_line_removes_duplicate_item(tmp_path, monkeypatch):
    """설계 검증 반례 I: 같은 항목이 앞 줄에 이미 있어도 뒤 줄의 «제약:» 이 지운다."""
    assert _backlog(tmp_path, monkeypatch, "- I 미착수\n- I 미착수 · 제약: x\n") == []
