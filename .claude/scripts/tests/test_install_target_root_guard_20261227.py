"""12-27 설계 검증 96차 #6: setup.bat·install.bat 은 TARGET 끝의 \\ 를 잘라 C:\\ 를 C: 로 만든다 →
%TARGET%\\.claude 가 C:\\.claude 가 되어 드라이브 루트에 설치·표식 쓰기 (C:\\.claude\\auto-dev-enabled·orca-stopped 사고 경로).
빈 값·드라이브 루트면 정리 직후 중단해야 한다. 실제 설치를 돌리지 않으려고 «:TRIM_TARGET 부터 방어 줄까지» 만 떼어 실행한다.
옛 판 역검증: SETUP_BAT_SRC / INSTALL_BAT_SRC = 옛 판 경로.
"""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRCS = {
    "setup": Path(os.environ.get("SETUP_BAT_SRC") or ROOT / "setup" / "setup.bat"),
    "install": Path(os.environ.get("INSTALL_BAT_SRC") or ROOT / "install.bat"),
}
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
pytestmark = pytest.mark.skipif(os.name != "nt", reason="cmd 배치 실행은 Windows 전용")


def _snippet(src: Path) -> str:
    lines = src.read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")     # 97차 #5: LF 판(git show)도
    i = next(n for n, ln in enumerate(lines) if ln.strip().upper() == ":TRIM_TARGET")
    out = [lines[i]]
    for ln in lines[i + 1:]:
        if not ln.lstrip().lower().startswith(("if ", "rem ", "for /f ")):
            break
        out.append(ln)
    return "\r\n".join(out)


def _run(tmp_path: Path, which: str, target: str):
    bat = tmp_path / f"{which}_guard.bat"
    body = ["@echo off", "chcp 65001 >nul", "setlocal enabledelayedexpansion", f'set "TARGET={target}"', f'set "LOGFILE={tmp_path / "guard.log"}"',
            _snippet(SRCS[which]), "echo PASSED_GUARD=!TARGET!", "exit /b 0"]
    bat.write_bytes(("\r\n".join(body) + "\r\n").encode("utf-8"))
    r = subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                       creationflags=NW, cwd=str(tmp_path))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


@pytest.mark.parametrize("which", ["setup", "install"])
@pytest.mark.parametrize("target", ["C:\\", "C:", "D:\\ ", "\\",
                                    # 97차 #3: 자르기 판정을 지나지만 풀면 루트인 꼴
                                    "C:/", "C:\\.", "C:\\Windows\\..", "..\\" * 15, "/", "\\\\?\\C:\\",
                                    # 98차 D1·D2: 공유 폴더 루트 · 장치 이름 공간
                                    "\\\\server\\share\\", "\\\\server\\share", "\\\\server\\share\\.", "//server/share/",
                                    "\\\\.\\C:\\",
                                    # 99차: for /f eol=; 로 판정을 건너뛰던 꼴
                                    ";" + "\\.." * 20 + "\\", ";", ";C:\\"])
def test_drive_root_or_empty_target_stops(tmp_path, which, target):
    rc, out = _run(tmp_path, which, target)
    assert rc == 2 and "PASSED_GUARD" not in out, out


@pytest.mark.parametrize("which", ["setup", "install"])
def test_normal_folder_target_passes_trimmed(tmp_path, which):
    rc, out = _run(tmp_path, which, "C:\\work\\proj\\ ")
    assert rc == 0 and "PASSED_GUARD=C:\\work\\proj" in out, out


@pytest.mark.parametrize("which", ["setup", "install"])
def test_relative_subfolder_target_passes(tmp_path, which):
    """97차 #3 방어가 정상 상대 경로·하위 폴더를 막지 않음"""
    rc, out = _run(tmp_path, which, "sub\\proj")
    assert rc == 0 and "PASSED_GUARD=sub\\proj" in out, out
    rc, out = _run(tmp_path, which, "\\\\server\\share\\proj")        # 98차 D1: 공유 폴더 아래 폴더는 정상
    assert rc == 0 and "PASSED_GUARD=\\\\server\\share\\proj" in out, out


@pytest.mark.parametrize("which", ["setup", "install"])
@pytest.mark.parametrize("target", ["", "C:\\", "C:\\Windows\\..", "\\\\?\\C:\\"])
def test_97_11_stop_reason_written_to_logfile(tmp_path, which, target):
    """97차 #11: 중단 사유가 콘솔에만 나오고 설치 로그(LOGFILE)에는 헤더만 남았다 (SETUP/INSTALL_BAT_SRC = 옛 판 역검증)"""
    rc, out = _run(tmp_path, which, target)
    log = (tmp_path / "guard.log").read_bytes().decode("utf-8", "replace") if (tmp_path / "guard.log").exists() else ""
    assert rc == 2 and "[ERROR]" in log, (out, log)
