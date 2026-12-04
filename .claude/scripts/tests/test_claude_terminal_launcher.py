"""R375 91차 P1 PowerShell 독립 실행 — setup/scripts/claude-terminal.ps1 -DryRun 시험 (창을 띄우지 않음).
1 한글·공백·작은따옴표 경로 → 그대로 해석·명령 안에서 따옴표 이스케이프 · UTF-8 콘솔 설정 포함
2 claude 가 PATH 에 없으면 launch false + 사유 · 종료 1 (조용히 다른 것 실행 X)
3 실제 PC 탐지 결과의 형태 (claude 있으면 launch true)"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PS1 = ROOT / "setup" / "scripts" / "claude-terminal.ps1"
pytestmark = [
    pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell"), reason="Windows PowerShell 전용"),
    # 실행기는 kit 도구 (setup/scripts 는 대상에 전파되지 않음 · 대상 격리 시험 사본도 .claude·plugins 만) → 없는 곳은 해당 없음
    pytest.mark.skipif(not PS1.is_file(), reason="claude-terminal.ps1 없음 (kit 밖 대상)"),
]


def _dry(project, env=None):
    exe = shutil.which("powershell")
    r = subprocess.run([exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1), "-Project", str(project), "-DryRun"],
                       capture_output=True, env=env, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = r.stdout.decode("utf-8").strip()   # 스크립트가 출력 인코딩을 UTF-8 로 지정 (깨지면 여기서 실패)
    return r.returncode, json.loads(out.splitlines()[-1])


def test_korean_space_quote_path(tmp_path):
    proj = tmp_path / "한글 폴더 it's"
    proj.mkdir()
    rc, d = _dry(proj)
    assert Path(d["project"]) == proj.resolve()
    assert "Set-Location -LiteralPath '" + str(proj.resolve()).replace("'", "''") + "'" in d["command"]
    assert d["command"].startswith("[Console]::InputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8;")
    assert d["command"].rstrip().endswith("claude")
    assert (rc == 0) == d["launch"] and (d["launch"] == bool(d["claude"]))


def test_missing_claude_is_reported_not_launched(tmp_path):
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    env["PATH"] = os.pathsep.join([str(Path(sysroot) / "System32"), str(Path(sysroot) / "System32" / "WindowsPowerShell" / "v1.0")])
    rc, d = _dry(tmp_path, env)
    assert rc == 1 and d["launch"] is False and d["claude"] is None and "claude" in d["reason"]
