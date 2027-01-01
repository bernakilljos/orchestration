# -*- coding: utf-8 -*-
"""R375 (12-22): 설치 배치의 «if errorlevel 1» / «if not errorlevel 1» 은 «rc >= 1» 이라 음수 종료 코드(-1 · 0xC0000005 등
충돌한 PowerShell·schtasks·python·git) 를 성공으로 본다.
Microsoft 문서 (https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/if · 2025-10-22 판):
  «errorlevel <number> Specifies a true condition only if the previous program run by Cmd.exe returned an exit code
   equal to or greater than number.»
수정: 외부 프로그램 뒤 판정을 0 과 정확히 비교 (if not "!errorlevel!"=="0" · robocopy 는 음수를 8 이상 실패로).

시험 방식: 모듈 사본(작업본 또는 SETUP_NEG_RC_BASE=<rev> 의 git show 판)에서 해당 명령 줄~다음 문장 직전까지 잘라
그 모듈의 setlocal 줄과 함께 실행한다. 잘린 구간의 외부 명령 줄은 전부 «cmd /d /c exit <rc>» 대역으로 바꾼다
(실제 설치기·schtasks·winget·pip·레지스트리·네트워크 0 · 창 없음).
역검증: SETUP_NEG_RC_BASE=88e5e94c 로 돌리면 음수 rc 시험이 실패해야 한다 (수정 전 판 = 음수를 성공으로 봄).
"""
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows cmd 배치")
BASE = os.environ.get("SETUP_NEG_RC_BASE", "").strip()

# 대역으로 바꿀 외부 명령 (줄 첫 낱말 · call 뒤 낱말 포함)
EXTERNAL = {"robocopy", "reg", "powershell", "winget", "git", "python", "python3", "pip", "npm", "npx", "claude",
            "schtasks", "copy", "wscript","headroom", "cmd", "!python_cmd!", '"%python_path%"', "refreshenv", "timeout", "pause"}
HEAD_RE = re.compile(r"(?i)^\s*setlocal\b.*$", re.M)

# (파일, 명령 줄 고유 문자열, 끝 줄(앞뒤 공백 포함 정확히 같은 줄 · "!" 로 시작하면 그 줄 직전까지), 실패 표지, 성공 표지)
CASES = {
    "01-core robocopy": ("setup/modules/01-core.bat", 'robocopy "%SCRIPT_DIR%.claude" "%TARGET%\\.claude"', "!rem >>> claude-md",
                         "[FAIL] .claude copy failed", "SNIPPET_END"),
    "05-services reg": ("setup/modules/05-services.bat", '-Name "OrchestrationStatusPush"', "!echo [+] Registering remote-agent (auto-start)...",      # 12-28 등록+시작 = _svc-start.ps1 한 줄
                        "[WARN] status-push failed", "status-push registered"),
    "05-services rdp": ("setup/modules/05-services.bat", "fDenyTSConnections", '!if "!SVC_FAIL!"=="1" (',
                        "[WARN] RDP failed", "RDP enabled"),
    "06-prereqs winget": ("setup/modules/06-prereqs.bat", "call winget install Anthropic.ClaudeCode", "    )",
                          "[WARN] Claude Code install failed", "[OK] Claude Code installed"),
    "07-github commit": ("setup/modules/07-github.bat", 'git commit -m "Initial commit from orchestration setup"', "!:DONE",
                         "SNIPPET_END", "[OK] Initial commit done"),
    "09-finalize watchdog": ("setup/modules/09-finalize.bat", 'call "%TARGET%\\.claude\\scripts\\external-watchdog-register.bat"',
                             "  )", "[WARN] Task Scheduler", "Done (1"),
    "09-finalize npm": ("setup/modules/09-finalize.bat", "  call npm install", "!)",
                        "[WARN] npm install failed", "Done"),
    "10-video pip": ("setup/modules/10-video-restore.bat", "!PYTHON_CMD! -m pip --version", "!echo       GPU Check:",
                     "[WARN] pip not found", "[OK] pip available"),
    "10-video clone": ("setup/modules/10-video-restore.bat", "git clone https://github.com/sczhou/CodeFormer.git", "  )",
                       "[WARN] git clone failed", "SNIPPET_END"),
    "11-media demucs": ("setup/modules/11-media-enhance.bat", "!PYTHON_CMD! -m pip install demucs", "!echo [2/4] PDF processing libs...",
                        "[WARN] demucs failed", "[OK] demucs"),
    # 2027-01-01: 종료 코드를 보지 않고 늘 [OK] 를 출력하던 설치 7곳
    "10-video torch": ("setup/modules/10-video-restore.bat", "echo       Installing PyTorch...", "!rem --- CodeFormer clone ---",
                       "[WARN] PyTorch install failed", "[OK] PyTorch installed"),
    "10-video codeformer deps": ("setup/modules/10-video-restore.bat", "echo       [OK] CodeFormer cloned", "!) else (",
                                 "[WARN] CodeFormer dependencies install failed", "[OK] Dependencies installed"),
    "10-video esrgan deps": ("setup/modules/10-video-restore.bat", "!PYTHON_CMD! -m pip install basicsr facexlib gfpgan", "!) else (",
                             "[WARN] Real-ESRGAN dependencies install failed", "[OK] Dependencies installed"),
    "10-video pip backup": ("setup/modules/10-video-restore.bat", "!PYTHON_CMD! -m pip install realesrgan", "!echo.",
                            "[WARN] pip packages install failed", "[OK] pip packages"),
    "11-media audio": ("setup/modules/11-media-enhance.bat", "!PYTHON_CMD! -m pip install noisereduce", "!!PYTHON_CMD! -m pip install demucs >nul 2>&1",
                       "[WARN] pip install failed: noisereduce", "[OK] noisereduce"),
    "11-media pdf": ("setup/modules/11-media-enhance.bat", "!PYTHON_CMD! -m pip install PyMuPDF", "!where tesseract >nul 2>&1",
                     "[WARN] pip install failed: PyMuPDF", "[OK] PyMuPDF"),
    "11-media ppt": ("setup/modules/11-media-enhance.bat", "!PYTHON_CMD! -m pip install python-pptx", "!echo [4/4] Project structure...",
                     "[WARN] pip install failed: python-pptx", "[OK] python-pptx"),
    "14-figma add": ("setup/modules/14-mcp-figma.bat", "call claude mcp add ClaudeTalkToFigma", "!endlocal",
                     "[WARN] MCP registration failed", "[OK] ClaudeTalkToFigma MCP registered"),
    "15-auto-dev schtasks": ("setup/modules/15-auto-dev.bat", 'schtasks /create /tn "%TASK_NAME%"', ")",
                             "[WARN] Task Scheduler registration failed", "SNIPPET_END"),
    "18-daily schtasks": ("setup/modules/18-daily-artifact-refresh.bat", 'schtasks /create /tn "%TASK_NAME%"', ")",
                          "schtasks register FAILED", "SNIPPET_END"),
    "19-webtech schtasks": ("setup/modules/19-webtech-sync.bat", "schtasks /create", ")",
                            "schtasks register FAILED", "SNIPPET_END"),
    "20-defender ps": ("setup/modules/20-defender-test-exclusion.bat", "Start-Process powershell.exe -Verb RunAs", ")",
                       "Defender exclusion not applied", "SNIPPET_END"),
    "install-from-git clone": ("setup/install-from-git.bat", "rem PAT ", "!echo       [OK] Kit cloned to temp",
                               "[ERROR] Clone failed", "SNIPPET_END"),
    "setup pip-core": ("setup/setup.bat", "python -m pip install --quiet playwright pillow matplotlib", "!python -m playwright install chromium",
                       "GOTO_PIP_CORE_DONE", "SNIPPET_END"),
    "install robocopy": ("install.bat", 'robocopy "%SCRIPT_DIR%.claude" "%TARGET%\\.claude"', "!",
                         "[FAIL] .claude copy failed", "SNIPPET_END"),
    "install rdp": ("install.bat", "fDenyTSConnections", ")", "[WARN] RDP", "RDP enabled"),
    "install whisper": ("install.bat", 'python -c "import whisper"', "!  echo [+] edge-tts 설치 중...",
                        "SNIPPET_END", "Whisper 이미 설치됨"),
    "install node": ("install.bat", "call winget install --id OpenJS.NodeJS.LTS", ")",
                     "[WARN] Node.js install failed", "SNIPPET_END"),
    "install claude": ("install.bat", "call winget install Anthropic.ClaudeCode", "!  ) else (",
                       "[WARN] Claude Code install failed", "[OK] Claude Code native installed"),
    # 2027-01-01: 복사·npm·git 결과를 보지 않고 늘 성공을 출력하던 곳
    "install backup robocopy": ("install.bat", 'robocopy "!TARGET!\\.claude" "!TARGET!\\!BNAME!"', "!) else (",
                                "[WARN] Backup incomplete", "      Done"),
    "install commands robocopy": ("install.bat", 'robocopy "!CMD_SRC!"', "!) else (",
                                  "[WARN] Global commands copy failed", "      Done"),
    "install service files": ("install.bat", 'set "SP_COPY_FAIL=0"', ")",
                              "[WARN] status-push / remote-agent file copy failed", "      Copied to"),
    "install npm": ("install.bat", "  call npm install\r\n", "!)", "[WARN] npm install failed", "      Done"),
    "install git remote": ("install.bat", 'git remote add origin "!GH_REPO_URL!"', "!)",
                           "[WARN] git remote add failed", "[OK] Remote:"),
    "01-core backup robocopy": ("setup/modules/01-core.bat", 'robocopy "%TARGET%\\.claude" "%TARGET%\\!BNAME!"', "!) else (",
                                "[WARN] Backup incomplete", "Backed up to"),
    "01-core manifest robocopy": ("setup/modules/01-core.bat", 'robocopy "%SCRIPT_DIR%.claude-plugin"', "!)",
                                  "[WARN] .claude-plugin copy failed", ".claude-plugin/ copied"),
    "03-settings commands robocopy": ("setup/modules/03-settings.bat", 'robocopy "!CMD_SRC!"', "!) else (",
                                      "[WARN] Global commands copy failed", "      Done"),
    "03-settings claude md": ("setup/modules/03-settings.bat", 'copy /Y "!GCLAUDE_SRC!"', "!) else (",
                              "[WARN] Global CLAUDE.md copy failed", "      Done"),
    "08-plugins guide": ("setup/modules/08-plugins.bat", 'copy /Y "%SCRIPT_DIR%docs\\CLAUDE_SETUP_GUIDE.md"', "!    )",
                         "[WARN] Setup guide copy failed", "Setup guide copied"),
    "15-auto-dev wrapper": ("setup/modules/15-auto-dev.bat", 'copy /Y "%WRAPPER_SRC%"', "!) else (",
                            "[WARN] auto-dev-wrapper.bat copy failed", "      Copied to"),
    "04-commands wrapper": ("setup/modules/04-commands.bat", 'copy /Y "%TARGET%\\.claude\\scripts\\%%F.bat"', "    )",   # 옛 파일이 남아 있으면 성공으로 보던 곳
                            "[WARN] %F.bat copy failed", "%F.bat installed"),
    "install wrapper": ("install.bat", 'copy /Y "%TARGET%\\.claude\\scripts\\%%F.bat"', "    )",
                        "[WARN] %F.bat copy failed", "[OK] %F.bat"),
    "01-core deploy config": ("setup/modules/01-core.bat", 'copy /Y "%TARGET%\\.claude\\deploy-config.env.example"', "!  )",
                              "[WARN] deploy-config.env copy failed", "deploy-config.env created"),
    "01-core env": ("setup/modules/01-core.bat", 'copy /Y "%TARGET%\\.env.example"', "!  )",
                    "[WARN] .env copy failed", ".env created from .env.example"),
    "install deploy config": ("install.bat", 'copy /Y "%TARGET%\\.claude\\deploy-config.env.example"', "!  ) else (",
                              "[WARN] deploy-config.env copy failed", "deploy-config.env created"),
    "install guide": ("install.bat", 'copy /Y "%SCRIPT_DIR%docs\\CLAUDE_SETUP_GUIDE.md"', "!)",
                      "[WARN] Setup guide copy failed", "CLAUDE_SETUP_GUIDE.md ->"),
    "install restart files": ("install.bat", "echo [1/3] Copying latest scripts...", "!rem --- 기존 프로세스 종료 ---",
                              "[WARN] status-push / remote-agent file copy failed", "      Done"),
    "05-services files": ("setup/modules/05-services.bat", "for %%F in (status-push.ps1", "!rem Register project path",
                          "[WARN] status-push / remote-agent file copy failed", "      Files copied to"),
    "03-settings profile": ("setup/modules/03-settings.bat", "$PROFILE.CurrentUserAllHosts", "!rem --- 글로벌 커맨드 설치 (godmode, devil, 10x 등 13개) ---",
                             "[WARN] PowerShell profile not updated", "      Done"),
    "03-settings project json": ("setup/modules/03-settings.bat", "$f=$env:TARGET + ", "!)",
                                 "[WARN] Project settings.json not updated", "      Done"),
    "03-settings vscode json": ("setup/modules/03-settings.bat", "$dst='!VSC_DST!'", "!  ) else (",
                                "[WARN] .vscode/settings.json not updated", "      Done"),
    "09-finalize llm json": ("setup/modules/09-finalize.bat", "$cfg.local_llm.type", "!  )",
                             "[WARN] orca-workers-config.json not updated", "[OK] orca-workers-config.json"),
    "install project json": ("install.bat", "$f='%~dp0.claude\\settings.json'", "!)",
                             "[WARN] Project settings.json not updated", "      Done"),
}


def _source(rel: str) -> str:
    if BASE:
        b = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE}:{rel}"], capture_output=True, check=True).stdout
    else:
        b = (ROOT / rel).read_bytes()
    s = b.decode("utf-8")
    return s.lstrip("\ufeff") if "\r\n" in s else s.replace("\n", "\r\n")


def _stub_line(line: str, rc: int) -> str:
    body = line.lstrip()
    ind = line[: len(line) - len(body)]
    words = body.split()
    if not words:
        return line
    first = words[0].lower()
    if first == "call" and len(words) > 1:
        first = words[1].lower().strip('"')
        if first.endswith(".bat") or "\\" in first or first.startswith("%"):
            first = "cmd"                                           # call 다른 배치 = 외부 실행으로 대역
    if first.startswith("for") and any(t in body.lower() for t in ("powershell", "git ", "python")):
        return ind + "rem stubbed-for"
    if first in EXTERNAL or first.rstrip("^") in EXTERNAL:
        keep = re.search(r'(?i)\|\|\s*set\s+"\w+=\w+"\s*$', body)          # «|| set 실패표시» 는 판정의 일부라 남긴다
        return ind + f"cmd /d /c exit {rc}" + (" " + keep.group(0) if keep else "")
    return line


def _snippet(rel: str, start: str, end: str, rc: int) -> str:
    src = _source(rel)
    k = src.index(start)
    i = src.rfind("\r\n", 0, k) + 2                                  # 명령 줄 처음
    rest = src[i:].split("\r\n")
    excl, want = end.startswith("!"), end[1:] if end.startswith("!") else end
    stop = next(n for n, ln in enumerate(rest) if n > 0 and ln.rstrip() == want)
    lines = rest[: stop if excl else stop + 1]
    out, skip_cont = [], False
    for ln in lines:
        if skip_cont:                                                # ^ 이어진 줄은 대역 명령에 흡수
            skip_cont = ln.rstrip().endswith("^")
            continue
        new = _stub_line(ln, rc)
        if new != ln and ln.rstrip().endswith("^"):
            skip_cont = True
        out.append(new)
    gotos = sorted({g.strip(":") for g in re.findall(r"(?i)\b(?:goto\s+|call\s+:)(:?\w+)", "\r\n".join(out))})
    head = HEAD_RE.search(src)
    parts = ["@echo off", "chcp 65001 >nul", head.group(0).strip() if head else "setlocal", *out,
             "echo SNIPPET_END", "exit /b 0"]
    for g in gotos:
        if re.search(rf"(?im)^:{g}\s*$", "\r\n".join(out)):
            continue                                                 # 구간 안 라벨은 그대로
        parts += [f":{g}", f"echo GOTO_{g}", "exit /b 0"]
    return "\r\n".join(parts) + "\r\n"


def _run(tmp: Path, name: str, rc: int):
    rel, start, end, _, _ = CASES[name]
    bat = tmp / "snippet.bat"
    bat.write_bytes(_snippet(rel, start, end, rc).encode("utf-8"))
    real = re.compile(r"(?im)(?:^|(?<!\^)[(&|])\s*(?:call\s+)?(robocopy|reg|powershell|winget|git|python3?|pip|npm|npx|claude|schtasks|"
                      r"wscript|headroom|!python_cmd!)(?:\.exe)?\s")
    hit = real.search(bat.read_text(encoding="utf-8"))
    assert not hit, (name, hit and hit.group(0))                     # 실제 외부 명령이 명령 자리에 하나라도 남으면 실행하지 않는다
    (tmp / "npm").mkdir()
    (tmp / "npm" / "%F.bat").write_text("rem old\n", encoding="utf-8")   # 지난 설치가 남긴 파일 (반복문 밖이라 %%F = 글자 %F)
    for f in ("status-push.ps1", "status-push-silent.vbs", "remote-agent.ps1", "remote-agent-silent.vbs"):
        (tmp / f).write_text("", encoding="utf-8")
    env = {**os.environ, "USERPROFILE": str(tmp), "TEMP": str(tmp), "TMP": str(tmp), "APPDATA": str(tmp),
           "REAL_USERPROFILE": str(tmp), "SCRIPT_DIR": f"{tmp}\\"}
    r = subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL, creationflags=NW, cwd=str(tmp))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def _is_failure(name: str, rc: int, out: str) -> bool:
    _, _, _, fail, ok = CASES[name]
    if fail == "SNIPPET_END":                                         # 실패 가지가 없는 곳 = 성공 표지가 없어야 실패로 다룬 것
        return ok not in out
    return fail in out or (rc != 0 and ok not in out)


@windows
@pytest.mark.parametrize("child_rc", [-1, -1073741819])
@pytest.mark.parametrize("name", sorted(CASES))
def test_negative_rc_is_reported_as_failure(tmp_path, name, child_rc):
    rc, out = _run(tmp_path, name, child_rc)
    assert "unexpected" not in out and "예상되지" not in out, out    # 구문 오류 없음
    assert _is_failure(name, rc, out), (name, child_rc, rc, out)


@windows
@pytest.mark.parametrize("name", sorted(CASES))
def test_positive_rc_still_failure_and_zero_still_success(tmp_path, name):
    bad = 8 if "robocopy" in name else 1                            # robocopy 1~7 = 성공 (복사함 등) · 8 이상 실패
    rc, out = _run(tmp_path, name, bad)
    assert _is_failure(name, rc, out), ("rc+", name, rc, out)
    (tmp_path / "z").mkdir()
    rc, out = _run(tmp_path / "z", name, 0)
    _, _, _, fail, ok = CASES[name]
    assert ok in out and (fail == "SNIPPET_END" or fail not in out), ("rc0", name, rc, out)


# ── 2027-01-01: 설정 JSON 을 고치는 PowerShell 줄 — 실제 줄을 임시 폴더에서 실행 (한글 값 보존 · 못 읽는 파일은 그대로) ──
JSON_LINES = {                                                       # (파일, 줄 고유 문자열, 고치는 파일)
    "03-settings account": ("setup/modules/03-settings.bat", "'statusLine'", ".claude/settings.json"),
    "03-settings project": ("setup/modules/03-settings.bat", "$f=$env:TARGET + ", ".claude/settings.json"),
    "03-settings vscode": ("setup/modules/03-settings.bat", "$dst='!VSC_DST!'", ".vscode/settings.json"),
    "09-finalize llm": ("setup/modules/09-finalize.bat", "$cfg.local_llm.type", ".claude/orca-workers-config.json"),
    "install account": ("install.bat", "'autoUpdatesChannel'", ".claude/settings.json"),
    "install project": ("install.bat", "$f='%~dp0.claude\\settings.json'", ".claude/settings.json"),
}


def _run_json_line(tmp: Path, name: str, body: str) -> bytes:
    rel, key, target = JSON_LINES[name]
    line = next(x.strip() for x in _source(rel).split("\r\n") if key in x and x.strip().startswith("powershell"))
    dst = tmp / target
    dst.parent.mkdir(parents=True)
    dst.write_bytes(body.encode("utf-8"))
    (tmp / "vs.json").write_text('{"python.defaultInterpreterPath": "__PYTHON_PATH__"}', encoding="utf-8")
    bat = tmp / "line.bat"
    bat.write_bytes("\r\n".join([
        "@echo off", "chcp 65001 >nul", "setlocal enabledelayedexpansion", f'set "REAL_USERPROFILE={tmp}"', "set LOCAL_LLM_TYPE=ollama",
        f'set "VSC_SRC={tmp / "vs.json"}"', f'set "VSC_DST={dst}"', line.replace("%~dp0", f"{tmp}\\"), ""]).encode("utf-8"))
    env = {**os.environ, "TARGET": str(tmp), "USERPROFILE": str(tmp)}
    env.pop("CLAUDE_CONFIG_DIR", None)                               # 실제 계정 설정에 쓰지 않는다
    subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, env=env, timeout=60, check=False,
                   stdin=subprocess.DEVNULL, creationflags=NW, cwd=str(tmp))
    return dst.read_bytes()


@windows
@pytest.mark.parametrize("name", sorted(JSON_LINES))
def test_settings_json_keeps_korean_values(tmp_path, name):
    body = '{"note": "한글 설명", "permissions": {}, "local_llm": {"type": null}}'
    got = _run_json_line(tmp_path, name, body)
    assert got != body.encode("utf-8")                               # 줄이 실제로 실행돼 값을 고쳤다
    assert json.loads(got.decode("utf-8-sig"))["note"] == "한글 설명"


@windows
@pytest.mark.parametrize("name", sorted(set(JSON_LINES) - {"03-settings vscode"}))   # vscode 는 .bak 을 남기고 새로 쓰는 것이 계약
def test_unreadable_settings_json_is_left_unchanged(tmp_path, name):
    body = '{"note": "a", // comment\n "permissions": {}}'
    assert _run_json_line(tmp_path, name, body) == body.encode("utf-8")


# ── 남은 «if [not] errorlevel» 은 0/1/2 만 돌려주는 내부·검색 명령 뒤에만 (19-orca-10min-loop 는 별도 분기에서 수정) ──
LOW_RISK = {"where", "findstr", "choice", "pushd", "copy", "start"}
FILES = sorted([*(ROOT / "setup" / "modules").glob("*.bat"), *(ROOT / "setup").glob("*.bat"), ROOT / "install.bat"])


def test_remaining_errorlevel_sites_follow_low_risk_commands_only():
    if BASE:
        pytest.skip("정적 검사는 작업본만")
    bad = []
    for f in FILES:
        if f.name == "19-orca-10min-loop.bat":
            continue
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        for n, ln in enumerate(lines):
            if not re.match(r"(?i)^\s*if\s+(not\s+)?errorlevel\s+\d", ln):
                continue
            k = n - 1
            while k >= 0 and (not lines[k].strip() or lines[k].strip().lower().startswith("rem")):
                k -= 1
            prev = lines[k].strip() if k >= 0 else ""
            if re.match(r"(?i)^if\s+(not\s+)?errorlevel", prev):      # 연속 choice 판정 (if errorlevel 2 / if errorlevel 1)
                continue
            last = prev.split("|")[-1].strip().split()               # 파이프면 마지막 명령의 rc
            first = (last[0].lower() if last else "")
            if first == "call" and len(last) > 1:
                first = last[1].lower()
            if first == "robocopy" and re.match(r"(?i)^\s*if\s+errorlevel\s+8\b", ln) and any(
                    re.match(r"(?i)^\s*if\s+!errorlevel!\s+LSS\s+0\b", x) for x in lines[n + 1:n + 8]):
                continue                                             # rc>=8 블록 뒤 음수 판정 블록이 따로 있음
            if first not in LOW_RISK:
                bad.append(f"{f.relative_to(ROOT)}:{n + 1}: {prev[:80]}")
    assert not bad, "\n".join(bad)


@windows
def test_step16_does_not_reinstall_removed_tools(tmp_path):
    """2026-10-12 에 지우고 다시 설치하지 않기로 한 두 도구를 새 설치가 다시 깔던 것 (2027-01-01) — 대역 명령만 실행한다."""
    mod = next((ROOT / "setup/modules").glob("16-*"))
    if BASE:
        old = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE}:setup/modules/{mod.name}"], capture_output=True, check=True).stdout
        mod = tmp_path / mod.name
        mod.write_bytes(old.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    stub, log = tmp_path / "bin", tmp_path / "calls.txt"
    stub.mkdir()
    for n in ("python", "npx", "headroom"):
        (stub / f"{n}.cmd").write_text(f'@echo {n} %*>>"{log}"\r\n@exit /b 1\r\n', encoding="ascii")
    env = {**os.environ, "PATH": f"{stub};{os.environ['SystemRoot']}\\System32", "USERPROFILE": str(tmp_path)}
    r = subprocess.run(["cmd", "/d", "/c", str(mod), str(tmp_path)], capture_output=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL, check=False, creationflags=NW, cwd=str(tmp_path))
    calls = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    assert "--skill task-observer" in calls, (calls, r.stdout)            # 유지하기로 한 스킬은 그대로 설치를 시도한다
    assert "headroom" not in calls and "claude-mem" not in calls, calls
    assert "[warn] task-observer install failed" in r.stdout.decode("utf-8", "replace")


@windows
@pytest.mark.parametrize("locked", ["none", "target", "appdata"])
def test_step04_reports_line_ending_rewrite_failure(tmp_path, locked):
    """읽기 전용 .bat 의 줄바꿈 정리에 실패해도 Done 을 출력하던 것 (2027-01-01) — 임시 폴더에서 모듈을 그대로 실행한다."""
    mod = tmp_path / "04-commands.bat"
    src = (subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE}:setup/modules/04-commands.bat"], capture_output=True, check=True).stdout
           if BASE else (ROOT / "setup/modules/04-commands.bat").read_bytes())
    mod.write_bytes(src.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    target, npm = tmp_path / "t", tmp_path / "app" / "npm"
    files = {"target": target / ".claude" / "scripts" / "x.bat", "appdata": npm / "codex-a.bat"}   # 원본이 없는 이름이라 복사 단계는 건너뛴다
    for f in files.values():
        f.parent.mkdir(parents=True)
        f.write_bytes(b"@echo off\n")
    if locked in files:
        files[locked].chmod(stat.S_IREAD)
    env = {**os.environ, "APPDATA": str(tmp_path / "app")}
    try:
        r = subprocess.run(["cmd", "/d", "/c", str(mod), str(target)], capture_output=True, env=env, timeout=120,
                           stdin=subprocess.DEVNULL, check=False, creationflags=NW, cwd=str(tmp_path))
        got = {k: f.read_bytes() for k, f in files.items()}
    finally:
        for f in files.values():
            f.chmod(stat.S_IREAD | stat.S_IWRITE)
    out = r.stdout.decode("utf-8", "replace")
    assert got == {k: b"@echo off\n" if k == locked else b"@echo off\r\n" for k in files}, out   # 나머지 파일은 그대로 정리된다
    assert ("[WARN] some .bat" in out, "Done" in out) == (locked != "none", locked == "none"), out
