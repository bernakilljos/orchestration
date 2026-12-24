"""R375 a4ca50f07cd98f13 잔여 (12-23 판정 · 증거 a4ca50f0_callpath_derivation_20261223.md § 3): git 작업 자원 충돌 오판.
반례: 작업 cwd 가 다른 저장소인데 `cd <저장소> && git add` · `git -C "$변수" add` 를 작업 cwd 색인으로 단정해 «충돌 없음».
계약: 앞선 cd·-C 가 글자로 확정되면 그 저장소 색인 · 확정 못 하면 UNKNOWN(git:index@?) = 모든 git 색인과 충돌 가능(직렬) ·
git 색인을 안 쓰는 작업·읽기 전용 git 은 막지 않음. 역검증: A4CA50F0_LIB_DIR 로 수정 전 agent_registry.py 사본 폴더 지정."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ.get("A4CA50F0_LIB_DIR") or str(Path(__file__).resolve().parents[1] / "lib"))
import agent_registry as ar  # noqa: E402


def _p(i, cmd, cwd=None, **kw):
    t = {"id": i, "prompt": "", "command": cmd, "allow_paths": [], **kw}
    if cwd:
        t["cwd"] = str(cwd)
    return t


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=str(path), check=True, capture_output=True)
    return path


@pytest.fixture()
def repos(tmp_path):
    return _repo(tmp_path / "kit"), _repo(tmp_path / "target")


def test_normal_same_and_different_repo(repos):
    """정상 입력 · 기존 계약(수정 전 판도 통과)."""
    kit, target = repos
    base = _p("a", "git add y", cwd=kit)
    assert ar._conflicts(base, _p("b", "git commit -m x", cwd=kit))
    assert ar._conflicts(base, _p("c", f"git -C {kit.as_posix()} add z", cwd=target))
    assert not ar._conflicts(base, _p("d", "git add z", cwd=target))
    assert ar.derive_resources(_p("g", "git commit -m x")) == {"git:index": "w"}
    assert ar.derive_resources(_p("h", "git -C ../other add .")) == {"git:index:../other": "w"}
    assert ar.derive_resources(_p("i", "git status && git log -3")) == {}


def test_cd_to_other_repo_is_that_repos_index(repos):
    kit, target = repos
    base = _p("a", "git add y", cwd=kit)
    for cmd in (f"cd {kit.as_posix()} && git add z", f'cd "{kit}" && git commit -m x', f"pushd {kit.as_posix()}; git add z",
                f"Set-Location {kit}; git add z", f"cd {target.as_posix()} && cd ../kit && git add z",
                f"cd {target.as_posix()} && git -C ../kit add z"):
        t = _p("b", cmd, cwd=target)
        assert ar._conflicts(base, t), cmd
        assert not ar._conflicts(_p("x", "git add q", cwd=target), t), cmd     # 확정된 경로 = 작업 cwd 저장소와는 충돌 아님
    # 명령이 prompt 필드에 있어도 같음 (기존 시험과 같은 입력 모양)
    assert ar._conflicts(base, {"id": "p", "prompt": f"cd {kit.as_posix()} && git add z", "allow_paths": [], "cwd": str(target)})


@pytest.mark.skipif(os.name != "nt", reason="Git Bash 드라이브 경로(/c/…)는 Windows 전용")
def test_git_bash_drive_path(repos):
    kit, target = repos
    msys = "/" + kit.drive[0].lower() + kit.as_posix()[2:]
    assert ar._conflicts(_p("a", "git add y", cwd=kit), _p("b", f"cd {msys} && git add z", cwd=target))


_ENV = "GIT_" + "INDEX_FILE"
UNKNOWN_CMDS = [
    'K=/somewhere; git -C "$K" add z',
    'cd "$REPO" && git add z',
    "cd %KIT% && git commit -m x",
    "cd $(git rev-parse --show-toplevel) && git add z",
    "cd ~/proj && git add z",
    "cd && git add z",
    "cd - && git add z",
    "pushd sub; popd; git add z",
    "(cd sub && ls); git add z",
    "git --git-dir=x/.git --work-tree=x add z",
    _ENV + "=idx git add z",
]


@pytest.mark.parametrize("cmd", UNKNOWN_CMDS)
def test_unresolvable_target_is_unknown_not_no_conflict(repos, cmd):
    kit, target = repos
    t = _p("u", cmd, cwd=target)
    assert ar.derive_resources(t) == {"git:index:?": "w"}, cmd
    assert ar._resource_sets(t)[1] == {"git:index@?"}
    for other in (_p("a", "git add y", cwd=kit), _p("b", "git commit -m x", cwd=target), _p("c", 'git -C "$X" add q', cwd=kit)):
        assert ar._conflicts(t, other) and ar._conflicts(other, t), (cmd, other["command"])
    by_id = {"a": _p("a", "git add y", cwd=kit), "u": t}
    assert ar._conflict_free(["a", "u"], by_id) == ["a"] and ar._conflict_free(["u", "a"], by_id) == ["u"]   # 같은 wave 금지 (직렬)
    ws = ar.wave_states(["a", "u"], ["a"], ["a"], {"a": 1, "u": 1}, by_id)
    assert ws["conflict_wait"] == {"u": ["a"]}


def test_unknown_does_not_block_unrelated_work(repos):
    kit, target = repos
    u = _p("u", 'git -C "$K" add z', cwd=target)
    for cmd in ("git status", "git log --oneline -3", "python app.py --port 8080", "sqlite3 a.db 'select 1'", "pytest -q"):
        assert not ar._conflicts(u, _p("o", cmd, cwd=kit)), cmd
    by_id = {"u": u, "o": _p("o", "pytest -q", cwd=kit), "r": _p("r", "git diff --stat", cwd=kit)}
    assert ar._conflict_free(["o", "r", "u"], by_id) == ["o", "r", "u"]


def test_config_option_is_not_a_path_and_declared_dynamic_is_unknown(repos):
    kit, target = repos
    assert ar.derive_resources(_p("c", "git -c user.name=x commit -m a")) == {"git:index": "w"}
    assert ar._conflicts(_p("a", "git add y", cwd=kit), _p("c", "git -c user.name=x commit -m a", cwd=kit))
    declared = {"id": "d", "prompt": "색인 갱신", "allow_paths": [], "cwd": str(target), "resources": {"git:index:$K": "w"}}
    assert ar._resource_sets(declared)[1] == {"git:index@?"}
    assert ar._conflicts(declared, _p("a", "git add y", cwd=kit))
