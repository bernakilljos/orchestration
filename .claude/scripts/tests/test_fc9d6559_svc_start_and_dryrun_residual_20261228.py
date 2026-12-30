"""R375 fc9d6559 지시 5·6: 빈 경로로 wscript 를 불러 오류 창이 뜨던 설치 경로 차단.

- 공통 도우미 setup/modules/_svc-start.ps1: 파일이 없으면 등록·시작 0회 · 있으면 //B //NoLogo 로 정확히 1회
- install.bat · 05-services.bat 는 이 도우미만 쓴다 (직접 wscript 호출·등록 0)
- 설치 감사기: 감싼 뒤에도 외부 명령이 남으면 cmd 를 띄우지 않고 실패 (통과 표식 없음)
실제 Run 등록·실제 wscript 는 쓰지 않는다 — 가짜 실행 파일과 시험 전용 레지스트리 키만.
옛 판 역검증: AUDIT_DRYRUN_SRC=<옛 감사기> · SVC_INSTALL_SRC=<옛 install.bat>
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "setup" / "modules" / "_svc-start.ps1"
INSTALL = Path(os.environ.get("SVC_INSTALL_SRC") or ROOT / "install.bat")
AUDIT = Path(os.environ.get("AUDIT_DRYRUN_SRC") or ROOT / ".claude" / "scripts" / "audit-install-dryrun.py")
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
win = pytest.mark.skipif(os.name != "nt", reason="Windows 전용 (wscript·레지스트리)")


@pytest.fixture
def run_key():
    import winreg
    sub = "Software\\OrchSvcTest_" + uuid.uuid4().hex
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub).Close()
    yield sub
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)          # 이 시험이 만든 키만


def _values(sub):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
        return {winreg.EnumValue(k, i)[0]: winreg.EnumValue(k, i)[1] for i in range(winreg.QueryInfoKey(k)[1])}


def _svc(tmp_path, run_key, vbs, rc=0, exe=None):
    calls = tmp_path / "calls.txt"
    fake = tmp_path / "fake wscript.cmd"
    fake.write_bytes(('@echo off\r\n>>"%s" echo %%*\r\nexit /b %d\r\n' % (calls, rc)).encode())
    r = subprocess.run([shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HELPER), "-Name", "SvcT",
                        "-Vbs", str(vbs), "-Exe", str(exe or fake), "-RunKey", "HKCU:\\" + run_key],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120, creationflags=NW)
    return r.returncode, r.stdout.decode("utf-8", "replace"), (calls.read_text(errors="replace").split("\n")[:-1] if calls.exists() else [])


@win
@pytest.mark.parametrize("kind", ["empty", "blank", "quotes", "missing", "folder"])
def test_unusable_script_is_neither_registered_nor_started(tmp_path, run_key, kind):
    vbs = {"empty": "", "blank": "   ", "quotes": '""', "missing": tmp_path / "없음.vbs", "folder": tmp_path}[kind]
    rc, out, calls = _svc(tmp_path, run_key, vbs)
    assert (rc != 0, calls, _values(run_key)) == (True, [], {}), out


@win
def test_usable_script_is_registered_and_started_once_with_quiet_options(tmp_path, run_key):
    vbs = tmp_path / "with space 한글.vbs"
    vbs.write_text("' x", encoding="utf-8")
    rc, out, calls = _svc(tmp_path, run_key, vbs)
    reg = _values(run_key)["SvcT"]
    assert (rc, len(calls), reg.endswith(' //B //NoLogo "%s"' % vbs), calls[0].strip().startswith('//B //NoLogo "')) == (0, 1, True, True), out


@win
def test_launcher_failure_is_reported(tmp_path, run_key):
    vbs = tmp_path / "a.vbs"
    vbs.write_text("' x", encoding="utf-8")
    bad_rc = _svc(tmp_path, run_key, vbs, rc=3)
    no_exe = _svc(tmp_path, run_key, vbs, exe=tmp_path / "nothing.exe")
    assert (bad_rc[0], "[WARN]" in bad_rc[1], no_exe[0], "[WARN]" in no_exe[1]) == (1, True, 1, True)


def _code_lines(p):
    return [ln for ln in p.read_text(encoding="utf-8").splitlines() if not re.match(r"\s*(?:rem\b|::|echo\b)", ln, re.I)]


@pytest.mark.parametrize("name", ["install.bat", "05-services.bat"])
def test_installers_only_use_the_shared_helper(name):
    p = INSTALL if name == "install.bat" else ROOT / "setup" / "modules" / name
    code = _code_lines(p)
    calls = [ln for ln in code if "_svc-start.ps1" in ln]
    assert ([ln for ln in code if "wscript" in ln.lower()], len(calls)) == ([], 4 if name == "install.bat" else 2)


def test_script_path_is_set_before_the_skip_jump():
    """status-push.ps1 이 없는 사본은 SP_SKIP 으로 건너뛴다 — 그 앞에서 두 경로가 정해져 있어야 빈 값이 가지 않는다."""
    s = INSTALL.read_text(encoding="utf-8")
    assert s.index('set "RA_VBS=') < s.index("goto SP_SKIP\n".replace("\n", "")) < s.index("OrchestrationRemoteAgent")


def _audit_ns():
    src = AUDIT.read_text(encoding="utf-8")
    ns = {"re": re}
    exec(src[src.index("DESTRUCTIVE = ["):src.index("def collect_errors")], ns)   # 모듈은 import 하면 감사를 바로 돌린다
    return ns


@pytest.mark.parametrize("line", [
    'if exist x wscript "%A%"', '(wscript "")', '@wscript ""', 'call wscript ""', 'echo a & wscript ""', 'echo a && cscript x.js',
    'ver | wscript ""', '"C:\\Windows\\System32\\wscript.exe" ""', 'C:\\Windows\\System32\\wscript.exe x.vbs', 'if 1==1 (reg add HKCU\\X)',
    'if not errorlevel 1 start "" x', 'for %%F in (a b) do wscript %%F', "for /f %%A in ('wmic os get x') do echo %%A", 'wscri^pt ""',
    'if exist y (echo a) else powershell -c x', 'if "%A%"=="b" schtasks /delete /tn x', 'cmd /c wscript ""', '%RUNNER% x', 'echo a ^\n & wscript ""',
])
def test_residual_external_command_is_found(line):
    ns = _audit_ns()
    assert ns["residual_commands"](ns["transform"](line)) != []


@pytest.mark.parametrize("line", [
    'rem wscript ""', ':: wscript ""', 'echo wscript "" 를 실행하세요', 'echo a ^& wscript ""', 'echo "a & wscript b"', 'set "X=wscript"',
    'if exist wscript.exe echo ok', 'if "%A%"=="wscript" goto END', ':wscript', 'wscript "x"', 'wmic process where "x" call terminate',
    'call set "X=a.cmd"', 'call echo open install.bat', 'call :LABEL x.bat', 'echo.', 'echo:', 'cd.', 'exit/b 1', 'goto:END', 'if defined X exit /b 0',
    "for /f %%a in ('type x.txt') do set \"Y=%%a\"",
    'if exist a (echo b) else (set "C=1")', 'goto END', 'for %%F in (wscript cscript) do echo %%F',
])
def test_text_comments_and_wrapped_lines_are_not_residual(line):
    ns = _audit_ns()
    assert ns["residual_commands"](ns["transform"](line)) == []


def test_current_installers_have_no_residual_command():
    ns = _audit_ns()
    got = {n: ns["residual_commands"](ns["transform"]((ROOT / n).read_text(encoding="utf-8", errors="replace")))
           for n in ("install.bat", "install_codex.bat", "install_gemini.bat")}
    assert got == {"install.bat": [], "install_codex.bat": [], "install_gemini.bat": []}


@win
def test_audit_with_residual_never_runs_cmd_and_leaves_no_pass_mark(tmp_path):
    kit, fake, temp = tmp_path / "kit", tmp_path / "bin", tmp_path / "temp"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    fake.mkdir(), temp.mkdir()
    ran = tmp_path / "ran.txt"
    (fake / "wscript.cmd").write_bytes(('@echo off\r\n>>"%s" echo x\r\n' % ran).encode())
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes())
    (kit / "install.bat").write_bytes(b'@echo off\r\nif 1==1 call "%s" ""\r\nexit /b 0\r\n' % str(fake / "wscript.cmd").encode("utf-8"))
    env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), env=env, capture_output=True, timeout=300,
                       stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert (r.returncode, "RESIDUAL_COMMAND" in out, ran.exists(), (kit / ".claude/state/audit-install-dryrun.stamp").exists(),
            list(temp.iterdir())) == (1, True, False, False, []), out[-600:]


def test_shell_scripts_pass_double_slash_options_unchanged():
    """Git Bash 는 //B 를 /B 로 바꿔 넘긴다 → wscript 가 그것을 스크립트 이름으로 읽어 오류 창을 띄운다 · 변환을 꺼야 한다."""
    bad, seen = [], 0
    for base in (".claude/hooks", ".claude/scripts", "plugins", "setup"):
        for p in (ROOT / base).rglob("*.sh"):
            for n, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if re.search(r"\b[wc]script(?:\.exe)?\s+/", ln) and not ln.lstrip().startswith("#"):
                    seen += 1
                    if not re.search(r"MSYS_NO_PATHCONV=1\s+[wc]script(?:\.exe)?\s+//B\s+//NoLogo\s", ln):
                        bad.append("%s:%d" % (p.relative_to(ROOT).as_posix(), n))
    assert (bad, seen >= 2) == ([], True)


# ── 12-29 독립 설계 검증의 반례 ──
@win
def test_launcher_without_its_service_file_is_not_registered(tmp_path, run_key):
    vbs = tmp_path / "status-push-silent.vbs"
    vbs.write_text("' x", encoding="utf-8")
    rc, out, calls = _svc(tmp_path, run_key, vbs)
    assert (rc, calls, _values(run_key)) == (2, [], {}), out


@win
def test_unconfirmed_start_is_not_success(tmp_path, run_key):
    vbs = tmp_path / "a.vbs"
    vbs.write_text("' x", encoding="utf-8")
    slow = tmp_path / "slow.cmd"
    slow.write_bytes(b"@echo off\r\nping -n 6 127.0.0.1 >nul\r\nexit /b 0\r\n")
    r = subprocess.run([shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HELPER), "-Name", "SvcT", "-Vbs", str(vbs),
                        "-Exe", str(slow), "-RunKey", "HKCU:\\" + run_key, "-WaitSec", "1"], capture_output=True, stdin=subprocess.DEVNULL,
                       timeout=120, creationflags=NW)
    assert r.returncode == 1, r.stdout


def test_default_autostart_place_is_the_current_user_run_key():
    m = re.search(r'\[string\]\$RunKey = "([^"]+)"', HELPER.read_text(encoding="utf-8-sig"))
    assert m.group(1) == r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"


@pytest.mark.parametrize("line", [
    '>nul wscript ""', '2>nul reg add HKCU\\X', '> "a b.txt" wscript ""', 'wscript>nul ""', 'taskkill>nul /f', 'if 1==1 >nul wscript ""',
    'for %%a in (1) DO wscript ""', 'for %%a in (1) do (wscript "")', 'w"script" ""', 'rem a b ^\nver & wscript ""',
    ';wscript a', ',wscript a', '=wscript a', 'if 1==1 ;wscript a', 'w%EMPTY%script a', 'ws%=%cript a', "for /f %%a in ('ver ^& wscript a') do echo x",
    "for /f %%a in ('ver ^| wscript a') do echo x", "for /f %%a in ('ver ^&^& reg query x') do echo x", 'if cmdextversion 1 wscript a',
    'if (a)==(a) wscript a', 'if 1==1 for %%a in (1) do wscript a', 'call>nul wscript a', 'ver & del x', 'ver & rd /s /q x', 'ver & copy a b',
    'ver & mklink a b', 'ver & dism /x', 'x.vbs', 'ver & unknown_tool a',
    'call setup\\modules\\05-services.bat', 'if 1==1 call "%~dp0x.bat"', 'forfiles /c "cmd /c wscript"', 'ver & "%A%\\x.cmd" y',
])
def test_residual_bypass_forms_are_found(line):
    ns = _audit_ns()
    assert ns["residual_commands"](ns["transform"](line)) != []


@pytest.mark.parametrize("line", [
    'echo x> "C:\\out\\a.txt"', 'type nul > "D:\\t.txt"', 'echo x>\\\\srv\\share\\a', 'echo x> ..\\a.txt', 'echo x> "%SystemRoot%\\a.txt"', 'sort a.txt /o C:\\b.txt',
    'date 01-01-2000', 'time 00:00', 'if not exist C:\\new md "C:\\new"', 'set "C=a & copy nul C:\\x"\necho %C%', 'set "OUT=C:\\x"\necho a> "%OUT%\\b"',
    'set "TEMP=C:\\x"\necho a> "%TEMP%\\b"', 'if 1==1 (echo a) > C:\\b.txt',
    'cd /d C:\\Users\\Public\necho x> a.txt', 'pushd D:\\\nmkdir zz', 'cd ..\necho x>> .gitignore', 'cd..', 'if exist x (cd \\)', 'chdir /d %WINDIR%', 'cd;C:\\Windows', 'if /i "%MODE%"=="set" cd /d C:\\Users', 'if "%M%"=="echo" mkdir C:\\zz', 'mkdir,C:\\zz', 'cd=C:\\Windows', 'pushd,D:\\x',
    'if exist a sort a.txt /o C:\\b.txt', 'for %%a in (1) do sort a.txt /o C:\\b.txt', 'echo x> "%USERPROFILE:~0,3%a.txt"', 'm^kdir C:\\zz', 'echo x> .^.\\a.txt',
    'if defined echo mkdir C:\\zz', 'set C=a^&del y\necho %C%', 'mkdir\\Users\\Public\\dir',
    'echo "x^\nver & wscript ""', 'tools\\find x', '.\\where a', 'C:\\x\\tasklist.exe', 'call :w C:\\x\n:w\necho a> "%~1\\a"',
    'echo x> "%TEMP%"\\..\\..\\evil.txt', 'echo x> ""C:\\Users\\Public\\a.txt', 'cd /d "%TEMP%"\\..\\..\\..', 'cd"C:\\Users\\Public"\necho x> a.txt', 'mkdir"C:\\zz"', 'call :w x C:\\Users\\Public\\e.txt\nexit /b\n:w\necho a> "%~2"', ';mkdir C:\\zz', '=mkdir C:\\zz', ',cd C:\\Windows', 'if 1==1 ;md C:\\zz',
    "for /f %%a in ('ver') do for /f %%b in ('mkdir C:\\zz') do echo %%b", "for /f %%a in ('ver') do for /f %%b in ('cd C:\\') do echo %%b",
    "for /f %%a in ('ver ^> C:\\x.txt') do echo %%a", "for /f %%a in ('ver ^& mkdir C:\\zz') do echo %%a", "for /f \"delims=\" %%a in ('mkdir C:\\zz') do set X=%%a",
    "if exist a for /f %%a in ('cd C:\\ ^& ver') do echo %%a", 'for /f "usebackq" %%a in (`sort a.txt /o C:\\b.txt`) do echo %%a', 'if 1==1 mkdir "%TEMP%"\\..\\..\\zz', 'echo\\..\\..\\x.exe', 'set /p X=\nif 1==1 mkdir "%X%\\n"',
])
def test_writes_outside_the_sandbox_are_found(line):
    """허용된 명령이라도 격리 폴더 밖에 쓰면 실행하지 않는다."""
    ns = _audit_ns()
    assert ns["residual_commands"](ns["transform"](line)) != []


@pytest.mark.parametrize("line", [
    'echo x> "%TEMP%\\a.txt"', 'echo x>nul 2>&1', 'echo a ^> C:\\b', 'echo "a > C:\\b"', 'set "TARGET=%~1"\nset "TARGET=!TARGET:~0,-1!"\nmkdir "!TARGET!\\docs"',
    'mkdir sub\\new', 'echo mkdir C:\\x', 'if 1==1 echo mkdir C:\\x', 'for %%a in (1) do echo sort a /o C:\\x', 'cd /d "%~dp0"', 'cd sub', 'pushd "%TEMP%\\a"\npopd', 'echo cd ..',
    "for /f %%a in ('type a.txt 2^>nul') do echo %%a", "for /f %%a in ('ver ^> \"%TEMP%\\a.txt\"') do echo mkdir C:\\x", "echo for /f %%a in ('mkdir C:\\x') do", 'set X=mkdir C:\\x',
])
def test_writes_inside_the_sandbox_are_allowed(line):
    ns = _audit_ns()
    assert ns["residual_commands"](ns["transform"](line)) == []


@win
def test_audit_really_runs_every_installer_to_the_end(tmp_path):
    """글자만 보는 시험이 놓친 것: 감싼 설치를 실제로 돌리면 앞 명령의 종료 코드가 남아 항상 실패했다 (12-29)."""
    kit, temp = tmp_path / "kit", tmp_path / "temp"
    temp.mkdir()
    for f in ("install.bat", "install_codex.bat", "install_gemini.bat", "setup/setup.bat", *(p.relative_to(ROOT).as_posix() for p in (ROOT / "setup" / "modules").iterdir() if p.is_file())):
        (kit / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, kit / f)
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.parent.mkdir(parents=True)
    script.write_bytes(AUDIT.read_bytes())
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), capture_output=True, timeout=300,
                       env={**os.environ, "TEMP": str(temp), "TMP": str(temp), "AUDIT_DRYRUN_BUDGET_SEC": "240"}, stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert (r.returncode, len(re.findall(r"\.bat: OK ===", out)), "미검사" in out, (kit / ".claude/state/audit-install-dryrun.stamp").exists()) == (0, 5, False, True), out[-1500:]


@win
@pytest.mark.parametrize("body, ok, said", [(b"echo x", True, "install.bat (도구 없음): OK"), (b"exit /b 3", False, "install.bat (도구 없음): 미검사 (종료 코드 3 로 중간에 멈춤)"),
                                            (b"nosuchcmd_zz", False, "install.bat (도구 없음): 1 errors")])
def test_audit_runs_the_branch_taken_when_a_tool_is_missing(tmp_path, body, ok, said):
    """where 가 못 찾은 갈래: 끝까지 가면 통과, 중간에 멈추면 뒤를 못 봤으므로 미검사, 없는 명령을 부르면 실패."""
    kit, temp = tmp_path / "kit", tmp_path / "temp"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    temp.mkdir()
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes())
    # 갈래 안의 명령은 «남은 명령» 검사에 먼저 걸리므로, 그 검사만 끄고 실행 결과를 본다
    if b"nosuchcmd" in body:
        script.write_bytes(script.read_bytes().replace(b"    left_over = residual_commands(", b"    left_over = [] and residual_commands("))
    (kit / "install.bat").write_bytes(b"@echo off\r\nwhere x >nul 2>&1\r\nif errorlevel 1 (\r\n  " + body + b"\r\n)\r\nexit /b 0\r\n")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), capture_output=True, timeout=300,
                       env={**os.environ, "TEMP": str(temp), "TMP": str(temp)}, stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert (r.returncode, "install.bat: OK" in out, said in out, (kit / ".claude/state/audit-install-dryrun.stamp").exists()) == (0 if ok else 1, True, True, ok), out[-600:]
    assert "파일이 없어 검사하지 않음: install_codex.bat" in out


@win
def test_audit_with_no_installer_leaves_no_pass_mark(tmp_path):
    kit = tmp_path / "kit"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes())
    r = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=str(tmp_path), capture_output=True, timeout=60, stdin=subprocess.DEVNULL, creationflags=NW)
    assert (r.returncode, "미측정: 검사한 설치 파일 0개" in r.stdout.decode("utf-8", "replace"), (kit / ".claude/state/audit-install-dryrun.stamp").exists()) == (0, True, False)


@win
@pytest.mark.parametrize("target", [False, True])
def test_kit_without_one_installer_fails(tmp_path, target):
    """키트에서 설치 파일 하나가 없어지면 실패. 전파 대상(전파 기록 있음)에는 원래 없을 수 있어 실패가 아니다."""
    kit, temp = tmp_path / "kit", tmp_path / "temp"
    for d in (kit / ".claude" / "scripts", kit / ".claude" / "state", kit / "setup" / "modules", temp):
        d.mkdir(parents=True)
    if target:
        (kit / ".claude/state/kit-merge-manifest.json").write_text("{}", encoding="utf-8")
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes())
    (kit / "install.bat").write_bytes(b"@echo off\r\nexit /b 0\r\n")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=str(tmp_path), capture_output=True, timeout=120,
                       env={**os.environ, "TEMP": str(temp), "TMP": str(temp)}, stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert (r.returncode, "키트의 설치 파일이 빠졌다" in out, (kit / ".claude/state/audit-install-dryrun.stamp").exists()) == ((0, False, True) if target else (1, True, False)), out


@win
@pytest.mark.parametrize("fail", ["0", "1"])
def test_first_install_ends_with_the_service_result(tmp_path, fail):
    """최초 설치의 끝부분만 떼어 돌린다: 서비스를 시작하지 못했으면 «설치 완료» 라고 하지 않고 1 로 끝난다."""
    text = (ROOT / "install.bat").read_text(encoding="utf-8")
    tail = re.search(r"^:INSTALL_DONE\n.*?^[^\n]*exit /b[^\n]*$", text.replace("\r\n", "\n"), re.S | re.M).group(0)
    bat = tmp_path / "end.bat"
    head = "\n".join(text.replace("\r\n", "\n").split("\n")[:5])      # 코드 페이지를 바꾼 뒤 다시 실행하는 머리줄 (한글이 든 bat 은 이것이 없으면 줄 위치를 잘못 읽는다)
    bat.write_bytes((head + "\nsetlocal enabledelayedexpansion\nset \"LOGFILE=" + str(tmp_path / "l.txt") + "\"\nset \"SVC_FAIL=" + fail + "\"\n"
                     + re.sub(r"(?m)^timeout .*$", "", tail) + "\n").replace("\n", "\r\n").encode("utf-8"))
    r = subprocess.run(["cmd", "/d", "/c", str(bat)], cwd=str(tmp_path), capture_output=True, timeout=60, stdin=subprocess.DEVNULL, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert (r.returncode, "설치 완료." in out, "설치 실패" in out) == (int(fail), fail == "0", fail == "1"), out


def test_every_installer_entry_is_audited_without_leftovers():
    """감사 대상 5개 모두 감싼 뒤 남는 명령이 없다 = 실제 감사가 끝까지 돈다."""
    ns = _audit_ns()
    targets = eval(re.search(r"^TARGETS = (\[.*\])$", AUDIT.read_text(encoding="utf-8"), re.M).group(1))
    left = {t: ns["residual_commands"](ns["transform"]((ROOT / t).read_text(encoding="utf-8", errors="replace")), len(Path(t).parent.parts)) for t in targets}
    assert (len(left), {t: v[:3] for t, v in left.items() if v}) == (5, {})


@win
def test_audit_fails_on_nonzero_exit_and_leaves_no_pass_mark(tmp_path):
    kit, temp = tmp_path / "kit", tmp_path / "temp"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    temp.mkdir()
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes())
    (kit / "install.bat").write_bytes(b"@echo off\r\nexit /b 5\r\n")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "--force"], cwd=str(tmp_path), capture_output=True, timeout=300,
                       env={**os.environ, "TEMP": str(temp), "TMP": str(temp)}, stdin=subprocess.DEVNULL, creationflags=NW)
    assert (r.returncode, b"EXIT_CODE: 5" in r.stdout, (kit / ".claude/state/audit-install-dryrun.stamp").exists()) == (1, True, False), r.stdout[-400:]


def test_setup_exe_service_path_stays_as_it_was():
    """12-29 사용자 지시 «setup.iss 경로 및 보안 완화 금지» — 두 단계 위(사용자 폴더)로 바꾸면 setup.exe 설치에서 원격 접근 서비스가 처음으로 켜진다."""
    s = (ROOT / "setup" / "setup.iss").read_text(encoding="utf-8-sig", errors="replace")
    line = [ln for ln in s.splitlines() if "05-services.bat" in ln and ln.startswith("Filename")]
    assert [re.findall(r'\{userappdata\}[^"]*', ln) for ln in line] == [["{userappdata}\\.."]]


@win
def test_reinstall_replaces_the_running_copy(tmp_path, run_key):
    """앞 실행을 끝내고 하나만 새로 시작 — 이름이 비슷한 다른 스크립트는 건드리지 않는다."""
    d = tmp_path / "사용자 폴더 [1]"
    d.mkdir()
    ps = [shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    for n in ("svc-x.ps1", "svc-x2.ps1"):
        (d / n).write_text("Write-Output UP\n[Console]::Out.Flush()\nStart-Sleep 90\n", encoding="utf-8-sig")
    (d / "svc-x-silent.vbs").write_text("' x", encoding="utf-8")
    old, other = (subprocess.Popen(ps + [str(d / n)], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=NW) for n in ("svc-x.ps1", "svc-x2.ps1"))
    try:
        assert (old.stdout.readline().strip(), other.stdout.readline().strip()) == (b"UP", b"UP")
        rc, out, calls = _svc(tmp_path, run_key, d / "svc-x-silent.vbs")
        assert (rc, len(calls), old.poll() is not None, other.poll(), "previous copy stopped" in out) == (0, 1, True, None, True), out
    finally:
        for p in (old, other):
            p.kill()
            p.wait(30)


@win
def test_a_window_opened_by_the_user_is_left_alone(tmp_path, run_key):
    """사용자가 직접 띄운 창(-NoExit)은 같은 스크립트여도 끝내지 않는다 («사용자 의도 창 종료 금지»)."""
    svc, vbs = tmp_path / "svc-z.ps1", tmp_path / "svc-z-silent.vbs"
    svc.write_text("Write-Output UP\n[Console]::Out.Flush()\nStart-Sleep 90\n", encoding="utf-8-sig")
    vbs.write_text("' x", encoding="utf-8")
    mine = subprocess.Popen([shutil.which("powershell"), "-NoLogo", "-NoProfile", "-NoExit", "-ExecutionPolicy", "Bypass", "-File", str(svc)], stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, creationflags=NW)
    try:
        assert mine.stdout.readline().strip() == b"UP"
        rc, out, calls = _svc(tmp_path, run_key, vbs)
        assert (rc, len(calls), mine.poll()) == (0, 1, None), out
    finally:
        mine.kill()
        mine.wait(30)


@win
@pytest.mark.parametrize("a,b", [("GetCurrent().User.Value", "GetCurrent().User.Value + '9'"), ("$o.CreationDate)", "$o.CreationDate.AddMinutes(-5))")],
                         ids=["다른 사용자", "pid 재사용"])
def test_a_process_that_is_not_ours_is_left_alone(tmp_path, run_key, monkeypatch, a, b):
    """관리자 권한으로 설치해도 다른 사용자의 서비스는 끝내지 않는다 · 조회 뒤 같은 pid 를 얻은 다른 프로그램도 끝내지 않는다."""
    text = HELPER.read_text(encoding="utf-8")
    assert text.count(a) == 1
    copy = tmp_path / "helper.ps1"
    copy.write_text(text.replace(a, b), encoding="utf-8")
    monkeypatch.setitem(globals(), "HELPER", copy)
    svc, vbs = tmp_path / "svc-w.ps1", tmp_path / "svc-w-silent.vbs"
    svc.write_text("Write-Output UP\n[Console]::Out.Flush()\nStart-Sleep 90\n", encoding="utf-8-sig")
    vbs.write_text("' x", encoding="utf-8")
    other = subprocess.Popen([shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(svc)], stdout=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, creationflags=NW)
    try:
        assert other.stdout.readline().strip() == b"UP"
        rc, out, calls = _svc(tmp_path, run_key, vbs)
        assert (rc, len(calls), other.poll(), "previous copy stopped" in out) == (0, 1, None, False), out   # 끝내지 않았으면 끝냈다고 하지 않는다
    finally:
        other.kill()
        other.wait(30)


@win
def test_a_copy_that_cannot_be_opened_is_not_called_ended(tmp_path, run_key, monkeypatch):
    """접근 거부를 «이미 끝남» 으로 보고 하나 더 띄우던 것 — 살아 있으면 새로 시작하지 않고 1 로 알린다."""
    text = HELPER.read_text(encoding="utf-8")
    assert text.count("$null = $q.Handle;") == 1
    copy = tmp_path / "helper.ps1"
    copy.write_text(text.replace("$null = $q.Handle;", "throw 'Access is denied';"), encoding="utf-8")
    monkeypatch.setitem(globals(), "HELPER", copy)
    svc, vbs = tmp_path / "svc-v.ps1", tmp_path / "svc-v-silent.vbs"
    svc.write_text("Write-Output UP\n[Console]::Out.Flush()\nStart-Sleep 90\n", encoding="utf-8-sig")
    vbs.write_text("' x", encoding="utf-8")
    old = subprocess.Popen([shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(svc)], stdout=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, creationflags=NW)
    try:
        assert old.stdout.readline().strip() == b"UP"
        rc, out, calls = _svc(tmp_path, run_key, vbs)
        assert (rc, len(calls), old.poll(), "still running" in out) == (1, 0, None, True), out
    finally:
        old.kill()
        old.wait(30)


@win
def test_running_copy_is_replaced_every_time(tmp_path, run_key):
    """12-29: 방금 끝낸 프로세스를 «아직 실행 중» 으로 보고 새로 시작하지 않던 것 (12회 중 8회) — 연속 6회 모두 새로 시작해야 한다."""
    svc, vbs = tmp_path / "svc-y.ps1", tmp_path / "svc-y-silent.vbs"
    svc.write_text("Write-Output UP\n[Console]::Out.Flush()\nStart-Sleep 90\n", encoding="utf-8-sig")
    vbs.write_text("' x", encoding="utf-8")
    got = []
    for n in range(6):
        old = subprocess.Popen([shutil.which("powershell"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(svc)], stdout=subprocess.PIPE,
                               stdin=subprocess.DEVNULL, creationflags=NW)
        try:
            assert old.stdout.readline().strip() == b"UP"
            got.append(_svc(tmp_path, run_key, vbs)[0])
        finally:
            old.kill()
            old.wait(30)
    assert got == [0] * 6


def test_status_service_restart_uses_quiet_options():
    s = (ROOT / ".claude" / "scripts" / "sync-status-service.ps1").read_text(encoding="utf-8-sig")
    calls = [ln for ln in s.splitlines() if "Start-Process wscript" in ln]
    assert [("//B //NoLogo" in ln) for ln in calls] == [True]


@win
@pytest.mark.parametrize("has_vbs", [True, False])
def test_running_status_service_is_not_stopped_when_it_cannot_be_restarted(tmp_path, has_vbs):
    """시작 파일이 없으면 옛 서비스를 그대로 두고 설치본도 바꾸지 않는다 (바꾸면 다음 실행은 해시가 같아 꺼진 채 남는다)."""
    kit, home = tmp_path / "kit", tmp_path / "home"
    (kit / ".claude" / "logs").mkdir(parents=True)
    (home / ".claude").mkdir(parents=True)
    dst = home / ".claude" / "status-push.ps1"
    (kit / "status-push.ps1").write_text("Start-Sleep 91\n", encoding="utf-8")
    dst.write_text("Start-Sleep 90\n", encoding="utf-8")
    if has_vbs:
        (home / ".claude" / "status-push-silent.vbs").write_text("WScript.Quit 0\n", encoding="ascii")
    old = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(dst)], creationflags=0x08000000, stdin=subprocess.DEVNULL)
    try:
        time.sleep(1)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / ".claude/scripts/sync-status-service.ps1"), "-Kit", str(kit)],
                           env={**os.environ, "USERPROFILE": str(home)}, cwd=str(tmp_path), capture_output=True, timeout=60, creationflags=0x08000000, stdin=subprocess.DEVNULL)
        assert r.returncode == 0
        assert (old.poll() is not None, dst.read_text(encoding="utf-8")) == ((True, "Start-Sleep 91\n") if has_vbs else (False, "Start-Sleep 90\n"))
    finally:
        old.kill()
        old.wait(30)


@win
def test_status_service_restart_is_confirmed_by_the_new_process(tmp_path):
    """새로 뜬 것이 실제로 돌 때만 표식을 지운다 · 표식만 남았고 이미 새것이 돌면 다시 끝내지 않는다 · 바로 끝나는 서비스는 성공이 아니다."""
    psutil = pytest.importorskip("psutil")
    kit, home = tmp_path / "kit", tmp_path / "home"
    (kit / ".claude" / "logs").mkdir(parents=True)
    (home / ".claude").mkdir(parents=True)
    dst, mark = home / ".claude" / "status-push.ps1", home / ".claude" / "status-push.ps1.restart"
    (kit / "status-push.ps1").write_text("Start-Sleep 92\n", encoding="utf-8")
    dst.write_text("Start-Sleep 90\n", encoding="utf-8")
    shutil.copy2(ROOT / "status-push-silent.vbs", home / ".claude" / "status-push-silent.vbs")
    log = kit / ".claude" / "logs" / "status-service-sync.log"

    def sync():
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / ".claude/scripts/sync-status-service.ps1"), "-Kit", str(kit)],
                           env={**os.environ, "USERPROFILE": str(home)}, cwd=str(tmp_path), capture_output=True, timeout=90, creationflags=0x08000000, stdin=subprocess.DEVNULL)
        assert r.returncode == 0
        return log.read_text(encoding="utf-8-sig").splitlines()[-1]

    def running():
        return {p.pid for p in psutil.process_iter(["name", "cmdline"]) if (p.info["name"] or "").lower() == "powershell.exe" and str(dst) in (p.info["cmdline"] or [])}
    old = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(dst)], creationflags=0x08000000, stdin=subprocess.DEVNULL)
    try:
        time.sleep(1)
        line = sync()
        first = running()
        assert (old.poll() is not None, len(first), old.pid in first, mark.exists(), "재시작 True" in line) == (True, 1, False, False, True), line
        mark.write_text("restart", encoding="ascii")
        os.utime(mark, (time.time() - 3600, time.time() - 3600))
        line = sync()
        assert (running(), mark.exists()) == (first, False), line
        (kit / "status-push.ps1").write_text("exit 0\n", encoding="utf-8")
        line = sync()
        assert (mark.exists(), "재시작 False" in line) == (True, True), line
    finally:
        old.kill()
        old.wait(30)
        for pid in running():
            psutil.Process(pid).kill()


@win
@pytest.mark.parametrize("fail", [0, 1])
def test_restart_result_is_not_reported_as_done_when_a_service_failed(tmp_path, fail):
    s = INSTALL.read_text(encoding="utf-8").replace("\r\n", "\n")
    tail = s[s.index('set "RESTART_MSG=재시작 완료."'):]
    tail = tail[:tail.index("exit /b %SVC_FAIL%") + len("exit /b %SVC_FAIL%")].replace("pause >nul", "rem")
    bat = tmp_path / "r.bat"
    bat.write_bytes(("@echo off\nsetlocal enabledelayedexpansion\nset \"SVC_FAIL=%d\"\n%s\n" % (fail, tail)).replace("\n", "\r\n").encode("utf-8"))
    r = subprocess.run(["cmd", "/d", "/c", "chcp 65001 >nul & call " + str(bat)], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=NW)
    assert (r.returncode, "재시작 완료" in r.stdout.decode("utf-8", "replace")) == (fail, not fail), r.stdout


def _audit_kit(tmp_path, body):
    kit, temp = tmp_path / "kit", tmp_path / "temp"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    temp.mkdir()
    script = kit / ".claude" / "scripts" / "audit-install-dryrun.py"
    script.write_bytes(AUDIT.read_bytes().replace(b"    left_over = residual_commands(", b"    left_over = [] and residual_commands("))     # 실행 결과만 본다
    (kit / "install.bat").write_bytes(b"@echo off\r\n" + body + b"\r\nexit /b 0\r\n")

    def go(*args, **env):
        r = subprocess.run([sys.executable, "-X", "utf8", str(script), *args], cwd=str(tmp_path), capture_output=True, timeout=300,
                           env={**os.environ, "TEMP": str(temp), "TMP": str(temp), **env}, stdin=subprocess.DEVNULL, creationflags=NW)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    return kit, go


@win
@pytest.mark.parametrize("body", [
    b"where x >nul 2>&1 || nosuchcmd_zz",
    b"set F=0\r\nwhere x >nul 2>&1 && set F=1\r\nif %F%==0 nosuchcmd_zz",
    b"if 1==1 (\r\n  where x >nul 2>&1 || nosuchcmd_zz\r\n)",
    b"where x >nul 2>&1\r\nif errorlevel 1 goto NOLABEL",
    b"chcp 949 >nul\r\nwhere x >nul 2>&1\r\nif errorlevel 1 goto NOLABEL",
])
def test_missing_tool_branch_errors_are_found(tmp_path, body):
    """12-29: «||»·«&&» 는 감싼 echo 의 성공을 봐서 없음 갈래가 돌지 않았고, 없는 라벨은 종료 코드를 무시해 통과로 적혔다."""
    kit, go = _audit_kit(tmp_path, body)
    rc, out = go("--force")
    assert (rc, "install.bat: OK" in out, "install.bat (도구 없음): OK" in out) == (1, True, False), out[-600:]


@win
def test_unchecked_branch_is_not_success_and_next_run_continues(tmp_path):
    kit, go = _audit_kit(tmp_path, b"where x >nul 2>&1\r\nping -n 3 127.0.0.1 >nul")
    stamp = kit / ".claude/state/audit-install-dryrun.stamp"
    rc, out = go(AUDIT_DRYRUN_BUDGET_SEC="6.5")
    assert (rc, "(도구 없음): 미검사" in out, stamp.exists()) == (1, True, False), out[-600:]
    rc, out = go()
    assert (rc, "install.bat: OK" in out, "(도구 없음): OK" in out, stamp.exists(), stamp.with_suffix(".partial").exists()) == (0, False, True, True, False), out[-600:]
