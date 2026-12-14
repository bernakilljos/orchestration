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
    assert sp[0] == str(repo.resolve())
    wt = gi.worktree_path(repo)
    for folder in (wt, gi.worktree_path(repo, "a" * 40), Path(str(wt) + ".tmp"), Path(str(gi.worktree_path(repo, "b" * 40)) + ".tmp")):
        assert _match(sp[1], folder), folder                     # 단일·스냅샷·임시 폴더 모두 덮음
    assert sp[2].endswith("pytest-of-*")


def test_scan_paths_follow_orch_gate_worktree_exception(tmp_path, monkeypatch):
    custom = tmp_path / "elsewhere" / "my-gate"
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(custom))
    repo = tmp_path / "repo"
    repo.mkdir()
    sp = gi.scan_paths(repo)
    assert sp[1] == f"{custom}*"
    assert _match(sp[1], gi.worktree_path(repo)) and _match(sp[1], gi.worktree_path(repo, "c" * 40))
    assert not _match(sp[1], tmp_path / "elsewhere" / "other")   # 같은 부모의 무관 폴더는 안 덮음


def _ps(*args, env=None):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


@needs_ps
def test_narrow_guard_refuses_broad_paths():
    up = os.environ.get("USERPROFILE", r"C:\Users\x")
    tmp = os.environ.get("TEMP", up)
    kit = str(SCRIPTS.parents[1])
    cases = {kit: True, rf"{tmp}\orch-gate-0123456789*": True, rf"{tmp}\pytest-of-*": True,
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
    assert str(SCRIPTS.parents[1]) in rec and any(p.endswith("pytest-of-*") for p in rec)
    # 같은 경로가 적용된 기록이 있으면 다시 묻지 않음 (UAC 반복 X)
    (tmp_path / "st" / "defender-exclusion.log").write_text(
        "2026-12-14 00:00:00 STATUS realtime=True tamper=True excluded=" + " ; ".join(rec) + "\n", encoding="utf-8")
    assert _ps("-Action", "Need", env=env).returncode == 11
