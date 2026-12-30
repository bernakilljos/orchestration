"""12-29 결함 점검 영역 6: 창 예방 훅이 Bash 도구만 봐서 PowerShell 도구의 Start-Process 는 검사 없이 창을 띄웠다."""
import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path.insert(0, str(HOOKS / "prompt"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


V = _load("bvw_ps", HOOKS / "tool" / "block_visible_windows.py")
OPENS = [
    "Start-Process notepad.exe", "start python run.py", "saps cmd", "$p = Start-Process python -ArgumentList 'run.py' -PassThru", "if ($x) { Start-Process a.exe }",
    "Start-Process `\n  python `\n  -ArgumentList run.py", "cmd /k dir", "cmd /c start python run.py", "powershell -Command \"Start-Process a.exe\"", "Get-Date; Start-Process a.exe",
    "Write-Output '-WindowStyle Hidden'; Start-Process b.exe", "& { Start-Process a.exe }",
    "powershell -NoProfile \"Start-Process a.exe\"", "iex 'Start-Process a.exe'", "$x = @(Start-Process a.exe -PassThru)", "Start-Process a.exe -ArgumentList '-WindowStyle Hidden'",
    "Write-Host it`'s; Start-Process a.exe; Write-Host 'x'", "powershell -NoProfile -ExecutionPolicy Bypass -Command Start-Process a.exe",
    "cmd /c \"cd /d C:\\app && start python run.py\"", "cmd /c \"echo go & start notepad\"", "Invoke-Item C:/a.txt", "ii run.bat", "Start-Process -NoNewWindow:$false notepad", "$p[0] = Start-Process a.exe -PassThru"]
QUIET = [
    "Start-Process python -WindowStyle Hidden", "Start-Process python -NoNewWindow -Wait", "Start-Process -W Hidden python", "Start-Process python -WindowStyle 'Hidden'",
    "$a = @{ FilePath = 'x'; WindowStyle = 'Hidden' }\nStart-Process @a", "cmd /c start \"\" /b python run.py", "cmd /c dir", "Get-Help Start-Process", "Select-String 'Start-Process' a.ps1",
    "Write-Output 'Start-Process a.exe'", "# Start-Process a.exe\nGet-Date", "git commit -m 'fix Start-Process'", "$t = @'\nStart-Process a.exe\n'@\n$t.Length", "npm start", "Start-Sleep 1", "Get-Content cmd.txt",
    "Write-Host it`'s; Write-Host 'Start-Process a.exe'", "powershell -NoProfile \"Get-Date\"", "iex 'Get-Date'", "'a.bat'", "@('run.bat') | ForEach-Object { Get-Content $_ }", "Start-Process a.exe -ArgumentList '/x y' -WindowStyle Hidden",
    "@{ start = 1; cmd = 'x' }", "$h = @{\n start = 'x'\n}", "cmd /c \"cd /d C:\\app && start /b python run.py\"", "cmd /c \"echo a & dir\""]
SCRIPTS = [
    ("a.bat", "@echo off\r\nstart \"srv\" cmd /k python run.py\r\n", True), ("b.bat", "@echo off\r\nstart \"\" /b python run.py\r\n", False),
    ("c.ps1", "Start-Process python `\r\n  -WindowStyle Hidden\r\n", False), ("d.ps1", "Get-Date\r\nStart-Process python\r\n", True),
    ("e.ps1", "Get-Date\r\nstart notepad\r\n", True), ("f.ps1", "$start = 1\r\n$h = @{\r\n start = 2\r\n}\r\nnpm start\r\n", False)]


def _rc(cmd, tool="PowerShell"):
    r = V.run(types.SimpleNamespace(raw=json.dumps({"tool_name": tool, "tool_input": {"command": cmd}})))
    return r.rc if r else 0


def test_dispatcher_sends_powershell_to_this_hook():
    row = next(h for h in _load("td_ps", HOOKS / "tool-dispatch.py").TABLE["pre"] if h[0] == "block-visible-windows")
    assert re.fullmatch(row[2], "PowerShell") and re.fullmatch(row[2], "Bash")


@pytest.mark.parametrize("cmd", OPENS)
def test_opening_a_window_is_blocked(cmd):
    assert _rc(cmd) == 2


@pytest.mark.parametrize("cmd", QUIET)
def test_hidden_or_mentioned_is_allowed(cmd):
    assert _rc(cmd) == 0


@pytest.mark.parametrize("name,body,bad", SCRIPTS)
def test_script_content_matters_only_when_it_runs(tmp_path, name, body, bad):
    f = tmp_path / name
    f.write_bytes(body.encode())
    p = f.as_posix()
    via = f"cmd /c \"{p}\"" if name.endswith(".bat") else f"powershell -NoProfile -File \"{p}\""
    more = [f"Start-Process '{p}' -WindowStyle Hidden", f"Start-Process cmd -ArgumentList '/c {p}' -WindowStyle Hidden"] if name.endswith(".bat") else [f"powershell -NoProfile {p}", f"pwsh -ExecutionPolicy Bypass {p}"]
    here = f"cd '{tmp_path.as_posix()}'; "
    for run in (f"& '{p}'", f". '{p}'", here + f".\\{name}", here + f"./{name}", here + f"& .\\{name}", via, *more):
        assert _rc(run) == (2 if bad else 0), run
    for read in (f"Get-Content '{p}'", f"Select-String start {p}", f"Test-Path '{p}'"):
        assert _rc(read) == 0, read


def test_cmd_runs_each_part_and_cd_accumulates(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "run.bat").write_text("start \"srv\" cmd /k python run.py\n", encoding="utf-8")
    d = tmp_path.as_posix()
    for run in (f'cmd /c "{d}/sub/run.bat --port 1"', f'cmd /c "cd /d {d}/sub && run.bat"', f'cmd /c "cd /d {d} && cd sub && call run.bat"', f"cd '{d}'; cd sub; .\\run.bat"):
        assert _rc(run) == 2, run
    for read in (f'cmd /c "type {d}/sub/run.bat"', f"cd '{d}'; .\\run.bat"):
        assert _rc(read) == 0, read


def test_path_with_a_space_and_list_arguments(tmp_path):
    d = tmp_path / "a b"
    d.mkdir()
    (d / "run.ps1").write_text("Start-Process python\n")
    (d / "run.bat").write_text("start python\n")
    p, b = (d / "run.ps1").as_posix(), (d / "run.bat").as_posix()
    here = f"cd '{d.as_posix()}'; "
    for c in (f'powershell -NoProfile "& \'{p}\'"', here + 'powershell "Start-Process notepad; .\\run.ps1"', here + 'powershell -NoProfile "Get-Date; .\\run.ps1"', "iex @'\nStart-Process notepad\n'@",
              f'powershell -NoProfile -File "{p}"', f"cd '{tmp_path.as_posix()}'; pwsh -ExecutionPolicy Bypass -File '.\\a b\\run.ps1'", f'pwsh "{p}"', f"powershell -Command \"& '{p}'\"",
              here + "powershell -v 2 -File run.bat", here + "Start-Process cmd -ArgumentList '/c','run.bat' -WindowStyle Hidden", f"& '{b}'"):
        assert _rc(c) == 2, c
    assert _rc(here + "@('run.bat') | ForEach-Object { Get-Content $_ }") == 0


def test_bash_judgement_is_unchanged():
    assert _rc("cmd /k dir", "Bash") == 2 and _rc("grep Start-Process a.ps1", "Bash") == 0
    assert _rc("$env:X = 'ALLOW_VISIBLE_WINDOW=1'; Start-Process a.exe") == 0      # 사용자가 창을 원할 때의 기존 표식
