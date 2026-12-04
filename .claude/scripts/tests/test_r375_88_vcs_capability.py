"""R375 88차 — 형상관리 독립 동적 처리: Git만 · SVN만 · 둘 다(중첩·같은 깊이) · 없음 · 도구 없음 · 탐지 실패 ·
경로 공백/한글 · 세션 근거(save_solution) 가 종류별 증거 유형으로. 격리 임시 폴더만 (대상 저장소 쓰기 없음)."""
import hashlib
import importlib.util
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import vcs_capability as vc  # noqa: E402

HAS_SVN = bool(shutil.which("svn") and shutil.which("svnadmin"))


def _git(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    g = lambda *a: subprocess.run(["git", "-C", str(path), *a], capture_output=True, text=True, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    g("config", "core.autocrlf", "false")
    return g


def _svn(tmp: Path, wc: Path):
    # 저장소 이름은 영문(작업본 이름의 해시) — 2026-12-04 회귀 게이트 재현: 다른 svn 시험 뒤에는 svnadmin 이 한글·공백 저장소 이름을 다른 인코딩으로
    #   만들어 svn 이 그 주소를 못 열었다(E180001). 이 시험이 보는 것은 «작업본 경로의 한글·공백» 처리라 작업본 이름은 그대로 둔다.
    repo = tmp / ("svnrepo-" + hashlib.sha256(wc.name.encode("utf-8")).hexdigest()[:10])
    for cmd in (["svnadmin", "create", str(repo)], ["svn", "checkout", "-q", "--non-interactive", repo.as_uri(), str(wc)]):
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 0, "%s → rc=%s · %s" % (cmd[:2], r.returncode, (r.stderr or r.stdout).strip()[:300])
    return repo


def _h(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def test_none_and_unknown_are_distinct(tmp_path):
    plain = tmp_path / "그냥 폴더"                                                     # 공백·한글
    plain.mkdir()
    d = vc.detect(plain)
    if d["kind"] != "none":                                                           # 임시 폴더 위에 저장소가 있는 PC 면 그 판정이 맞다
        pytest.skip("임시 폴더 상위가 형상관리 안: %s" % d["roots"])
    assert d["roots"] == {} and vc.owner(d, plain / "a.txt") is None
    u = vc.detect(tmp_path / "없는 경로")
    assert u["kind"] == "unknown" and "경로 없음" in u["reasons"]


def test_git_only_and_git_file_marker(tmp_path):
    g = _git(tmp_path / "repo")
    d = vc.detect(tmp_path / "repo")
    assert d["kind"] == "git" and d["tool_ok"]["git"]
    (tmp_path / "repo" / "a.txt").write_text("x", encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "c")
    wt = tmp_path / "wt"
    g("worktree", "add", "-q", str(wt))                                               # .git 이 파일인 worktree
    assert (wt / ".git").is_file() and vc.detect(wt)["kind"] == "git"
    assert vc.wc_identity(vc.detect(wt), "git")["head"]


def test_tool_missing_is_not_none(tmp_path, monkeypatch):
    _git(tmp_path / "repo")
    monkeypatch.setattr(vc.shutil, "which", lambda name: None)
    d = vc.detect(tmp_path / "repo")
    assert d["kind"] == "git" and d["tool_ok"]["git"] is False                       # 표식 있음 · 도구 없음 ≠ 무형상관리
    assert any("도구 없음" in r for r in d["reasons"]) and vc.wc_identity(d, "git") is None


@pytest.mark.skipif(not HAS_SVN, reason="svn 도구 없음 — 실제 실행 미검증 (설치 강제 X)")
def test_svn_only_identity_and_modified(tmp_path):
    # 2026-12-04 회귀 게이트 재현: svn 명령줄 도구는 한글 경로를 콘솔 코드페이지 상태에 따라 다른 이름으로 만든다(같은 시험이 단독·묶음에서 성공·실패) —
    #   우리 코드가 아니라 svn 도구 환경 문제라 svn 작업본은 영문+공백 · 한글 경로 처리는 git·무형상관리 시험이 검증 (원장 잔여 기록)
    wc = tmp_path / "work copy"
    _svn(tmp_path, wc)
    (wc / "a.txt").write_text("x", encoding="utf-8")
    subprocess.run(["svn", "add", "-q", str(wc / "a.txt")], check=True, capture_output=True)
    d = vc.detect(wc / "a.txt")
    ident = vc.wc_identity(d, "svn") if d.get("tool_ok", {}).get("svn") else None
    mod = vc.svn_modified(d) if ident else None
    if not (ident and mod is not None):
        # 2026-12-04 회귀 게이트 실측: 전체 시험 1,800건 직후에만 svn 이 30초 넘게 멈춰 실패(단독·게이트 실행기 단독은 3.9초 통과) —
        #   로직이 아니라 환경 지연인지 실제로 재서 확인한 경우에만 건너뜀 (지연이 아니면 아래 검사로 그대로 실패)
        import time as _t
        t0 = _t.perf_counter()
        r = subprocess.run(["svn", "info", "--show-item", "revision", "--non-interactive", str(wc)], capture_output=True, text=True,
                           timeout=vc.TIMEOUT * 6)
        took = _t.perf_counter() - t0
        if took > vc.TIMEOUT:
            pytest.skip("svn 응답 지연 %.1f초 > 제한 %.0f초 (환경 · 같은 로직은 test_session_evidence_svn_identity_manifest 가 검증) · rc=%s"
                        % (took, vc.TIMEOUT, r.returncode))
    assert d["kind"] == "svn" and d["tool_ok"]["svn"], d
    assert ident["type"] == "svn" and len(ident["uuid"]) >= 32 and ident["revision"] == "0", ident
    assert mod == ["a.txt"], mod


@pytest.mark.skipif(not HAS_SVN, reason="svn 도구 없음 — 실제 실행 미검증")
def test_both_nested_and_same_depth(tmp_path):
    wc = tmp_path / "svnwc"
    _svn(tmp_path, wc)
    _git(wc / "inner")                                                                # svn 작업본 안의 git (중첩)
    d = vc.detect(wc / "inner")
    assert d["kind"] == "git+svn"
    assert vc.owner(d, wc / "inner" / "x.py") == "git" and vc.owner(d, wc / "y.py") == "svn"
    both = tmp_path / "both"
    _svn(tmp_path, both)
    _git(both)                                                                        # 같은 폴더에 둘 다 = 모호
    assert vc.owner(vc.detect(both), both / "z.py") == "ambiguous"


def _ss(monkeypatch, root: Path):
    spec = importlib.util.spec_from_file_location("ss88", ROOT / ".claude" / "scripts" / "save_solution.py")
    ss = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ss)
    monkeypatch.setattr(ss, "ROOT", root)
    return ss


def test_session_evidence_none_uses_manifest(tmp_path, monkeypatch):
    root = tmp_path / "무형상"
    root.mkdir()
    if vc.detect(root)["kind"] != "none":
        pytest.skip("임시 폴더 상위가 형상관리 안")
    f = root / "a.py"
    f.write_bytes(b"x = 1\n")
    other = root / "b.py"
    other.write_bytes(b"y = 1\n")
    ss = _ss(monkeypatch, root)
    ev = ss._session_evidence("2000-01-01 00:00:00", {"a.py": {_h(f)}, "b.py": {"0000000000000000"}}, root=root)
    assert ev["kind"] == "none" and ev["files"] == ["a.py"]                          # 내가 쓴 내용 그대로인 파일만
    assert ev["evidence"] == ["manifest a.py:%s" % _h(f)] and not any("commit" in e for e in ev["evidence"])


def test_session_evidence_git_unchanged_contract(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    g = _git(root)
    f = root / "a.py"
    f.write_bytes(b"x = 1\n")
    g("add", ".")
    g("commit", "-qm", "fix: 내 수정")
    ss = _ss(monkeypatch, root)
    ev = ss._session_evidence("2000-01-01 00:00:00", {"a.py": {_h(f)}}, root=root)
    assert ev["kind"] == "git" and ev["files"] == ["a.py"] and ev["evidence"][0].startswith("commits ")


def test_session_evidence_tool_missing_and_unknown(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    _git(root)
    (root / "a.py").write_bytes(b"x\n")
    ss = _ss(monkeypatch, root)
    real = vc.detect(root)
    monkeypatch.setattr(vc, "detect", lambda p: {**real, "tool_ok": {"git": False}, "reasons": ["git 표식은 있으나 도구 없음"]})
    ev = ss._session_evidence("2000-01-01 00:00:00", {"a.py": {_h(root / "a.py")}}, root=root)
    assert ev["files"] == [] and any("도구 없음" in n for n in ev["notes"])            # 근거 미확인 (지어내지 않음)
    monkeypatch.setattr(vc, "detect", lambda p: {"kind": "unknown", "roots": {}, "tools": {}, "tool_ok": {}, "reasons": ["권한 거부"]})
    ev = ss._session_evidence("2000-01-01 00:00:00", {"a.py": {"x"}}, root=root)
    assert ev["files"] == [] and ev["notes"] == ["형상관리 탐지 실패: 권한 거부"]


@pytest.mark.skipif(not HAS_SVN, reason="svn 도구 없음 — 실제 실행 미검증")
def test_session_evidence_svn_identity_manifest(tmp_path, monkeypatch):
    wc = tmp_path / "svn wc"
    _svn(tmp_path, wc)
    f = wc / "a.py"
    f.write_bytes(b"x = 1\n")
    subprocess.run(["svn", "add", "-q", str(f)], check=True, capture_output=True)
    ss = _ss(monkeypatch, wc)
    ev = ss._session_evidence("2000-01-01 00:00:00", {"a.py": {_h(f)}}, root=wc)
    assert ev["kind"] == "svn" and ev["files"] == ["a.py"]
    assert ev["evidence"][0].startswith("svn uuid=") and " r0 " in ev["evidence"][0] and "a.py:%s" % _h(f) in ev["evidence"][0]
    assert "미커밋 1" in ev["subjects"][0]


# ---- 88차 원장 상위 위험: 대상에서 kit 전용 동작이 돌던 것 ----
def test_collab_notice_silent_without_collab_folder(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("acr88", ROOT / ".claude" / "scripts" / "ai-collab-report.py")
    acr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(acr)
    monkeypatch.setattr(acr, "COLLAB", tmp_path / ".ai-collab")                      # 협업 폴더 없는 프로젝트
    spawned = []
    assert acr.prompt_notice(spawn=lambda: spawned.append(1)) == "" and spawned == []  # 문구·백그라운드 fetch 없음


def test_sync_to_team_exits_in_propagated_target(tmp_path):
    from_kit = ROOT / ".claude" / "scripts" / "sync-to-team.sh"
    tgt = tmp_path / "proj"
    (tgt / ".claude" / "scripts").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    shutil.copy(from_kit, tgt / ".claude" / "scripts" / "sync-to-team.sh")
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text("{}", encoding="utf-8")   # 전파받은 대상
    team = tmp_path / "orchestration_v1_team"
    team.mkdir()
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    from _common import bash_exe
    r = subprocess.run([bash_exe(), str(tgt / ".claude" / "scripts" / "sync-to-team.sh")], capture_output=True, text=True)
    assert r.returncode == 0 and list(team.iterdir()) == []                           # 팀 폴더에 아무것도 안 씀


def test_slow_tool_is_retried_not_reported_missing(monkeypatch):
    """회귀 게이트 실측(2026-12-04): 바쁠 때 svn 한 번이 시간 제한을 넘겨 «도구 없음» 으로 오판 — 시간 초과는 한 번 더 넉넉히."""
    calls = []

    def fake_run(args, **kw):
        calls.append(kw["timeout"])
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        return subprocess.CompletedProcess(args, 0, stdout="ok\n", stderr="")
    monkeypatch.setattr(vc.subprocess, "run", fake_run)
    assert vc._run(["svn", "--version"], ".") == "ok\n"
    assert len(calls) == 2 and calls[1] > calls[0]                                   # 두 번째는 더 긴 시간
    monkeypatch.setattr(vc.subprocess, "run", lambda args, **kw: (_ for _ in ()).throw(FileNotFoundError(args[0])))
    assert vc._run(["svn", "--version"], ".") is None                                # 실행 불가 = 재시도 없이 없음
