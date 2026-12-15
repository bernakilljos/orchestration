"""R375 개선 12 — 영향 분석: Python AST 참조 판정 · hook 설정 관계 (independent_verifier)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

N = {"foo_mod", "foo-mod"}


@pytest.mark.parametrize("src", [
    "import foo_mod\n",
    "from lib.foo_mod import x\n",
    "from lib import foo_mod\n",
    "x = foo_mod.run()\n",
    "spec = load('.claude/scripts/foo-mod.py')\n",
    "REG = [('a', 'foo_mod', 3)]\n",                 # importlib 등록표 (정확 일치)
    "subprocess.run(['bash', 'hooks/foo-mod.sh'])\n",
    "cmd = 'python foo-mod.py --x'\n",
])
def test_real_references(src):
    assert iv._py_refs(src, N) is True


@pytest.mark.parametrize("src", [
    '"""foo-mod 와 같은 방식으로 처리한다."""\n',
    "# foo_mod 를 쓴다\nx = 1\n",
    "msg = 'foo_mod 결과를 확인하세요 (안내 문장)'\n",
    "y = foo_module + 1\n",
])
def test_mentions_are_not_references(src):
    assert iv._py_refs(src, N) is False


def test_syntax_error_falls_back_to_text():
    assert iv._py_refs("def (:\n foo_mod", N) is None
    assert iv._refs("a.py", "def (:\n foo_mod", N) is True        # 글자 판정으로 대체 (보수적)
    assert iv._refs("a.sh", "bash foo-mod.sh", N) is True


def _git(cwd, *a):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path, with_test):
    r = tmp_path / "r"
    (r / ".claude" / "hooks" / "tool").mkdir(parents=True)
    (r / ".claude" / "scripts" / "tests").mkdir(parents=True)
    (r / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreCompact": [{"hooks": [
        {"command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/remind.sh"'}]}]}}), encoding="utf-8")
    (r / ".claude" / "hooks" / "remind.sh").write_text("echo hi\n", encoding="utf-8")
    (r / ".claude" / "hooks" / "tool-dispatch.py").write_text('HOOKS = [\n    ("guard-x", "guard_x", "Edit", 5, "pre"),\n]\n',
                                                               encoding="utf-8")
    (r / ".claude" / "hooks" / "tool" / "guard_x.py").write_text("def run(c):\n    return 0\n", encoding="utf-8")
    (r / ".claude" / "scripts" / "tests" / "test_other.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    if with_test:
        (r / ".claude" / "scripts" / "tests" / "test_guard.py").write_text(
            "import guard_x\n\ndef test_g():\n    assert guard_x.run(None) == 0\n", encoding="utf-8")
    (r / "pytest.ini").write_text("[pytest]\npython_files = test_*.py\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i")
    return r


def test_hook_registrations_reads_settings_and_dispatch(tmp_path):
    r = _repo(tmp_path, True)
    regs = iv._hook_registrations(r)
    assert regs[".claude/hooks/remind.sh"] == "settings.json PreCompact"
    assert regs[".claude/hooks/tool/guard_x.py"] == "tool-dispatch 등록"


def test_registered_hook_without_direct_test_is_full(tmp_path):
    r = _repo(tmp_path, False)
    s = iv.impact_selection(r, [".claude/hooks/tool/guard_x.py"])
    assert s["full"] and "hook 등록 파일" in s["full"]


def test_registered_hook_with_direct_test_is_selected(tmp_path):
    r = _repo(tmp_path, True)
    s = iv.impact_selection(r, [".claude/hooks/tool/guard_x.py"])
    t = ".claude/scripts/tests/test_guard.py"
    assert t in s["tests"] and not (s["full"] or "").startswith("hook 등록")


def test_unreadable_settings_is_empty_not_crash(tmp_path):
    assert iv._hook_registrations(tmp_path) == {}
