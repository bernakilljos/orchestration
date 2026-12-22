"""R375 c73a4a08 잔여(12-22): «패키지 변경 및 publish 직전 변경 시험 원문 확인».
기존 4f65157a 시험은 _packages 를 가짜로 바꿨다 → 여기서는 **실제 importlib.metadata** 에 dist-info 를 넣고 빼서 패키지 변경을 재현한다.
게시 직전 변경도 실제 git 인덱스를 시험 도중 바꿔 실제 publish() 로 확인 (mock 없음 · runner 만 가짜 시험 실행기)."""
import importlib
import importlib.util
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from tests._gitkit import init_repo  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
# 역검증용: MUTANT_GATE_ISOLATED 가 있으면 결함 주입 사본을 시험 (기본은 실제 파일)
_spec = importlib.util.spec_from_file_location("gate_isolated_c73a_res", os.environ.get("MUTANT_GATE_ISOLATED") or ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


@pytest.fixture
def tmp_path():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        yield Path(d)


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    init_repo(repo, user=None)
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "init")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    return repo


def _add_dist(site: Path, ver: str):
    d = site / ("fakepkg_zz-%s.dist-info" % ver)
    d.mkdir(parents=True, exist_ok=True)
    (d / "METADATA").write_text("Metadata-Version: 2.1\nName: fakepkg-zz\nVersion: %s\n" % ver, encoding="utf-8")
    importlib.invalidate_caches()
    return d


def _remove_dist(d: Path):
    (d / "METADATA").unlink()
    d.rmdir()
    importlib.invalidate_caches()


def test_real_package_install_and_remove_changes_fresh_key_not_cached(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.setattr(gi, "_ENV_CACHE", {})
    base = gi.env_key()
    assert base is not None
    d = _add_dist(site, "1.0")
    assert "fakepkg-zz==1.0" in gi._packages()                 # 실제 패키지 목록에 보임
    assert gi.env_key() == base                                # 캐시: 설치가 안 보임 (프로세스 수명 캐시 · 설계)
    k1 = gi.env_key_fresh()
    assert k1 != base                                          # 다시 읽으면 바뀜
    d2 = _add_dist(site, "2.0")                                # 같은 패키지 판만 바뀜 → 또 다른 지문
    _remove_dist(d)
    k2 = gi.env_key_fresh()
    assert k2 not in (base, k1)
    _remove_dist(d2)
    assert gi.env_key_fresh() == base                          # 제거하면 원래 지문 복귀


def test_reusable_denied_after_real_package_change(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.setattr(gi, "_ENV_CACHE", {})
    monkeypatch.setattr(gi, "reuse_disabled", lambda: False)
    tree, head = "t" * 40, "h" * 40
    rec = {"tree": tree, "status": "pass", "isolated": {"head": head, "env": gi.env_key()}}
    assert gi.reusable(rec, tree, head)                        # 대조군: 같은 환경이면 재사용
    d = _add_dist(site, "1.0")
    gi.env_key_fresh()                                         # 판정 직전 다시 읽기 (run·share 경로가 하는 일)
    assert not gi.reusable(rec, tree, head)                    # 패키지가 바뀌었으니 재사용 X
    _remove_dist(d)


def _result_runner(restage=None):
    def run(wt):
        if restage:
            restage()                                          # 시험 도중 메인 인덱스가 바뀜 (게시 직전 변경)
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": "pass", "at": int(time.time())}), encoding="utf-8")
        return 0
    return run


def test_index_changed_before_publish_keeps_canonical_untouched(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    monkeypatch.setattr(gi, "_ENV_CACHE", {})
    repo = _repo(tmp_path)
    canonical = repo / gi.GATE_REL

    def restage():
        (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
        _git(repo, "add", "a.py")                              # 코드 지문이 달라지는 변경
    tested_tree = _git(repo, "write-tree")
    rc = gi.run(repo, _result_runner(restage))
    assert _git(repo, "write-tree") != tested_tree
    assert rc == 4                                             # 통과했지만 «정본 복사 안 함» 코드
    assert not canonical.exists()                              # 정본에 옛 트리 결과가 올라가지 않음
    per_tree = repo / ".claude" / "state" / ("regression-gate.%s.json" % tested_tree[:12])
    assert per_tree.exists()                                   # 트리별 결과는 보존


def test_publish_direct_stale_tree_refused_then_current_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(gi, "_ENV_CACHE", {})
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    res = tmp_path / "res.json"
    res.write_text(json.dumps({"tree": t1, "status": "pass", "at": int(time.time())}), encoding="utf-8")
    (repo / "a.py").write_text("x = 9\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    assert gi.publish(repo, t1, res) is False                  # 게시 직전 인덱스가 바뀜 → 거부
    assert not (repo / gi.GATE_REL).exists()
    t2 = _git(repo, "write-tree")
    res.write_text(json.dumps({"tree": t2, "status": "pass", "at": int(time.time())}), encoding="utf-8")
    assert gi.publish(repo, t2, res) is True                   # 대조군: 현재 트리는 게시됨
    assert json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["tree"] == t2
