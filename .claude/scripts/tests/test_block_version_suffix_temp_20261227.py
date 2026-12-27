"""버전 접미사 훅의 임시 폴더 예외 (12-27 결함 점검 영역2 오탐 · 143차 설계 검증 1~5).
파이썬 판(tool/block_version_suffix.py)과 셸 판(block-version-suffix.sh)이 같은 입력에 같은 판정을 내는지 함께 본다."""
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
for _d in (HOOKS / "prompt", HOOKS / "tool"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
import block_version_suffix as bvs  # noqa: E402

BASH = shutil.which("bash")


def _py(fp: str) -> int:
    r = bvs.run(types.SimpleNamespace(raw=json.dumps({"tool_input": {"file_path": fp}})))
    return r.rc if r is not None else 0


def _sh(fp: str, env: dict) -> int:
    return subprocess.run([BASH, str(HOOKS / "block-version-suffix.sh")], input=json.dumps({"tool_input": {"file_path": fp}}),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=60).returncode


@pytest.fixture
def tmpenv(tmp_path, monkeypatch):
    td = tmp_path / "Local" / "Temp"
    (td / "scratch").mkdir(parents=True)
    wt = td / "orch-gate-x"
    (wt / "docs").mkdir(parents=True)
    (wt / ".git").write_text("gitdir: x", encoding="utf-8")
    repo = tmp_path / "repo" / "docs"
    repo.mkdir(parents=True)
    monkeypatch.setenv("TEMP", str(td))
    monkeypatch.setenv("TMP", str(td))
    env = dict(os.environ, TEMP=str(td), TMP=str(td))
    return td, wt, repo, env


def _both(fp, env):
    return _py(fp), (_sh(fp, env) if BASH else None)


def test_temp_one_off_file_passes(tmpenv):
    td, _, _, env = tmpenv
    py, sh = _both(str(td / "scratch" / "msg_v2.txt"), env)
    assert py == 0 and sh in (0, None)


@pytest.mark.parametrize("name", ["report-v2.docx", "guide_v3.md"])
def test_repo_artifact_still_blocked(tmpenv, name):
    _, _, repo, env = tmpenv
    py, sh = _both(str(repo / name), env)
    assert py == 2 and sh in (2, None)


def test_dotdot_escape_blocked(tmpenv):
    td, _, _, env = tmpenv
    py, sh = _both(str(td) + "/scratch/../../report-v2.md", env)
    assert py == 2 and sh in (2, None)


def test_git_worktree_under_temp_blocked(tmpenv):
    _, wt, _, env = tmpenv
    py, sh = _both(str(wt / "docs" / "report-v2.docx"), env)
    assert py == 2 and sh in (2, None)


def test_no_temp_env_no_exemption(tmpenv, monkeypatch):
    td, _, _, env = tmpenv
    monkeypatch.setenv("TEMP", "")
    monkeypatch.setenv("TMP", "")
    env = dict(env, TEMP="", TMP="")
    py, sh = _both(str(td / "scratch" / "msg_v2.txt"), env)
    assert py == 2 and sh in (2, None)


def test_shallow_temp_root_no_exemption(tmpenv, monkeypatch):
    td, _, _, env = tmpenv
    root = str(Path(td).anchor)
    monkeypatch.setenv("TEMP", root)
    monkeypatch.setenv("TMP", root)
    env = dict(env, TEMP=root, TMP=root)
    py, sh = _both(str(td / "scratch" / "msg_v2.txt"), env)
    assert py == 2 and sh in (2, None)


def test_non_suffix_file_not_blocked(tmpenv):
    _, _, repo, env = tmpenv
    py, sh = _both(str(repo / "report.docx"), env)
    assert py == 0 and sh in (0, None)
