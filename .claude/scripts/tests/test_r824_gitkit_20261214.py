"""R824 공통 git fixture(_gitkit.init_repo) — 진짜 git init 과 같은 결과인지 · 시험 간 오염이 없는지."""
import subprocess
from pathlib import Path
import pytest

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


def test_init_repo_refuses_existing_repo_and_readme_conflict(tmp_path):
    """R375 리뷰 bd1da889: 템플릿 복사가 기존 저장소·기존 파일을 덮어쓰지 않는다 (거부) · 일반 파일만 있는 폴더는 보존하며 초기화."""
    import subprocess as sp
    existing = tmp_path / "has_git"
    existing.mkdir()
    sp.run(["git", "init", "-q", str(existing)], check=True, capture_output=True)
    sp.run(["git", "-C", str(existing), "config", "user.name", "keep-me"], check=True)
    with pytest.raises(FileExistsError):
        init_repo(existing)
    assert sp.run(["git", "-C", str(existing), "config", "user.name"], capture_output=True, text=True).stdout.strip() == "keep-me"
    bare = tmp_path / "bare.git"
    sp.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
    with pytest.raises(FileExistsError):
        init_repo(bare, bare=True)
    clash = tmp_path / "clash"
    clash.mkdir()
    (clash / "README.txt").write_text("user content", encoding="utf-8")
    with pytest.raises(FileExistsError):
        init_repo(clash, commit=True)
    assert (clash / "README.txt").read_text(encoding="utf-8") == "user content" and not (clash / ".git").exists()
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "keep.txt").write_text("k", encoding="utf-8")
    init_repo(plain)
    assert (plain / ".git").is_dir() and (plain / "keep.txt").read_text(encoding="utf-8") == "k"


def test_23538762_failed_template_build_does_not_poison_slot(tmp_path, monkeypatch):
    """23538762 #8 실패 복구: 템플릿 만들기(_build)가 중간에 실패하면 반쯤 만든 폴더 t<N> 이 남고 _TPL 에는 없어
    다음 호출이 같은 이름으로 mkdir → FileExistsError — 한 번의 일시 git 실패로 그 일꾼의 같은 종류 저장소가 끝까지 막혔다.
    (GITKIT_SRC = 옛 판 역검증)"""
    import importlib.util
    import os
    src = os.environ.get("GITKIT_SRC") or str(Path(__file__).resolve().parent / "_gitkit.py")
    sp = importlib.util.spec_from_file_location("gitkit_23538762", src)
    gk = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(gk)
    monkeypatch.setattr(gk, "_BASE", [tmp_path / "base"])
    (tmp_path / "base").mkdir()
    real = gk._git
    state = {"n": 0}

    def flaky(cwd, *args):
        if args[:1] == ("commit",) and state["n"] == 0:
            state["n"] += 1
            raise subprocess.CalledProcessError(1, ["git", "commit"])
        return real(cwd, *args)

    monkeypatch.setattr(gk, "_git", flaky)
    with pytest.raises(subprocess.CalledProcessError):
        gk.init_repo(tmp_path / "a", branch="m23538762", commit=True)
    r = gk.init_repo(tmp_path / "b", branch="m23538762", commit=True)     # 두 번째는 git 정상 → 만들어져야 함
    assert (r / ".git").is_dir() and (r / "README.txt").read_text(encoding="utf-8") == "init\n"


def test_96_9_stale_marked_template_swept_unmarked_and_fresh_kept(tmp_path):
    """96차 #9: 일꾼 강제 종료로 atexit 이 안 돌면 gitkit-tpl-* 가 계속 쌓였다(381개) — 표식 있는 오래된 폴더만 지우고
    표식 없는 폴더(예전 잔여·사람 폴더)와 지금 쓰는 폴더는 남긴다. (GITKIT_SRC = 옛 판 역검증 · 옛 판엔 정리 없음)"""
    import importlib.util
    import os
    import time
    src = os.environ.get("GITKIT_SRC") or str(Path(__file__).resolve().parent / "_gitkit.py")
    sp = importlib.util.spec_from_file_location("gitkit_96_9", src)
    gk = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(gk)
    assert hasattr(gk, "_sweep_stale"), "옛 판: 강제 종료 잔여를 정리하는 경로 없음"
    old, fresh, unmarked = (tmp_path / f"gitkit-tpl-{n}" for n in ("old", "fresh", "plain"))
    for d in (old, fresh, unmarked):
        d.mkdir()
        (d / "r").mkdir()
    (old / gk._OWNER).write_text("1 0\n", encoding="utf-8")
    (fresh / gk._OWNER).write_text("2 0\n", encoding="utf-8")
    t = time.time() - gk.STALE_S - 60
    os.utime(old / gk._OWNER, (t, t))
    os.utime(unmarked, (t, t))
    other = tmp_path / "keep-me"
    other.mkdir()
    os.utime(other, (t, t))
    assert gk._sweep_stale(tmp_path) == 1
    assert not old.exists()
    assert fresh.is_dir() and unmarked.is_dir() and other.is_dir()


def test_96_9_readonly_git_objects_removed(tmp_path):
    """96차 #9 실측 원인: rmtree(ignore_errors=True) 가 Windows 읽기 전용 .git/objects 를 못 지우고 조용히 남겼다
    (실제 저장소 템플릿으로 확인 · GITKIT_SRC = 옛 판 역검증)"""
    import importlib.util
    import os
    src = os.environ.get("GITKIT_SRC") or str(Path(__file__).resolve().parent / "_gitkit.py")
    sp = importlib.util.spec_from_file_location("gitkit_96_9b", src)
    gk = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(gk)
    assert hasattr(gk, "_rmtree"), "옛 판: atexit 이 rmtree(ignore_errors=True) 라 읽기 전용 객체가 남음"
    d = tmp_path / "gitkit-tpl-ro"
    gk._build(d / "r", False, "m969", ("t", "t@t"), True)
    assert any(not os.access(p, os.W_OK) for p in (d / "r" / ".git" / "objects").rglob("*") if p.is_file())
    gk._rmtree(d)
    assert not d.exists()
