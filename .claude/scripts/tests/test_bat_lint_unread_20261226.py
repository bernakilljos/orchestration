"""bat-lint 가 읽지 못한 파일을 검사 수로 세어 «위반 0» 통과하던 결함 (12-26 결함 점검 영역3 #4 · 헌장 B1).

옛 판 지정: 환경변수 BL_PATH (역검증용 사본 경로).
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BL = os.environ.get("BL_PATH") or str(ROOT / ".claude" / "scripts" / "bat-lint.py")


def _run(*args):
    r = subprocess.run([sys.executable, "-X", "utf8", BL, *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=str(ROOT))
    return r.returncode, r.stdout


def test_missing_file_is_not_pass(tmp_path):
    rc, out = _run(str(tmp_path / "없는 파일.bat"))
    assert rc == 2, out


def test_readable_clean_file_passes(tmp_path):
    f = tmp_path / "ok.bat"
    f.write_text("@echo off\r\necho hi\r\n", encoding="utf-8")
    rc, out = _run(str(f))
    assert rc == 0, out


def test_mixed_missing_and_clean_is_not_pass(tmp_path):
    f = tmp_path / "ok.bat"
    f.write_text("@echo off\r\n", encoding="utf-8")
    rc, out = _run(str(f), str(tmp_path / "gone.bat"))
    assert rc == 2, out


def test_help_is_not_a_file():
    rc, out = _run("--help")
    assert rc == 0 and "못 읽음" not in out, out


def test_r52_14_staged_absolute_path_is_checked():
    """52차 #14: --staged 에 절대 경로를 주면 git show :C:/… 가 실패해 «검사 0 · 위반 0» rc 0 으로 통과하던 것."""
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.bat"], capture_output=True, text=True)
    rel = [x for x in r.stdout.splitlines() if x][0]
    rc, out = _run("--staged", str(ROOT / rel))
    assert "검사 1" in out, out


def test_r52_15_doc_lists_exit_2():
    rc, out = _run("--help")
    assert " 2 검사 못 함" in out.split("종료:")[1], out
