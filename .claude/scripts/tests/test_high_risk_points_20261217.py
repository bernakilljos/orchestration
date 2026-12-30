# -*- coding: utf-8 -*-
"""a3137f0e — «시험 없음» 이던 고위험 지점의 표적 격리 시험 (판정 5ec74d3b 3항).

실제 설치·전송·게시·레지스트리·프로세스 종료는 일어나지 않는다: 임시 폴더 · 로컬 서버 · 가짜 명령만 쓰고,
바꿔치기 뒤에도 실제 명령이 남아 있으면 실행하지 않는다. 지점별 연결표 = .ai-collab/evidence/R375/a3137f0e_high_risk_map_20261217.md
"""
import http.server
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NW = 0x08000000 if os.name == "nt" else 0
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows 설치 모듈 전용")


def _bash():
    git = shutil.which("git")
    if sys.platform != "win32":
        return shutil.which("bash")
    return next((str(d / "bin/bash.exe") for d in Path(git).resolve().parents if (d / "bin/bash.exe").exists()), None) if git else None


BASH = _bash()
needs_bash = pytest.mark.skipif(not BASH, reason="bash 없음")


def _sh(script, *args, env=None, cwd=None):
    r = subprocess.run([BASH, str(script), *args], env={**os.environ, **(env or {})}, cwd=cwd, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=120, creationflags=NW)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def _need(p):
    if not p.is_file():
        pytest.skip(f"{p.name} 없음 (kit 밖 대상 · setup/·일부 plugins 는 전파되지 않음)")
    return p


def _copy_lf(src, dst):
    _need(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    return dst


# ── 외부 주소로 전송 (3지점) ─────────────────────────────────────────────────────
@pytest.fixture
def server():
    class H(http.server.BaseHTTPRequestHandler):
        code, body, got = 200, b"ok", []

        def do_POST(self):
            H.got.append(json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)).decode("utf-8")))
            self.do_GET()

        def do_GET(self):
            self.send_response(H.code)
            self.end_headers()
            self.wfile.write(H.body)

        def log_message(self, *a):
            pass
    H.got = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    H.url = f"http://127.0.0.1:{srv.server_port}/hook"
    yield H
    srv.shutdown()
    srv.server_close()


_NOPROXY = {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}


@needs_bash
@pytest.mark.parametrize("code,left", [(200, 0), (500, 1), (400, 1)])
def test_outbox_keeps_queue_until_server_accepts(tmp_path, server, code, left):
    server.code = code
    (tmp_path / "plugins").mkdir()
    hook = _copy_lf(ROOT / "plugins/exec_session_guard/hooks/outbox-write.sh", tmp_path / "h.sh")
    rc, out = _sh(hook, "PostToolUseFailure", env={"CLAUDE_PROJECT_DIR": str(tmp_path), "SLACK_WEBHOOK_URL": server.url, **_NOPROXY})
    assert rc == 0 and len(server.got) == 1, out
    assert server.got[0]["attachments"][0]["title"].startswith("작업 실패")          # 한글이 UTF-8 그대로 도착
    assert len(list((tmp_path / ".claude/state/slack-outbox").glob("*.json"))) == left


@needs_bash
def test_outbox_without_webhook_only_queues(tmp_path, server):
    (tmp_path / "plugins").mkdir()
    hook = _copy_lf(ROOT / "plugins/exec_session_guard/hooks/outbox-write.sh", tmp_path / "h.sh")
    _sh(hook, "PostToolUseFailure", env={"CLAUDE_PROJECT_DIR": str(tmp_path), "SLACK_WEBHOOK_URL": ""})
    assert server.got == [] and len(list((tmp_path / ".claude/state/slack-outbox").glob("*.json"))) == 1


@needs_bash
@pytest.mark.parametrize("code,word,kind", [(200, "[NOTIFY] ", "both"), (500, "[NOTIFY-FAIL]", "both"), (200, "[NOTIFY-SKIP]", "none")])
def test_notify_reports_real_result(tmp_path, server, code, word, kind):
    server.code = code
    hook = _copy_lf(ROOT / "plugins/exec_orch/hooks/hook-06-notify.sh", tmp_path / "n.sh")
    env = {"NOTIFY_TYPE": kind, "NOTIFY_MENTION": "", "SLACK_WEBHOOK_URL": server.url, "TEAMS_WEBHOOK_URL": server.url, **_NOPROXY}
    runner = tmp_path / "r.sh"                           # 한글 인자는 파일로 (시험 실행기의 인자 변환과 무관하게)
    runner.write_bytes(f'bash "{hook.as_posix()}" danger "한글 메시지" "{tmp_path.as_posix()}"\n'.encode("utf-8"))
    rc, out = _sh(runner, env=env, cwd=tmp_path)
    assert rc == 0 and out.count(word) == (2 if kind == "both" else 1), out
    assert len(server.got) == (2 if kind == "both" else 0) and all("한글 메시지" in json.dumps(g, ensure_ascii=False) for g in server.got)


@windows_only
@pytest.mark.parametrize("code,ok", [(200, 2), (500, 0)])
def test_notify_bat_reports_real_result(tmp_path, server, code, ok):
    server.code = code
    _need(ROOT / ".claude/scripts/notify.bat")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/deploy-config.env").write_text(
        f"NOTIFY_TYPE=both\nSLACK_WEBHOOK_URL={server.url}\nTEAMS_WEBHOOK_URL={server.url}\n")
    r = subprocess.run(["cmd", "/d", "/c", str(ROOT / ".claude/scripts/notify.bat"), "danger", "message"], cwd=tmp_path,
                       env={**os.environ, **_NOPROXY}, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=NW)
    out = r.stdout.decode("utf-8", "replace")
    assert out.count("[OK]") == ok and out.count("[FAIL]") == 2 - ok, out


# ── 원격 저장소에 게시 (1지점) ───────────────────────────────────────────────────
def _git(cwd, *a):
    r = subprocess.run(["git", "-c", "core.autocrlf=false", *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8", creationflags=NW)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _trends(tmp_path, server):
    repo, bare, fake = tmp_path / "repo", tmp_path / "bare.git", tmp_path / "bin"
    fake.mkdir()
    (fake / "gh").write_bytes(b'#!/usr/bin/env bash\necho "$@" >> "$GHLOG"\n')
    os.chmod(fake / "gh", 0o755)
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("core.hooksPath", str(tmp_path / "nohooks"))):
        _git(repo, "config", k, v)
    (repo / "work.py").write_text("v1\n", encoding="utf-8")
    sc = _copy_lf(ROOT / ".claude/scripts/external-trends-sync.sh", repo / ".claude/scripts/external-trends-sync.sh")
    sc.write_text(re.sub(r'\]="https?://[^"]+"', f']="{server.url}"', sc.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-q", "origin", "main")
    sd = repo / ".claude/state/external-trends"
    sd.mkdir(parents=True)
    (sd / "hn-prompt-engineering.sha").write_text("old\n")
    (repo / "local.py").write_text("아직 올리지 않은 커밋\n", encoding="utf-8")
    _git(repo, "add", "local.py")
    _git(repo, "commit", "-qm", "local only")
    (repo / "work.py").write_text("스테이징한 미완성\n", encoding="utf-8")
    _git(repo, "add", "work.py")
    env = {"CLAUDE_PROJECT_DIR": str(repo), "PATH": str(fake) + os.pathsep + os.environ["PATH"], "GHLOG": str(tmp_path / "gh.log"), **_NOPROXY}
    rc, out = _sh(sc, env=env, cwd=repo)
    assert rc == 0, out
    heads = _git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    return repo, bare, heads


@needs_bash
def test_trends_publishes_only_its_own_files(tmp_path, server):
    server.body = b"new body"
    repo, bare, heads = _trends(tmp_path, server)
    auto = [h for h in heads if h.startswith("auto/")]
    assert len(auto) == 1 and "--head " + auto[0] in (tmp_path / "gh.log").read_text(encoding="utf-8")
    sent = _git(bare, "diff", "--name-only", "main", auto[0]).split()
    assert sent and all(x.startswith((".claude/tasks/", ".claude/state/external-trends/")) for x in sent), sent
    # 사용자의 가지·스테이징·파일 내용·아직 안 올린 커밋은 그대로
    assert _git(repo, "branch", "--show-current").strip() == "main"
    assert _git(repo, "diff", "--cached", "--name-only").split() == ["work.py"]
    assert (repo / "work.py").read_text(encoding="utf-8") == "스테이징한 미완성\n"
    assert _git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


@needs_bash
def test_trends_error_page_is_not_a_change(tmp_path, server):
    server.code, server.body = 500, b"error page"
    _, _, heads = _trends(tmp_path, server)
    assert heads == ["main"] and not (tmp_path / "gh.log").exists()


# ── 설치 모듈: 설치·레지스트리·프로세스 종료·AI 도구 설정 (가짜 명령) ─────────────────────
STUB = r"""@echo off
>>"%FAKE_LOG%" echo %*
if "%FAKE_FAIL%"=="1" exit /b 1
echo %* | findstr /r /c:"^winget install" /c:"^npm install -g" >nul || exit /b 0
for %%K in (codex gemini claude cloudflared tesseract) do (echo %* | findstr /i "%%K" >nul && type nul > "%FAKE_BIN%\%%K.bat")
exit /b 0
"""
_REAL = r"winget|reg|taskkill|start|timeout|choice|refreshenv|npm"


def _module(tmp, rel, have=(), fail=False, args=(), home=None):
    """모듈 사본에서 바깥에 영향을 주는 명령을 모두 대역으로 바꿔 실행 → (출력, 부른 명령 목록)."""
    fb, log, home = tmp / "bin", tmp / "calls.log", home or tmp / "home"
    fb.mkdir(exist_ok=True)
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    stub = tmp / "stub.bat"
    stub.write_bytes(STUB.replace("\n", "\r\n").encode())
    for n in have:
        # claude·npm 은 npm 설치본과 같은 «.cmd» 모양 — call 없이 부르면 부른 쪽 배치가 거기서 끝난다
        (fb / f"{n}.cmd").write_bytes(b'@echo off\r\ncall "%FAKE_STUB%" ' + n.encode() + b" %*\r\nexit /b %errorlevel%\r\n")
    s = _need(ROOT / rel).read_bytes().decode("utf-8").replace("\r\n", "\n")
    # 12-28 fc9d6559: 자동 시작 등록+시작 = 이 도우미 한 줄 → 대역이 받은 이름·경로를 기록
    s = re.sub(r'(?im)^(\s*)powershell\b.*_svc-start\.ps1"(.*)$', lambda m: f'{m[1]}call "{stub}" svc-start{m[2]}', s)
    s = re.sub(r"(?im)^(\s*)powershell\b.*$", r"\1ver >nul", s)
    s = re.sub(rf"(?im)^(\s*)(?:call\s+)?({_REAL})(?=\s)", lambda m: f'{m[1]}call "{stub}" {m[2]}', s)
    s = re.sub(r"(?m)^(\s*)!PYTHON_CMD!", r"\1call !PYTHON_CMD!", s)                # 대역 python 은 .cmd (실제는 .exe)
    s = re.sub(r"(?im)^(\s*)tasklist\b.*$", r"\1ver | findstr /b /c:no-such >nul", s)
    assert not re.search(rf"(?im)^\s*(?:call\s+)?(powershell|tasklist|{_REAL})\s", s)
    mod = tmp / "kit" / rel
    mod.parent.mkdir(parents=True, exist_ok=True)
    mod.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    parent = tmp / "parent.bat"
    quoted = " ".join(f'"{a}"' for a in args)
    parent.write_bytes(f'@echo off\r\nchcp 65001 >nul\r\ncall "{mod}" {quoted}\r\necho CHILD_RC=%errorlevel%\r\n'.encode("utf-8"))
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    env = {"SystemRoot": sysroot, "ComSpec": sysroot + r"\System32\cmd.exe", "PATHEXT": ".COM;.EXE;.BAT;.CMD", "TEMP": str(tmp), "TMP": str(tmp),
           "PATH": f"{fb};{sysroot}\\System32", "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "local"), "ProgramFiles": str(home / "pf"),
           "FAKE_LOG": str(log), "FAKE_BIN": str(fb), "FAKE_FAIL": "1" if fail else "0", "FAKE_STUB": str(stub)}
    r = subprocess.run(["cmd", "/d", "/c", str(parent)], env=env, cwd=tmp, capture_output=True, stdin=subprocess.DEVNULL, timeout=120, creationflags=NW)
    calls = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines()] if log.exists() else []
    return r.stdout.decode("utf-8", "replace"), calls


M06, M09, M11 = "setup/modules/06-prereqs.bat", "setup/modules/09-finalize.bat", "setup/modules/11-media-enhance.bat"
M05, M14, M17 = "setup/modules/05-services.bat", "setup/modules/14-mcp-figma.bat", "setup/modules/17-community-standards.bat"


@windows_only
def test_prereqs_installs_nothing_when_present(tmp_path):
    out, calls = _module(tmp_path, M06, have=("npm", "winget", "codex", "gemini", "claude", "cloudflared"))
    assert "CHILD_RC=0" in out and not [c for c in calls if " install" in c], calls


@windows_only
def test_prereqs_installs_only_missing_tools(tmp_path):
    out, calls = _module(tmp_path, M06, have=("npm", "winget", "gemini"))
    inst = [c for c in calls if " install" in c]
    assert len(inst) == 3 and all(any(k in c for k in ("@openai/codex", "ClaudeCode", "cloudflared")) for c in inst), inst
    assert "[OK] codex installed" in out and "[OK] Claude Code installed" in out and "[OK] cloudflared installed" in out


@windows_only
def test_prereqs_failed_install_is_never_reported_as_ok(tmp_path):
    out, calls = _module(tmp_path, M06, have=("npm", "winget"), fail=True)
    assert len([c for c in calls if " install" in c]) == 4
    assert "installed" not in out.replace("not found", ""), out
    assert out.count("[WARN]") == 4 and "CHILD_RC=0" in out, out


@windows_only
def test_prereqs_node_missing_tries_winget_once_and_continues(tmp_path):
    out, calls = _module(tmp_path, M06, have=("winget",), fail=True)
    assert [c for c in calls if "NodeJS" in c] and "[WARN] npm still not found" in out and "CHILD_RC=0" in out


@windows_only
@pytest.mark.parametrize("fail", [False, True])
def test_finalize_npm_install_result_and_claude_launch(tmp_path, fail):
    t = tmp_path / "target"
    t.mkdir()
    (t / "package.json").write_text("{}")
    out, calls = _module(tmp_path, M09, have=("npm", "claude"), fail=fail, args=(t, "false"))
    assert "npm install" in calls
    assert ("[WARN] npm install failed" in out) is fail and ("      Done" in out) is (not fail), out
    launched = [c for c in calls if c.startswith("claude")]
    if fail:                                           # 대역 choice 가 1(= Y) 로 끝남
        assert launched == ["claude --dangerously-skip-permissions"]
    assert "[Module 09] Finalize OK" in out and "CHILD_RC=0" in out, out


@windows_only
@pytest.mark.parametrize("fail", [False, True])
def test_media_tesseract_install_result(tmp_path, fail):
    out, calls = _module(tmp_path, M11, have=("python", "winget"), fail=fail, args=(tmp_path / "t",))
    assert len([c for c in calls if "Tesseract" in c]) == 1
    assert ("[OK] Tesseract installed" in out) is (not fail) and ("Tesseract install failed" in out) is fail, out


@windows_only
@pytest.mark.parametrize("fail", [False, True])
def test_services_touch_only_own_autostart_names(tmp_path, fail):
    sd = tmp_path / "src"
    sd.mkdir()
    for n in ("status-push.ps1", "status-push-silent.vbs", "remote-agent.ps1", "remote-agent-silent.vbs"):
        (sd / n).write_text("")
    out, calls = _module(tmp_path, M05, fail=fail, args=(tmp_path / "t", str(sd) + "\\/", tmp_path / "home"))
    d = str(tmp_path / "home" / ".claude")
    # 도우미는 받은 이름 하나만 등록한다(test_fc9d6559_svc_start_*) → 여기서는 우리 이름 2개만 넘기고 레지스트리를 직접 바꾸지 않는지 본다
    assert [c for c in calls if c.startswith(("svc-start", "reg "))] == [
        f'svc-start -Name "OrchestrationStatusPush" -Vbs "{d}\\status-push-silent.vbs"',
        f'svc-start -Name "OrchestrationRemoteAgent" -Vbs "{d}\\remote-agent-silent.vbs"'], calls
    assert r'$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"' in (ROOT / "setup" / "modules" / "_svc-start.ps1").read_text(encoding="utf-8-sig")      # 등록 자리는 도우미의 기본값
    kills = [c for c in calls if c.startswith("taskkill")]
    assert kills == ['taskkill /f /fi "WINDOWTITLE eq remote-agent*"'], kills       # 이름이 다른 창은 대상이 아님
    assert ("[WARN] status-push failed" in out, "[WARN] remote-agent failed" in out, "[X] Some services failed" in out) == (fail, fail, fail), out
    # 12-29 fc9d6559 지시 5 «실패 반영 · 거짓 성공 금지»: 등록·시작 실패를 상위 설치(setup.bat STEP_RESULT)가 알 수 있게 종료 코드로 알린다
    assert (f"CHILD_RC={int(fail)}" in out, "Services OK" in out) == (True, not fail), out


@windows_only
def test_figma_registers_once_and_reports_failure(tmp_path):
    out, calls = _module(tmp_path, M14, have=("claude", "npx"))
    assert [c for c in calls if "mcp add ClaudeTalkToFigma" in c] and "MCP registered" in out, out
    (tmp_path / "bin/claude.cmd").write_bytes(b'@echo off\r\necho ClaudeTalkToFigma: npx\r\ncall "%FAKE_STUB%" claude %*\r\n')
    (tmp_path / "calls.log").unlink()
    out, calls = _module(tmp_path, M14)                   # 이미 등록됨 = 다시 등록하지 않음
    assert "already registered" in out and not [c for c in calls if "mcp add" in c], calls
    f = tmp_path / "f"
    f.mkdir()
    out, _ = _module(f, M14, have=("claude", "npx"), fail=True)
    assert "[WARN] MCP registration failed" in out and "MCP registered" not in out, out


@windows_only
def test_community_standards_runs_every_item_with_npm_claude(tmp_path):
    out, calls = _module(tmp_path, M17, have=("claude", "npx"))
    assert [c.split()[1:4] for c in calls if c.startswith("claude")] == [
        ["mcp", "add", "firecrawl"], ["plugin", "install", "anthropics/skills#frontend-design"],
        ["plugin", "install", "anthropics/skills#react-best-practices"]], calls
    assert "Community standards done" in out and "CHILD_RC=0" in out, out


@windows_only
def test_community_standards_skips_installed_skills(tmp_path):
    for n in ("frontend-design", "react-best-practices"):
        (tmp_path / "home/.claude/skills" / n).mkdir(parents=True)
    _, calls = _module(tmp_path, M17, have=("claude",))     # npx 없음 → MCP 등록도 안 함
    assert not [c for c in calls if c.startswith("claude")], calls


# ── AI 도구 실행: 워커 (3지점) ────────────────────────────────────────────────────
@windows_only
@pytest.mark.parametrize("rc,done", [(0, True), (1, False)])
def test_claude_worker_runs_task_once_and_finishes_the_round(tmp_path, rc, done):
    """npm 설치본(claude.cmd)에서도 작업 뒤 처리가 이어진다 · 실패한 작업은 완료 폴더로 가지 않는다."""
    p, fb = tmp_path / "p", tmp_path / "bin"
    (p / ".claude/tasks").mkdir(parents=True)
    fb.mkdir()
    (p / ".claude/orca-workers").write_text("1")
    (p / ".claude/tasks/task-01-a.md").write_text("do it\n")
    log = tmp_path / "c.log"
    (fb / "claude.cmd").write_bytes(f'@echo off\r\n>>"{log}" echo run\r\nexit /b {rc}\r\n'.encode())
    s = (ROOT / ".claude/scripts/claude-auto.bat").read_bytes().decode("utf-8").replace("\r\n", "\n")
    s = re.sub(r"(?im)^(\s*)timeout\b.*$", r"\1exit 7", s)                       # 기다리는 대신 그 자리에서 끝냄
    s = re.sub(r"(?im)^(\s*)powershell\b.*$", r"\1ver >nul", s)
    bat = tmp_path / "claude-auto.bat"
    bat.write_bytes(s.replace("\n", "\r\n").encode("utf-8"))
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    r = subprocess.run(["cmd", "/d", "/c", str(bat), "--child", "1"], cwd=p, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=NW,
                       env={"SystemRoot": sysroot, "ComSpec": sysroot + r"\System32\cmd.exe", "PATHEXT": ".COM;.EXE;.BAT;.CMD", "TEMP": str(tmp_path),
                            "PATH": f"{fb};{sysroot}\\System32"})
    assert r.returncode == 7, r.stdout.decode("utf-8", "replace")[-800:]
    assert log.read_text().split() == ["run"]
    assert (p / ".claude/tasks/done/task-01-a.md").exists() is done


# ── AI 도구 설정 변경: 자동 설치 훅 (원본·사본 12지점) ─────────────────────────────────
def _autoinstall(tmp, servers, projects=None, claude_rc=0):
    proj, fake, home = tmp / "proj", tmp / "bin", tmp / "home"
    for d in (proj / "plugins", fake, home):
        d.mkdir(parents=True, exist_ok=True)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": servers, "projects": projects or {}}), encoding="utf-8")
    log = tmp / "claude.log"
    (fake / "claude").write_bytes(f'#!/usr/bin/env bash\necho "$@" >> "{log.as_posix()}"\nexit {claude_rc}\n'.encode())
    # python: 설정 읽기는 실제로 · 패키지 설치(-m pip·playwright)는 하지 않음 · import playwright = 있음
    py = Path(sys.executable).as_posix()
    (fake / "python").write_bytes(
        f'#!/usr/bin/env bash\ncase "$*" in\n  *"-m pip"*|*"-m playwright"*) echo "PIP $*" >> "{log.as_posix()}"; exit 0;;\n'
        f'  *"import playwright"*) exit 0;;\nesac\nexec "{py}" "$@"\n'.encode())
    (fake / "powershell").write_bytes(b"#!/usr/bin/env bash\nexit 0\n")
    for n in ("claude", "python", "powershell"):
        os.chmod(fake / n, 0o755)
    hook = _copy_lf(ROOT / "plugins/exec_orch/hooks/auto-install-deps.sh", tmp / "hook.sh")
    runner = tmp / "run.sh"
    unix = subprocess.run([BASH, "-c", 'cygpath -u "$1" 2>/dev/null || echo "$1"', "_", str(fake)], capture_output=True, text=True, creationflags=NW).stdout.strip()
    runner.write_bytes(f'export PATH="{unix}:$PATH"\nbash "{hook.as_posix()}"\nrc=$?\nsleep 2\nexit $rc\n'.encode("utf-8"))
    rc, out = _sh(runner, env={"CLAUDE_PROJECT_DIR": proj.as_posix(), "HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(home)}, cwd=proj)
    return rc, (log.read_text(encoding="utf-8").splitlines() if log.exists() else []), out, proj


_GOOD = {"playwright": {"command": "cmd", "args": ["/c", "npx", "-y", "@playwright/mcp"]}, "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]},
         "context7": {"type": "http", "url": "https://mcp.context7.com/mcp"}}


@needs_bash
def test_autoinstall_changes_nothing_when_already_right(tmp_path):
    rc, calls, out, _ = _autoinstall(tmp_path, {**_GOOD, "my-own-server": {"command": "x"}})
    assert rc == 0 and calls == [], (calls, out)


@needs_bash
def test_autoinstall_retires_only_listed_names_and_continues_on_failure(tmp_path):
    rc, calls, out, _ = _autoinstall(tmp_path, {**_GOOD, "mermaid": {"command": "x"}, "filesystem": {"command": "x"}, "my-own-server": {"command": "x"}},
                                     claude_rc=1)
    assert rc == 0 and sorted(calls) == ["mcp remove filesystem -s user", "mcp remove mermaid -s user"], (calls, out)


@needs_bash
def test_autoinstall_registers_missing_and_repairs_broken(tmp_path):
    rc, calls, out, proj = _autoinstall(tmp_path, {"playwright": {"command": "cmd", "args": ["C:/", "npx"]}, "context7": {"command": "npx", "args": ["old"]}})
    assert rc == 0
    assert calls.count("mcp remove playwright -s user") == 1 and calls.count("mcp remove context7 -s user") == 1
    assert "mcp add playwright -s user -- cmd /c npx -y @playwright/mcp" in calls, (calls, out)     # /c 가 C:/ 로 바뀌지 않음
    assert "mcp add fetch -s user -- uvx mcp-server-fetch" in calls
    assert "mcp add --transport http -s user context7 https://mcp.context7.com/mcp" in calls and len(calls) == 5, calls


@needs_bash
def test_autoinstall_removes_local_filesystem_only_for_this_project(tmp_path):
    here = str((tmp_path / "proj").resolve()).replace("\\", "/")
    rc, calls, out, _ = _autoinstall(tmp_path, dict(_GOOD), {"C:/other": {"mcpServers": {"filesystem": {}}}})
    assert rc == 0 and calls == [], (calls, out)
    (tmp_path / "proj/.claude/state/auto-install-deps.last").unlink()                # 1시간 제한 해제
    rc, calls, out, _ = _autoinstall(tmp_path, dict(_GOOD), {here: {"mcpServers": {"filesystem": {}}}})
    assert calls == ["mcp remove filesystem -s local"], (calls, out)


def test_autoinstall_copy_is_identical():
    a, b = (_need(ROOT / d / "auto-install-deps.sh") for d in ("plugins/exec_orch/hooks", ".claude/hooks"))
    assert a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


# ── 프로세스 강제 종료 (감시기 2지점 · 나머지 1지점은 05-services 위) ──────────────────────
def _load(name, rel):
    p = ROOT / ".claude/scripts" / rel
    if str(p.parent) not in sys.path:
        sys.path.insert(0, str(p.parent))
    spec = importlib.util.spec_from_file_location(name, str(p))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("flag,age,alive,expect", [("", 99999, True, 0), ("0", 99999, True, 0), ("1", 99999, True, 1), ("1", 1, True, 0), ("1", 99999, False, 0)])
def test_watchdog_kills_editor_only_with_explicit_flag_and_stale(tmp_path, monkeypatch, flag, age, alive, expect):
    w = _load("hr_watchdog", "external-watchdog.py")
    hit = []
    monkeypatch.setenv("WATCHDOG_AUTO_RESTART", flag)
    monkeypatch.setenv("WATCHDOG_NOTIFY", "0")
    monkeypatch.setattr(w, "find_process", lambda n, errors=None: alive)
    monkeypatch.setattr(w, "heartbeat_age_sec", lambda r: age)
    monkeypatch.setattr(w, "log", lambda *a, **k: None)
    monkeypatch.setattr(w, "restart_vscode", lambda r: hit.append(r))
    w.run_once(tmp_path)
    assert len(hit) == expect


@windows_only
def test_watchdog_helper_kill_fallback_targets_one_pid(monkeypatch):
    h = _load("hr_helpers", "lib/watchdog_helpers.py")
    calls = []
    h.platform.system()                       # 12-28: OS 이름 조회를 먼저 캐시 — WMI 가 바쁘면 파이썬이 `ver` 를 subprocess 로 불러 아래 기록에 섞임
    monkeypatch.setattr(h, "_HAS_PSUTIL", False)                                     # psutil 없는 PC
    monkeypatch.setattr(h.subprocess, "run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    assert h.kill_worker_tree(0) is False and h.kill_worker_tree(-1) is False and h.kill_worker_tree(5, dry_run=True) is True
    assert calls == []
    h.kill_worker_tree(987654321)
    assert calls == [["taskkill", "/F", "/T", "/PID", "987654321"]], calls


# ── DB 쓰기 (6지점) ────────────────────────────────────────────────────────────
def _db(tmp):
    p = tmp / ".claude/state/orca.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _rows(db, sql):
    c = sqlite3.connect(str(db))
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_task_state_claim_is_won_once(tmp_path, monkeypatch):
    t = _load("hr_task_state", "lib/task_state.py")
    db = _db(tmp_path)
    monkeypatch.setattr(t, "DB", db)
    assert t.update("a", "locked", "w") is False and not db.exists()                 # DB 가 없으면 만들지 않음
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, status TEXT, worker_id TEXT, locked_at INT, completed_at INT)")
    c.executemany("INSERT INTO tasks(task_id,status) VALUES (?,'pending')", [("a",), ("b",)])
    c.commit()
    c.close()
    wins = []
    ts = [threading.Thread(target=lambda i=i: wins.append(t.update("a", "locked", f"w{i}"))) for i in range(8)]
    [x.start() for x in ts]
    [x.join(60) for x in ts]
    assert wins.count(True) == 1 and len(wins) == 8
    winner = _rows(db, "SELECT worker_id FROM tasks WHERE task_id='a'")[0][0]
    assert t.update("a", "completed") is False                                       # 12-19 dec173d3: 명시 소유자 locked 무토큰 완료 거부
    assert t.update("a", "completed", winner) is True and t.update("a", "locked", "late") is False
    assert _rows(db, "SELECT status FROM tasks ORDER BY task_id") == [("completed",), ("pending",)]


def test_activation_and_decision_logs_append_only(tmp_path, monkeypatch):
    a, d = _load("hr_act", "log-activation.py"), _load("hr_dec", "log-decision.py")
    db = _db(tmp_path)
    for m in (a, d):
        monkeypatch.setattr(m, "DB_PATH", db)
    monkeypatch.setattr(a, "LOG_DIR", tmp_path / "logs")
    q = "x'); DROP TABLE activations; --"
    for _ in range(2):
        a.log("skill", "n", q)
        d.log(q)
    assert _rows(db, "SELECT trigger_text FROM activations") == [(q,), (q,)]
    assert _rows(db, "SELECT user_msg FROM decisions") == [(q,), (q,)]


def test_determinism_log_appends_and_counts(tmp_path, monkeypatch):
    m = _load("hr_det", "track-determinism.py")
    db = _db(tmp_path)
    monkeypatch.setattr(m, "DB_PATH", db)
    for r in ("a", "b", "b"):
        m.log("p", "ai", r, 0.0, "verify")
    assert _rows(db, "SELECT COUNT(*), COUNT(DISTINCT result_hash) FROM determinism") == [(3, 2)]


def test_graph_rebuild_failure_keeps_old_graph(tmp_path, monkeypatch):
    """사람이 직접 실행 · 전체를 지우고 다시 쓰므로 중간 실패 때 옛 그래프가 남아야 한다."""
    m = _load("hr_graph", "rag-graph.py")
    db = _db(tmp_path)
    monkeypatch.setattr(m, "DB_PATH", db)
    monkeypatch.setattr(m, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(m.Path, "home", staticmethod(lambda: tmp_path / "nohome"))
    c = sqlite3.connect(str(db))
    m.ensure_graph_table(c)
    c.execute("INSERT INTO graph_edges (entity_a, entity_b, doc_path) VALUES ('a','b','old')")
    c.commit()
    c.close()
    (tmp_path / "CLAUDE.md").write_text("x", encoding="utf-8")

    def boom(t):
        raise RuntimeError("중간 실패")
    monkeypatch.setattr(m, "extract_entities", boom)
    with pytest.raises(RuntimeError):
        m.build_graph()
    assert _rows(db, "SELECT doc_path FROM graph_edges") == [("old",)]


def test_assistant_sync_is_idempotent(tmp_path):
    home, cwd = tmp_path / "home", tmp_path / "proj"
    db = _db(cwd)
    safe = re.sub(r"[^a-zA-Z0-9]", "-", str(cwd))
    (home / ".claude/projects" / safe).mkdir(parents=True)
    (home / ".claude/projects" / safe / "s1.jsonl").write_text("\n".join([
        json.dumps({"type": "user", "timestamp": "2026-12-01T00:00:00.1Z", "message": {"content": "질문"}}, ensure_ascii=False), "깨진 줄 {",
        json.dumps({"type": "assistant", "timestamp": "2026-12-01T00:00:01.1Z", "message": {"content": [{"type": "text", "text": "답"}]}}, ensure_ascii=False)]),
        encoding="utf-8")
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home), "CLAUDE_PROJECT_DIR": str(cwd), "PYTHONUTF8": "1", "ORCHESTRATION_ROOT": str(cwd)}
    env.pop("CLAUDE_TRANSCRIPT_PATH", None)
    src = (ROOT / ".claude/scripts/lib/state_db.py")
    code = ("import sys,sqlite3;sys.path.insert(0,r'%s');import state_db as s;" % src.parent) + "getattr(s,'init_db',getattr(s,'ensure_schema',lambda *a:None))()"
    subprocess.run([sys.executable, "-c", code], env=env, cwd=cwd, capture_output=True, timeout=60, creationflags=NW)
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE IF NOT EXISTS conversations (id INTEGER PRIMARY KEY, session_id TEXT, turn INT, role TEXT, content TEXT, content_hash TEXT, "
              "tokens INT, ts TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.commit()
    c.close()
    for _ in range(2):
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/sync-assistant-from-jsonl.py"), str(cwd)], env=env, cwd=cwd,
                           capture_output=True, timeout=60, creationflags=NW)
        assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert _rows(db, "SELECT role, ts FROM conversations ORDER BY ts") == [("user", "2026-12-01 00:00:00"), ("assistant", "2026-12-01 00:00:01")]
