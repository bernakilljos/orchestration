"""R375 88차 — 형상관리 독립 동적 처리: Git만 · SVN만 · 둘 다(중첩·같은 깊이) · 없음 · 도구 없음 · 탐지 실패 ·
경로 공백/한글 · 세션 근거(save_solution) 가 종류별 증거 유형으로. 격리 임시 폴더만 (대상 저장소 쓰기 없음)."""
import re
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


SVN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<status><target path=".">
<entry path="src\\한글.py"><wc-status item="modified" props="none" revision="1"></wc-status></entry>
<entry path="새 폴더"><wc-status item="added" props="none" revision="-1"></wc-status></entry>
<entry path="r.py"><wc-status item="replaced" props="none" revision="1"></wc-status></entry>
<entry path="gone.py"><wc-status item="deleted" props="none" revision="1"></wc-status></entry>
<entry path="p"><wc-status item="normal" props="modified" revision="1"></wc-status></entry>
</target></status>"""


def test_svn_korean_names_survive_the_console_codepage(tmp_path, monkeypatch):
    """svn 일반 출력은 콘솔 코드페이지(949)라 한글 이름이 깨졌다 → 두 목록 모두 UTF-8 인 XML 로 읽는다. 가짜 svn 은 실제처럼 --xml 일 때만 UTF-8."""
    spec = importlib.util.spec_from_file_location("iv_svn_names", ROOT / ".claude/scripts/lib/independent_verifier.py")
    iv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(iv)
    (tmp_path / ".svn").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "새 폴더").mkdir()
    for n in ("src/한글.py", "r.py"):
        (tmp_path / n).write_text("x = 1\n", encoding="utf-8")
    text = {"xml": SVN_XML}

    def fake(args, **k):
        raw = text["xml"].encode("utf-8") if "--xml" in args else "M       src\\한글.py\n".encode("cp949")
        return subprocess.CompletedProcess(args, 0, raw.decode(k["encoding"], k["errors"]), "")
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: "svn")
    det = {"roots": {"svn": str(tmp_path)}, "tools": {"svn": "svn"}, "tool_ok": {"svn": True}}
    assert vc.svn_modified(det) == ["src/한글.py", "새 폴더", "r.py"]
    assert iv._svn_changed(tmp_path) == ["src/한글.py", "r.py"]               # 문법 검사 대상은 파일만
    assert vc.svn_modified(det, uncommitted=True) == ["src/한글.py", "새 폴더", "r.py", "gone.py", "p"]      # 삭제·속성 변경도 미커밋
    text["xml"] = "<status><target"                                          # 해석하지 못한 출력은 «변경 없음» 이 아니다
    assert vc.svn_modified(det) is None and iv._svn_changed(tmp_path) is None


def test_clear_is_not_safe_when_only_a_deletion_is_pending(tmp_path, monkeypatch):
    """svn delete 만 한 작업본을 «미커밋 0 · 안전» 으로 안내하던 것."""
    sys.path.insert(0, str(ROOT / ".claude/hooks/prompt"))
    spec = importlib.util.spec_from_file_location("icr_svn", ROOT / ".claude/hooks/prompt/inject_compact_reminder.py")
    icr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(icr)
    (tmp_path / ".svn").mkdir()
    head, tail = '<?xml version="1.0" encoding="UTF-8"?><status><target path=".">', "</target></status>"
    box = {"xml": head + '<entry path="gone.py"><wc-status item="deleted" props="none"/></entry>' + tail}
    monkeypatch.setattr(subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 0, box["xml"], ""))
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: "svn")
    ok, why = icr._safe_to_clear_git(str(tmp_path))
    assert ok is False and "gone.py" in why
    box["xml"] = head + tail
    assert icr._safe_to_clear_git(str(tmp_path)) == (True, "SVN 미커밋 0")


@pytest.mark.parametrize("rc, out, want", [(128, "", None), (0, " M a.py\n", False), (0, "", True)])
def test_clear_reads_a_worktree_and_does_not_trust_a_failed_git(tmp_path, monkeypatch, rc, out, want):
    """.git 이 파일인 작업 사본도 저장소로 보고, git 이 실패하면 «미커밋 0» 이 아니라 모름이다."""
    sys.path.insert(0, str(ROOT / ".claude/hooks/prompt"))
    spec = importlib.util.spec_from_file_location("icr_git", ROOT / ".claude/hooks/prompt/inject_compact_reminder.py")
    icr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(icr)
    (tmp_path / ".git").write_text("gitdir: x", encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, rc, out, ""))
    assert icr._safe_to_clear_git(str(tmp_path))[0] is want


def _icr():
    sys.path.insert(0, str(ROOT / ".claude/hooks/prompt"))
    spec = importlib.util.spec_from_file_location("icr_many", ROOT / ".claude/hooks/prompt/inject_compact_reminder.py")
    icr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(icr)
    return icr


def _fake_git(monkeypatch, by_name, svn_xml=""):
    """저장소 폴더 이름 → (종료 코드, 출력). 적지 않은 저장소는 깨끗함."""
    def fake(args, **k):
        if "-C" in args:
            rc, out = by_name.get(Path(args[args.index("-C") + 1]).name, (0, ""))
            return subprocess.CompletedProcess(args, rc, out, "")
        return subprocess.CompletedProcess(args, 0, svn_xml if "--xml" in args else "", "")
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: n)


@pytest.mark.parametrize("by_name, want", [
    ({"z": (0, " M a.py\n")}, False),                       # 여덟 번째 저장소의 수정도 본다
    ({"a0": (128, ""), "z": (0, " M a.py\n")}, False),      # 하나가 실패해도 다른 곳의 수정이 이긴다
    ({"a0": (128, "")}, None),
    ({}, True)])
def test_clear_checks_every_child_repo(tmp_path, monkeypatch, by_name, want):
    for n in ["a%d" % i for i in range(7)] + ["z"]:
        (tmp_path / n).mkdir()
        (tmp_path / n / ".git").write_text("gitdir: x", encoding="utf-8")
    _fake_git(monkeypatch, by_name)
    assert _icr()._safe_to_clear_git(str(tmp_path))[0] is want


def test_clear_reports_repos_it_had_no_time_for(tmp_path, monkeypatch):
    (tmp_path / "a" / ".git").mkdir(parents=True)
    _fake_git(monkeypatch, {})
    assert _icr()._safe_to_clear_git(str(tmp_path), budget=0) == (None, "저장소 1개 시간 안에 확인 못 함")


def test_clear_sees_a_child_svn_working_copy(tmp_path, monkeypatch):
    """바로 아래 SVN 작업본의 수정을 보지 않아 «안전» 으로 안내하던 것."""
    icr = _icr()
    (tmp_path / "a" / ".git").mkdir(parents=True)
    (tmp_path / "b" / ".svn").mkdir(parents=True)
    xml = '<status><target path="."><entry path="x.py"><wc-status item="modified" props="none"/></entry></target></status>'
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: n)
    monkeypatch.setattr(subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 0, xml if "--xml" in a else "", ""))
    assert icr._safe_to_clear_git(str(tmp_path)) == (False, "SVN b 미커밋 1건(x.py)")


def test_clear_sees_a_separate_working_copy_inside_another(tmp_path, monkeypatch):
    """바깥도 SVN 작업본이면 그 아래 따로 받은 작업본의 수정을 보지 않던 것."""
    icr = _icr()
    (tmp_path / ".svn").mkdir()
    (tmp_path / "b" / ".svn").mkdir(parents=True)
    xml = '<status><target path="."><entry path="x.py"><wc-status item="modified" props="none"/></entry></target></status>'

    def run(a, **k):
        inner = str(tmp_path / "b") in " ".join(map(str, a)) + " " + str(k.get("cwd") or "")
        return subprocess.CompletedProcess(a, 0, xml if "--xml" in a and inner else "<status/>" if "--xml" in a else "", "")
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: n)
    monkeypatch.setattr(subprocess, "run", run)
    assert icr._safe_to_clear_git(str(tmp_path)) == (False, "SVN b 미커밋 1건(x.py)")


def test_clear_sees_a_separate_git_repo_inside_a_git_repo(tmp_path):
    """바깥 저장소에는 «?? 폴더/» 로만 보여 안쪽 저장소의 수정을 «안전» 으로 안내하던 것."""
    _git(tmp_path)
    (tmp_path / "in").mkdir()
    _git(tmp_path / "in")
    (tmp_path / "in" / "x.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path / "in", check=True, capture_output=True)
    ok, why = _icr()._safe_to_clear_git(str(tmp_path))
    assert (ok, why.startswith("in 미커밋")) == (False, True), why


def test_dropped_result_is_not_recorded_as_shown(tmp_path, monkeypatch):
    """디스패처가 시간 초과로 결과를 버린 뒤에는 «이미 안내함» 을 남기지 않는다."""
    src = (Path(__file__).resolve().parents[2] / "hooks/prompt-dispatch.py").read_text(encoding="utf-8")
    body = src[src.index("if th.is_alive():"):src.index("(결과 버림)")]
    hook = (Path(__file__).resolve().parents[2] / "hooks/prompt/inject_compact_reminder.py").read_text(encoding="utf-8")
    assert ("hctx.dropped = True" in body, 'getattr(ctx, "dropped", False)' in hook[hook.index("def _seen"):hook.index("def _seen") + 400]) == (True, True)


def test_clear_budget_fits_inside_the_hook_limit():
    import inspect
    limit = float(re.search(r"^HOOK_TIMEOUT_SEC = ([\d.]+)", (Path(__file__).resolve().parents[2] / "hooks/prompt-dispatch.py").read_text(encoding="utf-8"), re.M)[1])
    assert inspect.signature(_icr()._safe_to_clear_git).parameters["budget"].default <= limit - 1


def test_ledger_change_list_does_not_read_failed_git_as_no_change(tmp_path, monkeypatch):
    """git 이 실패하면 «변경 0 · 확인됨» 이 아니라 모름 · 커밋이 없는 저장소와 시간 초과는 각각 정상 목록·모름."""
    import importlib.util as ilu
    spec = ilu.spec_from_file_location("rl_cf", Path(__file__).resolve().parents[1] / "request-ledger.py")
    rl = ilu.module_from_spec(spec)
    spec.loader.exec_module(rl)
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "n.py").write_text("x", encoding="utf-8")
    req = {"id": "R1", "ts": "2026-12-01T00:00:00"}
    first = rl._changed_since(req)
    (tmp_path / ".git" / "index").write_bytes(b"broken")
    broken, ctx = rl._changed_since(req), rl._git_context(req)["dirty"]
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 30)))
    assert (first, broken, ctx, rl._changed_since(req)) == (["n.py"], None, None, None)


def test_clear_looks_at_the_enclosing_git_repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / "sub").mkdir()
    _fake_git(monkeypatch, {"sub": (0, "A  n.py\n")})
    assert _icr()._safe_to_clear_git(str(tmp_path / "sub"))[0] is False


def test_clear_sees_svn_changes_even_with_a_nested_git_repo(tmp_path, monkeypatch):
    (tmp_path / ".svn").mkdir()
    (tmp_path / "tool" / ".git").mkdir(parents=True)
    _fake_git(monkeypatch, {}, SVN_XML)
    ok, why = _icr()._safe_to_clear_git(str(tmp_path))
    assert ok is False and "SVN 미커밋" in why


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


@pytest.mark.skipif(not HAS_SVN, reason="svn 도구 없음 — 실제 실행 미검증")
def test_nested_git_repo_files_are_not_outer_svn_changes(tmp_path):
    """a56dc4a2 (12-17): 안쪽 git 저장소 파일이 바깥 SVN 프로젝트의 변경 목록에 섞이지 않는다 (새 폴더 안 깊은 곳도 같음)."""
    wc = tmp_path / "svnwc"
    _svn(tmp_path, wc)
    _git(wc / "inner")
    (wc / "inner" / "own.py").write_text("x = 1\n", encoding="utf-8")
    _git(wc / "새 폴더" / "deep")
    (wc / "새 폴더" / "deep" / "own2.py").write_text("x = 1\n", encoding="utf-8")
    (wc / "새 폴더" / "mine.py").write_text("x = 1\n", encoding="utf-8")
    got = vc.changes(wc)
    assert got["known"] is True
    assert "새 폴더/mine.py" in got["files"], got
    assert not any(f.endswith(("own.py", "own2.py")) for f in got["files"]), got
    assert "own.py" in vc.changes(wc / "inner")["files"]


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


# ---- 환경 묶음 (2026-12-11): «무엇이 바뀌었나» 공통 답 — 모름·일부만 앎을 «변경 0» 과 구분 ----
def _audit_db(root: Path, *paths):
    (root / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(root / ".claude" / "state" / "orca.db")) as c:
        c.execute("CREATE TABLE IF NOT EXISTS file_audit (ts TEXT, path TEXT)")
        c.executemany("INSERT INTO file_audit VALUES ('2026-12-11 00:00:00', ?)", [(str(p),) for p in paths])


def _plain(tmp_path, name="그냥 폴더"):
    root = tmp_path / name
    root.mkdir()
    if vc.detect(root)["kind"] != "none":
        pytest.skip("임시 폴더 상위가 형상관리 안")
    return root


def test_changes_git_korean_space_and_rename(tmp_path):
    root = tmp_path / "한글 저장소"
    g = _git(root)
    (root / "옛 이름.py").write_text("x = 1\n" * 5, encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "c")
    g("mv", "옛 이름.py", "새 이름.py")
    (root / "새 폴더").mkdir()
    (root / "새 폴더" / "b.py").write_text("y\n", encoding="utf-8")
    r = vc.changes(root)
    assert r["known"] and r["complete"] and r["files"] == ["새 이름.py", "새 폴더/b.py"]
    assert vc.changes(root, files=["새 폴더/b.py"])["files"] == ["새 폴더/b.py"]


def test_changes_none_uses_edit_record_and_says_partial(tmp_path):
    root = _plain(tmp_path)
    assert vc.changes(root)["known"] is False                                        # 기록도 없으면 모름 (변경 0 아님)
    _audit_db(root, root / "a.py", tmp_path / "밖.py")
    r = vc.changes(root)
    assert r["known"] and r["complete"] is False and r["files"] == ["a.py"]          # 폴더 밖 기록은 제외
    assert vc.changes(root, since="2027-01-01 00:00:00")["files"] == []


def test_changes_tool_missing_is_unknown_not_empty(tmp_path, monkeypatch):
    _git(tmp_path / "repo")
    monkeypatch.setattr(vc.shutil, "which", lambda name: None)
    r = vc.changes(tmp_path / "repo")
    assert r["known"] is False and r["files"] == [] and any("도구 없음" in x for x in r["reasons"])


def test_changes_cli_exit_codes(tmp_path):
    root = _plain(tmp_path)
    cli = [sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "lib" / "vcs_capability.py"), "changed"]
    run = lambda p: subprocess.run([*cli, str(p), "-z"], capture_output=True)
    assert run(root).returncode == 3
    _audit_db(root, root / "한글.py")
    r = run(root)
    assert r.returncode == 4 and r.stdout.decode("utf-8") == "한글.py\0"
    _git(tmp_path / "repo")
    assert run(tmp_path / "repo").returncode == 0


def test_environment_switch_is_seen_without_restart(tmp_path):
    root = _plain(tmp_path)
    _audit_db(root, root / "a.py")
    (root / "a.py").write_text("x\n", encoding="utf-8")
    assert vc.changes(root)["kind"] == "none"
    _git(root)                                                                        # 쓰는 중에 git 을 도입
    r = vc.changes(root)
    assert r["kind"] == "git" and r["complete"] and "a.py" in r["files"]
    shutil.move(str(root / ".git"), str(tmp_path / "gone"))                           # 다시 없앰
    assert vc.changes(root)["kind"] == "none"


@pytest.mark.skipif(not HAS_SVN, reason="svn 도구 없음 — 실제 실행 미검증")
def test_changes_svn_offline_both_and_kit_copies(tmp_path):
    wc = tmp_path / "work copy"
    repo = _svn(tmp_path, wc)
    (wc / "a.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["svn", "add", "-q", str(wc / "a.py")], check=True, capture_output=True)
    (wc / "kit").mkdir()
    (wc / "kit" / "same.py").write_bytes(b"k\r\n")
    (wc / "kit" / "edited.py").write_bytes(b"changed\n")
    (wc / ".claude" / "state").mkdir(parents=True)
    import json as _json
    (wc / ".claude" / "state" / "kit-merge-manifest.json").write_text(_json.dumps(
        {"kit/same.py": hashlib.md5(b"k\n").hexdigest(), "kit/edited.py": hashlib.md5(b"k\n").hexdigest()}), encoding="utf-8")
    repo.rename(tmp_path / "offline")                                                 # 저장소 접근 불가 (로컬 조회는 계속 됨)
    r = vc.changes(wc)
    assert r["known"] and r["files"] == ["a.py", "kit/edited.py"], r                   # 그대로인 kit 사본·실행 기록 제외 · 고친 사본은 남음
    _git(wc)
    r = vc.changes(wc)
    assert r["kind"] == "git+svn" and r["source"] == ["git", "svn"] and "a.py" in r["files"]


def _iv(name="iv88"):
    spec = importlib.util.spec_from_file_location(name, ROOT / ".claude" / "scripts" / "lib" / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_judge_does_not_verify_when_change_list_unknown():
    iv = _iv()
    ev = {"task_count": 1, "tasks_completed": 1, "tasks_exec_verified": 1, "tasks": [{"verify_type": "shell"}],
          "scope": {"enforced": True, "violations": []}}
    assert iv.judge(ev)["status"] == "VERIFIED"                                       # 종전 증거 형식 그대로
    ok = dict(ev, change_list={"kind": "git", "known": True, "complete": True, "reasons": []})
    assert iv.judge(ok)["status"] == "VERIFIED"
    unk = dict(ev, change_list={"kind": "unknown", "known": False, "complete": False, "reasons": ["도구 없음"]})
    assert iv.judge(unk)["status"] == "UNVERIFIED"
    part = {"kind": "none", "known": True, "complete": False, "reasons": ["편집 기록 기준"]}
    assert iv.judge(dict(ev, change_list=part, changed_paths=[]))["status"] == "UNVERIFIED"
    r = iv.judge(dict(ev, change_list=part, changed_paths=["a.py"]))
    assert r["status"] == "VERIFIED" and "아는 변경만" in r["reasons"][0]               # 통과하되 범위가 일부임을 적음


def test_target_impact_ignores_propagated_kit_files(tmp_path):
    """전파된 kit 코드에 같은 낱말이 있으면 대상 파일이 «공통 모듈» 로, kit pytest.ini 가 대상 시험 폴더로 잡혀 대상 시험이 0개였다."""
    import json as _json
    root = tmp_path / "대상"
    g = _git(root)
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")
    kit = root / ".claude" / "scripts"
    (kit / "tests").mkdir(parents=True)
    names = [".claude/scripts/pytest.ini"] + [".claude/scripts/k%d.py" % i for i in range(12)]
    (root / names[0]).write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    for n in names[1:]:
        (root / n).write_text("import calc\ncalc.add(1, 2)\n", encoding="utf-8")
    (root / ".claude" / "state").mkdir()
    (root / ".claude" / "state" / "kit-merge-manifest.json").write_text(_json.dumps({n: "x" for n in names}), encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "c")
    iv = _iv("iv88b")
    r = iv.impact_selection(root, ["calc.py"])
    assert r["tests"] == ["test_calc.py"] and r["full"] is None, r
    assert "kit 파일" in iv.impact_selection(root, [names[1]])["full"]                 # 대상에서 kit 을 고치면 그 사실을 말함


def test_merge_to_target_help_is_not_a_target():
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "merge-to-target.py"), "--help"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "DRY-RUN]" not in r.stdout and "사용:" in r.stdout


def test_6f0a_capability_state_axes_and_setting_mismatch(tmp_path, monkeypatch):
    """R375 6f0ad2d3: 종류별 capability = 상태(available·degraded·unavailable)·관측 시각·로컬 읽기/원격 쓰기/사용자 허용 축 분리 ·
    사용자 설정(ORCH_VCS_EXPECT·ORCH_VCS_DENY)과 실제 불일치 이유 · 원격 쓰기는 미관측 = unknown (추측 X)."""
    for v in ("ORCH_VCS_EXPECT", "ORCH_VCS_DENY"):
        monkeypatch.delenv(v, raising=False)
    _git(tmp_path / "repo")
    d = vc.detect(tmp_path / "repo")
    c = d["caps"]["git"]
    assert c["state"] == "available" and c["local_read"] == "available" and d["observed_at"] and c["observed_at"]
    assert "저장소 실제 조회 아님" in c["local_read_basis"]                     # 6f0ad2d3: 도구 실행 ≠ 실제 조회
    assert c["remote_write"]["state"] == "unknown" and c["user_allowed"]["state"] == "allowed"
    assert "setting_mismatch" not in d
    # degraded: 첫 실행 시간 초과 → 재시도 성공
    real = vc.subprocess.run
    n = {"c": 0}

    def slow_once(args, **kw):
        if args[-1] == "--version" and n["c"] == 0:
            n["c"] += 1
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        return real(args, **kw)
    monkeypatch.setattr(vc.subprocess, "run", slow_once)
    assert vc.detect(tmp_path / "repo")["caps"]["git"]["state"] == "degraded"
    monkeypatch.setattr(vc.subprocess, "run", real)
    # 사용자 설정 불일치: svn 기대인데 없음 · git 거부인데 사용 중 → 이유 2개 · 허용 축만 denied (사용 가능 상태는 그대로)
    monkeypatch.setenv("ORCH_VCS_EXPECT", "svn,git")
    monkeypatch.setenv("ORCH_VCS_DENY", "git")
    d = vc.detect(tmp_path / "repo")
    assert d["caps"]["git"]["state"] == "available" and d["caps"]["git"]["user_allowed"]["state"] == "denied"
    assert any("svn 기대" in m for m in d["setting_mismatch"]) and any("ORCH_VCS_DENY" in m for m in d["setting_mismatch"])
    # 도구 없음 = unavailable (none 아님)
    monkeypatch.delenv("ORCH_VCS_DENY")
    monkeypatch.setattr(vc.shutil, "which", lambda name: None)
    d = vc.detect(tmp_path / "repo")
    assert d["kind"] == "git" and d["caps"]["git"]["state"] == "unavailable"
    assert any("git 기대" in m and "도구 없음" in m for m in d["setting_mismatch"])


def _deny_marker(monkeypatch, under: Path, marks=(".git", ".svn")):
    """under 아래(포함)의 표식 조회만 권한 거부 — Python 3.14 Path.exists()=os.path.exists 는 이 오류를 False 로 삼킨다 (실측 3.14.2)."""
    real = vc.os.stat
    base = str(under.resolve()).lower()

    def fake(p, *a, **k):
        s = str(p)
        if s.lower().startswith(base) and Path(s).name in marks:
            raise PermissionError(13, "denied", s)
        return real(p, *a, **k)
    monkeypatch.setattr(vc.os, "stat", fake)


def test_6f0a_permission_denied_marker_is_unknown_not_none(tmp_path, monkeypatch):
    """R375 6f0ad2d3 (46d2b9f6 공식 pathlib 3.14): 표식 조회 권한 거부 = 미관측(unknown) — 종전 exists() 가 False 로 삼켜 none 오판."""
    for v in ("ORCH_VCS_EXPECT", "ORCH_VCS_DENY"):
        monkeypatch.delenv(v, raising=False)
    plain = tmp_path / "plain"
    plain.mkdir()
    if vc.detect(plain)["kind"] != "none":
        pytest.skip("임시 폴더 상위가 형상관리 안")
    _deny_marker(monkeypatch, tmp_path)
    d = vc.detect(plain)
    assert d["kind"] == "unknown" and any("권한 거부" in r for r in d["reasons"]) and d["unobserved"]
    monkeypatch.setenv("ORCH_VCS_EXPECT", "git")              # 기대 설정도 미관측을 «표식 없음» 으로 단정하지 않음
    d = vc.detect(plain)
    assert d["setting_mismatch"] == ["git 기대(설정) — 미관측(권한 거부 · 부재 단정 X)"]
    monkeypatch.undo()
    monkeypatch.setenv("ORCH_VCS_EXPECT", "git")              # 권한 문제 없는 진짜 없음 = 표식 없음
    assert vc.detect(plain)["setting_mismatch"] == ["git 기대(설정) — 표식 없음"]


def test_6f0a_found_provider_keeps_unobserved_scope(tmp_path, monkeypatch):
    """R375 6f0ad2d3: 발견한 git 과 권한 거부로 못 본 상위 범위를 함께 보존 (발견 = 전체 탐색 완료 아님)."""
    for v in ("ORCH_VCS_EXPECT", "ORCH_VCS_DENY"):
        monkeypatch.delenv(v, raising=False)
    _git(tmp_path / "repo")
    _deny_marker(monkeypatch, tmp_path, marks=(".svn",))
    d = vc.detect(tmp_path / "repo")
    assert d["kind"] == "git" and d["unobserved"] and any("일부 미관측" in r for r in d["reasons"])


# ── 30798f94 F1·F2 (12-17): 끊긴 update 의 작업본 · SVN 안의 실행 기록 폴더 ──
@pytest.mark.skipif(not HAS_SVN, reason="svn 없음")
def test_svn_interrupted_update_is_not_a_complete_revision(tmp_path, monkeypatch):
    """F1: 전송이 끊긴 작업본은 r1 «번호» 만 있고 파일이 없다 → 완전한 판의 증거로 남기지 않는다 · 로컬 변경 목록은 그대로 안다."""
    wc = tmp_path / "wc"
    _svn(tmp_path, wc)
    sv = ["svn", "--non-interactive", "-q"]
    (wc / "a.txt").write_text("1", encoding="utf-8")
    subprocess.run([*sv, "add", str(wc / "a.txt")], check=True)
    subprocess.run([*sv, "commit", "-m", "x", str(wc)], check=True)
    subprocess.run([*sv, "update", str(wc)], check=True)
    (wc / "a.txt").write_text("내 수정", encoding="utf-8")
    det = vc.detect(wc)
    assert vc.wc_identity(det, "svn")["complete"] is True and "wc_complete" not in vc.changes(wc)
    # 끊긴 update 가 남기는 것과 같은 표시: 작업본 DB 의 루트 상태 = incomplete (실제 전송 끊김 재현은 a56dc4a2_svn_loopback 증거 P4)
    import sqlite3
    c = sqlite3.connect(str(wc / ".svn" / "wc.db"))
    c.execute("UPDATE nodes SET presence='incomplete' WHERE local_relpath='' AND op_depth=0")
    c.commit()
    c.close()
    ident, r = vc.wc_identity(det, "svn"), vc.changes(wc)
    assert ident["revision"] == "1" and ident["complete"] is False
    assert r["known"] and r["complete"] and r["files"] == ["a.txt"]          # 로컬 변경 목록은 맞다
    assert r["wc_complete"] is False and any("미완성" in x for x in r["reasons"])
    subprocess.run([*sv, "update", str(wc)], check=True)                     # 이어받으면 정상으로
    assert vc.wc_identity(det, "svn")["complete"] is True and "wc_complete" not in vc.changes(wc)
    monkeypatch.setattr(vc, "_svn_incomplete", lambda *a: None)              # 조회 실패 = 모름 (완전으로 보지 않음)
    assert vc.wc_identity(det, "svn")["complete"] is None


@pytest.mark.skipif(not HAS_SVN, reason="svn 없음")
def test_svn_unversioned_runtime_folder_is_not_a_change(tmp_path):
    """F2: svn 이 «.claude/state» 폴더 자체를 새 항목으로 줄 때도 실행 기록은 변경이 아니다 · 이름이 비슷한 사용자 폴더는 그대로 변경."""
    wc = tmp_path / "wc"
    _svn(tmp_path, wc)
    (wc / ".claude" / "commands").mkdir(parents=True)
    subprocess.run(["svn", "add", "-q", "--non-interactive", str(wc / ".claude")], check=True)
    for d in ("state", "logs", "backups", "context-cache", "state2", "statement"):
        (wc / ".claude" / d / "sub").mkdir(parents=True)
        (wc / ".claude" / d / "sub" / "f.json").write_text("{}", encoding="utf-8")
    (wc / "state").mkdir()
    (wc / "state" / "mine.py").write_text("1", encoding="utf-8")
    files = vc.changes(wc)["files"]
    assert {".claude/state2/sub/f.json", ".claude/statement/sub/f.json", "state/mine.py"} <= set(files)
    assert not [f for f in files if f.startswith(vc.RUNTIME_DIRS)]


def test_verifier_and_isolation_do_not_read_failed_git_as_no_change(tmp_path, monkeypatch):
    """git 색인이 깨지면 «변경 0» 이 아니라 모름."""
    import independent_verifier as iv
    import real_repair_chain as rrc
    _git(tmp_path)
    assert iv.change_snapshot(tmp_path)["known"] is True
    (tmp_path / ".git" / "index").write_bytes(b"broken")
    monkeypatch.setattr(rrc, "ROOT", tmp_path)
    got = iv.change_snapshot(tmp_path)
    assert (got["kind"], got["known"], rrc.check_sandbox_isolation(str(tmp_path / "sb"))["ok"]) == ("git", False, False)


def test_failed_new_file_list_is_unknown_and_not_a_passed_regression(tmp_path, monkeypatch):
    """새 파일 목록만 실패해도 «모름» · 변경을 모르면 고른 시험 0개를 통과로 두지 않는다."""
    import independent_verifier as iv
    import real_repair_chain as rrc
    _git(tmp_path)
    real = iv._run_git_in
    monkeypatch.setattr(iv, "_run_git_in", lambda cwd, args, *a, **k: None if "--others" in args else real(cwd, args, *a, **k))
    assert (iv.change_snapshot(tmp_path)["known"], rrc.run_affected_regression(str(tmp_path), "x", "t", None, iv)["ok"]) == (False, False)


def test_isolation_check_works_without_version_control(tmp_path, monkeypatch):
    """형상관리가 없는 폴더를 늘 «격리 실패» 로 판정하던 것."""
    import real_repair_chain as rrc
    (tmp_path / "r").mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setattr(rrc, "ROOT", tmp_path / "r")
    assert rrc.check_sandbox_isolation(str(tmp_path / "sb"), ["a.py"])["ok"] is True


def test_change_list_has_staged_and_korean_names(tmp_path):
    """스테이징만 한 변경이 «0건 · 확인됨» 이고 한글 이름이 숫자 코드로 나와 범위 검사와 어긋나던 것."""
    import independent_verifier as iv
    g = _git(tmp_path)
    (tmp_path / "가.py").write_text("1", encoding="utf-8")
    g("add", "-A")
    g("commit", "-qm", "i")
    (tmp_path / "가.py").write_text("2", encoding="utf-8")
    g("add", "-A")
    s = iv.change_snapshot(tmp_path)
    assert (s["known"], s["files"]) == (True, ["가.py"])


def test_policy_check_is_not_passed_when_status_cannot_be_read(tmp_path, monkeypatch):
    """앞뒤 조회가 모두 실패하면 빈 글끼리 같아 «원본 그대로» 로 통과하던 것."""
    import real_repair_chain as rrc
    (tmp_path / "sb").mkdir()
    _git(tmp_path / "sb")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    (tmp_path / "r").mkdir()
    monkeypatch.setattr(rrc, "ROOT", tmp_path / "r")
    r = rrc.policy_check(str(tmp_path / "sb"), ["a.py"], [], rrc._git_out(tmp_path / "r", "status", "--porcelain"))
    assert (r["ok"], r["issues"]) == (False, ["status_unknown"])


def test_rename_keeps_both_names(tmp_path):
    """이름을 바꾸면 새 이름만 남아, 범위 밖 파일을 옮겨 온 것이 범위 검사에서 빠지던 것."""
    import independent_verifier as iv
    g = _git(tmp_path)
    (tmp_path / "old.py").write_text("x = 1\n" * 20, encoding="utf-8")
    g("add", "-A")
    g("commit", "-qm", "i")
    g("mv", "old.py", "new.py")
    assert sorted(iv.change_snapshot(tmp_path)["files"]) == ["new.py", "old.py"]
