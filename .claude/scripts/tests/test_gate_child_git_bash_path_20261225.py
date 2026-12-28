"""12-25 B10 게이트 6차: PowerShell 에서 띄운 게이트 PATH 에 Git\\cmd 만 있어 bash 를 못 찾음 → 상태줄 성능 측정 4ms 실패
(perf_unmeasured 차단) + 시험 3건 FileNotFoundError(분리 실행에서만 실패). 정본 = gate-isolated._with_git_bash_path.
GI_PATH 로 옛 판 사본을 넣어 역검증한다."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GI = Path(os.environ.get("GI_PATH") or ROOT / ".claude" / "scripts" / "gate-isolated.py")
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PATH 검색 전용")


def _gi():
    spec = importlib.util.spec_from_file_location("_gi_bash_t", GI)
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(GI.parent / "lib"))
    try:
        spec.loader.exec_module(m)
    finally:
        sys.path.remove(str(GI.parent / "lib"))
    return m


def _fake_git(tmp_path):
    g = tmp_path / "Git"
    for rel in ("cmd/git.exe", "bin/bash.exe", "usr/bin/bash.exe"):
        (g / rel).parent.mkdir(parents=True, exist_ok=True)
        (g / rel).write_bytes(b"MZ")
    return g


def test_git_cmd_only_path_gets_bash_dirs(tmp_path):
    g = _fake_git(tmp_path)
    env = {"PATH": str(g / "cmd"), "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")}
    out = _gi()._with_git_bash_path(env)
    parts = out["PATH"].split(os.pathsep)
    assert parts[:2] == [str((g / "bin").resolve()), str((g / "usr" / "bin").resolve())], parts
    assert parts[-1] == str(g / "cmd")


def test_path_with_bash_unchanged(tmp_path):
    g = _fake_git(tmp_path)
    env = {"PATH": os.pathsep.join([str(g / "bin"), str(g / "cmd")])}
    assert _gi()._with_git_bash_path(env)["PATH"] == env["PATH"]


def test_no_git_left_as_is(tmp_path):
    env = {"PATH": str(tmp_path)}
    assert _gi()._with_git_bash_path(env) == env


def test_real_child_finds_bash_from_powershell_like_path():
    """실제 재현: Git\\cmd 만 든 PATH 로 python 자식이 ["bash", "-c", "echo ok"] 를 띄운다 (옛 판 = FileNotFoundError)."""
    import shutil
    git = shutil.which("git")
    if not git:
        pytest.skip("git 없음")
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    gd = next((a / "cmd" for a in Path(git).resolve().parents if (a / "cmd" / "git.exe").is_file()), Path(git).parent)
    env["PATH"] = os.pathsep.join([str(gd), str(Path(sys.executable).parent), sysroot + r"\System32"])
    env = _gi()._with_git_bash_path(env)
    # 12-28 R375#4: System32\\bash.exe(WSL 껍데기)가 있으면 CreateProcess 는 이름만으로 부를 때 PATH 보다 그것을 먼저 고른다 (PATH 로 못 고침 ·
    #   제품 코드는 bash_exe() 전체 경로 사용) → 그 PC 에서는 PATH 조회 결과가 Git bash 인지로 확인 · 없는 PC 는 종전대로 이름만으로
    name = "shutil.which('bash')" if (Path(sysroot) / "System32" / "bash.exe").exists() else "'bash'"
    r = subprocess.run([sys.executable, "-c", f"import shutil,subprocess;print(subprocess.run([{name},'-c','echo ok'],"
                        "capture_output=True,text=True).stdout.strip())"], env=env, capture_output=True, text=True, timeout=60)
    assert (r.stdout or "").strip() == "ok", (r.stdout, (r.stderr or "")[-300:])
