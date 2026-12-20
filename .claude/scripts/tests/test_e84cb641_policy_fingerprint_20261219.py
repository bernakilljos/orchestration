"""R375 e84cb641 부분 판정 보완 (12-19): 시험 정책 파일만 바꾼 커밋의 게이트 stale 판정.

검토 반례: 격리 Git 저장소에서 pytest.ini 의 python_files 만 바꾸면 write-tree 는 바뀌어도
code_fingerprint(확장자 필터)는 같아 → 커밋 훅이 지난 게이트 결과를 최신으로 받아들임 · 훅은 게이트를 요구조차 안 함.
지금: 시험 정책 파일(pytest.ini·tox.ini·.coveragerc)·의존성 목록(_DEPS_FULL)도 지문·훅 요구 조건에 포함 (두 계산 일치).
"""
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("iv_e84", KIT / ".claude/scripts/lib/independent_verifier.py")
iv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iv)
GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(not GIT, reason="git 없음")


def _repo(tmp: Path) -> Path:
    d = tmp / "r"
    d.mkdir()
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run([GIT, *a], cwd=d, check=True)
    (d / "a.py").write_text("x = 1\n", encoding="utf-8")
    (d / "pytest.ini").write_text("[pytest]\npython_files = test_*.py\n", encoding="utf-8")
    (d / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    subprocess.run([GIT, "add", "-A"], cwd=d, check=True)
    return d


@pytest.mark.parametrize("name,new", [("pytest.ini", "[pytest]\npython_files = check_*.py\n"),
                                      ("requirements.txt", "pytest==9.0\n")])
def test_policy_only_change_changes_fingerprint(tmp_path, name, new):
    d = _repo(tmp_path)
    before = iv.code_fingerprint(d)
    (d / name).write_text(new, encoding="utf-8")
    subprocess.run([GIT, "add", name], cwd=d, check=True)
    assert iv.code_fingerprint(d) != before


def test_doc_only_change_keeps_fingerprint(tmp_path):
    """기존 계약 보존: 문서(guide.txt)만 더 stage 하면 지문 그대로 (게이트 재실행 X)."""
    d = _repo(tmp_path)
    before = iv.code_fingerprint(d)
    (d / "guide.txt").write_text("doc\n", encoding="utf-8")
    subprocess.run([GIT, "add", "guide.txt"], cwd=d, check=True)
    assert iv.code_fingerprint(d) == before


def test_hook_policy_regex_matches_gate_inputs():
    """커밋 훅의 POLICY_RX 와 게이트 _gate_input 이 같은 정책·의존성 파일을 고름."""
    sh = (KIT / ".claude/hooks/pre-commit-full-check.sh").read_text(encoding="utf-8")
    rx = re.compile(re.search(r"POLICY_RX='([^']*)'", sh).group(1), re.I)
    names = ["pytest.ini", "sub/tox.ini", ".coveragerc", "requirements-dev.txt", "pyproject.toml", "setup.cfg", "poetry.lock",
             "package-lock.json", "yarn.lock", "guide.txt", "README.md", "pytest.ini.bak", "notes/requirements.md"]
    for n in names:
        hook = bool(rx.search(n)) or n.lower().endswith(iv._CODE_EXT)
        assert hook == iv._gate_input(n), n
    assert iv._gate_input("pytest.ini") and not iv._gate_input("guide.txt") and not iv._gate_input(".ai-collab/state.json")


# ── 12-20 잔여 보완: 지문만 고치고 «건너뛰기» 판정은 확장자 목록이라 pytest.ini·의존성만 stage 하면 시험 0개 skip 통과 ──
class _Reached(Exception):
    pass


def _gate_past_skip(d: Path, monkeypatch) -> dict:
    """게이트가 skip 에서 멈추는지, 시험 선택(impact_selection)까지 가는지만 본다 (실제 시험 실행 X)."""
    monkeypatch.setenv("REGRESSION_GATE_NO_PREFLIGHT", "1")
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")

    def _stop(*a, **k):
        raise _Reached()
    monkeypatch.setattr(iv, "impact_selection", _stop)
    try:
        return iv.regression_gate(d)
    except _Reached:
        return {"status": "reached_selection"}


@pytest.mark.parametrize("name,new", [("pytest.ini", "[pytest]\npython_files = check_*.py\n"),
                                      ("requirements.txt", "pytest==9.0\n")])
def test_policy_only_staging_is_not_skipped(tmp_path, monkeypatch, name, new):
    d = _repo(tmp_path)
    subprocess.run([GIT, "commit", "-qm", "base"], cwd=d, check=True)
    (d / name).write_text(new, encoding="utf-8")
    subprocess.run([GIT, "add", name], cwd=d, check=True)
    assert _gate_past_skip(d, monkeypatch)["status"] == "reached_selection"


def test_doc_only_staging_still_skips(tmp_path, monkeypatch):
    """기존 계약 보존: 문서만 stage = 시험 없이 skip."""
    d = _repo(tmp_path)
    subprocess.run([GIT, "commit", "-qm", "base"], cwd=d, check=True)
    (d / "guide.txt").write_text("doc\n", encoding="utf-8")
    subprocess.run([GIT, "add", "guide.txt"], cwd=d, check=True)
    assert _gate_past_skip(d, monkeypatch)["status"] == "skip"


def test_wt_fingerprint_sees_unstaged_policy_edit(tmp_path):
    """미스테이징 pytest.ini 수정도 재사용 판정용 작업 트리 지문을 바꾼다 (문서 수정은 그대로)."""
    d = _repo(tmp_path)
    subprocess.run([GIT, "commit", "-qm", "base"], cwd=d, check=True)
    base = iv._wt_code_fp(d)
    (d / "guide.txt").write_text("doc\n", encoding="utf-8")
    assert iv._wt_code_fp(d) == base
    (d / "pytest.ini").write_text("[pytest]\npython_files = check_*.py\n", encoding="utf-8")
    assert iv._wt_code_fp(d) != base


# ── 12-20 R375 0489578f 잔여: 코드가 읽는 설정(.toml·.ini·.cfg)은 영향 선택(_CONFIG_EXT)엔 있는데 지문·훅에서 빠졌다 ──
def test_config_ext_is_gate_input_and_hook_agrees():
    sh = (KIT / ".claude/hooks/pre-commit-full-check.sh").read_text(encoding="utf-8")
    rx = re.compile(re.search(r"POLICY_RX='([^']*)'", sh).group(1), re.I)
    for n in [".codex/config.toml", "setup/modules/x.ini", "conf/a.cfg", ".claude/config/x.json", "x.yaml"]:
        assert n.lower().endswith(iv._CONFIG_EXT)
        assert iv._gate_input(n), n                                     # 영향 선택 대상이면 게이트 입력
        assert bool(rx.search(n)) or n.lower().endswith(iv._CODE_EXT), n  # 커밋 훅도 게이트 요구
    for n in [".ai-collab/x.toml", "notes/config.toml.md", "README.md", "a.ini.bak"]:
        assert not iv._gate_input(n), n


# ── 12-20 R375 0489578f (b50763c0 · pytest 공식 customize: 9.0+ pytest.toml·.pytest.toml 최우선 · .pytest.ini 도 pytest.ini 지위) ──
@pytest.mark.parametrize("name", ["pytest.toml", ".pytest.toml", ".pytest.ini", "sub/.pytest.ini", "pytest.ini"])
def test_pytest_priority_configs_force_full_and_fingerprint(name):
    assert iv._gate_input(name)
    assert iv._FULL_ALWAYS.search(name), name
    sh = (KIT / ".claude/hooks/pre-commit-full-check.sh").read_text(encoding="utf-8")
    rx = re.compile(re.search(r"POLICY_RX='([^']*)'", sh).group(1), re.I)
    assert rx.search(name), name                                             # 커밋 훅도 게이트 요구
