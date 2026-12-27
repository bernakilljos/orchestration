"""12-27 99차 범위 밖(b28): 설치 대상 폴더를 만들지 못했을 때
- setup.bat 은 mkdir 실패를 확인하지 않고 그대로 진행했다 → 중단(rc 1) + 설치 로그(LOGFILE)에 사유
- install.bat 은 중단은 했으나 사유가 콘솔에만 남았다 → LOGFILE 에도 사유
실제 설치를 돌리지 않으려고 «폴더 생성 블록» 만 떼어 실행한다. 만들 수 없는 경로 = 일반 파일 아래 하위 폴더.
옛 판 역검증: SETUP_BAT_SRC / INSTALL_BAT_SRC = 옛 판 경로 (i4/*.pre_mkdirlog.bat).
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


def _snippet(which: str) -> str:
    lines = SRCS[which].read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    # 101차 판: 괄호 블록 없이 한 줄씩 (if not exist "!TARGET!\" …) · 옛 판(역검증): setup 한 줄 / install 괄호 블록
    flat = [n for n, ln in enumerate(lines) if ln.startswith('if not exist "') and 'mkdir "' in ln and "TARGET" in ln
            and "\\." not in ln.split("mkdir", 1)[1][:12]]
    if flat:
        i = flat[0]
        while i > 0 and lines[i - 1].startswith('if not exist "') and "TARGET" in lines[i - 1]:
            i -= 1
        out = [lines[i]]
        for ln in lines[i + 1:]:
            if not ln.lstrip().lower().startswith(("if ", "rem ")):
                break
            out.append(ln)
        return "\r\n".join(out)
    i = next(n for n, ln in enumerate(lines) if ln.strip() == 'if not exist "%TARGET%" (')
    depth, out = 0, []
    for ln in lines[i:]:
        out.append(ln)
        depth += ln.count("(") - ln.count(")")
        if depth <= 0:
            break
    return "\r\n".join(out)


def _run(tmp_path: Path, which: str, target: str):
    bat = tmp_path / f"{which}_mkdir.bat"
    body = ["@echo off", "chcp 65001 >nul", "setlocal enabledelayedexpansion", f'set "TARGET={target}"',
            f'set "LOGFILE={tmp_path / "mkdir.log"}"', _snippet(which), "echo PASSED_MKDIR", "exit /b 0"]
    bat.write_bytes(("\r\n".join(body) + "\r\n").encode("utf-8"))
    r = subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                       creationflags=NW, cwd=str(tmp_path))
    log = (tmp_path / "mkdir.log").read_bytes().decode("utf-8", "replace") if (tmp_path / "mkdir.log").exists() else ""
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace"), log


@pytest.mark.parametrize("which", ["setup", "install"])
def test_uncreatable_target_stops_with_log(tmp_path, which):
    blocker = tmp_path / "blocker.txt"
    blocker.write_text("x", encoding="utf-8")
    rc, out, log = _run(tmp_path, which, str(blocker / "sub"))
    assert rc == 1, (out, log)
    assert "PASSED_MKDIR" not in out, out
    assert "[ERROR]" in log, (out, log)


@pytest.mark.parametrize("which", ["setup", "install"])
def test_creatable_target_is_created_and_passes(tmp_path, which):
    target = tmp_path / "new" / "proj"
    rc, out, log = _run(tmp_path, which, str(target))
    assert rc == 0 and "PASSED_MKDIR" in out and target.is_dir(), (out, log)
    assert "[ERROR]" not in log, log


@pytest.mark.parametrize("which", ["setup", "install"])
def test_101_paren_path_created_and_passes(tmp_path, which):
    """101차 R2: 괄호 블록 안 %TARGET% 는 «Program Files (x86)» 같은 경로에서 구문 오류(rc 255)"""
    target = tmp_path / "Program Files (x86)" / "p"
    rc, out, log = _run(tmp_path, which, str(target))
    assert rc == 0 and "PASSED_MKDIR" in out and target.is_dir(), (out, log)


@pytest.mark.parametrize("which", ["setup", "install"])
def test_101_ampersand_path_not_executed(tmp_path, which):
    """101차 R3: 만들 수 없는 경로의 & 뒤 글자가 명령으로 실행되고 로그에 사유 대신 그 출력이 남았다"""
    blocker = tmp_path / "blocker.txt"
    blocker.write_text("x", encoding="utf-8")
    rc, out, log = _run(tmp_path, which, str(blocker / "a&echo INJECTED_CMD"))
    assert rc == 1 and "INJECTED_CMD" not in out.replace("a&echo INJECTED_CMD", ""), (out, log)
    assert "[ERROR]" in log and "a&echo INJECTED_CMD" in log, (out, log)


def _arg_slice() -> str:
    """102차 P1: 위 시험은 TARGET 을 직접 넣어 실제 인자 줄(install «set TARGET=%~1»)을 거치지 않았다 → 인자 해석부터 폴더 판정까지"""
    lines = SRCS["install"].read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    i = next(n for n, ln in enumerate(lines) if ln.strip() == "set TARGET=")
    j = next(n for n in range(i, len(lines)) if lines[n].startswith('if not exist "') and "exit /b 1" in lines[n])
    return "\r\n".join(lines[i:j + 1])


def _arg_pre() -> list:
    """104차: 지연 확장을 켜기 전에 인자를 받아 두는 줄 (set "ORCH_ARGn=%~n") — 시험도 setlocal 앞에 둔다 (옛 판 = 빈 목록)"""
    lines = SRCS["install"].read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    return [ln for ln in lines if ln.startswith('set "ORCH_ARG') and "=%~" in ln]


def _echo_line(which: str) -> str:
    lines = SRCS[which].read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")
    return next(ln for ln in lines if ln.lstrip().startswith("echo   Target"))


def _run_arg(tmp_path: Path, body_mid: str, arg: str, preset: str = "", pre=(), lead: str = ""):
    bat = tmp_path / "arg_run.bat"
    body = ["@echo off", "chcp 65001 >nul", *pre, "setlocal enabledelayedexpansion",
            f'set "LOGFILE={tmp_path / "mkdir.log"}"', preset, body_mid, "echo PASSED_MKDIR", "exit /b 0"]
    bat.write_bytes(("\r\n".join(body) + "\r\n").encode("utf-8"))
    r = subprocess.run(f'cmd /d /s /c ""{bat}" {lead} "{arg}""', capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL, creationflags=NW, cwd=str(tmp_path))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


@pytest.mark.parametrize("name", ["Program Files (x86)", "a&echo INJECTED_CMD", "c^d"])
def test_102_install_arg_path_kept(tmp_path, name):
    """102차 P0: 따옴표 없는 set TARGET=%~1 → 괄호 rc 255 · & 뒤 명령 실행·경로 절단 · ^ 사라짐
    (! 가 든 경로는 지원 범위 밖 — 12-27 107차: 대상 경로를 쓰는 85곳·모듈 전부를 지연 확장 표기로 바꿔야 해 별도 단위 · guide.txt 한계 절)"""
    target = tmp_path / name / "p"
    rc, out = _run_arg(tmp_path, _arg_slice(), str(target), pre=_arg_pre())
    assert rc == 0 and "PASSED_MKDIR" in out and target.is_dir(), out
    assert "INJECTED_CMD" not in out.replace("a&echo INJECTED_CMD", ""), out


@pytest.mark.parametrize("which", ["setup", "install"])
def test_102_target_echo_not_executed(tmp_path, which):
    """102차 P0: echo %TARGET% (따옴표 없음) → & 경로의 뒤 글자가 명령으로 실행"""
    preset = f'set "TARGET={tmp_path / "a&echo INJECTED_CMD"}"'
    rc, out = _run_arg(tmp_path, _echo_line(which), "x", preset)
    assert rc == 0 and "a&echo INJECTED_CMD" in out, out
    assert "INJECTED_CMD" not in out.replace("a&echo INJECTED_CMD", ""), out


@pytest.mark.parametrize("lead", ["full", "codex anl", "full codex gemini"])
def test_107_install_mode_shift_keeps_path(tmp_path, lead):
    """107차 H4: 모드 인자 조합(full · codex anl · full codex gemini)에서도 대상 경로를 바르게 고름 (b29 중간 판의 shift 3 회귀 방지 시험)"""
    target = tmp_path / "m x" / "p"
    rc, out = _run_arg(tmp_path, _arg_slice(), str(target), pre=_arg_pre(), lead=lead)
    assert rc == 0 and "PASSED_MKDIR" in out and target.is_dir(), out
