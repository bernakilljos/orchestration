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


# ── R375 68f8924b 검토 보완 반례 ──────────────────────────────────────────────

@pytest.mark.parametrize("url,kind", [
    ("https://github.com.evil.example/a/b.git", "unknown"),        # 호스트 뒤에 붙은 가짜 도메인
    ("https://evil.example/github.com/a.git", "unknown"),          # 경로 속 github.com
    ("https://github.com:pw@evil.example/a.git", "unknown"),       # 사용자 정보 속 github.com
    ("git@evil.example:github.com/a.git", "unknown"),              # SCP 경로 속
    ("C:/repos/github.com/a", "unknown"),                          # Windows 로컬 경로
    ("https://user@github.com:443/a/b.git", "github"),             # 사용자 정보·포트 제거
    ("ssh://git@github.com/a/b.git", "github"),
    ("git@github.com:a/b.git", "github"),
    ("https://GitHub.COM/a/b", "github"),
    ("https://notgithub.com/a", "unknown"),                        # 하위 도메인 아님
    ("https://gitlab.corp.example/a.git", "gitlab"),               # 점 없는 이름 = 호스트 한 마디
    ("https://mygitlab.example/a.git", "unknown"),
    ("svn+ssh://srv/r", "svn"),
    ("https://srv.example/svn/repo", "svn"),
])
def test_host_rule_exact_hostname(url, kind):
    assert vs.limits(url)["kind"] == kind


def test_local_host_override_wins_over_kit_rule(tmp_path):
    cfg = tmp_path / ".claude" / "config"
    cfg.mkdir(parents=True)
    (cfg / "vcs-limits.local.json").write_text(json.dumps({"hosts": [
        {"kind": "corp-ghes", "match": ["ghes.github.com"], "file_block_mb": 1, "file_warn_mb": 0.5}]}), encoding="utf-8")
    lim = vs.limits("https://ghes.github.com/a.git", tmp_path)
    assert lim["kind"] == "corp-ghes" and lim["block"] == 1 * vs.MIB
    assert vs.limits("https://github.com/a.git", tmp_path)["kind"] == "github"


def test_invalid_policy_values_ignored_and_reported(tmp_path, monkeypatch):
    cfg = tmp_path / ".claude" / "config"
    cfg.mkdir(parents=True)
    (cfg / "vcs-limits.local.json").write_text(
        '{"hosts": [{"kind": "svn", "file_block_mb": NaN, "file_warn_mb": -5},'
        ' {"kind": "github", "file_block_mb": Infinity, "path_limits": [{"glob": "x/*", "block_kb": "big"}]},'
        ' "junk", {"nokind": 1}], "unknown": [1]}', encoding="utf-8")
    lim = vs.limits("svn://s/r", tmp_path)
    assert lim["block"] is None and lim["warn"] is None
    assert any("NaN" in b or "nan" in b for b in lim["invalid"]) and any("-5" in b for b in lim["invalid"])
    gh = vs.limits("https://github.com/a", tmp_path)
    assert gh["block"] == 100 * vs.MIB                                 # 잘못된 덮어쓰기 = 무시 · 정본 값 유지
    assert all(pl["glob"] != "x/*" for pl in gh["path_limits"])
    monkeypatch.setenv("ORCH_VCS_FILE_BLOCK_MB", "nan")
    monkeypatch.setenv("ORCH_VCS_FILE_WARN_MB", "abc")
    lim = vs.limits("https://github.com/a", tmp_path)
    assert lim["block"] == 100 * vs.MIB and lim["warn"] == 50 * vs.MIB and not lim["override"]
    assert "잘못된 한도 설정" in vs.report({"blocked": [], "warned": [], "unknown": [], "checked": 1}, lim, "커밋")
    (cfg / "vcs-limits.local.json").write_text("[1, 2]", encoding="utf-8")   # 최상위 구조 오류
    assert vs.limits("svn://s/r", tmp_path)["invalid"]


def test_missing_object_is_unmeasured_not_zero_and_gitlink_skipped(tmp_path):
    r = _repo(tmp_path)
    (r / "ok.txt").write_text("ok")
    _g(r, "add", "ok.txt")
    _g(r, "update-index", "--add", "--cacheinfo", "100644,%s,ghost.bin" % ("1" * 40))
    _g(r, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % ("2" * 40))
    items = dict(vs.staged_items(r))
    assert items["ghost.bin"] is None and "sub" not in items and items["ok.txt"] == 2
    assert vs.main(["staged", "--root", str(r)]) == 2                  # 미측정 = 통과(0) 아님


def _commit(r, msg):
    _g(r, "add", "-A")
    _g(r, "commit", "-qm", msg, "--no-verify")
    return _g(r, "rev-parse", "HEAD").stdout.strip()


def test_push_excludes_only_target_remote_objects(tmp_path):
    """다른 원격에만 있는 큰 파일은 새 원격으로 push 할 때 빼면 안 된다 (종전 --remotes 전체 제외 결함)."""
    other, target = tmp_path / "other.git", tmp_path / "target.git"
    for b in (other, target):
        subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(b)], check=True)
    r = _repo(tmp_path, url=str(target))
    _g(r, "remote", "add", "other", str(other))
    (r / "big.bin").write_bytes(b"x" * 3000)
    head = _commit(r, "big")
    _g(r, "push", "-q", "--no-verify", "other", "main")                 # other 에만 올라감 → refs/remotes/other/main
    got = {p for p, _ in vs.push_items(r, [(head, "0" * 40)], "origin")}
    assert "big.bin" in got                                             # target(origin) 에는 없음 → 세어야 함
    assert vs.push_items(r, [(head, "0" * 40)], "other") == []          # other 로는 이미 있음
    assert "big.bin" in {p for p, _ in vs.push_items(r, [(head, "0" * 40)], str(target))}   # URL push = 보수적 전부


def test_push_same_blob_multiple_paths_and_special_names(tmp_path):
    b = _bare(tmp_path)
    r = _repo(tmp_path, url=str(b))
    body = b"#" * (500 * 1024 + 1)
    (r / "keep.yml").write_bytes(body)
    head = _commit(r, "a")
    _g(r, "push", "-q", "--no-verify", "origin", "main")
    wf = r / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_bytes(body)                                   # 같은 blob · 원격에 이미 있음 → 경로 새로
    (r / "한글 파일 이름.txt").write_text("가")
    new = _commit(r, "b")
    items = vs.push_items(r, [(new, head)], "origin")
    paths = {p for p, _ in items}
    assert "한글 파일 이름.txt" in paths
    assert ".github/workflows/ci.yml" in paths                         # 원격에 이미 있는 blob 이라도 새 경로는 따로 센다
    res = vs.evaluate(items, vs.limits("https://github.com/a/b", r))
    assert [p for p, _, _ in res["blocked"]] == [".github/workflows/ci.yml"]   # 경로 한도(500 KB) 적용 · keep.yml 은 원격에 있음


def test_svn_size_check_warning_surfaced_and_failure_not_silent(tmp_path, monkeypatch):
    sys.path.insert(0, str(KIT / ".claude" / "hooks" / "tool"))
    sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
    import importlib
    h = importlib.import_module("pre_commit_full_check")
    (tmp_path / "a.bin").write_bytes(b"x" * 3000)
    monkeypatch.setenv("ORCH_VCS_FILE_WARN_MB", str(1000 / vs.MIB))
    warn = []
    assert h._svn_size_check(tmp_path, ["a.bin"], warn) is None
    assert warn and "a.bin" in warn[0] and "URL 확인 실패" in warn[0]   # svn 작업본 아님 → 서버 URL 미확인 명시
    warn = []
    assert h._svn_size_check(None, ["a.bin"], warn) is None            # 검사기 예외 = 막지 않되 미측정 알림
    assert warn and "미측정" in warn[0]


def test_check_files_uses_real_server_url_when_given(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 3000)
    cfg = tmp_path / ".claude" / "config"
    cfg.mkdir(parents=True)
    (cfg / "vcs-limits.local.json").write_text(json.dumps({"hosts": [
        {"kind": "corp-svn", "match": ["svn.corp.example"], "file_block_mb": 2000 / vs.MIB}]}), encoding="utf-8")
    rc, msg = vs.check_files(tmp_path, ["a.bin"], "https://svn.corp.example/repos/x")
    assert rc == 1 and "corp-svn" in msg
    rc, _ = vs.check_files(tmp_path, ["a.bin"], "svn://other/r")
    assert rc == 0


def _install(r, bash):
    sc = r / ".claude" / "scripts"
    (sc / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copy2(KIT / ".claude" / "scripts" / "install-git-hooks.sh", sc / "install-git-hooks.sh")
    shutil.copy2(LIB / "vcs_size_limits.py", sc / "lib" / "vcs_size_limits.py")
    (r / ".claude" / "config").mkdir(exist_ok=True)
    shutil.copy2(KIT / ".claude" / "config" / "vcs-limits.json", r / ".claude" / "config" / "vcs-limits.json")
    return subprocess.run([bash, str(sc / "install-git-hooks.sh")], cwd=r, capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(r)}, check=True)


def test_installer_preserves_user_hooks_and_passes_stdin(tmp_path):
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash 없음")
    b = _bare(tmp_path)
    r = _repo(tmp_path, url=str(b))
    hooks = r / ".git" / "hooks"
    seen = tmp_path / "seen.txt"
    (hooks / "pre-commit").write_text("#!/usr/bin/env bash\necho user-pc >> '%s'\n" % seen.as_posix(), encoding="utf-8")
    (hooks / "pre-push").write_text("#!/usr/bin/env bash\n# git lfs pre-push 흉내: 표준 입력을 읽는다\ncat >> '%s'\n"
                                    % seen.as_posix(), encoding="utf-8")
    _install(r, bash)
    assert (hooks / "pre-commit.user").exists() and (hooks / "pre-push.user").exists()
    assert "vcs_size_limits" in (hooks / "pre-push").read_text(encoding="utf-8")
    before = {p.name: p.read_text(encoding="utf-8") for p in hooks.iterdir() if p.is_file()}
    _install(r, bash)                                                   # 다시 설치 = 변화 없음 (.user 덮어쓰기 X)
    assert {p.name: p.read_text(encoding="utf-8") for p in hooks.iterdir() if p.is_file()} == before
    (r / "a.txt").write_text("a")
    _g(r, "add", "a.txt")
    _g(r, "commit", "-qm", "a")                                         # 훅 경유 커밋
    assert "user-pc" in seen.read_text(encoding="utf-8")
    p = _g(r, "push", "origin", "main", check=False)
    assert p.returncode == 0, p.stderr
    assert "refs/heads/main" in seen.read_text(encoding="utf-8")       # 사용자 pre-push 가 갱신 ref 목록을 받음
    (r / "big.bin").write_bytes(b"x" * 3000)
    _g(r, "add", "big.bin")
    _g(r, "commit", "-qm", "big", "--no-verify")
    p = _g(r, "push", "origin", "main", check=False, env={**os.environ, "ORCH_VCS_FILE_BLOCK_MB": str(2000 / vs.MIB)})
    assert p.returncode != 0 and "big.bin" in p.stderr                  # 사용자 훅 보존해도 용량 검사는 그대로


def test_installer_uses_git_hooks_path_and_worktree(tmp_path):
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash 없음")
    r = _repo(tmp_path)
    _g(r, "config", "core.hooksPath", "myhooks")
    _install(r, bash)
    assert "vcs_size_limits" in (r / "myhooks" / "pre-push").read_text(encoding="utf-8")
    assert not (r / ".git" / "hooks" / "pre-push").exists()
    r2 = tmp_path / "w2"
    r2.mkdir()
    _g(r2, "init", "-q", "-b", "main")
    _g(r2, "config", "user.email", "t@t")
    _g(r2, "config", "user.name", "t")
    (r2 / "f").write_text("f")
    _commit(r2, "init")
    wt = tmp_path / "wt"
    _g(r2, "worktree", "add", "-q", str(wt), "-b", "side")
    _install(wt, bash)                                                  # .git 이 파일인 worktree 에서도 설치
    assert "vcs_size_limits" in (r2 / ".git" / "hooks" / "pre-push").read_text(encoding="utf-8")


def test_installer_keeps_user_hook_when_move_fails(tmp_path):
    """8397fe4c: 사용자 훅을 .user 로 옮기지 못하면(잠김·권한) 원본을 kit 훅으로 덮어쓰지 않는다 (종전: mv 실패 뒤 return 0)."""
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash 없음")
    r = _repo(tmp_path)
    hooks = r / ".git" / "hooks"
    orig = "#!/usr/bin/env bash\necho user-hook\n"
    (hooks / "pre-push").write_text(orig, encoding="utf-8")
    (hooks / "pre-commit").write_text(orig, encoding="utf-8")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "mv").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")       # 옮기기 실패 주입
    (fake / "mv").chmod(0o755)
    sc = r / ".claude" / "scripts"
    (sc / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copy2(KIT / ".claude" / "scripts" / "install-git-hooks.sh", sc / "install-git-hooks.sh")
    shutil.copy2(LIB / "vcs_size_limits.py", sc / "lib" / "vcs_size_limits.py")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r),
           "PATH": subprocess.run([bash, "-lc", f'cygpath -u "{fake}" 2>/dev/null || echo "{fake.as_posix()}"'],
                                  capture_output=True, text=True).stdout.strip() + ":" + "/usr/bin:/bin:" + os.environ.get("PATH", "")}
    out = subprocess.run([bash, str(sc / "install-git-hooks.sh")], cwd=r, capture_output=True, text=True, env=env)
    assert (hooks / "pre-push").read_text(encoding="utf-8") == orig            # 원본 그대로
    assert (hooks / "pre-commit").read_text(encoding="utf-8") == orig
    assert not (hooks / "pre-push.user").exists()
    assert "보존 실패" in out.stdout


def test_push_ignores_stale_tracking_ref_after_remote_branch_deleted(tmp_path):
    """8397fe4c: 원격에서 브랜치가 지워졌는데 로컬 추적 ref(refs/remotes/origin/feat)가 남아 있으면 종전 --remotes 제외가
    원격에 없는 큰 파일을 빼 검사가 누락됐다 → 지금 원격 실제 ref(ls-remote) 기준 · 조회 실패면 전부(보수적)."""
    b = _bare(tmp_path)
    r = _repo(tmp_path, url=str(b))
    (r / "a.txt").write_text("a")
    base = _commit(r, "a")
    _g(r, "push", "-q", "--no-verify", "origin", "main")
    _g(r, "checkout", "-q", "-b", "feat")
    (r / "big.bin").write_bytes(b"x" * 3000)
    feat = _commit(r, "big")
    _g(r, "push", "-q", "--no-verify", "origin", "feat")
    subprocess.run([GIT, "-C", str(b), "branch", "-D", "feat"], check=True, capture_output=True)   # 다른 사람이 원격 브랜치 삭제
    assert _g(r, "rev-parse", "refs/remotes/origin/feat").stdout.strip() == feat                  # 로컬 추적 ref 는 남음(stale)
    _g(r, "checkout", "-q", "-b", "feat2")
    got = {p for p, _ in vs.push_items(r, [(feat, "0" * 40)], "origin")}
    assert "big.bin" in got and "a.txt" not in got                      # 원격 main 에 있는 것만 제외
    _g(r, "remote", "set-url", "origin", str(tmp_path / "없는-원격.git"))
    got = {p for p, _ in vs.push_items(r, [(feat, "0" * 40)], "origin")}
    assert {"big.bin", "a.txt"} <= got                                  # 원격 조회 실패 = 제외 없이 전부
    assert base
