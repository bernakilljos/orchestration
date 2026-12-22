"""12-22 자체 발견: 하위 에이전트 worktree(.claude/worktrees/agent-*/) 안 편집이 메인 세션의 «미실행 계약 시험»으로 잡혀
Stop 을 반복 차단 — worktree 는 별도 작업본(자기 시험·병합 몫)이라 메인 작업본 계약 대상이 아니다.
ORCH_TEST_CT_SRC 로 다른 판(HEAD 사본)의 contract_tests.py 를 불러 역검증한다."""
import importlib.util
import os
from pathlib import Path

_SRC = Path(os.environ.get("ORCH_TEST_CT_SRC") or Path(__file__).resolve().parents[1] / "lib" / "contract_tests.py")


def _mod():
    spec = importlib.util.spec_from_file_location("ct_wt_under_test", _SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _repo(tmp_path):
    t = tmp_path / ".claude" / "scripts" / "tests"
    t.mkdir(parents=True)
    (t / "test_x.py").write_text("import mod_x\n", encoding="utf-8")
    wt = tmp_path / ".claude" / "worktrees" / "agent-abc" / ".claude" / "scripts"
    wt.mkdir(parents=True)
    (wt / "mod_x.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / ".claude" / "scripts" / "mod_x.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def test_worktree_edit_not_recorded(tmp_path):
    ct = _mod()
    root = _repo(tmp_path)
    ct.record_edit(root, "sid1", str(root / ".claude/worktrees/agent-abc/.claude/scripts/mod_x.py"))
    assert not ct._load(root, "sid1").get("edits")


def test_main_tree_edit_still_recorded(tmp_path):
    ct = _mod()
    root = _repo(tmp_path)
    ct.record_edit(root, "sid1", str(root / ".claude/scripts/mod_x.py"))
    assert ".claude/scripts/mod_x.py" in (ct._load(root, "sid1").get("edits") or {})
