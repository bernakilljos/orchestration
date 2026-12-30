"""post-codex-verify.sh — 커밋이 거부되면 실패로 기록하고, 그 작업이 바꾼 파일만 커밋한다 (12-29 결함 점검 영역 3).
임시 저장소에서 실제 스크립트를 실행한다. 역검증: PCV_SRC=<옛 post-codex-verify.sh>."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("PCV_SRC") or ROOT / "plugins" / "exec_orch" / "hooks" / "post-codex-verify.sh")
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _bash():
    git = shutil.which("git")
    if os.name == "nt" and git:
        p = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        if p.exists():
            return str(p)
    return shutil.which("bash")


pytestmark = pytest.mark.skipif(not _bash() or not shutil.which("git"), reason="bash·git 필요")


def _git(repo, *a):
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, encoding="utf-8", creationflags=NW, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "plugins" / "exec_orch" / "hooks").mkdir(parents=True)
    (r / "plugins" / "exec_orch" / "hooks" / "post-codex-verify.sh").write_bytes(SRC.read_bytes().replace(b"\r\n", b"\n"))
    (r / ".gitignore").write_text(".claude/state/\n", encoding="utf-8")
    (r / "a.txt").write_text("1\n", encoding="utf-8")
    _git(r, "init", "-q")
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("core.autocrlf", "false"), ("core.hooksPath", ".git/hooks"),
                 ("commit.gpgsign", "false")):
        _git(r, "config", k, v)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _run(repo, mode, slug="t"):
    return subprocess.run([_bash(), "plugins/exec_orch/hooks/post-codex-verify.sh", mode, slug], cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", timeout=120, creationflags=NW)


def _status(repo):
    return (repo / ".claude" / "state" / "codex-verify" / "t.status").read_text().strip()


def _last(repo):
    return sorted(x for x in _git(repo, "-c", "core.quotepath=false", "show", "--name-only", "--format=", "HEAD").splitlines() if x)


def test_rejected_commit_is_not_ok(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_bytes(b"#!/bin/sh\necho no >&2\nexit 1\n")
    hook.chmod(0o755)
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo), "[OK]" in r.stdout) == (1, "commit-failed", False), r.stdout + r.stderr


def test_only_files_changed_by_the_task_are_committed(repo):
    (repo / ".env").write_text("X=1\n", encoding="utf-8")                 # 다른 작업이 남긴 추적 안 된 파일
    (repo / "staged.txt").write_text("s\n", encoding="utf-8")
    _git(repo, "add", "staged.txt")                                       # 다른 작업의 스테이징
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    (repo / "새 파일 [1].txt").write_text("n\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (_status(repo), _last(repo), _git(repo, "diff", "--cached", "--name-only").split()) == (
        "ok", ["a.txt", "새 파일 [1].txt"], ["staged.txt"]), r.stdout + r.stderr


def test_deleted_file_is_committed(repo):
    _run(repo, "pre")
    (repo / "a.txt").unlink()
    _run(repo, "post")
    assert (_status(repo), _git(repo, "ls-files", "a.txt")) == ("ok", "")


def test_work_committed_by_the_task_itself_is_ok(repo):
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "self")
    _run(repo, "post")
    assert (_status(repo), _git(repo, "log", "-1", "--format=%s").strip()) == ("ok", "self")


def test_no_change_is_reported_even_with_other_dirty_files(repo):
    (repo / "other.txt").write_text("o\n", encoding="utf-8")
    _git(repo, "add", "other.txt")
    _run(repo, "pre")
    _run(repo, "post")
    assert (_status(repo), _git(repo, "log", "-1", "--format=%s").strip()) == ("halluc", "init")


def test_no_change_leaves_a_marker_commit(repo):
    _run(repo, "pre")
    _run(repo, "post")
    assert "[HALLUCINATION]" in _git(repo, "log", "-1", "--format=%s")


def test_missing_pre_record_commits_nothing(repo):
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo), _git(repo, "log", "-1", "--format=%s").strip()) == (1, "no-pre", "init")


@pytest.mark.parametrize("cmd,want", [(("mv", "a.txt", "b.txt"), ["b.txt"]), (("rm", "-q", "a.txt"), [])])
def test_staged_rename_or_delete_is_committed(repo, cmd, want):
    _run(repo, "pre")
    _git(repo, *cmd)
    r = _run(repo, "post")
    left = [f for f in _git(repo, "ls-files").split() if f in ("a.txt", "b.txt")]
    assert (_status(repo), left, _git(repo, "status", "--porcelain").strip()) == ("ok", want, ""), r.stdout + r.stderr


def test_state_folder_is_never_committed_when_not_ignored(repo):
    (repo / ".gitignore").write_text("x\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "ignore 없음")
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    _run(repo, "post")
    assert (_status(repo), _last(repo)) == ("ok", ["a.txt"])


def _merging(repo):
    _git(repo, "checkout", "-qb", "side")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "side")
    _git(repo, "checkout", "-q", "-")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "main2")
    _git(repo, "merge", "-q", "-s", "ours", "--no-commit", "side")


@pytest.mark.parametrize("change", [False, True])
def test_merge_in_progress_is_not_concluded(repo, change):
    _merging(repo)
    _run(repo, "pre")
    if change:
        (repo / "a.txt").write_text("2\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo), (repo / ".git" / "MERGE_HEAD").exists(), _git(repo, "log", "-1", "--format=%s").strip()) == (
        1, "commit-failed", True, "main2")


def test_second_post_does_not_commit_later_work(repo):
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    _run(repo, "post")
    (repo / "later.txt").write_text("x\n", encoding="utf-8")
    _run(repo, "post")
    assert (_status(repo), _git(repo, "ls-files", "later.txt")) == ("no-pre", "")


@pytest.mark.parametrize("mode", ["pre", "post"])
@pytest.mark.parametrize("slug", ["feat/x", "../../../../esc_probe", "a\\b", ".."])
def test_name_that_leaves_the_state_folder_is_refused(repo, mode, slug):
    r = _run(repo, mode, slug)
    assert (r.returncode, list(repo.parent.glob("esc_probe*"))) == (1, [])


def test_rejected_commit_leaves_the_index_as_it_was(repo):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (repo / "mine.txt").write_text("m\n", encoding="utf-8")
    _git(repo, "add", "mine.txt")
    before = _git(repo, "ls-files", "-s")
    _run(repo, "pre")
    (repo / "a.txt").write_text("2\n", encoding="utf-8")
    (repo / "new.txt").write_text("n\n", encoding="utf-8")
    _run(repo, "post")
    assert (_status(repo), _git(repo, "ls-files", "-s")) == ("commit-failed", before)


def test_file_replaced_by_a_folder_is_committed(repo):
    _run(repo, "pre")
    (repo / "a.txt").unlink()
    (repo / "a.txt").mkdir()
    (repo / "a.txt" / "in.txt").write_text("n\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (_status(repo), [x for x in _git(repo, "ls-files").split() if x.startswith("a.txt")]) == ("ok", ["a.txt/in.txt"]), r.stdout


def test_mode_only_change_is_not_called_false_report(repo):
    _run(repo, "pre")
    _git(repo, "update-index", "--chmod=+x", "a.txt")
    r = _run(repo, "post")
    assert (r.returncode, "[HALLUCINATION]" in _git(repo, "log", "-1", "--format=%s")) == (0 if _status(repo) == "ok" else 1, False)


def test_user_work_in_the_same_file_is_not_committed(repo):
    """pre 때 미커밋이던 파일을 작업이 고치면 그 파일은 커밋하지 않고 알린다 — 스테이징 구분도 그대로 · 다른 파일은 커밋."""
    (repo / "a.txt").write_text("1\nSTAGED\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    (repo / "a.txt").write_text("1\nSTAGED\nUNSTAGED\n", encoding="utf-8")
    index = _git(repo, "ls-files", "-s", "a.txt")
    assert _run(repo, "pre").returncode == 0
    (repo / "a.txt").write_text("1\nSTAGED\nUNSTAGED\nCODEX\n", encoding="utf-8")
    (repo / "new.txt").write_text("n\n", encoding="utf-8")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo), _last(repo), _git(repo, "ls-files", "-s", "a.txt")) == (1, "unclear", ["new.txt"], index), r.stdout


@pytest.mark.parametrize("lose", ["untracked", "reverted"])
def test_lost_user_work_is_not_ok(repo, lose):
    """추적 안 된 사용자 파일을 지우거나 미커밋 변경을 되돌린 작업은 커밋도 없이 ok 로 적히던 것."""
    head = _git(repo, "rev-parse", "HEAD")
    f = repo / ("mine.txt" if lose == "untracked" else "a.txt")
    f.write_text("my work\n", encoding="utf-8")
    assert _run(repo, "pre").returncode == 0
    if lose == "untracked":
        f.unlink()
    else:
        _git(repo, "checkout", "--", "a.txt")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo), f.name in r.stdout, _git(repo, "rev-parse", "HEAD") == head) == (1, "unclear", True, True), r.stdout


def test_mixed_case_names_are_committed(repo):
    """정렬은 C 순서인데 비교는 PC 로케일 순서라, 대소문자가 섞인 이름이면 정상 작업이 commit-failed 로 끝나던 것."""
    names = ["README.md", "Zed.txt", "a.txt", "b_c.txt", "B-d.txt", "가.txt"]
    env = {**os.environ, "LC_ALL": "ko_KR.UTF-8", "LANG": "ko_KR.UTF-8"}
    cmd = [_bash(), "plugins/exec_orch/hooks/post-codex-verify.sh"]
    subprocess.run([*cmd, "pre", "t"], cwd=repo, env=env, capture_output=True, timeout=120, creationflags=NW, check=True)
    for n in names:
        (repo / n).write_text("2\n", encoding="utf-8")
    r = subprocess.run([*cmd, "post", "t"], cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120, creationflags=NW)
    assert (_status(repo), _last(repo)) == ("ok", sorted(names)), r.stdout + r.stderr


def test_commit_removed_by_the_task_is_not_ok(repo):
    (repo / "a.txt").write_text("mine\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "user work")
    _run(repo, "pre")
    _git(repo, "reset", "-q", "--hard", "HEAD~1")
    r = _run(repo, "post")
    assert (r.returncode, _status(repo)) == (1, "unclear"), r.stdout + r.stderr


def test_second_post_after_unclear_does_not_commit_later_work(repo):
    (repo / "a.txt").write_text("my work\n", encoding="utf-8")
    _run(repo, "pre")
    (repo / "a.txt").write_text("codex\n", encoding="utf-8")
    _run(repo, "post")
    assert _status(repo) == "unclear"
    (repo / "later.txt").write_text("x\n", encoding="utf-8")
    _run(repo, "post")
    assert (_status(repo), _git(repo, "ls-files", "later.txt")) == ("no-pre", "")


def test_kit_installed_in_a_subfolder_commits(repo):
    """저장소의 하위 폴더에 설치하면 목록은 최상위 기준, 커밋은 현재 폴더 기준이라 정상 작업이 늘 commit-failed 로 끝나던 것."""
    app = repo / "app"
    (app / "plugins" / "exec_orch" / "hooks").mkdir(parents=True)
    shutil.copy(repo / "plugins" / "exec_orch" / "hooks" / "post-codex-verify.sh", app / "plugins" / "exec_orch" / "hooks")
    shutil.copy(repo / ".gitignore", app)
    (app / "a.txt").write_text("1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "app")
    _run(app, "pre")
    (app / "a.txt").write_text("2\n", encoding="utf-8")
    (app / "new.txt").write_text("n\n", encoding="utf-8")
    r = _run(app, "post")
    assert (_status(app), _last(repo), _git(repo, "status", "--porcelain").strip()) == ("ok", ["app/a.txt", "app/new.txt"], ""), r.stdout + r.stderr


def test_same_size_edit_in_the_same_second_is_seen(repo):
    """비교용 색인을 새 시각으로 복사하면 git 의 같은 시각 재검사가 사라져, 크기가 같은 수정을 «변경 0» 으로 보던 것."""
    f, idx = repo / "a.txt", repo / ".git" / "index"
    _run(repo, "pre")
    t = f.stat().st_mtime_ns
    f.write_text("2\n", encoding="utf-8")
    os.utime(f, ns=(t, t))
    os.utime(idx, ns=(t, t))
    r = _run(repo, "post")
    assert (_status(repo), _last(repo)) == ("ok", ["a.txt"]), r.stdout + r.stderr


def test_every_documented_post_call_has_a_pre_call():
    bad = []
    for d in (ROOT / "plugins", ROOT / ".claude" / "commands", ROOT / ".claude" / "rules", ROOT / ".claude" / "skills"):
        for f in d.rglob("*.md"):
            s = f.read_text(encoding="utf-8", errors="replace")
            if "post-codex-verify.sh post" in s and "post-codex-verify.sh pre" not in s:
                bad.append(f.relative_to(ROOT).as_posix())
    assert bad == []
