"""R351 F3 — sync-plugins.py 가 커밋 안 된 .claude/ 수정본을 조용히 덮어쓰던 것 (격리 저장소 · 운영 저장소 변경 없음).

종전: 기본 sync 모드는 drift 검사를 --check·--verbose 때만 하고 shutil.copy2 로 덮어씀 → .claude/commands 를 직접 고친 뒤
커밋 전에 sync 하면 그 수정이 흔적 없이 사라짐. 이제 커밋 안 된 수정이 있는 대상은 건너뛰고 drift(rc 2) 로 알림 · --force 로만 덮어씀.
mtime 비교는 git checkout 뒤 순서가 섞여 믿을 수 없어 쓰지 않음 (커밋된 내용은 git 이력으로 복구 가능).
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SYNC = ROOT / ".claude" / "scripts" / "sync-plugins.py"


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True, capture_output=True)


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "scripts").mkdir(parents=True)
    shutil.copy(SYNC, r / ".claude" / "scripts" / SYNC.name)
    (r / ".claude" / "scripts" / "lib").mkdir()        # 운영과 같은 경로(공통 변경 목록)로 돌게
    for n in ("vcs_capability.py", "orch_names.py", "paths.py"):
        shutil.copy(SYNC.parent / "lib" / n, r / ".claude" / "scripts" / "lib" / n)
    (r / "plugins" / "p1" / "commands").mkdir(parents=True)
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 1\n", encoding="utf-8")
    (r / ".claude" / "commands").mkdir(parents=True)
    (r / ".claude" / "commands" / "a.md").write_text("원본 1\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _sync(r, *a):
    p = subprocess.run([sys.executable, "-X", "utf8", str(r / ".claude" / "scripts" / SYNC.name), *a],
                       cwd=str(r), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return p.returncode, p.stdout


def test_normal_plugin_edit_still_copied(tmp_path):
    r = _repo(tmp_path)
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 2\n", encoding="utf-8")
    rc, out = _sync(r)
    assert rc == 0 and (r / ".claude" / "commands" / "a.md").read_text(encoding="utf-8") == "원본 2\n", out


def test_uncommitted_local_edit_not_overwritten(tmp_path):
    r = _repo(tmp_path)
    (r / ".claude" / "commands" / "a.md").write_text("직접 고친 내용\n", encoding="utf-8")
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 2\n", encoding="utf-8")
    rc, out = _sync(r)
    assert rc == 2 and "커밋 안 된" in out and ".claude/commands/a.md" in out, out
    assert (r / ".claude" / "commands" / "a.md").read_text(encoding="utf-8") == "직접 고친 내용\n"   # 수정본 보존


def test_staged_local_edit_also_protected_and_force_overwrites(tmp_path):
    r = _repo(tmp_path)
    (r / ".claude" / "commands" / "a.md").write_text("스테이징한 수정\n", encoding="utf-8")
    _git(r, "add", ".claude/commands/a.md")
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 3\n", encoding="utf-8")
    assert _sync(r)[0] == 2
    assert (r / ".claude" / "commands" / "a.md").read_text(encoding="utf-8") == "스테이징한 수정\n"
    rc, out = _sync(r, "--force")
    assert rc == 0 and (r / ".claude" / "commands" / "a.md").read_text(encoding="utf-8") == "원본 3\n", out


# ── R351 F1: 중복 커밋 훅 정리 — infra-check 가 막는 모든 경우를 full-check 가 막는지 (등록 제거의 안전 근거) ──
import json as _json
import os as _os
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

_HOOKS = ROOT / ".claude" / "hooks"


def _hook_rc(r, name):
    bash = shutil.which("bash")
    p = subprocess.run([bash, str(_HOOKS / name)], input=_json.dumps({"tool_input": {"command": "git commit -m x"}}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r), "PRECOMMIT_PREFLIGHT": "1"}, cwd=str(r))
    return p.returncode


def test_full_check_covers_every_infra_block(tmp_path):
    if not shutil.which("bash"):
        pytest.skip("bash 없음")
    import itertools
    r = tmp_path / "hk"
    (r / "plugins").mkdir(parents=True)
    init_repo(r, user=None)
    (r / "seed.txt").write_text("s\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    infra = ["plugins/p/x.md", ".claude/hooks/h.md", "setup/m.md", "notes.md"]
    docs = ["guide.txt", "CLAUDE.md", "setup/BUILD.md"]
    blocked = 0
    for n in range(1, 3):
        for combo in itertools.combinations(infra + docs, n):
            _git(r, "rm", "-rq", "--cached", "--ignore-unmatch", ".")
            for f in combo:
                (r / f).parent.mkdir(parents=True, exist_ok=True)
                (r / f).write_text(f"{combo}\n", encoding="utf-8")
                _git(r, "add", f)
            if _hook_rc(r, "pre-commit-infra-check.sh") == 2:
                blocked += 1
                assert _hook_rc(r, "pre-commit-full-check.sh") == 2, combo
    assert blocked >= 3                                   # 빈 검사 방지: infra-check 가 실제로 막은 조합이 있어야 함


def test_dispatcher_runs_full_check_only():
    src = (ROOT / ".claude" / "hooks" / "tool-dispatch.py").read_text(encoding="utf-8")
    assert '("pre-commit-full-check", "pre_commit_full_check"' in src
    assert '("pre-commit-infra-check", "pre_commit_infra_check"' not in src


# ── R351 F2: 커밋 검사는 CLAUDE.md 를 고치지 않는다 (갱신은 사전 준비 단계에서만) ──
def _stats_repo(tmp_path):
    r = tmp_path / "st"
    (r / ".claude" / "hooks").mkdir(parents=True)
    (r / ".claude" / "scripts").mkdir(parents=True)
    shutil.copy(_HOOKS / "pre-commit-full-check.sh", r / ".claude" / "hooks" / "pre-commit-full-check.sh")
    shutil.copy(ROOT / ".claude" / "scripts" / "auto-update-stats.sh", r / ".claude" / "scripts" / "auto-update-stats.sh")
    (r / "plugins" / "p").mkdir(parents=True)
    (r / "plugins" / "p" / "x.md").write_text("a\n", encoding="utf-8")
    (r / "CLAUDE.md").write_text("# t\n<!-- AUTO-STATS -->\n> old stats\n<!-- AUTO-STATS -->\n", encoding="utf-8")
    (r / "guide.txt").write_text("g\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    (r / "plugins" / "p" / "x.md").write_text("b\n", encoding="utf-8")
    (r / "guide.txt").write_text("g\nfix\n", encoding="utf-8")
    _git(r, "add", "-A")
    return r


def _run_full(r, preflight):
    env = {**_os.environ, "CLAUDE_PROJECT_DIR": str(r)}
    env.pop("PRECOMMIT_PREFLIGHT", None)
    if preflight:
        env["PRECOMMIT_PREFLIGHT"] = "1"
    p = subprocess.run([shutil.which("bash"), str(r / ".claude" / "hooks" / "pre-commit-full-check.sh")],
                       input=_json.dumps({"tool_input": {"command": "git commit -m x"}}), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, cwd=str(r))
    return p.returncode, p.stderr


def test_commit_check_is_read_only_and_preflight_updates(tmp_path):
    if not shutil.which("bash"):
        pytest.skip("bash 없음")
    r = _stats_repo(tmp_path)
    before = (r / "CLAUDE.md").read_bytes()
    rc, err = _run_full(r, preflight=False)
    assert rc == 2 and "CLAUDE.md" in err and "고치지 않음" in err, err
    assert (r / "CLAUDE.md").read_bytes() == before                      # 커밋 검사는 파일을 쓰지 않는다
    rc, err = _run_full(r, preflight=True)
    assert "CLAUDE.md" in err and "old stats" not in (r / "CLAUDE.md").read_text(encoding="utf-8")   # 사전 준비에서 갱신
    _git(r, "add", "CLAUDE.md")
    rc, err = _run_full(r, preflight=False)
    assert "CLAUDE.md" not in err, err                                     # 갱신본 stage 뒤엔 요구 없음


def _edited(r):
    (r / ".claude" / "commands" / "a.md").write_text("직접 고친 내용\n", encoding="utf-8")
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 2\n", encoding="utf-8")
    (r / "plugins" / "p1" / "commands" / "new.md").write_text("새 파일\n", encoding="utf-8")


def _kept(r):
    c = r / ".claude" / "commands"
    return (c / "a.md").read_text(encoding="utf-8") == "직접 고친 내용\n", (c / "new.md").is_file(), sorted(p.name for p in c.glob("*.tmp"))


def test_failed_git_status_does_not_overwrite(tmp_path):
    """git status 가 실패하면 «수정 없음» 으로 보고 덮어쓰던 것 — 새 파일만 복사한다."""
    r = _repo(tmp_path)
    _edited(r)
    (r / ".git" / "index").write_bytes(b"broken")
    rc, out = _sync(r)
    assert (rc, _kept(r)) == (2, (True, True, [])), out


def test_missing_git_tool_does_not_overwrite(tmp_path, monkeypatch):
    """git 도구가 없으면 «보호를 못 함» 이라고만 알리고 덮어쓰던 것."""
    r = _repo(tmp_path)
    _edited(r)
    monkeypatch.setenv("PATH", str(tmp_path))
    rc, out = _sync(r)
    assert (rc, _kept(r)) == (2, (True, True, [])), out


def test_copy_written_by_the_last_sync_is_updated_before_a_commit(tmp_path):
    """동기화가 쓴 사본까지 «직접 수정» 으로 봐, 고치고 동기화한 뒤 또 고치면 커밋 전에는 갱신이 막히던 것 · 그 사본을 손으로 고치면 보호."""
    r = _repo(tmp_path)
    src, dst = r / "plugins" / "p1" / "commands" / "new.md", r / ".claude" / "commands" / "new.md"
    got = []
    for text in ("1\n", "2\n"):
        src.write_text(text, encoding="utf-8")
        got.append((_sync(r)[0], dst.read_text(encoding="utf-8")))
    dst.write_text("손으로\n", encoding="utf-8")
    src.write_text("3\n", encoding="utf-8")
    got.append((_sync(r)[0], dst.read_text(encoding="utf-8")))
    assert got == [(0, "1\n"), (0, "2\n"), (2, "손으로\n")]


def test_edit_log_without_version_control_is_not_proof_of_no_edit(tmp_path):
    """형상관리가 없고 편집 기록만 있는 폴더: 셸로 고친 파일은 기록에 없어 덮어쓰던 것."""
    import sqlite3
    r = _repo(tmp_path)
    shutil.rmtree(r / ".git", onexc=lambda f, p, e: (_os.chmod(p, 0o700), f(p)))
    (r / ".claude" / "state").mkdir()
    c = sqlite3.connect(r / ".claude" / "state" / "orca.db")
    c.execute("CREATE TABLE file_audit (ts TEXT, path TEXT, session_id TEXT)")
    c.commit()
    c.close()
    _edited(r)
    assert (_sync(r)[0], _kept(r)) == (2, (True, True, []))


def test_one_blocked_file_does_not_stop_the_rest(tmp_path):
    """한 파일을 바꾸지 못하면 거기서 멈추고 뒤 파일이 옛 판으로 남던 것 → 나머지는 복사하고 실패(1)로 끝난다."""
    r = _repo(tmp_path)
    (r / "plugins" / "p1" / "commands" / "b.md").write_text("b\n", encoding="utf-8")
    (r / "plugins" / "p1" / "commands" / "z.md").write_text("z\n", encoding="utf-8")
    (r / ".claude" / "commands" / "b.md").mkdir()          # 같은 이름의 폴더 = 바꿔치기 거부
    (r / ".claude" / "commands" / "b.md" / "x").write_text("x", encoding="utf-8")
    rc, out = _sync(r, "--force")
    assert (rc, (r / ".claude" / "commands" / "z.md").is_file(), "복사하지 못한 파일 1개" in out) == (1, True, True), out


def test_unreadable_copy_is_protected_and_the_rest_continues(tmp_path):
    """사본을 읽지 못하면(여기서는 같은 이름의 폴더) 고친 것인지 알 수 없다 → 덮지 않고 나머지는 계속 (전체가 예외로 멈추던 것)."""
    import hashlib
    r = _repo(tmp_path)
    for n in ("b", "z"):
        (r / "plugins" / "p1" / "commands" / f"{n}.md").write_text(n + "\n", encoding="utf-8")
    (r / ".claude" / "commands" / "b.md").mkdir()
    st = r / ".claude" / "state"
    st.mkdir()
    (st / "kit-merge-manifest.json").write_text(_json.dumps({".claude/commands/b.md": hashlib.md5(b"old").hexdigest()}), encoding="utf-8")
    rc, out = _sync(r)
    assert (rc, (r / ".claude" / "commands" / "z.md").is_file(), "Traceback" in out) == (2, True, False), out


def test_locked_copy_does_not_stop_the_other_updates(tmp_path):
    """사본 하나가 잠겨 읽히지 않아도 커밋된 다른 사본은 갱신된다 (전체가 «확인 못 함» 이 되던 것)."""
    import os
    r = _repo(tmp_path)
    src, dst = r / "plugins" / "p1" / "commands", r / ".claude" / "commands"
    for n in ("b", "z"):
        for d in (src, dst):
            (d / f"{n}.md").write_text("old\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "old")
    for n in ("b", "z"):
        (src / f"{n}.md").write_text("new\n", encoding="utf-8")
    with open(dst / "b.md", "r+b") as fh:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 4)
        else:
            os.chmod(dst / "b.md", 0)
            if os.access(dst / "b.md", os.R_OK):
                pytest.skip("root 는 권한과 상관없이 읽는다")
        try:
            rc, out = _sync(r)
        finally:
            if os.name == "nt":
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 4)
            else:
                os.chmod(dst / "b.md", 0o644)
    assert (rc, (dst / "z.md").read_text(encoding="utf-8"), (dst / "b.md").read_text(encoding="utf-8")) == (2, "new\n", "old\n"), out


def test_prune_keeps_an_uncommitted_file(tmp_path):
    r = _repo(tmp_path)
    f = r / ".claude" / "commands" / "mine.md"
    f.write_text("내 것\n", encoding="utf-8")
    assert (_sync(r, "--prune")[0], f.is_file(), _sync(r, "--prune", "--force")[0], f.exists()) == (2, True, 0, False)


def test_edit_hidden_from_the_change_list_is_protected(tmp_path):
    """변경 목록에 나오지 않는 수정본: assume-unchanged · 중첩 저장소 · 추적 이름의 대소문자 차이."""
    got = {}
    for how in ("숨김 표시", "중첩 저장소"):
        r = _repo(tmp_path / how)
        if how == "숨김 표시":
            _git(r, "update-index", "--assume-unchanged", ".claude/commands/a.md")
        else:
            _git(r, "rm", "-rq", "--cached", ".claude/commands")
            init_repo(r / ".claude" / "commands", user=None)
            _git(r / ".claude" / "commands", "add", "-A")
            _git(r / ".claude" / "commands", "commit", "-qm", "in")
        _edited(r)
        got[how] = (_sync(r)[0], _kept(r)[0])
    assert got == {"숨김 표시": (2, True), "중첩 저장소": (2, True)}


def test_read_only_source_can_be_synced_again_and_one_file_forced(tmp_path):
    """읽기 전용 원본(SVN 잠금 필요 파일)의 속성이 사본에 옮겨 가 다음 갱신이 막히던 것 · 파일 하나만 버리고 덮어쓰기."""
    r = _repo(tmp_path)
    src, dst = r / "plugins" / "p1" / "commands" / "new.md", r / ".claude" / "commands" / "new.md"
    got = []
    for text in ("1\n", "2\n"):
        if src.exists():
            _os.chmod(src, 0o644)
        src.write_text(text, encoding="utf-8")
        _os.chmod(src, 0o444)
        got.append((_sync(r)[0], dst.read_text(encoding="utf-8")))
    _os.chmod(src, 0o644)
    dst.write_text("손\n", encoding="utf-8")
    src.write_text("3\n", encoding="utf-8")
    got.append((_sync(r, "--force-file", ".claude/commands/new.md")[0], dst.read_text(encoding="utf-8")))
    assert got == [(0, "1\n"), (0, "2\n"), (0, "3\n")]


def test_preview_with_prune_deletes_nothing(tmp_path):
    r = _repo(tmp_path)
    f = r / ".claude" / "commands" / "old.md"
    f.write_text("x\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "old")
    left = [(_sync(r, m, "--prune"), f.is_file())[1] for m in ("--dry", "--check")]
    _sync(r, "--prune")
    assert (left, f.is_file()) == ([True, True], False)


def test_install_step_tells_a_warning_from_a_sync_that_did_not_run(tmp_path):
    """파이썬은 스크립트가 없어도 2 로 끝난다 → 요약이 있을 때만 경고, 없으면 설치 실패."""
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    t = (ROOT / ".claude" / "scripts" / "install.sh").read_text(encoding="utf-8")
    (tmp_path / "t.sh").write_text("set -e\n" + t[t.index('echo "[3/5]'):t.index("# 4. .env")] + "\necho DONE\n", encoding="utf-8", newline="\n")
    s = tmp_path / ".claude" / "scripts" / "sync-plugins.sh"
    s.parent.mkdir(parents=True)
    got = []
    for body in ("echo '=== Summary ==='; exit 2", "exit 2", "exit 1"):
        s.write_text(body + "\n", encoding="utf-8", newline="\n")
        p = subprocess.run([bash, "t.sh"], cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        got.append((p.returncode, "DONE" in p.stdout))
    assert got == [(0, True), (1, False), (1, False)]


def test_install_in_a_subfolder_and_ignored_copy_are_protected(tmp_path):
    """저장소의 하위 폴더에 설치하면 경로가 어긋나, .gitignore 로 빼면 목록에 안 나와 보호가 빠지던 것."""
    top = tmp_path / "top"
    top.mkdir()
    r = _repo(top)
    shutil.rmtree(r / ".git", onexc=lambda f, p, e: (_os.chmod(p, 0o700), f(p)))
    init_repo(top, user=None)
    _git(top, "add", "-A")
    _git(top, "commit", "-qm", "init")
    _edited(r)
    assert (_sync(r)[0], _kept(r)) == (2, (True, True, []))
    other = tmp_path / "ig"
    other.mkdir()
    r2 = _repo(other)
    (r2 / ".gitignore").write_text(".claude/commands/\n", encoding="utf-8")
    _git(r2, "rm", "-rq", "--cached", ".claude/commands")
    _git(r2, "add", ".gitignore")
    _git(r2, "commit", "-qm", "ignore")
    _edited(r2)
    assert (_sync(r2)[0], _kept(r2)) == (2, (True, True, []))


def test_crlf_committed_copy_is_still_updated(tmp_path):
    """CRLF 로 커밋된 사본이 있는 저장소에서 autocrlf 를 켜면 고치지 않은 사본까지 «직접 수정» 으로 막던 것."""
    r = _repo(tmp_path)
    dst = r / ".claude" / "commands" / "a.md"
    dst.write_bytes(b"1\r\n")
    _git(r, "-c", "core.autocrlf=false", "add", "-A")
    _git(r, "commit", "-qm", "crlf")
    _git(r, "config", "core.autocrlf", "true")
    (r / "plugins" / "p1" / "commands" / "a.md").write_bytes(b"2\n")
    assert (_sync(r)[0], dst.read_bytes()) == (0, b"2\n")


def test_copy_as_delivered_by_the_kit_is_updated_without_a_sync_record(tmp_path):
    """형상관리가 없고 동기화 기록도 없는 기존 대상: 전파 때 해시와 같으면 손대지 않은 사본이다."""
    import hashlib
    r = _repo(tmp_path)
    shutil.rmtree(r / ".git", onexc=lambda f, p, e: (_os.chmod(p, 0o700), f(p)))
    dst = r / ".claude" / "commands" / "a.md"
    st = r / ".claude" / "state"
    st.mkdir()
    (st / "kit-merge-manifest.json").write_text(_json.dumps({".claude/commands/a.md": hashlib.md5("원본 1\n".encode()).hexdigest()}), encoding="utf-8")
    dst.write_bytes("원본 1\r\n".encode())
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 2\n", encoding="utf-8")
    first = (_sync(r)[0], dst.read_text(encoding="utf-8"))
    dst.write_text("손\n", encoding="utf-8")
    (r / "plugins" / "p1" / "commands" / "a.md").write_text("원본 3\n", encoding="utf-8")
    assert (first, _sync(r)[0], dst.read_text(encoding="utf-8")) == ((0, "원본 2\n"), 2, "손\n")


def test_copy_that_never_gets_replaced_is_reported(tmp_path, monkeypatch):
    """마지막 시도까지 읽기 전용으로 막히면 예외 없이 돌아와 옛 사본이 «동기화됨» 으로 기록되던 것."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync_put_probe", SYNC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    src, dst = tmp_path / "s.md", tmp_path / "d.md"
    src.write_text("new\n", encoding="utf-8")
    dst.write_text("old\n", encoding="utf-8")

    def denied(*_a, **_k):
        raise PermissionError("denied")
    monkeypatch.setattr(m.os, "replace", denied)
    monkeypatch.setattr(m.os, "access", lambda *_a, **_k: False)
    with pytest.raises(PermissionError):
        m._put(src, dst)
    assert [p.name for p in tmp_path.glob("*.tmp")] == []
