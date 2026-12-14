"""R824 (12-14): Defender 시험 경로 제외 — 경로 정본 1곳(gate-isolated.scan_paths)·예외(ORCH_GATE_WORKTREE) 자동 추종·넓은 경로 거부.

관리자 권한 없이 도는 부분만 시험한다 (Need·Narrow). 실제 Add/Remove(관리자·UAC)는 이 PC 기록(.claude/logs/defender-exclusion.log)으로 확인.
"""
import fnmatch
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
PS1 = SCRIPTS / "defender-test-exclusion.ps1"
_spec = importlib.util.spec_from_file_location("gate_isolated_scan", SCRIPTS / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)

needs_ps = pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("powershell")), reason="Windows PowerShell 전용")


def _match(pattern: str, p: Path) -> bool:
    return fnmatch.fnmatch(str(p).lower(), pattern.lower())


def test_scan_paths_cover_every_gate_folder_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ORCH_GATE_WORKTREE", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    sp = gi.scan_paths(repo)
    assert str(repo.resolve()) not in sp and len(sp) == 2        # R375 리뷰 bd1da889: 저장소 전체 제외는 승인 범위 밖
    wt = gi.worktree_path(repo)
    for folder in (wt, gi.worktree_path(repo, "a" * 40), Path(str(wt) + ".tmp"), Path(str(gi.worktree_path(repo, "b" * 40)) + ".tmp")):
        assert _match(sp[0], folder), folder                     # 단일·스냅샷·임시 폴더 모두 덮음
    assert sp[1].endswith("pytest-of-*")
    assert not _match(sp[0], repo) and not _match(sp[0], repo / "x.py")


def test_scan_paths_follow_orch_gate_worktree_exception(tmp_path, monkeypatch):
    custom = tmp_path / "elsewhere" / "my-gate"
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(custom))
    repo = tmp_path / "repo"
    repo.mkdir()
    sp = gi.scan_paths(repo)
    assert sp[0] == f"{custom}*"
    assert _match(sp[0], gi.worktree_path(repo)) and _match(sp[0], gi.worktree_path(repo, "c" * 40))
    assert not _match(sp[0], tmp_path / "elsewhere" / "other")   # 같은 부모의 무관 폴더는 안 덮음


def _ps(*args, env=None):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


@needs_ps
def test_narrow_guard_refuses_broad_paths():
    up = os.environ.get("USERPROFILE", r"C:\Users\x")
    tmp = os.environ.get("TEMP", up)
    kit = str(SCRIPTS.parents[1])
    sot = gi.scan_paths(SCRIPTS.parents[1])
    cases = {kit: False,                                      # 저장소 전체 = 승인 범위 밖 (bd1da889)
             sot[0]: True, sot[1]: True,                       # 정본 회귀 폴더 그대로만
             rf"{tmp}\orch-gate-0123456789*": sot[0].lower() == rf"{tmp}\orch-gate-0123456789*".lower(),   # e9b87861: 임의 접두사 X
             rf"{tmp}\pytest-ofx*": False, rf"{tmp}\anything-12345*": False,
             rf"{tmp}\x\..\pytest-of-*": False,                 # 정규형 아님 (.. 경유)
             "C:\\": False, "C:\\*": False, rf"{up}\*": False, rf"{up}\a*": False, tmp: False,
             rf"{tmp}\ab*": False, rf"{tmp}\x*y*": False, "relative\\orch-gate-*": False,
             rf"{os.environ.get('SystemRoot', 'C:/Windows')}\orch-gate-*": False}
    r = _ps("-Action", "Narrow", "-TestPath", "|".join(cases))
    got = {}
    for ln in r.stdout.splitlines():
        v, _, p = ln.partition(" ")
        got[p] = v == "True"
    assert got == cases, r.stdout + r.stderr


@needs_ps
def test_need_records_sot_paths_including_exception(tmp_path):
    custom = tmp_path / "gate-here"
    env = {**os.environ, "DEFENDER_EXCL_STATE_DIR": str(tmp_path / "st"), "ORCH_GATE_WORKTREE": str(custom)}
    r = _ps("-Action", "Need", env=env)
    if r.returncode == 10:
        pytest.skip("이 PC 는 Defender 가 실시간 검사 주체가 아님 (" + r.stdout.strip() + ")")
    assert r.returncode == 0, r.stdout + r.stderr                # 기록이 빈 폴더 → 아직 미적용 = 필요
    rec = json.loads((tmp_path / "st" / "defender-scan-paths.json").read_text(encoding="utf-8-sig"))
    assert f"{custom}*" in rec                                   # 예외 경로가 자동으로 따라옴
    assert str(SCRIPTS.parents[1]) not in rec and any(p.endswith("pytest-of-*") for p in rec)   # 저장소 전체 제외 X
    # 같은 경로가 적용된 기록이 있으면 다시 묻지 않음 (UAC 반복 X)
    (tmp_path / "st" / "defender-exclusion.log").write_text(
        "2026-12-14 00:00:00 STATUS realtime=True tamper=True excluded=" + " ; ".join(rec) + "\n", encoding="utf-8")
    assert _ps("-Action", "Need", env=env).returncode == 11


def test_setup_module_requires_explicit_approval_before_any_uac():
    """R375 리뷰 bd1da889: 보안 설정 변경은 별도 승인 — setup 20번 모듈은 승인 표식이 없으면 PowerShell·UAC 호출 전에 끝난다
    (UAC 창 자체를 승인으로 보지 않음) · 설치 순서(setup.bat)에 연결되지 않음."""
    kit = SCRIPTS.parents[1]
    bat = (kit / "setup" / "modules" / "20-defender-test-exclusion.bat").read_text(encoding="utf-8").splitlines()
    code = [l for l in bat if l.strip() and not l.strip().upper().startswith("REM")]
    gate = next(i for i, l in enumerate(code) if 'not exist' in l and "DEFENDER-TEST-EXCLUSION-APPROVED" in l)
    first_ps = next(i for i, l in enumerate(code) if l.strip().lower().startswith("powershell"))
    assert gate < first_ps and "exit /b 0" in code[gate + 2]
    runas = next(i for i, l in enumerate(code) if "RunAs" in l)
    assert gate < runas
    for f in (kit / "setup").glob("*.bat"):
        assert "20-defender" not in f.read_text(encoding="utf-8", errors="replace"), f   # 자동 설치 순서 미연결


def _approval_env(tmp_path, lines=None):
    st = tmp_path / "st"
    st.mkdir(exist_ok=True)
    env = {**os.environ, "DEFENDER_EXCL_STATE_DIR": str(st), "DEFENDER_EXCL_APPROVAL": str(tmp_path / "APPROVED")}
    if lines is not None:
        (tmp_path / "APPROVED").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (st / "defender-scan-paths.json").write_text(json.dumps(gi.scan_paths(SCRIPTS.parents[1])), encoding="utf-8")
    return env, st


@needs_ps
def test_add_remove_refused_without_user_approval_record(tmp_path):
    """R375 e9b87861: BAT 표식만이 아니라 PS1 직접 호출도 승인 기록 없으면 거부 (관리자·설정 변경 이전에 종료)."""
    env, st = _approval_env(tmp_path)
    for action in ("Add", "Remove"):
        r = _ps("-Action", action, env=env)
        assert r.returncode == 20, r.stdout + r.stderr
    log = (st / "defender-exclusion.log").read_text(encoding="utf-8-sig")
    assert "REFUSE Add: no user approval record" in log and "REFUSE Remove" in log and "ADDNEW" not in log


@needs_ps
def test_add_refused_when_recorded_path_not_in_approval(tmp_path):
    """승인 기록에 없는 경로가 기록되어 있으면(경로 변경·재사용) 전체 거부 = 재승인 필요."""
    sot = gi.scan_paths(SCRIPTS.parents[1])
    env, st = _approval_env(tmp_path, lines=["# 승인 경로", sot[1]])     # 한 경로만 승인
    r = _ps("-Action", "Add", env=env)
    assert r.returncode == 22, r.stdout + r.stderr
    assert "not in approval record" in (st / "defender-exclusion.log").read_text(encoding="utf-8-sig")


def test_ps1_never_removes_unowned_exclusions_statically():
    """기존 사용자 예외(TEMP 전체 등)를 지우는 경로가 없어야 함: Remove-MpPreference 는 ADDNEW 소유 경로만 대상."""
    code = PS1.read_text(encoding="utf-8-sig")
    assert "$Legacy" not in code and "drop broad" not in code.split("function Get-UnknownOwned")[0]
    rm = [l for l in code.splitlines() if "Remove-MpPreference" in l and not l.strip().startswith("#")]
    assert rm == ["    if ($mine.Count) { Remove-MpPreference -ExclusionPath $mine }"], rm
    assert "$owned = @(Get-Owned | Where-Object { $cur -icontains $_ })" in code          # 8397fe4c: 현재 소유만
    assert "$mine = @($owned | Where-Object { $appr -icontains (Get-Canonical \"$_\") })" in code   # 대상별 승인
    assert "' ADDNEW (" in code                                       # 소유 = 실제 새로 추가한 것만


def test_approval_gate_detects_defender_changes_only():
    spec = importlib.util.spec_from_file_location("ag_r824", SCRIPTS / "approval-gate.py")
    ag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ag)
    hit = ["powershell -NoProfile -File .claude/scripts/defender-test-exclusion.ps1 -Action Add",
           'powershell -File "C:/k/.claude/scripts/defender-test-exclusion.ps1" -Action Remove',
           "powershell -Command Add-MpPreference -ExclusionPath C:/x", "Set-MpPreference -DisableRealtimeMonitoring $true",
           "cmd /c setup\\modules\\20-defender-test-exclusion.bat"]
    miss = ["powershell -File .claude/scripts/defender-test-exclusion.ps1 -Action Need",
            "powershell -File .claude/scripts/defender-test-exclusion.ps1 -Action Status",
            "Get-MpPreference"]
    for c in hit:
        d = ag.detect_risk(c)
        assert d and d["category"] == "system", c
    for c in miss:
        assert not ag.detect_risk(c), c


@needs_ps
def test_remove_takes_only_currently_owned_and_approved_paths(tmp_path):
    """R375 8397fe4c: Remove = ① 지금 소유(로그 재생 ADDNEW→REMOVE/ABSENT) ② 승인 기록에 있는 경로만 ·
    승인 없는 소유 경로는 HOLD · 이 스크립트가 없어진 것을 본(ABSENT) 뒤 다시 생긴 경로 = 남이 다시 넣음 → 유지 ·
    사용자 예외 유지. 실제 Defender 는 건드리지 않음(가짜 cmdlet 함수가 같은 이름을 가림)."""
    env, st = _approval_env(tmp_path)
    base = tmp_path / "t"
    A, B, D, U = (str(base / n) + "*" for n in ("orch-aaaa", "orch-bbbb", "orch-dddd", "user-keep"))
    (tmp_path / "APPROVED").write_text(A + "\n" + D + "\n", encoding="utf-8")       # A·D 만 승인
    (st / "defender-exclusion.log").write_text(
        "2026-12-14 10:00:00 ADDNEW %s ; %s ; %s | already present (not owned) \n" % (A, B, D)
        + "2026-12-14 11:00:00 ABSENT %s | owned path missing - ownership dropped\n" % D, encoding="utf-8")
    cur = tmp_path / "cur.txt"
    cur.write_text("\n".join([A, B, D, U]), encoding="utf-8")          # D = 사용자가 다시 넣음 · U = 사용자 예외
    removed = tmp_path / "removed.txt"
    mp = "Mp" + "Preference"
    wrap = tmp_path / "wrap.ps1"
    wrap.write_text(f"""
function Get-{mp} {{ [pscustomobject]@{{ ExclusionPath = @(Get-Content -LiteralPath '{cur}' | Where-Object {{ $_ }}) }} }}
function Remove-{mp} {{ param([string[]]$ExclusionPath)
  Add-Content -LiteralPath '{removed}' -Value $ExclusionPath
  $keep = @(Get-Content -LiteralPath '{cur}' | Where-Object {{ $_ -and ($ExclusionPath -notcontains $_) }})
  Set-Content -LiteralPath '{cur}' -Value $keep }}
function Add-{mp} {{ throw 'Add must not run' }}
function Get-MpComputerStatus {{ [pscustomobject]@{{ RealTimeProtectionEnabled = $true; IsTamperProtected = $true; AMRunningMode = 'Normal' }} }}
& '{PS1}' -Action Remove
exit $LASTEXITCODE
""", encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(wrap)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert r.returncode == 0, r.stdout + r.stderr
    assert removed.read_text(encoding="utf-8-sig").split() == [A]                     # 소유·승인 둘 다 = A 만
    left = cur.read_text(encoding="utf-8-sig").split()
    assert B in left and D in left and U in left
    log = (st / "defender-exclusion.log").read_text(encoding="utf-8-sig")
    assert "HOLD not in approval record (kept): " + B in log
