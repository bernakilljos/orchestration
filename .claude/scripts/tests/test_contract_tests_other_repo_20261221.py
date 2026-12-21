# -*- coding: utf-8 -*-
"""12-21 실측: lottoclaude 세션이 kit(다른 저장소)의 시험 파일을 고치자 Stop [계약 시험] 이 그 수정을
`C:/work/...` 로 적고, kit 에서 같은 시험을 상대·절대 경로로 3번 돌려 통과해도 «미실행» 으로 막았다.
저장소 밖 파일은 그 저장소의 커밋 게이트 몫이라 이 저장소의 계약 시험으로 요구하지 않는다.
이 저장소 안 파일은 그대로 요구한다."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SID = "other-repo"


def _ct():
    spec = importlib.util.spec_from_file_location("ct_other", ROOT / ".claude/scripts/lib/contract_tests.py")
    ct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ct)
    return ct


def _repo(base: Path) -> Path:
    t = base / ".claude/scripts/tests"
    t.mkdir(parents=True)
    (base / ".claude/scripts/widget_core.py").write_text("x = 1\n", encoding="utf-8")
    (t / "test_widget.py").write_text("import widget_core\n", encoding="utf-8")
    return base


def test_edit_in_other_repo_is_not_required(tmp_path):
    ct = _ct()
    proj = _repo(tmp_path / "proj")
    other = _repo(tmp_path / "kit")
    ct.record_edit(proj, SID, str(other / ".claude/scripts/widget_core.py"))
    ct.record_edit(proj, SID, str(other / ".claude/scripts/tests/test_widget.py"))
    assert ct.pending(proj, SID) == {}


def test_edit_in_this_repo_still_required(tmp_path):
    ct = _ct()
    proj = _repo(tmp_path / "proj")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    assert ct.pending(proj, SID), "이 저장소 안 수정까지 빼면 안 된다"
