"""2026-12-14 사용자 지시 «github·svn·cicd 파일·용량 제한 동적으로» — lib/vcs_size_limits 실제 git 저장소 검증 (mock 아님).

큰 파일을 실제로 만들지 않고 환경 변수 한도(ORCH_VCS_FILE_*_MB)를 낮춰 같은 경로를 탄다. 호스트 판별은 원격 주소로."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import vcs_size_limits as vs  # noqa: E402

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="git 없음")


def _g(cwd, *a, check=True, env=None):
    return subprocess.run([GIT, "-C", str(cwd), *a], capture_output=True, text=True, check=check, env=env)


def _repo(tmp_path, url="https://github.com/x/y.git"):
    r = tmp_path / "w"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    _g(r, "config", "user.email", "t@t")
    _g(r, "config", "user.name", "t")
    _g(r, "config", "commit.gpgsign", "false")
    _g(r, "remote", "add", "origin", url)
    return r


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("ORCH_VCS_FILE_WARN_MB", raising=False)
    monkeypatch.delenv("ORCH_VCS_FILE_BLOCK_MB", raising=False)


def test_host_kind_from_remote_url():
    assert vs.limits("https://github.com/a/b.git")["kind"] == "github"
    assert vs.limits("git@github.com:a/b.git")["kind"] == "github"
    assert vs.limits("https://gitlab.example.com/a/b.git")["kind"] == "gitlab"
    assert vs.limits("svn://srv/repo")["kind"] == "svn"
    assert vs.limits("https://git.corp.local/a.git")["kind"] == "unknown"


def test_github_limits_are_verified_doc_values_and_others_unknown():
    gh = vs.limits("https://github.com/a/b.git")
    assert gh["verified"] and gh["warn"] == 50 * vs.MIB and gh["block"] == 100 * vs.MIB
    assert any("docs.github.com" in s for s in gh["source"])
    for url in ("https://gitlab.example.com/a.git", "svn://srv/r", "https://git.corp.local/a.git"):
        assert vs.limits(url)["block"] is None            # 서버 관리자 설정 = 미확인 → 차단 기준 없음


def test_staged_block_and_warn_by_env_override(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    (r / "big.bin").write_bytes(b"x" * 3000)
    (r / "mid.bin").write_bytes(b"x" * 1500)
    (r / "small.txt").write_text("ok")
    _g(r, "add", ".")
    monkeypatch.setenv("ORCH_VCS_FILE_WARN_MB", str(1000 / vs.MIB))
    monkeypatch.setenv("ORCH_VCS_FILE_BLOCK_MB", str(2000 / vs.MIB))
    lim = vs.limits(vs.remote_url(r), r)
    assert not lim["verified"] and lim["override"]
    res = vs.evaluate(vs.staged_items(r), lim)
    assert [p for p, _, _ in res["blocked"]] == ["big.bin"]
    assert [p for p, _, _ in res["warned"]] == ["mid.bin"]
    assert vs.main(["staged", "--root", str(r)]) == 1


def test_unknown_host_never_blocks(tmp_path):
    r = _repo(tmp_path, url="https://git.corp.local/a.git")
    (r / "f.bin").write_bytes(b"x" * 10)
    _g(r, "add", ".")
    assert vs.main(["staged", "--root", str(r)]) == 0


def test_github_workflow_file_500kb_rule(tmp_path):
    r = _repo(tmp_path)
    wf = r / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_bytes(b"#" * (500 * 1024 + 1))
    (wf / "ok.yml").write_bytes(b"#" * 100)
    _g(r, "add", ".")
    res = vs.evaluate(vs.staged_items(r), vs.limits(vs.remote_url(r), r))
    assert [p for p, _, _ in res["blocked"]] == [".github/workflows/ci.yml"]


def test_deleted_file_is_not_counted(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    (r / "big.bin").write_bytes(b"x" * 3000)
    _g(r, "add", ".")
    _g(r, "commit", "-qm", "a", "--no-verify")
    _g(r, "rm", "-q", "big.bin")
    monkeypatch.setenv("ORCH_VCS_FILE_BLOCK_MB", str(2000 / vs.MIB))
    assert vs.staged_items(r) == []


def test_local_json_overrides_host_limits(tmp_path):
    r = _repo(tmp_path, url="svn://srv/r")
    cfg = r / ".claude" / "config"
    cfg.mkdir(parents=True)
    (cfg / "vcs-limits.local.json").write_text(json.dumps(
        {"hosts": [{"kind": "svn", "file_block_mb": 2000 / vs.MIB}]}), encoding="utf-8")
    (r / "a.bin").write_bytes(b"x" * 3000)
    (r / "b.txt").write_text("ok")
    rc, msg = vs.check_files(r, ["a.bin", "b.txt"], "svn://srv/r")
    assert rc == 1 and "a.bin" in msg and "b.txt" not in msg


def _bare(tmp_path):
    b = tmp_path / "remote.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(b)], check=True)
    return b


def test_push_counts_only_commits_not_on_remote(tmp_path, monkeypatch):
    b = _bare(tmp_path)
    r = _repo(tmp_path, url=str(b))
    (r / "old.bin").write_bytes(b"x" * 3000)
    _g(r, "add", ".")
    _g(r, "commit", "-qm", "old", "--no-verify")
    _g(r, "push", "-q", "--no-verify", "origin", "main")
    old = _g(r, "rev-parse", "HEAD").stdout.strip()
    (r / "new.txt").write_text("small")
    _g(r, "add", ".")
    _g(r, "commit", "-qm", "new", "--no-verify")
    new = _g(r, "rev-parse", "HEAD").stdout.strip()
    items = vs.push_items(r, [(new, old)])
    assert {p for p, _ in items} == {"new.txt"}           # 이미 원격에 있는 old.bin 은 다시 세지 않음
    monkeypatch.setenv("ORCH_VCS_FILE_BLOCK_MB", str(2000 / vs.MIB))
    assert not vs.evaluate(items, vs.limits(str(b), r))["blocked"]
    # 원격 끝을 로컬이 모름(남이 먼저 push) → 추적 브랜치 기준으로 대체 (실패 X)
    assert vs.push_items(r, [(new, "f" * 40)]) is not None


def test_pre_push_hook_blocks_real_push_and_reverse(tmp_path):
    """설치기(install-git-hooks.sh)가 만든 실제 pre-push 훅으로 실제 push — 한도 초과 차단 · 훅 없으면 통과(역검증)."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash 없음")
    b = _bare(tmp_path)
    r = _repo(tmp_path, url=str(b))
    sc = r / ".claude" / "scripts"
    (sc / "lib").mkdir(parents=True)
    shutil.copy2(KIT / ".claude" / "scripts" / "install-git-hooks.sh", sc / "install-git-hooks.sh")
    shutil.copy2(LIB / "vcs_size_limits.py", sc / "lib" / "vcs_size_limits.py")
    (r / ".claude" / "config").mkdir()
    shutil.copy2(KIT / ".claude" / "config" / "vcs-limits.json", r / ".claude" / "config" / "vcs-limits.json")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r)}
    subprocess.run([bash, str(sc / "install-git-hooks.sh")], cwd=r, env=env, capture_output=True, check=True)
    assert "vcs_size_limits" in (r / ".git" / "hooks" / "pre-push").read_text(encoding="utf-8")
    assert "vcs_size_limits" in (r / ".git" / "hooks" / "pre-commit").read_text(encoding="utf-8")
    (r / "big.bin").write_bytes(b"x" * 3000)
    _g(r, "add", "big.bin")
    _g(r, "commit", "-qm", "big", "--no-verify")
    env_lim = {**os.environ, "ORCH_VCS_FILE_BLOCK_MB": str(2000 / vs.MIB)}
    p = _g(r, "push", "origin", "main", check=False, env=env_lim)
    assert p.returncode != 0 and "big.bin" in p.stderr, p.stderr
    assert _g(b, "rev-parse", "--verify", "-q", "refs/heads/main", check=False).returncode != 0   # 원격에 안 올라감
    p2 = _g(r, "push", "--no-verify", "origin", "main", check=False, env=env_lim)                  # 훅을 건너뛰면 올라감 = 훅이 막은 것
    assert p2.returncode == 0, p2.stderr


def test_svn_commit_hook_size_check_blocks_and_warn_does_not_short_circuit(tmp_path, monkeypatch):
    """svn commit PreToolUse 훅 배선: 한도 초과 = 차단(rc 2) · 경고만 = None (다음 검사인 문법 게이트로 진행해야 함)."""
    sys.path.insert(0, str(KIT / ".claude" / "hooks" / "tool"))
    sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
    import importlib
    h = importlib.import_module("pre_commit_full_check")
    (tmp_path / "a.bin").write_bytes(b"x" * 3000)
    monkeypatch.setenv("ORCH_VCS_FILE_BLOCK_MB", str(2000 / vs.MIB))
    r = h._svn_size_check(tmp_path, ["a.bin"])
    assert r is not None and r.rc == 2 and "a.bin" in r.err
    monkeypatch.delenv("ORCH_VCS_FILE_BLOCK_MB")
    monkeypatch.setenv("ORCH_VCS_FILE_WARN_MB", str(1000 / vs.MIB))
    assert h._svn_size_check(tmp_path, ["a.bin"]) is None
