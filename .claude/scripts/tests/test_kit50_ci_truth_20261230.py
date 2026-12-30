"""12-30 «키트 결함 50건» 43·44번 — PR 자동 검사가 실패를 성공으로 덮지 않는가."""
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WF = ROOT / ".github" / "workflows" / "auto-review.yml"
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402


def _steps():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))["jobs"]["smoke-test"]["steps"]


def test_no_step_hides_failure():
    runs = [s for s in _steps() if "run" in s]
    assert len(runs) >= 4
    assert [s["run"] for s in runs if "|| true" in s["run"] or "|| :" in s["run"] or s.get("continue-on-error")] == []


def test_windows_only_package_has_platform_marker():
    from packaging.requirements import Requirement
    import shlex
    pkgs = shlex.split(next(s["run"] for s in _steps() if s.get("name") == "Install deps"))[2:]
    win = [Requirement(p) for p in pkgs if p.startswith("pywin32")]
    assert len(win) == 1 and win[0].marker.evaluate({"sys_platform": "win32"}) and not win[0].marker.evaluate({"sys_platform": "linux"})
    assert "psutil" in pkgs


def test_smoke_failure_reaches_exit_code(tmp_path):
    """실패를 넣으면 종료 코드로 나온다 — python 을 가짜로 바꿔 한 도구만 실패시킴 (실제 도구는 실행하지 않음)."""
    d = tmp_path / ".claude" / "scripts"
    d.mkdir(parents=True)
    (d / "smoke-test.sh").write_bytes((ROOT / ".claude" / "scripts" / "smoke-test.sh").read_bytes())
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "python").write_bytes(b'#!/bin/bash\ncase "$*" in *"$BREAK"*) echo "boom-reason"; exit 3;; esac\nexit 0\n')
    os.chmod(fake / "python", 0o755)

    def run(brk):
        cmd = f'export PATH="$(cd "{fake.as_posix()}" && pwd):$PATH"; bash "{(d / "smoke-test.sh").as_posix()}"'
        return subprocess.run([bash_exe(), "-c", cmd], env={**os.environ, "BREAK": brk}, capture_output=True, text=True, encoding="utf-8", timeout=60)
    good, bad = run("없는도구"), run("cost-dashboard")
    assert good.returncode == 0 and "FAIL=0" in good.stdout, good.stdout + good.stderr
    assert bad.returncode == 1 and "[X] cost-dashboard" in bad.stdout and "boom-reason" in bad.stdout
