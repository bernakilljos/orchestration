"""R824 공통 git fixture(_gitkit.init_repo) — 진짜 git init 과 같은 결과인지 · 시험 간 오염이 없는지."""
import subprocess
from pathlib import Path

from tests._gitkit import init_repo


def _out(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout.strip()


def test_same_as_real_init_branch_and_user(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@t"]):
        subprocess.run(["git", "-C", str(real), *a], check=True)
    fast = init_repo(tmp_path / "fast", branch="main")
    for r in (real, fast):
        assert _out(r, "rev-parse", "--is-inside-work-tree") == "true"
        assert _out(r, "symbolic-ref", "--short", "HEAD") == "main"
        assert _out(r, "config", "user.email") == "t@t"
        assert _out(r, "status", "--porcelain") == ""
    # 복사본이 자기 폴더를 저장소 최상위로 인식 (원본 경로를 가리키지 않음)
    assert Path(_out(fast, "rev-parse", "--show-toplevel")).resolve() == fast.resolve()


def test_copies_are_independent(tmp_path):
    a = init_repo(tmp_path / "a", branch="main", commit=True)
    (a / "x.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "-C", str(a), "add", "x.txt"], check=True)
    subprocess.run(["git", "-C", str(a), "commit", "-q", "-m", "a only"], check=True)
    subprocess.run(["git", "-C", str(a), "config", "user.email", "changed@x"], check=True)
    b = init_repo(tmp_path / "b", branch="main", commit=True)
    assert _out(b, "rev-list", "--count", "HEAD") == "1"       # a 의 커밋이 새지 않음
    assert not (b / "x.txt").exists()
    assert _out(b, "config", "user.email") == "t@t"              # a 의 설정 변경이 새지 않음
    assert _out(a, "rev-list", "--count", "HEAD") == "2"


def test_existing_files_kept_like_git_init(tmp_path):
    d = tmp_path / "w"
    d.mkdir()
    (d / "keep.txt").write_text("k", encoding="utf-8")
    init_repo(d)
    assert (d / "keep.txt").read_text(encoding="utf-8") == "k"
    assert "keep.txt" in _out(d, "status", "--porcelain")      # 추적 안 된 파일로 보임 = git init 과 같음


def test_bare_remote_push_roundtrip(tmp_path):
    remote = init_repo(tmp_path / "remote.git", bare=True, branch="main", user=None)
    assert _out(remote, "rev-parse", "--is-bare-repository") == "true"
    w = init_repo(tmp_path / "w", branch="main", commit=True)
    subprocess.run(["git", "-C", str(w), "remote", "add", "origin", str(remote)], check=True)
    subprocess.run(["git", "-C", str(w), "push", "-q", "origin", "main"], check=True, capture_output=True)
    assert _out(remote, "rev-list", "--count", "main") == "1"
    # 다음 bare 복사본은 앞 push 결과를 갖지 않음
    r2 = init_repo(tmp_path / "remote2.git", bare=True, branch="main", user=None)
    assert subprocess.run(["git", "-C", str(r2), "rev-parse", "--verify", "-q", "main"], capture_output=True).returncode != 0
