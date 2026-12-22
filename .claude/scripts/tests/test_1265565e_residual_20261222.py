"""R375 1265565e (12-22) — 사용자 지정 생성물 정리: 기존 시험(test_r258_own_cleanup 등)이 덮지 않는 반례.

모든 폴더는 tempfile.TemporaryDirectory 안 (가짜 TEMP · 가짜 프로젝트 · «바깥 원본» 폴더) — 실제 사용자 파일·운영 DB·.claude/state 는 쓰지 않는다.
junction 은 실제 `mklink /J` (Windows) · 그 밖의 OS 는 symlink.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "tool"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


oc = _load("oc_1265", KIT / ".claude/scripts/own-cleanup.py")
SID = "11111111-2222-3333-4444-555555555555"
RM = "r" + "m -rf"


@pytest.fixture
def env(monkeypatch):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as top:
        root = Path(os.path.realpath(top))
        temp, proj, outside = root / "T", root / "proj", root / "outside"
        for p in (temp, proj / ".claude" / "state", proj / ".claude" / "logs", outside):
            p.mkdir(parents=True)
        monkeypatch.setattr(tempfile, "tempdir", str(temp))
        monkeypatch.setattr(oc, "ROOT", proj)
        monkeypatch.setattr(oc, "STATE", proj / ".claude/state/own-cleanup.json")
        monkeypatch.setattr(oc, "REG", proj / ".claude/state/own-artifacts.json")
        monkeypatch.setattr(oc, "LOG", proj / ".claude/logs/own-cleanup.log")
        monkeypatch.setattr(oc, "PROG", proj / ".claude/state/own-cleanup-progress.json")
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        monkeypatch.setattr(oc, "_birth", lambda p: time.time() + 86400)   # 무관한 프로세스가 «폴더 생성 뒤 시작» 규칙에 걸리지 않게
        monkeypatch.setattr(oc, "BUDGET_SEC", 120.0)
        monkeypatch.setattr(oc, "review_approvals", lambda *a, **k: {"withdrawn": [], "remaining": []})   # 승인 DB 는 이 시험의 대상 아님
        yield temp, proj, outside


def _mk(p: Path, files=("a.txt", "sub/b.txt")):
    for f in files:
        q = p / f
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text("x", encoding="utf-8")
    return p


def _old(p: Path, age: float):
    t = time.time() - age
    for base, dirs, files in os.walk(p):
        for n in dirs + files:
            os.utime(os.path.join(base, n), (t, t))
    os.utime(p, (t, t))


def _link(link: Path, target: Path):
    """실제 링크 — Windows 는 junction(mklink /J), 아니면 symlink. 못 만들면 건너뜀."""
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if r.returncode:
            pytest.skip("junction 생성 불가")
        assert oc._is_link(str(link))
        return
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink 생성 불가")


def _unlink(link: Path):
    try:
        os.rmdir(link)
    except OSError:
        try:
            os.unlink(link)
        except OSError:
            pass


# ── 명시적 대상 · 정본 경로 · 경로 탈출 ─────────────────────────────────
def test_register_refuses_junction_to_outside_and_dotdot_escape(env):
    temp, proj, outside = env
    _mk(outside / "precious")
    lnk = temp / "lnk"
    _link(lnk, outside / "precious")
    try:
        assert "error" in oc.register(str(lnk), SID)                         # 임시 폴더 안 이름 · 실제 위치는 밖
        assert "error" in oc.register(str(lnk / "sub"), SID)                 # 링크 통과 하위 경로
        (temp / "a").mkdir()
        assert "error" in oc.register(str(temp / "a" / ".." / ".." / "outside"), SID)   # .. 탈출
        assert "error" in oc.register(str(temp / "a" / ".." / ".."), SID)
        ok = _mk(temp / "b")
        r = oc.register(str(temp / "a" / ".." / "b"), SID)                   # 임시 폴더 안으로 돌아오는 .. = 정본 경로로 등록
        assert r == {"registered": str(ok)}
        assert oc._registered()[0]["path"] == str(ok)
    finally:
        _unlink(lnk)
    assert (outside / "precious" / "a.txt").exists()


def test_registered_path_swapped_for_junction_keeps_outside_data(env):
    temp, proj, outside = env
    art = _mk(temp / "my-run-1")
    assert "registered" in oc.register(str(art), SID)
    _old(art, 3600)
    for q, link, isdir in list(oc._entries(str(art))):                       # 등록 뒤 같은 이름이 바깥을 가리키는 링크로 바뀜
        (os.rmdir if isdir else os.unlink)(q)
    os.rmdir(art)
    _mk(outside / "originals")
    _link(art, outside / "originals")
    try:
        r = oc.run(SID)
        assert (outside / "originals" / "a.txt").exists() and (outside / "originals" / "sub" / "b.txt").exists()
        assert os.path.lexists(art) and any(k["path"] == str(art) and "임시 폴더 밖" in k["why"] for k in r["kept"])
    finally:
        _unlink(art)


def test_registered_with_inner_junction_removes_link_only(env):
    temp, proj, outside = env
    keep = _mk(outside / "user-files")
    art = _mk(temp / "my-run-2")
    _link(art / "shortcut", keep)
    assert "registered" in oc.register(str(art), SID)
    _old(art, 3600)
    oc.run(SID)
    assert (keep / "a.txt").exists() and (keep / "sub" / "b.txt").exists()   # 링크 너머 원본 보존
    assert not art.exists()                                                  # 링크 자체와 등록 폴더는 정리


# ── 재촬영: 새 run 디렉터리 vs 승인된 기존 생성물 정리 ──────────────────
def test_recapture_new_run_dir_kept_while_old_run_dir_cleaned(env):
    temp, proj, outside = env
    old_run, new_run = _mk(temp / "cap-run-001"), _mk(temp / "cap-run-002")
    for p in (old_run, new_run):
        assert "registered" in oc.register(str(p), SID)
    _old(old_run, 3600)                                                      # 오래된 run = 승인된 기존 생성물
    r = oc.run(SID)
    assert not old_run.exists()
    assert new_run.exists() and any(k["path"] == str(new_run) and "사용 중" in k["why"] for k in r["kept"])
    assert [x["path"] for x in oc._registered()] == [str(new_run)]


# ── PID 소유권 ─────────────────────────────────────────────────────────
def test_registered_kept_only_for_process_that_owns_it(env):
    temp, proj, outside = env
    art_a, art_b = _mk(temp / "run-a"), _mk(temp / "run-b")
    for p in (art_a, art_b):
        assert "registered" in oc.register(str(p), SID)
        _old(p, 3600)
    owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(art_a))
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(outside))   # 무관한 PID
    try:
        r = oc.run(SID)
        assert art_a.exists() and any(k["path"] == str(art_a) and "사용 중 프로세스" in k["why"] for k in r["kept"])
        assert str(owner.pid) in next(k["why"] for k in r["kept"] if k["path"] == str(art_a))
        assert not art_b.exists()                                           # 무관한 프로세스는 막지 않는다
        assert other.poll() is None and owner.poll() is None                # 정리는 어떤 프로세스도 죽이지 않는다
    finally:
        for p in (owner, other):
            p.kill()
            p.wait()


def test_own_cleanup_source_has_no_process_kill():
    src = (KIT / ".claude/scripts/own-cleanup.py").read_text(encoding="utf-8")
    for bad in (".kill(", ".terminate(", "taskkill", "os.kill(", "Stop-Process"):
        assert bad not in src, bad


# ── 실패 시 후속 중단 ───────────────────────────────────────────────────
def test_manifest_save_failure_stops_delete_of_registered(env, monkeypatch):
    temp, proj, outside = env
    art = _mk(temp / "run-m")
    assert "registered" in oc.register(str(art), SID)
    _old(art, 3600)
    monkeypatch.setattr(oc, "_save_manifest", lambda p, items: None)
    r = oc.run(SID)
    assert art.exists() and (art / "sub" / "b.txt").exists()
    assert any(k["path"] == str(art) and "재개 기록 저장 실패" in k["why"] for k in r["kept"]) and r["removed"] == []


def test_register_list_write_failure_registers_nothing(env, monkeypatch):
    temp, proj, outside = env
    art = _mk(temp / "run-w")
    monkeypatch.setattr(oc, "_write_reg", lambda items: False)
    assert "error" in oc.register(str(art), SID)
    assert oc._registered() == []
    _old(art, 3600)
    oc.run(SID)
    assert art.exists()                                                      # 등록 실패 = 정리 대상 아님


# ── 삭제 의도와 실제 대상 일치 ─────────────────────────────────────────
def test_temp_only_delete_judges_real_target_not_written_text(env):
    temp, proj, outside = env
    t = str(temp).replace("\\", "/")
    _mk(temp / "real")
    _mk(outside / "precious")
    lnk = temp / "lnk"
    _link(lnk, outside / "precious")
    try:
        assert oc.temp_only_delete(f'{RM} "{t}/real/sub"') is True            # 대조군 (판정이 항상 False 가 아님)
        assert oc.temp_only_delete(f'{RM} "{t}/lnk/sub"') is False            # 글자는 임시 폴더 안 · 실제는 바깥
        assert oc.temp_only_delete(f'{RM} "{t}/lnk"') is False
        assert oc.temp_only_delete(f'{RM} "{t}/real/../../outside"') is False
        assert oc.temp_only_delete(f'{RM} "{t}/real/.."') is False            # 끝이 .. = 임시 폴더 자체
        assert oc.temp_only_delete(f'{RM} "{t}/real" "{str(outside).replace(chr(92), "/")}/precious"') is False   # 하나라도 밖
    finally:
        _unlink(lnk)
    assert (outside / "precious" / "a.txt").exists()


def test_gate_routine_kind_temp_delete_rejects_junction_target(env):
    temp, proj, outside = env
    import approval_gate_detect as agd
    croot = temp / "claude"
    croot.mkdir()
    _mk(croot / "run-ok")
    _mk(outside / "precious")
    lnk = croot / "lnk"
    _link(lnk, outside / "precious")
    pp = lambda c: False  # noqa: E731
    p = lambda x: str(x).replace("\\", "/")  # noqa: E731
    try:
        assert agd.routine_kind(f"{RM} '{p(croot / 'run-ok')}'", str(proj), "data_loss", pp) == "temp_delete"   # 대조군
        assert agd.routine_kind(f"{RM} '{p(lnk)}'", str(proj), "data_loss", pp) == ""
        assert agd.routine_kind(f"{RM} '{p(lnk)}/sub'", str(proj), "data_loss", pp) == ""
        assert agd.routine_kind(f"{RM} '{p(croot)}/run-ok/../../../outside'", str(proj), "data_loss", pp) == ""
    finally:
        _unlink(lnk)


# ── 생성물 소유권: 하네스 자기 폴더는 «등록» 으로 지울 수 없다 ──────────────
def test_register_refuses_harness_root_and_current_session_dir(env):
    temp, proj, outside = env
    cur = _mk(temp / "claude" / "projA" / SID / "scratchpad")
    run_dir = _mk(cur / "capture-run-9")
    assert "error" in oc.register(str(temp / "claude"), SID)                  # 하네스 루트 (모든 프로젝트·세션 포함)
    assert "error" in oc.register(str(temp / "claude" / "projA"), SID)        # 프로젝트 폴더 (모든 세션 포함)
    assert "error" in oc.register(str(temp / "claude" / "projA" / SID), SID)  # 지금 세션 폴더 통째
    assert "registered" in oc.register(str(run_dir), SID)                     # 지금 세션 작업 폴더 «안» 의 run 폴더는 정상 등록
    # 옛 판 등록 목록에 이미 들어 있어도 run 이 지우지 않는다
    oc._write_reg([{"path": str(_real_p(cur)), "session": SID, "registered_at": 0},
                   {"path": str(_real_p(temp / "claude" / "projA")), "session": SID, "registered_at": 0}])
    _old(cur, 3600)
    oc.run(SID)
    assert cur.exists() and (cur / "capture-run-9" / "a.txt").exists()


def _real_p(p):
    return Path(os.path.realpath(str(p)))
