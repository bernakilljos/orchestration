"""R350 커밋 직전 누락 발견 → 회귀 게이트 반복 실행 근절 (격리 저장소 · 운영 저장소 변경 없음).

세션 실측(2026-11-20): plugin.json 의 core_skill 참조만 고쳤는데 커밋 훅이 marketplace.json 을 요구 → 버전을 억지로 올림 →
JSON(코드 확장자) 이 바뀌어 게이트 stale → 재실행(메모리 보류 포함 3회). 두 원인:
  ① 동반 파일 검사가 커밋 순간에만 돌아 비싼 게이트 '뒤' 에 발견됨 → 게이트가 시험 전에 같은 훅을 미리보기로 불러 한 번에 알림
  ② manifest 가 조금만 바뀌어도 marketplace 요구 → 스테이징된 manifest·marketplace 를 대조해 실제로 어긋날 때만 요구
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("PCH_SRC") or ROOT / ".claude" / "hooks" / "pre-commit-full-check.sh")   # 역검증: PCH_SRC=옛 판 훅
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음 (훅 실행 불가)")


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True, capture_output=True)


def _write_json(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "hooks").mkdir(parents=True)
    shutil.copy(HOOK, r / ".claude" / "hooks" / HOOK.name)
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib" / "independent_verifier.py").write_text("# placeholder\n", encoding="utf-8")
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.0", "skills": ["s1", "s2"]})
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "1.0"}]})
    (r / "guide.txt").write_text("guide\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _missing(r):
    return iv.staging_preflight(r)


def test_manifest_edit_without_version_change_needs_no_marketplace(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.0", "skills": ["s2"]})
    (r / "guide.txt").write_text("guide\nfix\n", encoding="utf-8")
    _git(r, "add", "-A")
    assert _missing(r) == []                      # 종전: 무조건 marketplace 요구 → 억지 버전 올림


def test_version_mismatch_and_unregistered_listed_at_once(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1", "skills": ["s1"]})
    _write_json(r / "plugins" / "beta" / "plugin.json", {"name": "beta", "version": "0.1"})
    _git(r, "add", "-A")                          # guide.txt 도 안 바꿈 → 누락 2종을 한 번에
    got = _missing(r)
    assert any(m.startswith("guide.txt") for m in got), got
    mp = [m for m in got if "marketplace.json" in m]
    assert len(mp) == 1 and "alpha" in mp[0] and "1.1" in mp[0] and "beta" in mp[0] and "미등록" in mp[0], got


def test_synced_marketplace_passes(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1"})
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "1.1"}]})
    (r / "guide.txt").write_text("guide\nbump\n", encoding="utf-8")
    _git(r, "add", "-A")
    assert _missing(r) == []


@pytest.mark.parametrize("body", ["exit 1", "echo '{broken'"])
def test_secret_hook_failure_is_unknown_when_publishing(tmp_path, monkeypatch, body):
    """12-29: 비밀값 훅이 죽거나 출력이 깨지면 «막을 것 없음» 이 됐다 — 게시는 커밋 훅이 다시 돌지 않으므로 판정 불가여야 한다."""
    r = _repo(tmp_path)
    # 앞 훅은 통과로 고정하고 비밀값 훅만 바꿔 본다
    (r / ".claude" / "hooks" / HOOK.name).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
    scan = r / ".claude" / "hooks" / "secret-scan.sh"
    scan.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
    assert iv.staging_preflight(r, preflight=False) == []
    scan.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8", newline="\n")
    assert iv.staging_preflight(r, preflight=False) is None
    assert iv.staging_preflight(r) == ["비밀값 훅이 돌지 못함 — 다시 실행"]      # 시험 앞에서도 막는다 — 긴 게이트 뒤 커밋에서야 알지 않게
    scan.unlink()                                                     # 이 훅을 쓰지 않는 저장소 = 종전대로 (게시 시험의 가짜 저장소가 이 꼴)
    assert iv.staging_preflight(r, preflight=False) == []


def test_commit_hook_that_dies_stops_the_gate(tmp_path):
    """동반 파일 훅이 돌다 죽으면 «누락 없음» 도 «판정 안 함» 도 아니다 — 게이트를 시작하지 않는다."""
    r = _repo(tmp_path)
    (r / ".claude" / "hooks" / HOOK.name).write_text("#!/usr/bin/env bash\nexit 127\n", encoding="utf-8", newline="\n")
    assert iv.staging_preflight(r) == ["커밋 훅이 돌지 못함 (종료 코드 127) — 다시 실행"]
    assert iv.staging_preflight(r, preflight=False) is None


def test_unstaged_marketplace_fix_still_flagged(tmp_path):
    """작업 폴더에서만 고치고 stage 안 하면 여전히 누락 (스테이징 내용으로 비교)."""
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "2.0"})
    (r / "guide.txt").write_text("guide\nx\n", encoding="utf-8")
    _git(r, "add", "-A")
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "2.0"}]})
    assert any("marketplace.json" in m for m in _missing(r))


def test_gate_stops_before_tests_and_lists_all(tmp_path):
    r = _repo(tmp_path)
    (r / "engine").mkdir()
    (r / "engine" / "a.py").write_text("x = 2\n", encoding="utf-8")
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1"})
    _git(r, "add", "-A")
    res = iv.regression_gate(r, timeout=60)
    assert res["status"] == "incomplete_staging", res
    assert res["tests"] == [] and len(res["missing"]) >= 2      # 시험 0건 실행 · guide + marketplace 한 번에
    stamp = json.loads((r / iv.REGRESSION_STAMP).read_text(encoding="utf-8"))
    assert stamp["status"] == "incomplete_staging"              # 커밋 훅은 이 기록을 통과로 보지 않는다



def test_cli_exit_code_incomplete_is_not_success(monkeypatch, capsys):
    """CLI 는 kit ROOT 에서 게이트를 돌리므로 하위 프로세스로 부르면 실제 저장소 전체 회귀가 뜬다 → 게이트만 대체해 종료 코드 확인."""
    monkeypatch.setattr(iv, "regression_gate", lambda *a, **k: {"status": "incomplete_staging", "missing": ["guide.txt"]})
    assert iv._cli_main(["x", "regression-gate"]) == 1           # 동반 파일 누락 = 미실행 (성공 0 아님)


def test_commit_hook_still_blocks_and_gate_check_unchanged(tmp_path):
    """미리보기 모드가 아닌 실제 커밋 훅은 그대로 차단 · 게이트 기록 검사(6번)도 그대로."""
    r = _repo(tmp_path)
    (r / "engine").mkdir()
    (r / "engine" / "a.py").write_text("x = 3\n", encoding="utf-8")
    (r / "guide.txt").write_text("guide\ny\n", encoding="utf-8")
    _git(r, "add", "-A")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r)}
    env.pop("PRECOMMIT_PREFLIGHT", None)
    p = subprocess.run([BASH, str(r / ".claude" / "hooks" / HOOK.name)], input=json.dumps({"tool_input": {"command": "git commit -m x"}}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(r))
    assert p.returncode == 2 and "회귀 방지 게이트" in p.stderr, p.stderr
    assert iv.staging_preflight(r) == []                         # 미리보기는 게이트 자신을 요구하지 않음


def _with_scan_hook(tmp_path):
    r = _repo(tmp_path)
    shutil.copy(ROOT / ".claude" / "hooks" / "secret-scan.sh", r / ".claude" / "hooks" / "secret-scan.sh")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "scan")
    return r


def test_commit_hook_filename_rule_is_seen_before_the_long_gate(tmp_path):
    r = _with_scan_hook(tmp_path)                 # 12-11: 게이트 55분 통과 뒤 커밋 순간에야 «위험 파일명» 으로 막혔다
    (r / "test_my_secret_thing.txt").write_text("x\n", encoding="utf-8")
    _git(r, "add", "-A")
    got = _missing(r)
    assert len(got) == 1 and "test_my_secret_thing.txt" in got[0], got


def test_ordinary_stage_passes_the_scan_hook(tmp_path):
    r = _with_scan_hook(tmp_path)
    (r / "plain.txt").write_text("x\n", encoding="utf-8")
    (r / "my_secret_unstaged.txt").write_text("x\n", encoding="utf-8")
    _git(r, "add", "plain.txt")
    assert _missing(r) == []                      # stage 에 없는 파일로는 막지 않는다


@pytest.mark.parametrize("tool, rc, rows, want", [
    (True, 2, '[{"File": "t.py", "StartLine": 3, "Secret": "VALUE"}]', ["비밀값 검사(gitleaks)가 커밋을 막음 — t.py:3"]),
    (True, 2, "{", ["비밀값 검사(gitleaks)가 커밋을 막음 — 자리를 읽지 못함"]),
    (True, 0, "[]", []),
    (True, 127, "[]", ["비밀값 검사(gitleaks)가 돌지 못함 — 다시 실행"]),
    (True, "0 실행실패", "[]", ["비밀값 검사(gitleaks)가 돌지 못함 — 다시 실행"]),      # 훅은 커밋을 막지 않으려 0 으로 끝난다
    (False, 2, "[]", [])])
def test_second_secret_hook_is_seen_before_the_long_gate(tmp_path, monkeypatch, tool, rc, rows, want):
    """12-29: 이 훅은 커밋·push 때만 돌아, 시험 파일의 가짜 값을 긴 게이트가 끝난 뒤에야 알 수 있었다. 도구가 없으면 부르지 않는다(내려받기 시작)."""
    r = _repo(tmp_path)
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: None if n == "gitleaks" else real(n, *a, **k))
    h = r / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    h.parent.mkdir(parents=True)
    say = "echo 'gitleaks 실행 실패 rc=126' >&2\n" if str(rc).endswith("실행실패") else ""
    h.write_text(f"#!/usr/bin/env bash\n{say}exit {str(rc).split()[0]}\n", encoding="utf-8", newline="\n")
    st = r / ".claude" / "state"
    (st / "tools").mkdir(parents=True)
    (st / "gitleaks-staged.json").write_text(rows, encoding="utf-8")
    if tool:
        (st / "tools" / "gitleaks.exe").write_bytes(b"")
    assert _missing(r) == want


def test_second_secret_hook_runs_in_an_isolated_worktree_and_when_publishing(tmp_path, monkeypatch):
    """격리 worktree 에는 도구 폴더가 없다 — 원래 저장소의 도구로 검사하고, 게시 때 돌지 못하면 판정 불가다."""
    r = _repo(tmp_path)
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: None if n == "gitleaks" else real(n, *a, **k))
    h = r / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    h.parent.mkdir(parents=True)
    # 설치를 시작하지 말라는 표시와 도구 폴더가 넘어왔을 때만 2, 아니면 1
    h.write_text('#!/usr/bin/env bash\n[ "$SEC_TOOLS_NO_INSTALL" = 1 ] && command -v gitleaks.exe >/dev/null && exit 2\nexit 1\n', encoding="utf-8", newline="\n")
    (r / ".claude" / "hooks" / HOOK.name).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "hook")
    tools = r / ".claude" / "state" / "tools"
    tools.mkdir(parents=True)
    (tools / "gitleaks.exe").write_bytes(b"MZ")
    (tools / "gitleaks.exe").chmod(0o755)
    wt = tmp_path / "wt"
    _git(r, "worktree", "add", "-q", "--detach", str(wt))
    blocked = ["비밀값 검사(gitleaks)가 커밋을 막음 — 자리를 읽지 못함"]
    assert (iv.staging_preflight(wt), iv.staging_preflight(wt, preflight=False)) == (blocked, blocked)
    (wt / "plugins" / "sec_scan" / "hooks" / h.name).write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
    assert iv.staging_preflight(wt, preflight=False) is None


def test_publishing_without_the_tool_still_runs_the_hooks_own_patterns(tmp_path, monkeypatch):
    """gitleaks 를 깐 적 없는 PC 에서 게시하면 훅을 부르지도 않고 «막을 것 없음» 이 됐다 — 게시 뒤에는 다시 검사할 곳이 없다."""
    r = _repo(tmp_path)
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: None if n == "gitleaks" else real(n, *a, **k))
    (r / ".claude" / "hooks" / HOOK.name).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8", newline="\n")
    h = r / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    h.parent.mkdir(parents=True)
    got = []
    for rc in (2, 0, 1):
        h.write_text(f'#!/usr/bin/env bash\n[ "$SEC_TOOLS_NO_INSTALL" = 1 ] && exit {rc}\nexit 3\n', encoding="utf-8", newline="\n")
        got.append(iv.staging_preflight(r, preflight=False))
    assert got == [["비밀값 검사(gitleaks)가 커밋을 막음 — 자리를 읽지 못함"], [], None]


@pytest.mark.parametrize("miss, rc", [(["비밀값 훅이 돌지 못함 — 다시 실행"], 3), (["guide.txt"], 1), ([], 0), (None, 3)])
def test_cli_preflight_exit_code(monkeypatch, miss, rc):
    monkeypatch.setattr(iv, "staging_preflight", lambda *a, **k: miss)
    assert iv._cli_main(["x", "preflight"]) == rc


@pytest.mark.parametrize("miss, want", [(["비밀값 훅이 커밋을 막음 — x", "guide.txt"], True), (["guide.txt", "비밀값 훅이 돌지 못함"], True), (["비밀값 훅이 커밋을 막음 — x", "비밀값 검사(gitleaks)가 돌지 못함"], True), (["비밀값 훅이 커밋을 막음 — x"], False)])
def test_mixed_reasons_are_told_together(miss, want):
    assert iv._mixed_missing(miss) is want


def _env_without_gitleaks(r):
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    env.update(CLAUDE_PROJECT_DIR=r.as_posix(), SEC_TOOLS_NO_INSTALL="1",
               PATH=os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not (Path(d) / "gitleaks.exe").exists() and not (Path(d) / "gitleaks").exists()))
    return env


@pytest.mark.parametrize("staged, work, enc", [
    ("x = 1\n", "k = 'gh" + "p_" + "A1b2C3d4E5" * 3 + "A1b2C3'\n", "utf-8"),       # 스테이징 뒤 넣은 값을 `git commit a.txt` 로 올리는 꼴
    ("AS" + "IA" + "Q7" * 8 + "\n", "x\n", "utf-16"),                               # 첫 글자부터 키 — 앞에 BOM 만 있다
])
def test_hooks_own_patterns_see_work_file_and_bom(tmp_path, staged, work, enc):
    r = _repo(tmp_path)
    (r / "a.txt").write_text(staged, encoding=enc)
    _git(r, "add", "-A")
    (r / "a.txt").write_text(work, encoding="utf-8")
    h = ROOT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    res = subprocess.run([BASH, h.as_posix()], input=json.dumps({"tool_input": {"command": "git commit a.txt"}}), capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=_env_without_gitleaks(r), cwd=str(r))
    assert res.returncode == 2


@pytest.mark.parametrize("bad, want", [(None, 0), ("한글 119.txt", 2)])
def test_hooks_own_patterns_finish_many_files_in_time(tmp_path, bad, want):
    """파일마다 프로세스를 여러 개 띄워 180파일이면 훅 제한 30초를 넘겼다 (gitleaks 없는 PC 의 큰 커밋이 막힘)."""
    r = _repo(tmp_path)
    for i in range(180):
        (r / f"한글 {i}.txt").write_text("x = 1\n", encoding="utf-8")
    if bad:
        (r / bad).write_text("k = 'gh" + "p_" + "A1b2C3d4E5" * 3 + "A1b2C3'\n", encoding="utf-8")
    _git(r, "add", "-A")
    trace = tmp_path / "git_trace.txt"
    h = ROOT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    res = subprocess.run([BASH, h.as_posix()], input=json.dumps({"tool_input": {"command": "git commit"}}), capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env={**_env_without_gitleaks(r), "GIT_TRACE": trace.as_posix()}, cwd=str(r))
    assert res.returncode == want
    if not bad:
        assert trace.read_text(encoding="utf-8", errors="replace").count("built-in: git") < 20      # 시간 대신 실행 횟수로 본다 (부하에 흔들리지 않게)


@pytest.mark.parametrize("name", ["한글 이름.py", "a b.txt", "plain.txt"])
def test_hooks_own_patterns_see_every_staged_name(tmp_path, name):
    """gitleaks 가 없을 때의 자체 검사가 이름을 공백으로 쪼개고 한글 이름을 못 찾아 그런 파일은 검사 없이 지나갔다."""
    r = _repo(tmp_path)
    h = r / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    h.parent.mkdir(parents=True)
    shutil.copy(ROOT / "plugins" / "sec_scan" / "hooks" / h.name, h)
    env = _env_without_gitleaks(r)
    got = []
    token = "k = 'gh" + "p_" + "A1b2C3d4E5" * 3 + "A1b2C3'\n"
    for text, enc in (("x = 1\n", "utf-8"), (token, "utf-8"), ("-----BEGIN RSA " + "PRIVATE KEY-----\n", "utf-8"), ("-----BEGIN " + "PRIVATE KEY-----\n", "utf-8"),
                      ("-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n", "utf-8"), (token, "utf-16"), ("x = 1\n", "utf-16")):      # utf-16 = PowerShell 5.1 의 > 기본값
        (r / name).write_text(text, encoding=enc)
        _git(r, "add", "-A")
        (r / name).write_text("작업 폴더만 고침\n", encoding="utf-8")      # 커밋될 내용을 봐야 한다
        got.append(subprocess.run([BASH, h.as_posix()], input=json.dumps({"tool_input": {"command": "git commit"}}), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", env=env, cwd=str(r)).returncode)
    assert got == [0, 2, 2, 2, 2, 2, 0]      # 첫 회는 훅 파일 자신도 스테이징된 상태 (형식 문구가 자기를 막지 않는다)


# ---- 12-15 Preflight 상태 4종 (READY·DEGRADED·BLOCKED·UNKNOWN) · 기존 검사 묶음 ----

def _pf(monkeypatch, tmp_path, miss=(), xdist=True, level="normal", collect=None):
    import importlib.util as _u
    import repair_sandbox as _sb
    monkeypatch.setattr(iv, "staging_preflight", lambda cwd: None if miss is None else list(miss))
    real = _u.find_spec
    monkeypatch.setattr(_u, "find_spec", lambda n, *a: (None if (n == "xdist" and not xdist) else real(n, *a)))
    if level == "error":
        monkeypatch.setattr(_sb, "memory_admission", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    else:
        monkeypatch.setattr(_sb, "memory_admission", lambda *a, **k: {"level": level})
    return iv.preflight_state(tmp_path)


@pytest.mark.parametrize("kw,want", [
    ({}, "READY"),
    ({"xdist": False}, "DEGRADED"),
    ({"level": "constrained"}, "DEGRADED"),
    ({"miss": ["setup/BUILD.md"]}, "BLOCKED"),
    ({"miss": None}, "UNKNOWN"),
    ({"miss": ["커밋 훅이 돌지 못함 (종료 코드 127) — 다시 실행"]}, "UNKNOWN"),
    ({"level": "error"}, "UNKNOWN"),
    ({"miss": ["x"], "xdist": False, "level": "error"}, "BLOCKED"),     # BLOCKED 가 우선
])
def test_preflight_state_four_states(monkeypatch, tmp_path, kw, want):
    res = _pf(monkeypatch, tmp_path, **kw)
    assert res["state"] == want and isinstance(res["prep_ms"], int)
    assert {c["name"] for c in res["checks"]} >= {"동반파일·비밀값", "pytest", "xdist", "자원"}


def test_preflight_collect_reused_by_fingerprint(monkeypatch, tmp_path):
    """같은 코드 지문+파이썬 버전이면 수집을 다시 돌리지 않는다 (지문이 바뀌면 다시)."""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "tests").mkdir(parents=True)
    calls = []

    class R:
        returncode, stdout = 0, ""
    monkeypatch.setattr(iv.subprocess, "run", lambda *a, **k: calls.append(a) or R())
    monkeypatch.setattr(iv, "code_fingerprint", lambda cwd: "fp1")
    monkeypatch.setattr(iv, "staging_preflight", lambda cwd: [])
    assert iv.preflight_state(tmp_path, collect=True)["state"] in ("READY", "DEGRADED") and len(calls) == 1
    r2 = iv.preflight_state(tmp_path, collect=True)
    assert len(calls) == 1 and any("재사용" in c["why"] for c in r2["checks"])
    monkeypatch.setattr(iv, "code_fingerprint", lambda cwd: "fp2")
    iv.preflight_state(tmp_path, collect=True)
    assert len(calls) == 2


# ---- 12-15 회귀시험 7단계 (기존 판정을 단계별로 · 미측정 ≠ 통과) ----

def test_regression_stages_map_failures_to_stage_and_keep_unmeasured(tmp_path, monkeypatch):
    rules = {"order": ["integration", "core", "extension"], "integration": ["merge-to-target"], "core": ["approval"],
             "extension": ["plugins/"]}
    monkeypatch.setattr(iv, "_stage_rules", lambda: rules)
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")
    (t / "test_b.py").write_text("# plugins/x\n", encoding="utf-8")
    (t / "test_c.py").write_text("# merge-to-target flow\n", encoding="utf-8")
    (t / "test_d.py").write_text("# 기타\n", encoding="utf-8")
    res = {"status": "regression", "summary": "1 failed", "full": "전체", "tests": ["tests"], "tree": "ab" * 20,
           "new_failures": ["tests/test_a.py::test_x"], "perf": {}}
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, res)}
    assert [s for s in st] == ["Preflight", "Core", "Extension", "Impact", "Integration", "Performance", "Full"]
    assert st["Preflight"]["status"] == "unmeasured"
    assert st["Core"]["status"] == "fail" and st["Core"]["new_failures"] == ["tests/test_a.py"]
    assert st["Extension"]["status"] == "unmeasured" and st["Integration"]["status"] == "unmeasured"
    assert st["Performance"]["status"] == "unmeasured"            # 성능 검사 없음 = 통과 아님
    assert st["Full"]["status"] == "unmeasured" and "분류 안 된 시험 1파일" in st["Full"]["detail"]
    # 문법 오류로 시험 미실행 → Preflight fail · 나머지는 unmeasured (통과로 세지 않음)
    st2 = {s["name"]: s["status"] for s in iv.regression_stages(tmp_path, {"status": "syntax_error", "reason": "x", "tests": ["tests"]})}
    assert st2["Preflight"] == "fail" and st2["Core"] == "unmeasured" and st2["Impact"] == "unmeasured"
    # 영향 범위만 = Full skip
    st3 = {s["name"]: s["status"] for s in iv.regression_stages(tmp_path, {**res, "full": "", "status": "pass", "new_failures": []})}
    assert st3["Full"] == "skip" and st3["Core"] == "unmeasured" and st3["Preflight"] == "unmeasured"


def test_targeted_first_fails_fast_and_never_runs_tests_twice(tmp_path, monkeypatch):
    """b075cb07-5: 전체 회귀 전에 영향 시험 먼저(같은 사본·같은 실행 함수) · 실패면 전체 생략 · 통과면 나머지만(--ignore · 두 번 X)."""
    import importlib.util as _u
    from pathlib import Path as _P
    lib = _P(__file__).resolve().parents[1] / "lib" / "independent_verifier.py"
    sp = _u.spec_from_file_location("iv_tf", lib)
    iv = _u.module_from_spec(sp)
    sp.loader.exec_module(iv)
    calls = []

    def fake(cwd, tests, timeout, nopyc=False, **kwargs):
        calls.append(list(tests))
        if tests == ["t/test_a.py"]:
            return ({"t/test_a.py::x"}, "1 failed", 1) if fake.fail else (set(), "1 passed", 0)
        return set(), "9 passed", 0
    monkeypatch.setattr(iv, "_pytest_failures", fake)
    fake.fail = True
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], [".claude/scripts/tests"], 100, res)
    assert rc == 1 and f == {"t/test_a.py::x"} and len(calls) == 1 and "생략" in res["targeted_first"]["full_run"]
    calls.clear()
    fake.fail = False
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], [".claude/scripts/tests"], 100, {})
    assert rc == 0 and len(calls) == 2 and calls[1] == [".claude/scripts/tests", "--ignore=t/test_a.py"]


def test_r824_incomplete_run_stages_never_pass(tmp_path, monkeypatch):
    """R824 db44e461 B: blocked(시간 초과·부분 실행)·inputs_changed 는 새 실패가 없어도 단계 통과 증거가 아님 → unmeasured."""
    rules = {"order": ["core"], "core": ["approval"]}
    monkeypatch.setattr(iv, "_stage_rules", lambda: rules)
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")
    base = {"summary": "3 passed", "full": "전체", "tests": ["tests"], "tree": "ab" * 20, "new_failures": [], "perf": {}}
    for st in ("blocked", "inputs_changed"):
        s = {x["name"]: x for x in iv.regression_stages(tmp_path, {**base, "status": st})}
        assert s["Core"]["status"] == "unmeasured" and "통과 증거 아님" in s["Core"]["detail"], st
        assert s["Impact"]["status"] == "unmeasured" and s["Full"]["status"] == "unmeasured", st
    # 완료된 전체 판정도 단계별 nodeid 실행 증거가 없으면 pass 가 아니다.
    for st in ("pass", "preexisting", "regression"):
        s = {x["name"]: x["status"] for x in iv.regression_stages(tmp_path, {**base, "status": st})}
        assert s["Core"] == "unmeasured" and s["Impact"] == "unmeasured", st

    untriggered = {x["name"]: x["status"] for x in iv.regression_stages(
        tmp_path, {**base, "status": "pass", "perf": {"status": "not_triggered", "items": []}})}
    assert untriggered["Performance"] == "unmeasured"


def test_r824_execution_sets_record_e_and_empty_reuse(tmp_path, monkeypatch):
    """R824 B·C: Full 단계에 실제 실행 E(요약 결과 수 합) · 재사용 R=0(OFF) · P 는 미측정(None) · 미완료는 E 미측정."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    base = {"full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 10 passed in 1s · [나머지 전체] 20 passed, 2 skipped in 5s",
            "targeted_first": {"full_run": "나머지 실행"}}
    es = iv.regression_stages(tmp_path, {**base, "status": "pass"})[-1]["execution_sets"]
    assert es["executed_nodes"] == 32 and es["reused_nodes"] == 0 and es["planned_nodes"] is None
    assert es["reuse_mode"] == "off" and es["phases"] == ["targeted", "rest"]
    es2 = iv.regression_stages(tmp_path, {**base, "status": "blocked"})[-1]["execution_sets"]
    assert es2["executed_nodes"] is None


def test_r824_targeted_budget_exhausted_marks_full_run_skipped(tmp_path, monkeypatch):
    """R824: 영향 시험 뒤 시간 예산 소진 → full_run 에 «생략» 기록 (preexisting 차단 소비자가 알아봄)."""
    monkeypatch.setattr(iv, "_pytest_failures", lambda cwd, tests, timeout, nopyc=False, **kwargs: (set(), "1 passed", 0))
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], ["t"], 0, res)
    assert rc == 3 and res["targeted_first"]["full_run"].startswith("생략")


def test_r824_phase_sec_recorded_and_missing_is_none(tmp_path, monkeypatch):
    """R824 7ae0c284: 단계별 시간 — 영향·나머지 둘 다 기록되면 숫자 · 나머지 기록 없으면 None (0 으로 지어내지 않음)."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    base = {"status": "pass", "full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 3 passed in 1s · [나머지 전체] 2 passed in 1s",
            "targeted_first": {"tests": 1, "sec": 12.5, "full_run": "나머지 실행"}, "rest_phase": {"sec": 7.0, "rc": 0}}
    es = iv.regression_stages(tmp_path, base)[-1]["execution_sets"]
    assert es["phase_sec"] == {"targeted": 12.5, "rest": 7.0}
    base2 = dict(base); base2.pop("rest_phase")
    assert iv.regression_stages(tmp_path, base2)[-1]["execution_sets"]["phase_sec"]["rest"] is None


def test_r824_planned_count_from_xdist_or_summary():
    """R824 7ae0c284: 실행 1회분 P — xdist «N workers [M items]» 우선(실행 전) · 없으면 요약 결과 합(deselected 제외 · 사후) · 둘 다 없으면 None."""
    assert iv._planned_count("created: 2/2 workers\n2 workers [9 items]\n.........\n9 passed in 1.0s") == {
        "count": 9, "source": "xdist_items(실행 전)"}
    assert iv._planned_count("..\n2 passed, 1 skipped, 162 deselected in 4.1s") == {"count": 3, "source": "summary(사후)"}
    assert iv._planned_count("") is None


def test_r824_planned_nodes_and_missing(tmp_path, monkeypatch):
    """R824 7ae0c284: P = 영향+나머지 실행별 계획 합 · E 보다 크면 누락(missing) · 한 실행이라도 미측정·나머지 단계 없음 = None."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    x = {"count": 3, "source": "xdist_items(실행 전)"}
    base = {"status": "pass", "full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 3 passed in 1s · [나머지 전체] 2 passed in 1s",
            "targeted_first": {"tests": 1, "sec": 1.0, "full_run": "나머지 실행", "planned": [x]},
            "rest_phase": {"sec": 1.0, "rc": 0, "planned": [{"count": 2, "source": "summary(사후)"}]}}
    es = iv.regression_stages(tmp_path, base)[-1]["execution_sets"]
    assert (es["planned_nodes"], es["executed_nodes"], es["missing_nodes"]) == (5, 5, 0)
    short = dict(base, rest_phase={"sec": 1.0, "rc": 0, "planned": [{"count": 4, "source": "xdist_items(실행 전)"}]})
    assert iv.regression_stages(tmp_path, short)[-1]["execution_sets"]["missing_nodes"] == 2   # 계획 7 · 실행 5 = 누락 2
    unk = dict(base, rest_phase={"sec": 1.0, "rc": 0, "planned": [{"count": 2, "source": "summary(사후)"}, None]})
    assert iv.regression_stages(tmp_path, unk)[-1]["execution_sets"]["planned_nodes"] is None
    no_rest = dict(base); no_rest.pop("rest_phase")
    es2 = iv.regression_stages(tmp_path, no_rest)[-1]["execution_sets"]
    assert es2["planned_nodes"] is None and es2["missing_nodes"] is None


@pytest.mark.parametrize("xdist", [False, True])
def test_b263_batch_plugin_records_planned_and_executed_nodeids(tmp_path, xdist):
    """b263f19b «P/E 실제 nodeid 집합»: 기존 결과 플러그인(_BATCH_PLUGIN) 확장 — P = 실행 전 수집(선택 필터 뒤) · E = nodeid→결과 ·
    xdist 일꾼 중복 기록 없음 · 결과 읽은 뒤 임시 폴더 삭제."""
    import subprocess
    if xdist:
        pytest.importorskip("xdist")
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "test_x.py").write_text("import pytest\n\ndef test_ok():\n    pass\n\ndef test_bad():\n    assert 0\n\n"
                                    "@pytest.mark.skip(reason='s')\ndef test_skip():\n    pass\n\ndef test_desel():\n    pass\n",
                                    encoding="utf-8")
    td = tmp_path / "td"
    td.mkdir()
    (td / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {**os.environ, "ORCH_BATCH_OUTCOMES": str(td / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(td / "planned.json"),
           "PYTHONPATH": str(td) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "-k", "not desel",
            *(["-n", "2"] if xdist else []), "test_x.py"]
    subprocess.run(args, cwd=str(proj), env=env, capture_output=True, text=True, timeout=120)
    r = iv._read_node_sets(td)
    assert not td.exists()                                                   # 읽은 뒤 삭제
    assert sorted(r["planned"]) == ["test_x.py::test_bad", "test_x.py::test_ok", "test_x.py::test_skip"]   # 선택 제외 뺀 계획
    assert "실행 전" in r["planned_source"]
    assert r["executed"] == {"test_x.py::test_ok": "passed", "test_x.py::test_bad": "failed", "test_x.py::test_skip": "skipped"}


def test_b263_node_sets_summary_missing_and_unmeasured():
    """P−E = 누락 · 한 실행이라도 기록 없음 = complete False · missing None (미측정 ≠ 0) · 집합 원문 압축 보존."""
    import base64
    import zlib
    a = {"planned": ["t::a", "t::b"], "planned_source": "x", "executed": {"t::a": "passed"}}
    b = {"planned": ["u::c"], "planned_source": "y", "executed": {"u::c": "failed"}}
    s = iv.node_sets_summary([a, b])
    assert (s["complete"], s["planned"], s["executed"], s["missing"], s["missing_ids"]) == (False, 3, 2, 1, ["t::b"])
    assert s["outcomes"] == {"failed": 1, "passed": 1} and s["reused"] == 0
    assert zlib.decompress(base64.b64decode(s["planned_z"])).decode("utf-8").split("\n") == ["t::a", "t::b", "u::c"]
    u = iv.node_sets_summary([a, None])
    assert u["complete"] is False and u["missing"] is None


def test_b263_regression_stages_prefers_complete_node_sets(tmp_path, monkeypatch):
    """집합 기록이 완전하면 planned·missing 은 실제 nodeid 집합 기준 · 불완전하면 종전 개수 기준으로 돌아감."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    ns = iv.node_sets_summary([{"planned": ["t::a", "t::b", "t::c"], "planned_source": "xdist_collection(실행 전)",
                                "executed": {"t::a": "passed", "t::b": "passed"}}])
    base = {"status": "pass", "full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 2 passed in 1s", "node_sets": ns,
            "targeted_first": {"tests": 1, "sec": 1.0, "full_run": "나머지 실행", "planned": [{"count": 2, "source": "s"}]},
            "rest_phase": {"sec": 1.0, "rc": 0, "planned": [{"count": 0, "source": "s"}]}}
    es = iv.regression_stages(tmp_path, base)[-1]["execution_sets"]
    assert (es["planned_nodes"], es["executed_nodes"], es["missing_nodes"], es["missing_ids"]) == (3, 2, 1, ["t::c"])
    assert es["planned_sha"] and es["planned_source"][0].startswith("nodeid 집합")
    es2 = iv.regression_stages(tmp_path, dict(base, node_sets=iv.node_sets_summary([None])))[-1]["execution_sets"]
    assert es2["planned_nodes"] == 2 and es2["missing_ids"] is None


# ── R824 b263f19b 2단계: 재사용 그림자 (재사용 OFF · 기록만) ──
def _ns(d):
    """{nodeid: outcome} → node_sets_summary 형식 (complete · executed_z)."""
    return iv.node_sets_summary([{"planned": sorted(d), "executed": dict(d), "planned_source": "t"}])


_PREV_E = {"tests/test_a.py::t1": "passed", "tests/test_a.py::t2": "passed",
           "tests/test_b.py::t1": "passed", "tests/test_b.py::t2": "failed"}


def _shadow(monkeypatch, cur_e, *, prev_env="E1", cur_env="E1", changed=("x.py",), sel=None, prev_ns=True):
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: "\n".join(changed) if args[:1] == ["diff"] else "")
    monkeypatch.setattr(iv, "impact_selection",
                        lambda cwd, ch: sel if sel is not None else {"tests": [".claude/scripts/tests/test_a.py"], "full": None})
    prev = {"tree": "a" * 40, "env_run_fp": prev_env, "tested_at": 1}
    if prev_ns:
        prev["node_sets"] = _ns(_PREV_E)
    res = {"tree": "b" * 40, "env_run_fp": cur_env, "node_sets": _ns(cur_e)}
    return iv.reuse_shadow(Path("."), prev, res)


def test_b263_shadow_unknown_without_prev_sets(monkeypatch):
    r = _shadow(monkeypatch, _PREV_E, prev_ns=False)
    assert r["status"] == "UNKNOWN" and r["mode"] == "off" and "reusable" not in r


def test_b263_shadow_unknown_without_run_env(monkeypatch):
    r = _shadow(monkeypatch, _PREV_E, prev_env="")
    assert r["status"] == "UNKNOWN" and "env_run_fp" in r["reason"]


def test_b263_shadow_impact_file_invalidates_and_counterexample(monkeypatch):
    cur = dict(_PREV_E)
    cur["tests/test_b.py::t1"] = "failed"          # 재사용 가능으로 셌는데 실제로 실패 = 반례
    cur["tests/test_c.py::t1"] = "passed"          # 새 노드
    r = _shadow(monkeypatch, cur)
    assert r["status"] == "measured" and r["mode"] == "off"
    assert r["invalidated"]["영향 시험 파일"] == 2 and r["invalidated"]["직전 비통과"] == 1
    assert r["reusable"] == 1                       # test_b::t1 만
    assert r["counterexamples"] == 1 and r["counterexample_ids"] == ["tests/test_b.py::t1"]
    assert r["new_nodes"] == 1 and r["gone_nodes"] == 0


def test_b263_shadow_env_change_invalidates_all(monkeypatch):
    r = _shadow(monkeypatch, _PREV_E, cur_env="E2")
    assert r["reusable"] == 0 and r["invalidated"]["실행 환경 지문 다름"] == 3 and r["counterexamples"] == 0


def test_b263_shadow_full_condition_invalidates_all(monkeypatch):
    r = _shadow(monkeypatch, _PREV_E, sel={"tests": [], "full": "공통 설정 변경"})
    assert r["reusable"] == 0 and any(k.startswith("전체 회귀 조건") for k in r["invalidated"])


def test_b263_shadow_removed_node_is_not_counterexample(monkeypatch):
    cur = {k: v for k, v in _PREV_E.items() if k != "tests/test_b.py::t1"}
    r = _shadow(monkeypatch, cur)
    assert r["counterexamples"] == 0 and r["gone_nodes"] == 1


# ── R824 재사용 그림자 가정 집계(hypothetical): 전체 회귀 조건에서도 «영향 선택 밖을 재사용했다면» 절감·반례 (재사용 OFF · 판정 불변) ──
_FULL_SEL = {"tests": [".claude/scripts/tests/test_a.py"], "full": "공통 모듈 x.py 를 99개 파일이 참조",
             "why": {".claude/scripts/tests/test_a.py": "바뀐 파일을 직접 참조 (전체 회귀 전 먼저)"}}


def test_r824_hypothetical_full_condition_no_counterexample(monkeypatch):
    """전체 회귀 조건: 기존 필드는 그대로 0 · 가정 집계는 영향 밖 직전 통과 수를 센다 (반례 없음)."""
    r = _shadow(monkeypatch, _PREV_E, sel=_FULL_SEL)
    assert r["mode"] == "off" and r["reusable"] == 0 and r["counterexamples"] == 0     # 기존 의미·값 불변
    assert any(k.startswith("전체 회귀 조건") for k in r["invalidated"])
    h = r["hypothetical"]
    assert h["status"] == "measured" and h["reusable"] == 1                            # test_b::t1 (t2 는 직전 실패)
    assert h["counterexamples"] == 0 and h["counterexample_ids"] == []
    assert h["est_saved_sec"] is None and "가정" in h["assumption"]                    # 단계 시간 기록 없음 = null


def test_r824_hypothetical_counterexample_and_new_nodeid(monkeypatch):
    """반례 = 영향 밖에서 직전 통과였는데 이번 결과가 다름 + 영향 밖 파일에 직전에 없던 nodeid (영향 파일 안 새 nodeid 는 제외)."""
    cur = dict(_PREV_E)
    cur["tests/test_b.py::t1"] = "failed"          # 결과 다름
    cur["tests/test_b.py::t9"] = "passed"          # 영향 밖 새 nodeid
    cur["tests/test_a.py::t9"] = "passed"          # 영향 파일 안 새 nodeid — 어차피 실행 → 반례 아님
    r = _shadow(monkeypatch, cur, sel=_FULL_SEL)
    h = r["hypothetical"]
    assert r["reusable"] == 0 and r["counterexamples"] == 0                            # 기존 필드는 전체 회귀 조건이라 0 그대로
    assert h["reusable"] == 1 and h["counterexamples"] == 2
    assert h["counterexample_ids"] == ["tests/test_b.py::t1", "tests/test_b.py::t9"]
    assert h["by_kind"] == {"결과 다름": 1, "직전에 없던 nodeid": 1}


def test_r824_hypothetical_counterexample_ids_capped(monkeypatch):
    cur = dict(_PREV_E, **{"tests/test_b.py::n%03d" % i: "passed" for i in range(70)})
    h = _shadow(monkeypatch, cur, sel=_FULL_SEL)["hypothetical"]
    assert h["counterexamples"] == 70 and len(h["counterexample_ids"]) == 50


def test_r824_hypothetical_unknown_when_either_set_incomplete(monkeypatch):
    """한쪽 집합이라도 불완전·없음 = UNKNOWN (미측정 ≠ 0 · 숫자를 만들지 않음)."""
    h0 = _shadow(monkeypatch, _PREV_E, sel=_FULL_SEL, prev_ns=False)["hypothetical"]
    assert h0["status"] == "UNKNOWN" and "reusable" not in h0 and "counterexamples" not in h0
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: "x.py")
    monkeypatch.setattr(iv, "impact_selection", lambda cwd, ch: _FULL_SEL)
    bad = iv.node_sets_summary([{"planned": sorted(_PREV_E) + ["tests/test_b.py::lost"], "executed": dict(_PREV_E),
                                 "planned_source": "t"}])                               # 계획됐는데 결과 없음 = 불완전
    r = iv.reuse_shadow(Path("."), {"tree": "a" * 40, "env_run_fp": "E1", "node_sets": _ns(_PREV_E)},
                        {"tree": "b" * 40, "env_run_fp": "E1", "node_sets": bad})
    assert r["status"] == "UNKNOWN" and r["hypothetical"]["status"] == "UNKNOWN"
    assert "counterexamples" not in r["hypothetical"]


def test_r824_hypothetical_env_change_is_not_reusable(monkeypatch):
    r = _shadow(monkeypatch, _PREV_E, cur_env="E2", sel=_FULL_SEL)
    h = r["hypothetical"]
    assert h["status"] == "measured" and h["reusable"] == 0 and h["counterexamples"] == 0
    assert h["est_saved_sec"] is None and "환경" in h["reason"]


def test_r824_hypothetical_est_saved_only_from_recorded_phase_time(monkeypatch):
    """예상 절감 = 기록된 단계 시간이 있을 때만 (없으면 null) · 판정·실행 범위 키는 건드리지 않음."""
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: "x.py")
    monkeypatch.setattr(iv, "impact_selection", lambda cwd, ch: _FULL_SEL)
    prev = {"tree": "a" * 40, "env_run_fp": "E1", "node_sets": _ns(_PREV_E)}
    res = {"tree": "b" * 40, "env_run_fp": "E1", "node_sets": _ns(_PREV_E), "status": "pass", "tests": ["t"],
           "full": "공통", "targeted_first": {"sec": 30.0, "full_run": "나머지 실행"}, "rest_phase": {"sec": 70.0}}
    before = {k: res[k] for k in ("status", "tests", "full", "tree", "env_run_fp")}
    h = iv.reuse_shadow(Path("."), prev, res)["hypothetical"]
    assert h["reusable"] == 1 and h["est_saved_sec"] == 25.0                           # (30+70) × 1/4
    assert {k: res[k] for k in before} == before and "reuse_shadow" not in res


def test_r824_hypothetical_partial_prev_scope_is_flagged(monkeypatch):
    """직전 기록이 부분 범위(영향 단계만)면 «직전에 없던 nodeid» 반례는 직전에 돌지 않은 시험을 포함 → caveat 로 표시 (전체 범위면 없음)."""
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: "x.py")
    monkeypatch.setattr(iv, "impact_selection", lambda cwd, ch: _FULL_SEL)
    cur = {"tree": "b" * 40, "env_run_fp": "E1", "node_sets": _ns(dict(_PREV_E, **{"tests/test_b.py::t9": "passed"}))}
    part = {"tree": "a" * 40, "env_run_fp": "E1", "node_sets": {**_ns(_PREV_E), "scope": "targeted_only"}}
    h = iv.reuse_shadow(Path("."), part, cur)["hypothetical"]
    assert h["counterexamples"] == 1 and "targeted_only" in h["caveat"]
    full = {"tree": "a" * 40, "env_run_fp": "E1", "node_sets": _ns(_PREV_E)}
    assert "caveat" not in iv.reuse_shadow(Path("."), full, cur)["hypothetical"]


def test_r824_shadow_prev_reads_latest_full_pass_for_isolated_gate(monkeypatch, tmp_path):
    """12-17: 격리 게이트는 직전 결과가 지워져 그림자가 항상 UNKNOWN → 메인 state 의 최근 «통과·전체·집합 완전·다른 트리» 기록으로 비교."""
    import os as _os
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    ns = _ns(_PREV_E)
    part = dict(ns, scope="targeted_only")
    rows = [("old", "pass", ns, 1), ("good", "pass", ns, 2), ("bad", "regression", ns, 3), ("part", "pass", part, 4),
            ("none", "pass", {}, 5), ("cur", "pass", ns, 6)]
    for name, st, n, at in rows:
        f = tmp_path / f"regression-gate.{name}.json"
        f.write_text(json.dumps({"tree": name, "status": st, "node_sets": n}), encoding="utf-8")
        _os.utime(f, (at, at))
    (tmp_path / "regression-gate.broken.json").write_text("{", encoding="utf-8")
    assert iv._shadow_prev(Path("."), {}, {"tree": "cur"})["tree"] == "good"
    own = {"tree": "x", "node_sets": ns}
    assert iv._shadow_prev(Path("."), own, {"tree": "cur"}) is own          # 직전 기록이 있으면 종전 그대로
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path / "없음"))
    assert iv._shadow_prev(Path("."), {}, {"tree": "cur"}) == {}


def test_b263_run_env_fp_excludes_head(monkeypatch, tmp_path):
    heads = iter(["h1", "h2", "h1", "h2"])
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: next(heads) if args[:1] == ["rev-parse"] else "")
    a, b = iv._gate_env_fp(tmp_path), iv._gate_env_fp(tmp_path)
    assert a and b and a != b                        # 기존 계약: HEAD 가 바뀌면 트리 재사용 지문도 바뀜
    ra, rb = iv._gate_run_fp(tmp_path), iv._gate_run_fp(tmp_path)
    assert ra and ra == rb and ra.startswith("run:")    # 실행 환경만 — HEAD 가 바뀌어도 같음


def test_b263_targeted_fail_still_records_node_sets(tmp_path, monkeypatch):
    """12-16 게이트 ea003032: 영향 시험 실패로 일찍 끝나면 node_sets 가 None 이었다 → 실행한 영향 단계 집합을 scope 표시와 함께 남김."""
    def fake(cwd, tests, timeout, nopyc=False, **kwargs):
        iv._LAST_GATE_WORKERS["phase_nodes"] = [{"planned": ["t/test_a.py::x", "t/test_a.py::y"],
                                                 "executed": {"t/test_a.py::x": "failed", "t/test_a.py::y": "passed"},
                                                 "planned_source": "serial"}]
        return {"t/test_a.py::x"}, "1 failed, 1 passed", 1
    monkeypatch.setattr(iv, "_pytest_failures", fake)
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], ["t"], 100, res)
    ns = res["node_sets"]
    assert rc == 1 and ns["scope"] == "targeted_only" and ns["complete"] is False
    assert ns["planned"] == 2 and ns["executed"] == 2 and ns["missing"] == 0


def test_symbol_first_catches_signature_change_before_targeted(tmp_path, monkeypatch):
    """12-16 게이트 ea003032 재현: _gate_env_fp 를 바꾼 묶음에서 그 이름을 쓰는 시험(test_b2)이 영향 단계 18분 뒤에야 실패 →
    바뀐 정의 이름을 직접 쓰는 영향 시험을 먼저 · 실패면 즉시 판정(영향·나머지 생략) · 통과면 두 번 돌리지 않고 나머지에서 --ignore."""
    narrow = ["t/test_b2.py", "t/test_x.py", "t/test_y.py"]
    for n, body in (("test_b2.py", "iv._gate_env_fp(c)\n"), ("test_x.py", "pass\n"), ("test_y.py", "pass\n")):
        (tmp_path / "t").mkdir(exist_ok=True)
        (tmp_path / "t" / n).write_text(body, encoding="utf-8")
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: ["_gate_env_fp"])
    calls = []

    def fake(cwd, tests, timeout, nopyc=False, **kwargs):
        calls.append(list(tests))
        iv._LAST_GATE_WORKERS["phase_nodes"] = [None]
        if tests == ["t/test_b2.py"]:
            return ({"t/test_b2.py::test_54"}, "1 failed", 1) if fake.fail else (set(), "1 passed", 0)
        return set(), "5 passed", 0
    monkeypatch.setattr(iv, "_pytest_failures", fake)
    fake.fail = True
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, narrow, ["t"], 100, res)
    assert rc == 1 and f == {"t/test_b2.py::test_54"} and calls == [["t/test_b2.py"]]
    assert "바뀐 함수 시험 먼저" in s and res["symbol_first"]["tests"] == ["t/test_b2.py"]
    calls.clear()
    fake.fail = False
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, narrow, ["t"], 100, res)
    assert rc == 0 and calls[0] == ["t/test_b2.py"] and calls[1] == ["t/test_x.py", "t/test_y.py"]
    assert calls[2] == ["t", "--ignore=t/test_b2.py", "--ignore=t/test_x.py", "--ignore=t/test_y.py"]   # 합집합 그대로 · 두 번 X
    monkeypatch.setenv("REGRESSION_GATE_NO_SYMBOL_FIRST", "1")
    calls.clear()
    iv._targeted_then_full(tmp_path, narrow, ["t"], 100, {})
    assert calls[0] == narrow                                                          # 끄면 종전 순서


def test_symbol_first_skips_when_no_gain(tmp_path):
    """바뀐 이름을 영향 시험 절반 이상이 쓰면 먼저 돌리는 이득 없음 → [] · 이름 없음 → []."""
    (tmp_path / "a.py").write_text("foo_bar()\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("foo_bar()\n", encoding="utf-8")
    assert iv.symbol_first_tests(tmp_path, ["foo_bar"], ["a.py", "b.py"]) == []
    assert iv.symbol_first_tests(tmp_path, [], ["a.py"]) == []


def test_symbol_first_ignores_common_names(tmp_path):
    """12-31: main·verify 같은 흔한 이름이 시험 파일 대부분에 걸려 «먼저» 단계가 67분이 됐다 → 드문 이름을 쓰는 파일만 먼저."""
    names = [f"t{i}.py" for i in range(60)]
    for i, n in enumerate(names):
        (tmp_path / n).write_text(("main()\n" if i < 25 else "") + ("rare_fn()\n" if i in (3, 40) else ""), encoding="utf-8")
    assert iv.symbol_first_tests(tmp_path, ["main", "rare_fn"], names) == ["t3.py", "t40.py"]
    assert iv.symbol_first_tests(tmp_path, ["main"], names) == []


def test_changed_symbols_from_staged_diff(tmp_path):
    """스테이징된 코드의 HEAD 대비 바뀐 정의 이름 (시험 파일 제외 · 짧은 이름 제외)."""
    r = init_repo(tmp_path / "r")
    (r / "m.py").write_text("def keep_me():\n    return 1\n\ndef change_me(a):\n    return a\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "m.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(r), "commit", "-qm", "b"], check=True, capture_output=True)
    (r / "m.py").write_text("def keep_me():\n    return 1\n\ndef change_me(a, run_only=False):\n    return a\n\ndef new_func():\n    pass\n",
                            encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "m.py"], check=True, capture_output=True)
    assert iv.changed_symbols(r) == ["change_me", "new_func"]


def test_scanner_python_port_and_its_test_pass_filename_rule(tmp_path):
    """12-21: 검사기 Python 판·그 시험이 이름에 secrets 가 있어 커밋 불가였다 → 정확한 경로만 이름 규칙 제외."""
    r = _with_scan_hook(tmp_path)
    for rel in (".claude/hooks/tool/pre_commit_secrets.py",
                ".claude/scripts/tests/test_pre_commit_secrets_no_idle_spawn_20261211.py"):
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    assert not [m for m in _missing(r) if "위험 파일명" in m or "secret" in m]   # guide.txt 동반 요구는 별개 규칙


def test_similar_secret_names_still_blocked(tmp_path):
    r = _with_scan_hook(tmp_path)                  # 예외는 정확한 경로뿐 — 다른 폴더·다른 이름은 그대로 막힌다
    (r / ".claude" / "hooks" / "tool").mkdir(parents=True, exist_ok=True)
    (r / ".claude" / "hooks" / "tool" / "my_secrets.py").write_text("x = 1\n", encoding="utf-8")
    (r / "pre_commit_secrets.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    got = " ".join(_missing(r))
    assert "my_secrets.py" in got and "pre_commit_secrets.py" in got, got


def _hook_rc(r, cmd="git commit"):
    p = subprocess.run([BASH, HOOK.as_posix()], input=json.dumps({"tool_input": {"command": cmd}, "cwd": r.as_posix()}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(r),
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PRECOMMIT_PREFLIGHT": "1"}, timeout=60)
    return p.returncode, p.stderr


def _eol_repo(tmp_path, body):
    r = _repo(tmp_path)
    (r / ".gitattributes").write_bytes(b"*.md text eol=lf\n")
    (r / "note.md").write_bytes(body)
    (r / "guide.txt").write_text("guide\nfix\n", encoding="utf-8")
    _git(r, "add", "-A")
    return r


def test_82_stray_cr_in_lf_rule_file_blocks_commit(tmp_path):
    # 12-27 영역1 #1: \r\r\n 이 정규화 뒤에도 CR 1개를 인덱스에 남김 (i/mixed)
    r = _eol_repo(tmp_path, b"a\r\nb\r\r\nc\r\n")
    rc, err = _hook_rc(r)
    assert rc == 2 and "note.md" in err and "줄 끝 섞임" in err


def test_82_plain_crlf_and_lf_pass(tmp_path):
    for i, body in enumerate((b"a\r\nb\r\n", b"a\nb\n")):
        r = _eol_repo(tmp_path / str(i), body)
        rc, err = _hook_rc(r)
        assert "줄 끝 섞임" not in err, err


def test_82_file_without_eol_rule_is_not_checked(tmp_path):
    r = _repo(tmp_path)
    (r / "raw.dat").write_bytes(b"a\r\nb\nc\r\r\n")
    (r / "guide.txt").write_text("guide\nfix\n", encoding="utf-8")
    _git(r, "add", "-A")
    rc, err = _hook_rc(r)
    assert "줄 끝 섞임" not in err, err


def _eol_dirty_repo(tmp_path):
    """깨끗한 note.md 를 커밋한 뒤 작업본만 \r\r\n 으로 바꿈 (스테이징 안 함)."""
    r = _repo(tmp_path)
    (r / ".gitattributes").write_bytes(b"*.md text eol=lf\n")
    (r / "note.md").write_bytes(b"a\nb\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    (r / "note.md").write_bytes(b"a\r\nb\r\r\nc\r\n")
    return r


def test_83_commit_all_checks_working_tree_eol(tmp_path):
    """83차 #1: «git commit -a»·«git add … && git commit» 은 훅 시점 인덱스에 없는 작업본이 커밋돼 10번 검사를 빠져나갔다."""
    r = _eol_dirty_repo(tmp_path)
    for cmd in ("git commit -a -m x", "git commit -am x", "git add note.md && git commit -m x"):
        rc, err = _hook_rc(r, cmd)
        assert rc == 2 and "note.md" in err and "줄 끝 섞임" in err, (cmd, err)


def test_83_plain_commit_ignores_unstaged_working_tree(tmp_path):
    """반례: 스테이징 안 한 작업본은 일반 «git commit» 에 들어가지 않으므로 줄 끝 검사 대상 아님."""
    r = _eol_dirty_repo(tmp_path)
    rc, err = _hook_rc(r, "git commit -m x")
    assert "줄 끝 섞임" not in err, err


def test_84_git_global_options_before_commit_all_checked(tmp_path):
    """84차 D1: «git -C <경로> commit -a»·«git -c k=v commit -a» 는 전역 옵션 값 때문에 10-b 를 빠져나갔다."""
    r = _eol_dirty_repo(tmp_path)
    for cmd in ("git -C . commit -a -m x", "git -c core.autocrlf=false commit -a -m x"):
        rc, err = _hook_rc(r, cmd)
        assert rc == 2 and "note.md" in err and "줄 끝 섞임" in err, (cmd, err)


def test_84_unrelated_add_and_message_flag_not_blocked(tmp_path):
    """84차 D2: 무관한 파일 add · 메시지 속 « -a» 는 note.md 작업본 CR 로 막지 않는다 (과잉 차단)."""
    r = _eol_dirty_repo(tmp_path)
    (r / "other.md").write_bytes(b"ok\n")
    for cmd in ("git add other.md && git commit -m x", 'git commit -m "fix sed -a flag"'):
        rc, err = _hook_rc(r, cmd)
        assert "줄 끝 섞임 (커밋될 작업본" not in err, (cmd, err)
