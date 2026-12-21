"""12-21 게이트 12:54 rc=1 미검증 — 전체 단계가 영향 시험 수만큼 «--ignore=<파일>» 을 명령줄에 붙여
Windows 명령줄 한도(32,767자)를 넘었다 (WinError 206 · _targeted_then_full → _pytest_run → _run_with_peak).
고친 뒤: 명령줄이 기준보다 길면 pytest 인자 파일(@파일)로 넘긴다 · 짧으면 종전 그대로 · 인자 파일은 실행 뒤 지운다."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402


def _long_ignores(n=1500):
    return ["--ignore=.claude/scripts/tests/zz_not_there_" + "x" * 20 + f"_{i}.py" for i in range(n)]


def test_short_command_unchanged():
    cmd = [sys.executable, "-m", "pytest", "-q", "a.py"]
    out, path = iv._pytest_argfile(cmd)
    assert out == cmd and path is None


def test_non_pytest_command_unchanged():
    cmd = ["git", "status"] + ["x" * 100] * 400
    out, path = iv._pytest_argfile(cmd)
    assert out == cmd and path is None


def test_long_command_moves_args_to_file():
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "t.py", *_long_ignores()]
    assert len(subprocess.list2cmdline(cmd)) > 32767
    out, path = iv._pytest_argfile(cmd)
    try:
        assert out[:5] == cmd[:5] and out[5] == "@" + path and len(out) == 6
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        assert lines == cmd[5:]
    finally:
        iv._drop_argfile(path)
    assert not Path(path).exists()


def test_run_with_peak_long_ignore_list_runs(tmp_path):
    (tmp_path / "test_tiny.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tiny.py", *_long_ignores()]
    assert len(subprocess.list2cmdline(cmd)) > 32767          # 고치기 전엔 여기서 WinError 206
    r = iv._run_with_peak(cmd, cwd=str(tmp_path), timeout=120, env={**__import__("os").environ, "PYTHONUTF8": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 passed" in r.stdout
    assert r.args == cmd                                       # 결과는 원래 명령 그대로 보고
