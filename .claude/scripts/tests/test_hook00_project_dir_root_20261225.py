"""2026-12-25 hook-00-init 이 인자 없이 등록돼(settings.json) 현재 폴더 기준으로 .claude/ 폴더를 만들던 것.

실측: 압축 직후 작업 폴더가 .claude/scripts/tests 였던 때 그 아래 .claude/{context-cache,tasks,learning} 빈 폴더가 생김(12-21).
기대: CLAUDE_PROJECT_DIR 이 있으면 그곳 기준 · 작업 폴더에는 아무것도 만들지 않음 · 인자가 있으면 인자 우선.
역검증: H00_PATH 환경 변수로 옛 판을 넘기면 실패해야 한다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
H00 = Path(os.environ.get("H00_PATH") or (KIT / "plugins" / "exec_orch" / "hooks" / "hook-00-init.sh"))
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _run(cwd: Path, env_proj: Path | None, args=()):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if env_proj is not None:
        env["CLAUDE_PROJECT_DIR"] = str(env_proj)
    subprocess.run([BASH, str(H00), *args], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                   capture_output=True, timeout=60)


def test_project_dir_env_wins_over_cwd(tmp_path):
    proj, cwd = tmp_path / "proj", tmp_path / "cwd"
    proj.mkdir(); cwd.mkdir()
    _run(cwd, proj)
    assert list(cwd.iterdir()) == []
    assert (proj / ".claude" / "context-cache").is_dir()


def test_explicit_arg_wins(tmp_path):
    proj, arg, cwd = tmp_path / "proj", tmp_path / "arg", tmp_path / "cwd"
    for d in (proj, arg, cwd):
        d.mkdir()
    _run(cwd, proj, (str(arg),))
    assert (arg / ".claude" / "tasks").is_dir()
    assert not (proj / ".claude").exists()


def test_no_env_falls_back_to_cwd(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    _run(cwd, None)
    assert (cwd / ".claude" / "learning").is_dir()
