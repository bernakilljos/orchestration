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
