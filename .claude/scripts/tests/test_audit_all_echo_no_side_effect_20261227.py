"""12-27 결함 점검 영역0 #1: audit-all.py 의 배치 구문 검사가 echo 줄을 실제로 실행해
리다이렉트(> >>)·파이프 뒤 명령까지 돌았다 — SessionEnd 훅마다 C:\\.claude\\auto-dev-enabled·orca-stopped 와
%TEMP%\\_setup_elevate.bat 이 쓰임 (TARGET 이 비면 드라이브 루트).
고친 뒤: 따옴표 밖 > < | & 앞에서 잘라 echo 문구만 실행한다 (구문 검사 목적은 그대로).
옛 판 역검증: AUDIT_ALL_SRC=<옛 판 경로>.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(os.environ.get("AUDIT_ALL_SRC") or Path(__file__).resolve().parents[1] / "audit-all.py")
COMMON = Path(__file__).resolve().parents[2] / "hooks" / "prompt"
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

pytestmark = pytest.mark.skipif(os.name != "nt", reason="cmd 배치 실행은 Windows 전용")


def _run(tmp_path: Path, bat_lines: list[str], extra_env=None, pre=None):
    kit = tmp_path / "kit"
    (kit / "setup" / "modules").mkdir(parents=True)
    (kit / ".claude" / "scripts").mkdir(parents=True)
    script = kit / ".claude" / "scripts" / "audit-all.py"
    script.write_bytes(SRC.read_bytes())
    (kit / ".claude" / "scripts" / "lib").mkdir()
    (kit / ".claude" / "scripts" / "lib" / "bat_echo_safe.py").write_bytes(
        (Path(__file__).resolve().parents[1] / "lib" / "bat_echo_safe.py").read_bytes())
    # audit-all 은 자기 위치 기준 ../hooks/prompt 의 _common 을 쓴다 → 정본을 그 자리에 복사
    (kit / ".claude" / "hooks" / "prompt").mkdir(parents=True)
    (kit / ".claude" / "hooks" / "prompt" / "_common.py").write_bytes((COMMON / "_common.py").read_bytes())
    (kit / "setup" / "modules" / "99-probe.bat").write_bytes(("\r\n".join(bat_lines) + "\r\n").encode("utf-8"))
    target, temp = tmp_path / "tgt", tmp_path / "temp"
    target.mkdir(), temp.mkdir()
    env = {**os.environ, "TARGET": str(target), "TEMP": str(temp), "TMP": str(temp), "PYTHONIOENCODING": "utf-8"}
    env.update((extra_env or {}) if not callable(extra_env) else extra_env(target))
    if pre:
        pre(temp)
    r = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=str(kit), env=env, capture_output=True,
                       timeout=300, stdin=subprocess.DEVNULL, creationflags=NW)
    return r, target


def test_redirect_in_echo_line_does_not_write_file(tmp_path):
    r, target = _run(tmp_path, ["@echo off", 'echo 한글 표식 > "%TARGET%\\written.txt"',
                                'echo 한글 덧붙임 >> "%TARGET%\\appended.txt"'])
    assert sorted(p.name for p in target.iterdir()) == [], r.stdout.decode("utf-8", "replace")[-800:]


def test_pipe_after_echo_does_not_run_next_command(tmp_path):
    r, target = _run(tmp_path, ["@echo off", 'echo 한글 파이프 | findstr 한글 > "%TARGET%\\piped.txt"',
                                'echo 한글 연결 & type nul > "%TARGET%\\chained.txt"'])
    assert sorted(p.name for p in target.iterdir()) == [], r.stdout.decode("utf-8", "replace")[-800:]


def test_quoted_and_escaped_operators_still_checked(tmp_path):
    # 따옴표 안·^ 이스케이프 연산자는 문구 일부 → 잘리지 않고 구문 검사 대상 그대로 · 거짓 깨짐 보고 없음
    # (audit-all 종료 코드는 임시 kit 의 다른 항목(OCR 훅 없음 등)으로 1 이라 판정에 쓰지 않는다)
    r, target = _run(tmp_path, ["@echo off", 'echo "한글 a>b" 정상 > "%TARGET%\\after_quote.txt"', "echo 한글 ^> 이스케이프"])
    out = r.stdout.decode("utf-8", "replace")
    assert "[bat_break]" not in out, out[-800:]
    assert sorted(p.name for p in target.iterdir()) == [], out[-800:]   # 따옴표 뒤 진짜 리다이렉트는 잘림


def test_variable_value_with_operator_does_not_run(tmp_path):
    # 결함 점검 05:30 영역3 #4: cmd 는 %VAR% 를 먼저 풀고 연산자를 해석 → 값 속 & > 가 실행되면 안 된다
    r, target = _run(tmp_path, ["@echo off", "echo 한글 값 %AUD_X% 끝", "echo 한글 지연 !AUD_X! 끝"],
                     extra_env=lambda tgt: {"AUD_X": f'a & type nul > "{tgt}\\from_var.txt"'})
    assert sorted(p.name for p in target.iterdir()) == [], r.stdout.decode("utf-8", "replace")[-800:]


def test_other_runs_temp_batch_not_overwritten_or_deleted(tmp_path):
    # 결함 점검 05:30 영역3 #5: 고정 이름 %TEMP%\_audit_all.bat 은 겹친 실행(SessionEnd 비동기·수동)의 파일을 덮고 지웠다
    sentinel = b"@echo off\r\nrem other run\r\n"
    r, _ = _run(tmp_path, ["@echo off", "echo 한글 하나"],
                pre=lambda temp: (temp / "_audit_all.bat").write_bytes(sentinel))
    left = tmp_path / "temp" / "_audit_all.bat"
    assert left.exists() and left.read_bytes() == sentinel, r.stdout.decode("utf-8", "replace")[-800:]
    # 자기 임시 배치는 남기지 않는다
    assert sorted(p.name for p in (tmp_path / "temp").iterdir()) == ["_audit_all.bat"]


BL_SRC = Path(os.environ.get("AUDIT_BAT_LINES_SRC") or Path(__file__).resolve().parents[1] / "audit-bat-lines.py")


def test_audit_bat_lines_echo_redirect_and_var_do_not_write(tmp_path):
    # 96차 #1: audit-bat-lines.py(Stop 비동기 훅)도 echo 줄을 리다이렉트째 단독·문맥 두 번 실행했다
    kit = tmp_path / "kit"
    (kit / "setup" / "modules").mkdir(parents=True)
    (kit / ".claude" / "scripts" / "lib").mkdir(parents=True)
    script = kit / ".claude" / "scripts" / "audit-bat-lines.py"
    script.write_bytes(BL_SRC.read_bytes())
    (kit / ".claude" / "scripts" / "lib" / "bat_echo_safe.py").write_bytes(
        (Path(__file__).resolve().parents[1] / "lib" / "bat_echo_safe.py").read_bytes())
    target, temp = tmp_path / "tgt", tmp_path / "temp"
    target.mkdir(), temp.mkdir()
    lines = ["@echo off", 'echo 한글 표식 > "%TARGET%\\bl_written.txt"', "echo 한글 값 %AUD_X% 끝"]
    (kit / "setup" / "modules" / "99-probe.bat").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    env = {**os.environ, "TARGET": str(target), "TEMP": str(temp), "TMP": str(temp), "PYTHONIOENCODING": "utf-8",
           "AUD_X": f'a & type nul > "{target}\\bl_from_var.txt"'}
    r = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=str(tmp_path), env=env, capture_output=True,
                       timeout=300, stdin=subprocess.DEVNULL, creationflags=NW)
    assert sorted(p.name for p in target.iterdir()) == [], r.stdout.decode("utf-8", "replace")[-800:]


DR_SRC = Path(os.environ.get("AUDIT_DRYRUN_SRC") or Path(__file__).resolve().parents[1] / "audit-install-dryrun.py")


def test_install_dryrun_writes_only_inside_sandbox(tmp_path):
    # 96차 #2: 감싼 install.bat 도 echo > 파일·mkdir 는 실행된다 — 저장소 루트(cwd)·실제 사용자 폴더에 쓰면 안 된다
    kit = tmp_path / "kit"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(DR_SRC.read_bytes())
    bat = ["@echo off", 'echo x> "%USERPROFILE%\\up_marker.txt"', 'mkdir "%~1\\cwd_marker"', "exit /b 0"]
    (kit / "install.bat").write_bytes(("\r\n".join(bat) + "\r\n").encode("utf-8"))
    home, temp = tmp_path / "home", tmp_path / "temp"
    home.mkdir(), temp.mkdir()
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home), "TEMP": str(temp), "TMP": str(temp),
           "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), env=env,
                       capture_output=True, timeout=300, stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")[-800:]
    assert sorted(p.name for p in home.iterdir()) == [], out
    assert sorted(p.name for p in kit.iterdir()) == [".claude", "install.bat"], out
    assert sorted(p.name for p in temp.iterdir()) == [], out          # 격리 폴더는 끝나면 지운다


def _lib():
    import importlib.util
    src = os.environ.get("BAT_ECHO_SAFE_SRC") or str(Path(__file__).resolve().parents[1] / "lib" / "bat_echo_safe.py")
    sp = importlib.util.spec_from_file_location("bat_echo_safe_97", src)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.mark.parametrize("line", ["echo 한글 %%a%%", "echo 한글 %%a %%b"])
def test_97_1_double_percent_does_not_become_env_var(tmp_path, line):
    """97차 #1: %% 를 짝으로 먼저 소비하지 않으면 %%a%% → %V% 가 되어 환경 변수 V 값 속 & > 가 실행됐다
    (BAT_ECHO_SAFE_SRC = 옛 판 역검증)"""
    out = tmp_path / "from_env.txt"
    bat = tmp_path / "probe.bat"
    bat.write_bytes(("@echo off\r\n" + _lib().echo_text_only(line) + "\r\n").encode("utf-8"))
    env = {**os.environ, "V": f'a & type nul > "{out}"'}
    subprocess.run(["cmd", "/d", "/c", str(bat)], cwd=str(tmp_path), env=env, capture_output=True, timeout=60,
                   stdin=subprocess.DEVNULL, creationflags=NW)
    assert not out.exists() and not (tmp_path / "from_env.txtb").exists()


@pytest.mark.parametrize("line,want", [("echo 한글 %~f0 끝", "echo 한글 V 끝"), ("echo 한글 %1 끝", "echo 한글 V 끝"),
                                       ("echo 한글 %* 끝", "echo 한글 V 끝"), ("echo 한글 끝 ^", "echo 한글 끝"),
                                       ("echo 한글 끝 ^^", "echo 한글 끝 ^^"), ("echo 한글 100%% %X%", "echo 한글 100%% V")])
def test_97_2_8_positional_args_and_trailing_caret(line, want):
    """97차 #2: 위치 인자를 변수로 안 봐 짝이 밀렸다 · #8: 끝 홀수 ^(다음 줄 삼킴) 처리 확인 시험이 없었다"""
    assert _lib().echo_text_only(line) == want


def test_97_6_dryrun_real_userprofile_redirected_into_sandbox(tmp_path):
    """97차 #6: install.bat:54 는 REAL_USERPROFILE 을 고정 꼴로 직접 만들어 격리 환경 변수로 안 바뀌고,
    그 아래 if not exist … mkdir(감싸지 않는 if 줄)이 실제 사용자 폴더에 썼다 (AUDIT_DRYRUN_SRC = 옛 판 역검증)"""
    kit = tmp_path / "kit"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(DR_SRC.read_bytes())
    real = tmp_path / "realhome"
    real.mkdir()
    bat = ["@echo off", "setlocal enabledelayedexpansion", f'set "REAL_USERPROFILE={real}"',
           'if not exist "!REAL_USERPROFILE!\\.claude" mkdir "!REAL_USERPROFILE!\\.claude" >nul 2>&1', "exit /b 0"]
    (kit / "install.bat").write_bytes(("\r\n".join(bat) + "\r\n").encode("utf-8"))
    home, temp = tmp_path / "home", tmp_path / "temp"
    home.mkdir(), temp.mkdir()
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home), "TEMP": str(temp), "TMP": str(temp),
           "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), env=env,
                       capture_output=True, timeout=300, stdin=subprocess.DEVNULL, creationflags=NW)
    assert sorted(p.name for p in real.iterdir()) == [], r.stdout.decode("utf-8", "replace")[-800:]
