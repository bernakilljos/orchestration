"""R1128 배치 괄호 블록 안 %errorlevel% 결함 (12-24 사용자 «심각한 버그»).

괄호 블록은 읽을 때 %errorlevel% 을 미리 바꿔(보통 0) 빌드·린트·시험 실패를 PASS 로 넘기던 것 —
가짜 npm(항상 실패)으로 실제 실행해 실패가 FAIL·중단으로 나오는지 확인. 같은 유형 정적 검사도 함께.
역검증: ORCH_BAT_BASE=<HEAD 판 폴더> 로 옛 판을 돌리면 실패해야 한다.
"""
import os
import re
import sys
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("ORCH_BAT_BASE") or (ROOT / ".claude" / "scripts"))
win = pytest.mark.skipif(os.name != "nt", reason="cmd.exe 배치 실행")


def _proj(tmp_path, rc=1):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "npm.cmd").write_text(f"@echo off\r\nexit /b {rc}\r\n", encoding="ascii")
    (tmp_path / "npx.cmd").write_text(f"@echo off\r\nexit /b {rc}\r\n", encoding="ascii")
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    for n in ("quality-gate.bat", "deploy.bat", "test.bat"):
        (tmp_path / ".claude" / "scripts" / n).write_bytes((SRC / n).read_bytes())
    (tmp_path / ".claude" / "deploy-config.env").write_text("TARGET_ENV=dev\n", encoding="ascii")
    return tmp_path


def _run(cwd, script):
    env = dict(os.environ, PATH=str(cwd) + os.pathsep + os.environ.get("PATH", ""))
    r = subprocess.run(["cmd", "/d", "/c", str(cwd / ".claude" / "scripts" / script)], cwd=cwd, env=env,
                       capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, r.stdout.decode("utf-8", "replace")


@win
def test_quality_gate_counts_failure(tmp_path):
    rc, out = _run(_proj(tmp_path, 1), "quality-gate.bat")
    assert "[FAIL] Lint" in out and "[FAIL] Build" in out and rc == 1, out


@win
def test_quality_gate_success_still_passes(tmp_path):
    rc, out = _run(_proj(tmp_path, 0), "quality-gate.bat")
    assert "[PASS] Build" in out and rc == 0, out


@win
def test_test_bat_failure_not_hidden_by_pipe(tmp_path):
    rc, out = _run(_proj(tmp_path, 1), "test.bat")
    assert "[FAIL] Frontend tests" in out and rc == 1, out


@win
def test_deploy_stops_when_build_fails(tmp_path):
    p = _proj(tmp_path, 0)
    # 품질 게이트는 통과 · 빌드만 실패: npm run build 만 1 을 돌려주는 가짜
    (p / "npm.cmd").write_text('@echo off\r\nif "%1"=="run" if "%2"=="build" exit /b 1\r\nexit /b 0\r\n', encoding="ascii")
    (p / ".claude" / "scripts" / "quality-gate.bat").write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    rc, out = _run(p, "deploy.bat")
    assert "[FAIL] Build failed" in out and rc == 1 and "[3/4]" not in out, out


def test_no_percent_errorlevel_inside_blocks():
    """같은 유형 정적 검사 — 저장소 전체 .bat/.cmd 의 괄호 블록 안 %errorlevel% 0건."""
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.bat", "*.cmd"], capture_output=True, text=True).stdout.split()
    bad = []
    for f in files:
        try:
            lines = (ROOT / f).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        depth = 0
        for n, ln in enumerate(lines, 1):
            s = ln.strip()
            if s.lower().startswith("rem") or s.startswith("::"):
                continue
            if depth > 0 and re.search(r"%errorlevel%", ln, re.I):
                bad.append(f"{f}:{n}")
            depth = max(0, depth + ln.count("(") - ln.count(")") - ln.count("^(") + ln.count("^)"))
    assert not bad, bad


def _proj2(tmp_path, names):
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "tasks").mkdir(parents=True)
    for n in names:
        (tmp_path / ".claude" / "scripts" / n).write_bytes((SRC / n).read_bytes())
    for tool in ("gemini", "codex"):
        (tmp_path / f"{tool}.cmd").write_text(f'@echo off\r\necho %*> "{tmp_path / (tool + "_args.txt")}"\r\nexit /b 0\r\n', encoding="ascii")
    return tmp_path


def _run_args(cwd, script, *args):
    env = dict(os.environ, PATH=str(cwd) + os.pathsep + os.environ.get("PATH", ""))
    r = subprocess.run(["cmd", "/d", "/c", str(cwd / ".claude" / "scripts" / script), *args], cwd=cwd, env=env,
                       capture_output=True, timeout=120, input=b"\r\n", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode, r.stdout.decode("utf-8", "replace")


@win
def test_gemini_verify_prompt_not_empty(tmp_path):
    p = _proj2(tmp_path, ["gemini.bat"])
    (p / ".claude" / "tasks" / "task-instruction.md").write_text("# t\n", encoding="utf-8")
    rc, out = _run_args(p, "gemini.bat", "--verify")
    args = (p / "gemini_args.txt").read_text(encoding="utf-8", errors="replace") if (p / "gemini_args.txt").exists() else ""
    assert "strict code reviewer" in args, (rc, out, args)


@win
def test_gemini_analyze_prompt_not_empty(tmp_path):
    p = _proj2(tmp_path, ["gemini.bat"])
    rc, out = _run_args(p, "gemini.bat", "--analyze")
    args = (p / "gemini_args.txt").read_text(encoding="utf-8", errors="replace") if (p / "gemini_args.txt").exists() else ""
    assert "Analyze the project" in args, (rc, out, args)


@win
def test_codex_analyze_writes_named_task_file(tmp_path):
    p = _proj2(tmp_path, ["codex.bat"])
    rc, out = _run_args(p, "codex.bat", "--analyze")
    assert (p / ".claude" / "tasks" / "task-codex-analyze.md").is_file(), (rc, out)
    args = (p / "codex_args.txt").read_text(encoding="utf-8", errors="replace") if (p / "codex_args.txt").exists() else ""
    assert "task-codex-analyze.md" in args, (rc, out, args)


def test_bat_lint_zero():
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "bat-lint.py")], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout[-2000:]
