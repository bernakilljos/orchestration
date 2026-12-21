"""R375 a4ca50f0 보완 (12-21 리뷰 62edd73a): git 색인 자원 = 실제 색인 정체로 판정.
반례: 'git add' 와 'git -C . add' · 절대 경로 -C · 따옴표 안 공백 경로가 같은 저장소인데 병렬 판정(또는 도출 누락)."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import agent_registry as ar  # noqa: E402


def _p(i, cmd, cwd=None):
    t = {"id": i, "prompt": cmd, "allow_paths": []}
    if cwd:
        t["cwd"] = str(cwd)
    return t


def _git(*a, cwd):
    subprocess.run(["git", *a], cwd=str(cwd), check=True, capture_output=True)


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git("init", "-q", cwd=path)
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i", cwd=path)
    return path


def test_same_repo_aliases_conflict(tmp_path):
    r = _repo(tmp_path / "r")
    (r / "sub").mkdir()
    base = _p("a", "git add a", cwd=r)
    for other in ("git -C . add b", f"git -C {r.as_posix()} commit -m x", f"git -C {str(r).upper()} add c",
                  "git -C .. add d"):
        cwd = r / "sub" if "-C .." in other else r
        assert ar._conflicts(base, _p("b", other, cwd=cwd)), other
    # 하위 폴더에서 -C 없이 실행해도 같은 저장소 색인
    assert ar._conflicts(base, _p("c", "git add x", cwd=r / "sub"))


def test_quoted_path_with_space(tmp_path):
    r = _repo(tmp_path / "my repo")
    a = _p("a", f'git -C "{r.as_posix()}" add a', cwd=tmp_path)
    b = _p("b", "git commit -m x", cwd=r)
    assert ar.derive_resources(a)            # 종전: 공백 경로면 도출 누락 ({})
    assert ar._conflicts(a, b)


def test_other_repo_and_other_worktree_parallel(tmp_path):
    r1, r2 = _repo(tmp_path / "r1"), _repo(tmp_path / "r2")
    assert not ar._conflicts(_p("a", "git add a", cwd=r1), _p("b", "git add b", cwd=r2))
    wt = tmp_path / "wt"
    _git("worktree", "add", "-q", "-b", "w", str(wt), cwd=r1)
    # 연결 worktree 는 자기 색인(.git/worktrees/<이름>/index) — 본 저장소와 병렬 가능 · 같은 worktree 별칭끼리는 충돌
    assert not ar._conflicts(_p("a", "git add a", cwd=r1), _p("b", "git add b", cwd=wt))
    assert ar._conflicts(_p("a", "git add a", cwd=wt), _p("b", f"git -C {wt.as_posix()} add b", cwd=r1))


def test_unresolvable_path_normalized_not_dropped(tmp_path):
    missing = tmp_path / "nope"
    a = _p("a", f"git -C {missing.as_posix()} add a", cwd=tmp_path)
    b = _p("b", "git -C nope add b", cwd=tmp_path)
    assert ar._conflicts(a, b)               # 저장소가 없어도 같은 경로 별칭은 같은 이름


def test_run_dag_cwd_used_when_task_has_no_cwd(tmp_path, monkeypatch):
    r = _repo(tmp_path / "r")
    monkeypatch.setattr(ar, "_DAG_CWD", str(r))
    monkeypatch.chdir(tmp_path)
    assert ar._conflicts(_p("a", "git add a"), _p("b", "git -C . commit -m x"))
