"""12-31 R800 결함 주입 시험 중 발견: Git Bash 가 «--path /orders» 를 «C:/Program Files/Git/orders» 로 바꿔 넘겨 화면 주소가 틀리게 등록됐다."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(S / "lib"))
import paths  # noqa: E402

G = r"D:\Tools\Git"


@pytest.mark.parametrize("env,raw,want", [
    ({"MSYSTEM": "MINGW64", "EXEPATH": G + r"\bin"}, "D:/Tools/Git/orders/1", "/orders/1"),
    ({"MSYSTEM": "MINGW64", "EXEPATH": G}, "D:/Tools/Git/", "/"),
    ({"MSYSTEM": "MINGW64", "SHELL": G + r"\usr\bin\bash.exe"}, "d:/tools/git/orders", "/orders"),
    ({"MSYSTEM": "MINGW64", "EXEPATH": G + r"\bin"}, "D:/Tools/GitHub/orders", "D:/Tools/GitHub/orders"),
    ({"MSYSTEM": "MINGW64", "EXEPATH": G + r"\bin"}, "/orders", "/orders"),
    ({"EXEPATH": G + r"\bin"}, "D:/Tools/Git/orders", "D:/Tools/Git/orders"),
    ({"MSYSTEM": "MINGW64"}, "D:/Tools/Git/orders", "D:/Tools/Git/orders"),
])
def test_undo_msys_route(monkeypatch, env, raw, want):
    monkeypatch.setattr(paths, "IS_WIN", True)
    for k in ("MSYSTEM", "EXEPATH", "SHELL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert paths.undo_msys_route(raw) == want


@pytest.mark.skipif(os.name != "nt", reason="Git Bash 경로 변환은 Windows 만")
def test_screens_add_from_git_bash_keeps_route(tmp_path):
    git = shutil.which("git")      # <Git>/cmd · <Git>/bin · <Git>/mingw64/bin 중 하나
    bash = next((str(b) for b in (r / "bin" / "bash.exe" for r in (Path(git).parents if git else ())) if b.is_file()), None)
    if not bash:
        pytest.skip("Git Bash 없음")
    env = {**os.environ, "DESIGN_REVIEW_ROOT": str(tmp_path)}
    env.pop("MSYS_NO_PATHCONV", None)
    cmd = f'"{Path(sys.executable).as_posix()}" -X utf8 "{(S / "design-gate.py").as_posix()}" screens-add t --kind route --path /orders/1'
    r = subprocess.run([bash, "-c", cmd], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["path"] == "/orders/1"
