"""b58c0b1c (12-25): 전파 목록에 운영 DB·WAL·SHM 파일이 들어가지 않는다 — state 폴더 밖이어도.
git 모드(커밋 트리)는 추적 DB 0개라 이미 안전 · 비Git 배포(KIT_MERGE_WORKTREE=1)의 walk() 폴더 훑기는 접미사만 보던 빈틈."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("mtt_b58c", ROOT / ".claude" / "scripts" / "merge-to-target.py")
mtt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mtt)


@pytest.mark.parametrize("name", ["x.db", "x.sqlite", "x.sqlite3", "x.db-wal", "x.db-shm", "x.sqlite-journal", "x.db-journal"])
def test_db_files_outside_state_not_listed(tmp_path, name):
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / name).write_bytes(b"SQLite format 3\x00")
    (tmp_path / ".claude" / "scripts" / "keep.py").write_text("x = 1\n", encoding="utf-8")
    got = list(mtt.walk(tmp_path, ".claude"))
    assert got == [".claude/scripts/keep.py"]


def test_ordinary_files_still_listed(tmp_path):
    (tmp_path / ".claude" / "rules").mkdir(parents=True)
    (tmp_path / ".claude" / "rules" / "a.md").write_text("a\n", encoding="utf-8")
    (tmp_path / ".claude" / "rules" / "dbnotes.md").write_text("b\n", encoding="utf-8")
    assert sorted(mtt.walk(tmp_path, ".claude")) == [".claude/rules/a.md", ".claude/rules/dbnotes.md"]
