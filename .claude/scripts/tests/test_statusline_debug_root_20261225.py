"""상태줄 진단 파일(last-statusline*.txt) 저장 위치 (12-25 영역 0 실측).

결함: CLAUDE_PROJECT_DIR 이 없으면 현재 폴더 기준으로 써서 .claude/scripts/.claude/state · tests/.claude/state 에 사본이 생김.
계약: 환경 변수가 있으면 그 경로 · 없으면 현재 폴더가 kit 프로젝트 루트(plugins/ 와 .claude/state 있음)일 때만 «.» · 아니면 "" (안 씀).
"""
from __future__ import annotations

import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
import statusline_context as sc  # noqa: E402


def test_env_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert sc._debug_save_root() == str(tmp_path)


def test_no_env_in_subfolder_does_not_save(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    (tmp_path / ".claude" / "state").mkdir(parents=True)      # 폴더 안에 .claude/state 가 있어도 plugins 없으면 루트 아님
    monkeypatch.chdir(tmp_path)
    assert sc._debug_save_root() == ""


def test_no_env_at_project_root_saves_here(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert sc._debug_save_root() == "."


def test_no_env_in_scripts_folder_does_not_save(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(KIT / ".claude" / "scripts")
    assert sc._debug_save_root() == ""
