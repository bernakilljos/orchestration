"""문서 독립 게시 ↔ 코드 게이트 분리 — 기본 인덱스의 옛 문서가 새 게시를 되돌리는 커밋 차단 (2026-12-15 R375).

재현(임시 저장소): 코드가 기본 인덱스에 스테이징된 채(게이트 중) 보고서를 별도 인덱스
(`GIT_INDEX_FILE=<경로> git commit`)로 게시 → HEAD 보고서 v2 · 기본 인덱스 보고서 v1 → 그 인덱스로 코드 커밋 → 보고서 v1 로 되돌아감.
코드 지문(code_tree)이 같아 회귀 게이트 검사(6번)는 못 잡는다 → pre-commit-full-check.sh 8번이 막는다.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402

KIT = Path(__file__).resolve().parents[3]
HOOK = KIT / ".claude/hooks/pre-commit-full-check.sh"


def _g(d, *a, idx=None):
    env = {k: v for k, v in os.environ.items() if k != "GIT_INDEX_FILE"}
    if idx:
        env["GIT_INDEX_FILE"] = str(idx)
    return subprocess.run(["git", *a], cwd=d, env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git 없음")
    d = tmp_path / "repo"
    (d / ".claude/hooks").mkdir(parents=True)
    (d / "plugins").mkdir()
    (d / ".ai-collab").mkdir()
    shutil.copy(HOOK, d / ".claude/hooks/")
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["config", "core.autocrlf", "false"]):
        _g(d, *a)
    (d / ".ai-collab/R.md").write_text("v1\n", encoding="utf-8")
    (d / "notes.md").write_text("n1\n", encoding="utf-8")
    _g(d, "add", "-A")
    _g(d, "commit", "-qm", "base")
    return d


def _hook(d: Path, cmd: str = "git commit -m code"):
    r = subprocess.run([bash_exe(), str(d / ".claude/hooks/pre-commit-full-check.sh")],
                       input=json.dumps({"tool_input": {"command": cmd}, "cwd": str(d)}), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, cwd=d,
                       env={**{k: v for k, v in os.environ.items() if k != "GIT_INDEX_FILE"}, "CLAUDE_PROJECT_DIR": str(d)})
    return r.returncode, r.stderr


def _publish_doc_separately(d: Path):
    """기본 인덱스에 다른 변경(notes)이 스테이징된 채, 보고서 v2 를 별도 인덱스로 게시."""
    (d / "notes.md").write_text("n2\n", encoding="utf-8")
    _g(d, "add", "notes.md")                                    # 기본 인덱스 = 게이트 중인 변경
    (d / ".ai-collab/R.md").write_text("v2\n", encoding="utf-8")
    idx = d.parent / "doc.index"
    _g(d, "read-tree", "HEAD", idx=idx)
    _g(d, "add", ".ai-collab/R.md", idx=idx)
    _g(d, "commit", "-qm", "doc", idx=idx)
    assert _g(d, "show", "HEAD:.ai-collab/R.md") == "v2\n"
    assert _g(d, "show", ":.ai-collab/R.md") == "v1\n"         # 기본 인덱스엔 옛 판이 남음 (재현 전제)


def test_blocks_commit_that_would_revert_separately_published_doc(repo):
    _publish_doc_separately(repo)
    rc, err = _hook(repo)
    assert rc == 2 and "되돌리는 스테이징" in err and ".ai-collab/R.md" in err, err


def test_allows_after_syncing_index_to_head_and_keeps_doc(repo):
    _publish_doc_separately(repo)
    _g(repo, "reset", "-q", "HEAD", "--", ".ai-collab/R.md")   # 안내된 고치기 — 게시한 문서 경로만 맞춤
    rc, err = _hook(repo)
    assert rc == 0, err
    _g(repo, "commit", "-qm", "code")
    assert _g(repo, "show", "HEAD:.ai-collab/R.md") == "v2\n"   # 게시가 보존됨
    assert _g(repo, "show", "HEAD:notes.md") == "n2\n"


def test_ordinary_new_edit_of_recent_file_not_blocked(repo):
    _publish_doc_separately(repo)
    (repo / ".ai-collab/R.md").write_text("v3\n", encoding="utf-8")
    _g(repo, "add", ".ai-collab/R.md")                          # 새 판(v3) = 되돌림 아님
    rc, err = _hook(repo)
    assert rc == 0, err
