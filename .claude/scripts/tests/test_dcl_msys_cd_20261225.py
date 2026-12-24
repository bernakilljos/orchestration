"""R375 7eeb42a1 잔여 «누락률 실제 관측» 에서 찾은 결함 — 12-25 실기록 decision-commit-link.jsonl 244줄 중
head_fail 159 (전부 `fatal: not a git repository`) · 원인: 명령 앞 `cd /c/pjt/...`·`git -C /c/...` (Git Bash 드라이브 표기) 를
Windows 파이썬 Path 가 C:\\c\\pjt\\... 로 이어 붙여 HEAD 조회 실패 → 연결 누락.
반례: Git Bash cd 꼴 · git -C 꼴 → 실제 저장소 · /tmp 같은 드라이브 아닌 POSIX 경로는 그대로 · Windows 경로는 그대로."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks"

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Git Bash 드라이브 표기는 Windows 에서만")


def _mod(monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS / "prompt"))
    monkeypatch.delitem(sys.modules, "_common", raising=False)   # 시험 뒤 원래 모듈 복원 (r344 순서 의존 실패 12-25)
    spec = importlib.util.spec_from_file_location("dcl_msys_t", str(HOOKS / "tool" / "decision_commit_link.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _bash(p: Path) -> str:
    s = str(p)
    return "/" + s[0].lower() + s[2:].replace("\\", "/")


def test_cd_git_bash_drive_path_resolves_to_real_repo(monkeypatch, tmp_path):
    m = _mod(monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    got = m._repo_dir(f"cd {_bash(repo)} && git commit -m x", str(tmp_path / "elsewhere"))
    assert Path(got).resolve() == repo.resolve()


def test_git_dash_c_git_bash_drive_path_resolves_to_real_repo(monkeypatch, tmp_path):
    m = _mod(monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    got = m._repo_dir(f"git -C {_bash(repo)} commit -m x", str(tmp_path / "elsewhere"))
    assert Path(got).resolve() == repo.resolve()


def test_non_drive_posix_path_left_as_is(monkeypatch, tmp_path):
    m = _mod(monkeypatch)
    got = m._repo_dir("cd /tmp/work && git commit -m x", str(tmp_path))
    assert got.replace("\\", "/").endswith("/tmp/work")
    assert not got.replace("\\", "/").lower().startswith("t:")


def test_windows_path_unchanged(monkeypatch, tmp_path):
    m = _mod(monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    got = m._repo_dir(f'cd "{repo}" && git commit -m x', str(tmp_path / "elsewhere"))
    assert Path(got).resolve() == repo.resolve()


def test_msys_to_win_helper_contract(monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS / "prompt"))
    monkeypatch.delitem(sys.modules, "_common", raising=False)   # 시험 뒤 원래 모듈 복원 (r344 순서 의존 실패 12-25)
    import _common
    assert _common.msys_to_win("/c/pjt/x") == "C:/pjt/x"
    assert _common.msys_to_win("/d") == "D:/"
    assert _common.msys_to_win("/tmp/x") == "/tmp/x"
    assert _common.msys_to_win("C:\\pjt") == "C:\\pjt"
