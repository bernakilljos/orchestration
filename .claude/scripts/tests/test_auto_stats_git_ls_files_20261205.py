"""2026-12-05 (lottoclaude 실측 · kit 정본): auto-update-stats.sh 가 작업 트리(ls·find)로 세어 커밋 안 된 파일까지 들어가
본 작업본 383 ≠ 격리 worktree(커밋 트리) 380 → 격리 게이트 사전 준비가 매번 «CLAUDE.md 동반 누락» 으로 멈췄다.
git 저장소면 인덱스(git ls-files) 기준 · git 저장소가 아니면 종전 방식. 격리 임시 저장소에서 실측 (운영 저장소 X)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".claude" / "scripts" / "auto-update-stats.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH or not shutil.which("git"), reason="bash·git 없음")

MARK = "<!-- AUTO-STATS -->"


def _g(cwd, *a):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _layout(root: Path):
    """커밋될 것: plugins 2개(+_template) · hooks 2 · rules 2 · scripts 2 (하위 폴더 lib 의 .py 는 종전처럼 안 셈)."""
    for p in ("plugins/exec_a/hooks", "plugins/exec_b/hooks", "plugins/_template/hooks", ".claude/rules", ".claude/scripts/lib"):
        (root / p).mkdir(parents=True, exist_ok=True)
    (root / "plugins/exec_a/hooks/a.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / "plugins/exec_b/hooks/b.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / "plugins/_template/hooks/t.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / "plugins/exec_a/plugin.json").write_text("{}", encoding="utf-8")
    (root / ".claude/rules/r1.md").write_text("# r1\n", encoding="utf-8")
    (root / ".claude/rules/r2.md").write_text("# r2\n", encoding="utf-8")
    (root / ".claude/scripts/s1.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".claude/scripts/s2.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".claude/scripts/lib/inner.py").write_text("y = 1\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text(f"# t\n\n{MARK}\n> old\n{MARK}\n\n## 2\n", encoding="utf-8")


def _extras(root: Path):
    """커밋 안 된(전파만 된) 파일 — 종전 방식은 이것까지 셌다."""
    (root / "plugins/exec_c/hooks").mkdir(parents=True)
    (root / "plugins/exec_c/hooks/c.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / "plugins/exec_a/hooks/a2.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".claude/rules/r3.md").write_text("# r3\n", encoding="utf-8")
    (root / ".claude/scripts/s3.py").write_text("z = 1\n", encoding="utf-8")


def _run(root: Path, *args) -> tuple[int, str]:
    r = subprocess.run([BASH, str(SCRIPT), *args], cwd=root, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(root)),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    return r.returncode, r.stdout + r.stderr


def _stats(root: Path) -> str:
    lines = (root / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    i = lines.index(MARK)
    return lines[i + 1]


def test_git_repo_counts_index_not_working_tree(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _layout(root)
    init_repo(root, user=None)
    _g(root, "config", "user.email", "t@t")
    _g(root, "config", "user.name", "t")
    _g(root, "add", "-A")
    _g(root, "commit", "-qm", "base")
    _extras(root)                                        # 커밋 안 된 plugin·hook·rule·script
    rc, out = _run(root)
    assert rc == 0, out
    # hooks 는 종전(find)과 같이 _template 의 훅도 센다 (plugins 수만 _template 제외) → 커밋된 a·b·t = 3
    assert _stats(root).endswith("plugins 2 stable + 0 spec-only - rules 2 - hooks 3 - scripts 2"), _stats(root)
    # --check: 지금 줄 = 인덱스 기준 → 최신(0) · 커밋 안 된 파일을 stage 하면 바뀜(1)
    assert _run(root, "--check")[0] == 0
    _g(root, "add", ".claude/scripts/s3.py")
    assert _run(root, "--check")[0] == 1
    rc, out = _run(root)
    assert rc == 0 and _stats(root).endswith("scripts 3"), _stats(root)


def test_experimental_plugins_are_counted_apart_from_the_index(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _layout(root)
    init_repo(root, user=None)
    _g(root, "config", "user.email", "t@t")
    _g(root, "config", "user.name", "t")
    name = sorted(p.name for p in (root / "plugins").iterdir() if p.is_dir() and p.name != "_template")[0]
    (root / "plugins" / name / "plugin.json").write_text('{"status": "experimental"}', encoding="utf-8")
    _g(root, "add", "-A")
    _g(root, "commit", "-qm", "base")
    new = root / "plugins" / "later"
    new.mkdir()
    (new / "plugin.json").write_text('{"status": "experimental"}', encoding="utf-8")      # 커밋 안 됨 = 세지 않음
    rc, out = _run(root)
    assert rc == 0 and "plugins 1 stable + 1 experimental - " in _stats(root), (out, _stats(root))


def test_git_ls_files_failure_exits_nonzero_and_keeps_claude_md(tmp_path):
    """R375 리뷰(2d347bf2): `git ls-files | wc -l` 은 git 실패가 wc 성공에 가려져 0 으로 집계될 수 있었다 → 실패 = 종료 2 · CLAUDE.md 그대로."""
    root = tmp_path / "repo"
    root.mkdir()
    _layout(root)
    init_repo(root, user=None)
    _g(root, "config", "user.email", "t@t")
    _g(root, "config", "user.name", "t")
    _g(root, "add", "-A")
    _g(root, "commit", "-qm", "base")
    real = shutil.which("git").replace("\\", "/")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "git").write_text('#!/bin/sh\ncase "$*" in *"ls-files"*) echo "shim: fail" >&2; exit 128 ;; esac\nexec "%s" "$@"\n' % real,
                              encoding="utf-8", newline="\n")
    os.chmod(fake / "git", 0o755)
    before = (root / "CLAUDE.md").read_text(encoding="utf-8")
    r = subprocess.run([BASH, str(SCRIPT)], cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60,
                       env=dict(os.environ, CLAUDE_PROJECT_DIR=str(root), PATH=str(fake) + os.pathsep + os.environ.get("PATH", "")))
    assert r.returncode == 2 and "ls-files 실패" in r.stderr, (r.returncode, r.stderr)
    assert (root / "CLAUDE.md").read_text(encoding="utf-8") == before            # 0 집계로 덮지 않음
    assert "plugins 0 " not in before


def test_non_git_dir_keeps_legacy_working_tree_count(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    _layout(root)
    _extras(root)
    rc, out = _run(root)
    assert rc == 0, out
    assert _stats(root).endswith("plugins 3 stable + 0 spec-only - rules 3 - hooks 5 - scripts 3"), _stats(root)
