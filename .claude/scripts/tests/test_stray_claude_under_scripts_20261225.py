"""정리 2b 절: .claude/ 아래 하위 폴더에 생긴 상태줄 진단 사본 폴더도 정리 (12-25 영역 0 실측).

결함: 2b 절이 `.claude/*` 아래를 통째로 빼고, 허용 파일 이름에 last-statusline*.txt 가 없어
.claude/scripts/.claude(12-04)·.claude/scripts/tests/.claude(12-21) 가 남음.
계약: 진단 사본만 든 중첩 .claude 는 지움 · 다른 파일이 섞이면 남김 · worktrees·backups 안은 대상 아님 · 진짜 .claude/state 그대로.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SRC = KIT / ".claude" / "scripts" / "cleanup-pollution.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _stray(base: Path, extra: str | None = None) -> Path:
    d = base / ".claude" / "state"
    d.mkdir(parents=True)
    (d / "last-statusline.txt").write_text("x", encoding="utf-8")
    (d / "last-statusline-cols.txt").write_text("x", encoding="utf-8")
    if extra:
        (d / extra).write_text("keep", encoding="utf-8")
    return base / ".claude"


@pytest.fixture
def kit(tmp_path):
    k = tmp_path / "kit"
    (k / ".claude" / "scripts").mkdir(parents=True)
    (k / ".claude" / "state").mkdir()
    (k / ".claude" / "logs").mkdir()
    (k / "plugins").mkdir()
    shutil.copy(SRC, k / ".claude" / "scripts" / "cleanup-pollution.sh")
    (k / ".claude" / "state" / "keep.json").write_text("{}", encoding="utf-8")
    return k


def _run(k: Path):
    r = subprocess.run([BASH, str(k / ".claude" / "scripts" / "cleanup-pollution.sh")], cwd=str(k),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r


def test_statusline_copy_under_scripts_removed(kit):
    a = _stray(kit / ".claude" / "scripts")
    b = _stray(kit / ".claude" / "scripts" / "tests")
    _run(kit)
    assert not a.exists() and not b.exists()
    assert (kit / ".claude" / "state" / "keep.json").exists()


def test_mixed_folder_kept(kit):
    a = _stray(kit / ".claude" / "scripts", extra="human-note.md")
    _run(kit)
    assert (a / "state" / "human-note.md").exists()


def test_worktrees_and_backups_untouched(kit):
    w = _stray(kit / ".claude" / "worktrees" / "agent-x")
    bk = _stray(kit / ".claude" / "backups" / "old")
    _run(kit)
    assert w.exists() and bk.exists()
