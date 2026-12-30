# -*- coding: utf-8 -*-
"""5b3bc151 설치 전후 상태 저장·비교. PC 상태는 읽기만 하고, 되돌리기는 사람이 확인할 명령 목록으로만 낸다(실행하지 않음).

  save <폴더> [설치 대상 폴더]   지금 상태를 저장 (예약 작업 XML · 레지스트리 값 9개 · 비밀 환경 변수의 있음/바뀜 · 원격 데스크톱 방화벽 규칙 · 사용자 설정 파일 · Defender 예외 · git 전역 설정)
  diff <앞 폴더> <뒤 폴더>   바뀐 항목과 되돌리는 명령
관리자 창과 일반 창은 보이는 예약 작업이 달라 섞어 비교하지 않는다. 비교하지 않는 것: 설치 대상 폴더에서 설정 7개를 뺀 나머지(.claude 전체, plugins, docs·context·templates·outputs), winget 으로 깐 프로그램, ~/.claude/skills, OneDrive 로 옮겨진 문서 폴더의 PowerShell 프로필.
비밀값이 든 파일은 사본을 만들지 않고 바뀜만 본다(가림 도구 lib/redact.py 가 고칠 곳을 찾으면 비밀값이 든 것으로 본다). 그 파일이 바뀌면 되돌리는 명령 대신 «확인 필요» 가 나온다.
저장 폴더에는 계정 이름과 SID 가 들어간다 → Git 저장소 안에는 저장하지 않는다.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import winreg
except ImportError:                 # Windows 전용 도구 (다른 OS 에서는 save 를 쓰지 않는다)
    winreg = None

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / ".claude" / "scripts" / "lib"))
import redact  # noqa: E402 — 비밀값 형식 정본

NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
TASK = re.compile(r"^\\(orca|orch|claude|webtech)", re.I)          # 설치 단계 15·18·19·register-* 와 권한 상승 실행기가 쓰는 이름
FILES = (".claude/settings.json", ".claude/CLAUDE.md", ".claude/CLAUDE.md.bak",
         "Documents/WindowsPowerShell/profile.ps1", "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1",
         ".claude/status-push.ps1", ".claude/status-push-silent.vbs", ".claude/remote-agent.ps1", ".claude/remote-agent-silent.vbs", ".claude/status-projects.txt",
         *(f"AppData/Roaming/npm/{n}.bat" for n in ("codex-a", "codex-auto", "codex-auto-global", "gemini-a", "gemini-auto", "gemini-auto-global", "gemini-verify", "claude-auto", "haiku-auto")))      # 04-commands.bat 의 목록과 같다
IN_TARGET = (".claude/settings.json", ".vscode/settings.json", ".vscode/settings.json.bak", ".claude/orca-stopped", "CLAUDE.md", ".gitignore", ".env")      # 설치 대상 폴더에서 설치가 고치는 설정 (03-settings.bat · 01-core.bat)
HASH_ONLY = ".env"                  # 키가 든 파일 이름 — 바뀜만 보고 사본은 만들지 않는다
FORMAT = 7                          # 저장 항목이 바뀌면 올린다 — 다른 판의 저장본과 섞어 비교하면 빠진 항목을 «새로 생김» 으로 읽는다
REG = (("HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem", "LongPathsEnabled"), ("HKCU\\Environment", "CLAUDE_CODE_MAX_THINKING_TOKENS"),
       ("HKCU\\Environment", "CLAUDE_AUTOCOMPACT_THRESHOLD"), ("HKCU\\Environment", "CLAUDE_CODE_SUBAGENT_MODEL"),
       ("HKCU\\Environment", "Path"), ("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", "OrchestrationStatusPush"),
       ("HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run", "OrchestrationRemoteAgent"),
       ("HKLM\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server", "fDenyTSConnections"),
       ("HKLM\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp", "UserAuthentication"))
SECRET = ("GITHUB_PERSONAL_ACCESS_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")        # 값은 비교에만 쓰고 저장·출력하지 않는다 (있음/없음과 바뀜 여부만)


def run(*a):
    try:
        r = subprocess.run(a, capture_output=True, timeout=120, stdin=subprocess.DEVNULL, **NOWIN)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""                  # 명령이 없거나 끝나지 않음 — 부르는 쪽이 «읽지 못함» 으로 적는다
    raw = r.stdout
    for enc in ("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp949"):
        try:
            return r.returncode, raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return r.returncode, raw.decode("utf-8", "replace")


KIND = {1: "REG_SZ", 2: "REG_EXPAND_SZ", 4: "REG_DWORD"}


def reg_get(key, val):
    """[형식, 값] · 없으면 None · 읽지 못하면 «읽지 못함» (없음과 섞이면 되돌릴 때 있던 값을 지우게 된다)."""
    hive, sub = key.split("\\", 1)
    try:
        with winreg.OpenKey({"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive], sub) as k:
            v, t = winreg.QueryValueEx(k, val)
        return [KIND.get(t, f"형식 {t}"), str(v)]
    except FileNotFoundError:
        return None
    except OSError:
        return "읽지 못함"


def slot(rel):
    """저장 폴더 안의 파일 이름 (홈 밖의 파일은 절대 경로가 들어온다)."""
    return re.sub(r"[:\\/]+", "__", rel)


def account_dirs(home):
    """기본(~/.claude) 말고 따로 쓰는 계정 폴더들 — 03-settings.bat 과 같은 규칙."""
    dirs = [Path(os.environ["CLAUDE_CONFIG_DIR"])] if os.environ.get("CLAUDE_CONFIG_DIR") else []
    dirs += [d for d in sorted(home.glob(".claude-*")) if d.is_dir() and ((d / "settings.json").exists() or (d / ".credentials.json").exists())]
    return list(dict.fromkeys(dirs))


def files_of(home, target):
    """저장할 파일. 홈 안은 상대 경로, 밖은 절대 경로. 설치는 계정 폴더마다 settings.json 을 고친다."""
    more = [d / "settings.json" for d in account_dirs(home)] + ([Path(target).resolve() / x for x in IN_TARGET] if target else [])
    return list(dict.fromkeys([*FILES, *(p.relative_to(home).as_posix() if p.is_relative_to(home) else p.as_posix() for p in more)]))


NAMED = re.compile(r"""(?i)(?:pass(?:word|wd)?|secret|webhook|(?<![a-z])pat|(?-i:(?<=[a-z0-9])Pat)|token|headers?|cookie)["']?\s*[:=]\s*["']?[^\s"']{6,}|["']--?(?:[a-z0-9]+[-_])*(?:pass(?:word|phrase)?|token|api[-_]?key|secret|pat|key|auth|header)["']\s*,\s*["'][^"']{6,}|https://(?:hooks\.slack\.com|(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks|[\w.-]*webhook\.office\.com)/""")      # 값의 형식으로는 안 걸리는 비밀값 — 이름이나 주소로 안다


def content(p):
    """파일 내용 · 없으면 None · 읽지 못하면 «읽지 못함» (is_file 은 권한이 없어도 거짓이라 «없음» 과 섞인다)."""
    try:
        return p.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:                         # 다른 프로그램이 잠근 파일 하나 때문에 저장 전체가 멈추지 않게
        return "읽지 못함"


def secretish(raw):
    """비밀값이 든 것으로 보이면 참 (읽을 수 없는 글도 참 — 모르는 내용은 사본을 만들지 않는다)."""
    if isinstance(raw, bytes) and raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw or isinstance(raw, bytes) and b"\0\0\0" in raw:
        return True                         # 표시 없는 UTF-16 은 글자 사이에 NUL 이 끼어 형식이 안 맞는다
    try:
        text = raw if isinstance(raw, str) else raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        return True
    return redact.mask(text) != text or bool(NAMED.search(text))


def names_of(home, seen):
    """설치가 늘리는 것의 이름만: MCP 서버(사용자 전체와 폴더별) · 플러그인 · 전역 npm 꾸러미와 Python 꾸러미(버전 포함). 설정 내용에는 토큰이 있을 수 있어 저장하지 않는다. seen 에는 MCP 등록을 본 계정을 적는다."""
    def read(p, pick):
        try:
            return sorted(pick(json.loads(p.read_text(encoding="utf-8"))))
        except FileNotFoundError:
            return []
        except (OSError, ValueError, AttributeError, TypeError):
            return "읽지 못함"
    # `claude mcp add` 는 범위를 안 주면 폴더별(projects.<경로>.mcpServers)로 등록한다 (설치 단계 14·17)
    servers = lambda d: [*(d.get("mcpServers") or {}), *(f"{k} · {n}" for k, v in (d.get("projects") or {}).items() for n in v.get("mcpServers") or {})]
    #   등록 파일은 계정마다 따로다: 기본 계정은 홈 바로 아래, 따로 쓰는 계정은 그 폴더 안
    #   이름이 같은 폴더가 둘이면 섞이므로 경로로 가른다 · settings.json 이 없어도 등록 파일이 있으면 계정이다
    reg = ".claude.json"
    more = dict.fromkeys([*account_dirs(home), *(f.parent for g in (".claude", ".claude-*") for f in sorted(home.glob(f"{g}/{reg}")))])
    mcp = {"기본 · ": read(home.joinpath(reg), servers)}
    mcp.update({(d.relative_to(home) if d.is_relative_to(home) else d).as_posix() + " · ": read(d / reg, servers) for d in more})
    seen.extend(mcp)
    got = {"MCP 서버": sorted(at + x for at, xs in mcp.items() for x in ([xs] if xs == "읽지 못함" else xs)),
           "플러그인": read(home / ".claude/plugins/installed_plugins.json", lambda d: d.get("plugins") or {})}
    top = home / "AppData/Roaming/npm/node_modules"
    packs = [p for p in top.glob("*/package.json")] + [p for p in top.glob("@*/*/package.json")]
    npm = [read(p, lambda d: [f"{d.get('name')}@{d.get('version')}"]) for p in packs]
    got["전역 npm"] = "읽지 못함" if "읽지 못함" in npm else sorted(x for one in npm for x in one)
    rc, t = run(shutil.which("python") or "python", "-m", "pip", "list", "--format=freeze", "--disable-pip-version-check")      # 설치 단계가 부르는 것과 같은 PATH 의 python
    got["Python 꾸러미"] = "읽지 못함" if rc else sorted(t.split())
    return got


def save(out, target=None):
    out = Path(out).resolve()
    if any((d / ".git").exists() for d in (out, *out.parents)):
        sys.exit("거부: Git 저장소 안에는 저장하지 않는다 — 계정 이름과 설정이 들어간다")
    if out.exists():
        sys.exit(f"거부: {out} 가 이미 있음 — 없는 폴더 이름을 줘야 한다 (state.json 이 없으면 저장하다 멈춘 폴더이니 확인 뒤 지운다)")
    if target and not Path(target).is_dir():
        sys.exit(f"거부: 설치 대상 폴더 {target} 이 없음")
    m = re.search(r"S-1-5-[\d-]+", run("whoami", "/user", "/fo", "csv", "/nh")[1])
    if not m:
        sys.exit("계정 SID 를 읽지 못함")
    import ctypes
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    who = run("powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter \"Name='explorer.exe'\" | % { (Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid).Sid }")[1].split()
    if not who:
        sys.exit("거부: 화면에 로그온한 사용자를 확인하지 못함 — 다른 계정의 폴더를 저장할 수 있으므로 다시 시도")
    if m.group(0) not in who:
        sys.exit("거부: 화면에 로그온한 사용자와 이 창의 계정이 다름 — 설치는 로그온한 사용자 폴더를 바꾸므로 그 계정으로 저장해야 한다")
    (out / "tasks").mkdir(parents=True)
    (out / "files").mkdir()
    state = {"tasks": {}, "reg": {}, "files": {}, "commands": {}, "home": os.environ["USERPROFILE"], "admin": admin, "at": time.time(), "format": FORMAT, "target": str(Path(target).resolve()) if target else None}
    state["sid"] = m.group(0)
    rc, csv = run("schtasks", "/query", "/fo", "csv", "/nh")
    if rc:
        sys.exit("예약 작업 목록을 읽지 못함")
    for name in sorted({ln.split('","')[0].strip('"') for ln in csv.splitlines() if ln.startswith('"\\')}):
        if not TASK.search(name):
            continue
        rc, xml = run("schtasks", "/query", "/xml", "/tn", name)
        if rc:
            state["tasks"][name] = "읽지 못함"
            continue
        f = out / "tasks" / (name.strip("\\").replace("\\", "__") + ".xml")
        if not secretish(xml):
            f.write_text(xml.replace("\r\n", "\n"), encoding="utf-16")        # schtasks /create /xml 이 받는 인코딩
        state["tasks"][name] = hashlib.sha256(xml.encode()).hexdigest()[:16]
    for key, val in REG:
        got = reg_get(key, val)
        state["reg"][f"{key}|{val}"] = ["비밀값이 들어 있어 값을 저장하지 않음", hashlib.sha256(got[1].encode()).hexdigest()[:8]] if isinstance(got, list) and secretish(got[1]) else got
    state["secret"] = {}
    for val in SECRET:
        got = reg_get("HKCU\\Environment", val)
        state["secret"][val] = got if got in (None, "읽지 못함") else hashlib.sha256(b"5b3bc151" + got[1].encode()).hexdigest()[:8]
    rc, t = run("powershell", "-NoProfile", "-Command", "(Get-NetFirewallRule -Name 'RemoteDesktop*' -ErrorAction SilentlyContinue | Sort-Object Name | % { $_.Name + '=' + $_.Enabled }) -join '|'")
    state["rdp_firewall"] = t.strip() if rc == 0 else "읽지 못함"
    home = Path(os.environ["USERPROFILE"])
    for rel in files_of(home, target):
        p = home / rel                      # 절대 경로면 그대로 그 파일이다
        raw = content(p)
        if raw == "읽지 못함":
            state["files"][rel] = raw
            continue
        state["files"][rel] = None if raw is None else hashlib.sha256(raw).hexdigest()[:16]
        if raw is not None and p.name != HASH_ONLY and not secretish(raw):
            (out / "files" / slot(rel)).write_bytes(raw)
    state["mcp_seen"] = []
    state["names"] = names_of(home, state["mcp_seen"])
    cmds = home / ".claude" / "commands"
    found, denied = [], []
    for at, _d, names in os.walk(cmds, onerror=denied.append):
        found += [Path(at) / n for n in names]
    for e in denied:                        # 읽지 못한 폴더 (끝의 / 로 표시) — «없음» 으로 두면 그 안의 원래 명령을 지우는 명령이 나온다
        if not isinstance(e, FileNotFoundError):
            state["commands"][Path(e.filename).relative_to(cmds).as_posix().replace(".", "", 1 if Path(e.filename) == cmds else 0) + "/"] = "읽지 못함"
    for p in sorted(found):
        rel = p.relative_to(cmds).as_posix()
        raw = content(p)
        if raw in (None, "읽지 못함"):
            state["commands"][rel] = "읽지 못함"
            continue
        state["commands"][rel] = hashlib.sha256(raw).hexdigest()[:16]
        if not secretish(raw):
            (out / "commands" / rel).parent.mkdir(parents=True, exist_ok=True)
            (out / "commands" / rel).write_bytes(raw)
    rc, t = run("powershell", "-NoProfile", "-Command", "(Get-MpPreference).ExclusionPath -join '|'")
    state["defender"] = "관리자만 볼 수 있음" if "administrator" in t.lower() or "관리자" in t else (t.strip() if rc == 0 else "읽지 못함")
    rc, t = run("git", "config", "--global", "core.longpaths")
    state["git_longpaths"] = t.strip() if rc in (0, 1) else "읽지 못함"         # 1 = 설정이 없음
    (out / "state.tmp").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "state.tmp").replace(out / "state.json")
    print(json.dumps({"예약 작업": state["tasks"], "레지스트리": {k: v if not k.endswith("|Path") else "저장함" for k, v in state["reg"].items()},
                      "비밀 변수": {k: v if v == "읽지 못함" else "있음" if v else "없음" for k, v in state["secret"].items()}, "원격 데스크톱 방화벽": state["rdp_firewall"], "파일": state["files"], "전역 명령": len(state["commands"]),
                      "Defender": state["defender"], "git longpaths": state["git_longpaths"]}, ensure_ascii=False, indent=1))


def q(v):
    return "'" + v.replace("'", "''") + "'"      # PowerShell 작은따옴표 글 — 안의 %VAR%, 큰따옴표, 끝의 역슬래시를 그대로 둔다


def undo(a_dir, a, b):
    """a(설치 전) 로 되돌리는 명령. 설치 뒤 생긴 것은 지우는 명령, 바뀐 것은 저장본으로 되돌리는 명령."""
    if (a.get("format"), b.get("format")) != (FORMAT, FORMAT):
        sys.exit("거부: 저장본이 이 도구와 다른 판으로 만들어짐 — 같은 판으로 다시 저장")
    a_dir = Path(a_dir).resolve()               # 관리자 창은 시작 폴더가 달라 상대 경로면 저장본을 못 찾는다
    if not a.get("at") or not b.get("at") or a["at"] >= b["at"]:
        sys.exit("거부: 첫째가 설치 전, 둘째가 설치 후 저장본이어야 함 (08:18 앞의 판으로 저장한 것은 시각이 없어 다시 저장) — 순서가 바뀌면 원래 있던 것을 지우는 명령이 나온다")
    if (a["sid"], a["home"]) != (b["sid"], b["home"]):
        sys.exit("거부: 두 저장본의 계정이 다름 — 같은 계정으로 저장해야 비교할 수 있다")
    if a.get("admin") != b.get("admin"):
        sys.exit("거부: 한쪽만 관리자 창에서 저장함 — 일반 창에서 안 보이던 예약 작업을 «새로 생김» 으로 읽어 지우는 명령이 나온다")
    if a["target"] != b["target"]:
        sys.exit("거부: 두 저장본의 설치 대상 폴더가 다름")
    if set(a["names"]) != set(b["names"]):
        sys.exit("거부: 두 저장본의 저장 항목이 다름 (도구의 판이 다름) — 같은 판으로 다시 저장")
    home_ = lambda rel: q(str(Path(a["home"]) / rel).replace("/", "\\"))      # 저장한 계정의 실제 폴더 — 관리자 창이 다른 계정이면 $env:USERPROFILE·HKCU 는 그 관리자를 가리킨다

    def put(src, rel):                          # 이름의 $·[] 를 글자 그대로 · 없어진 상위 폴더부터 만든다
        if not Path(src).is_file():
            return f"# 확인 필요: {rel} 이 바뀜 (비밀값이 있거나 글로 읽을 수 없어 사본이 없음)"
        return f"New-Item -ItemType Directory -Force -Path (Split-Path -LiteralPath {home_(rel)}) | Out-Null; Copy-Item -Force -LiteralPath {q(str(src))} -Destination {home_(rel)}"
    out = ["# PowerShell 관리자 창에서 한 줄씩 확인하며 실행"]
    if not a["target"]:
        print("설치 대상 폴더를 주지 않고 저장함 — 그 폴더의 설정 변화는 비교하지 않았다", file=sys.stderr)
    bad = [f"예약 작업 {n}" for d in (a, b) for n, v in d["tasks"].items() if v == "읽지 못함"]
    bad += [k for k in ("defender", "rdp_firewall", "git_longpaths") for d in (a, b) if d[k] in ("읽지 못함", "관리자만 볼 수 있음")]
    bad += [k for d in (a, b) for part in ("reg", "secret") for k, v in d[part].items() if v == "읽지 못함"]
    bad += [k for d in (a, b) for k, v in d["names"].items() if v == "읽지 못함"]
    blind = {x.removesuffix("읽지 못함") for d in (a, b) for x in d["names"]["MCP 서버"] if x.endswith(" · 읽지 못함")}      # 못 읽은 계정만 비교에서 뺀다
    bad += [x + "MCP 서버" for x in blind]
    bad += [rel for d in (a, b) for part in ("files", "commands") for rel, v in d[part].items() if v == "읽지 못함"]
    out += [f"# 확인 필요: 읽지 못해 비교할 수 없음 — {n}" for n in sorted(set(bad))]
    half = set(a["mcp_seen"]) ^ set(b["mcp_seen"])      # 계정 목록은 창의 CLAUDE_CONFIG_DIR 에 따라 다르다 — 한쪽만 본 계정을 «사라짐» 으로 읽지 않는다
    out += [f"# 확인 필요: {x}MCP 서버 — 설치 {'전' if x in b['mcp_seen'] else '후'} 저장본이 보지 않은 계정이라 비교할 수 없음 · 다른 쪽에 있는 것 {[n.removeprefix(x) for d in (a, b) for n in d['names']['MCP 서버'] if n.startswith(x)]}" for x in sorted(half)]
    blind |= half
    for n in sorted(set(a["tasks"]) | set(b["tasks"])):
        if a["tasks"].get(n) == b["tasks"].get(n) or "읽지 못함" in (a["tasks"].get(n), b["tasks"].get(n)):
            continue
        f = Path(a_dir) / "tasks" / (n.strip("\\").replace("\\", "__") + ".xml")
        out.append(f'schtasks /delete /tn "{n}" /f' if n not in a["tasks"] else
                   (f'schtasks /create /tn "{n}" /xml "{f}" /f' if f.is_file() else f"# 확인 필요: {n} 의 설치 전 XML 사본이 없음"))
    for k in a["reg"]:
        if a["reg"][k] != b["reg"].get(k) and "읽지 못함" not in (a["reg"][k], b["reg"].get(k)):
            key, val = k.split("|")
            v = a["reg"][k]
            ps = "Registry::" + key.replace("HKCU", "HKEY_USERS\\" + a["sid"]).replace("HKLM", "HKEY_LOCAL_MACHINE")
            kind = {"REG_SZ": "String", "REG_EXPAND_SZ": "ExpandString", "REG_DWORD": "DWord"}.get(v[0]) if v else None
            out.append(f"Remove-ItemProperty -LiteralPath '{ps}' -Name '{val}'" if v is None else
                       f"# 확인 필요: {val} 의 형식 {v[0]}" if not kind else
                       f"New-ItemProperty -LiteralPath '{ps}' -Name '{val}' -PropertyType {kind} -Force -Value {v[1] if kind == 'DWord' else q(v[1])}")
    for k, v in a["secret"].items():
        if v != b["secret"].get(k) and "읽지 못함" not in (v, b["secret"].get(k)):
            out.append(f"# 확인 필요: 사용자 환경 변수 {k} 가 {'새로 생김' if v is None else '바뀜'} (값은 저장하지 않음)")
    half_fw = "읽지 못함" in (a["rdp_firewall"], b["rdp_firewall"])      # 한쪽을 못 읽었으면 «새로 생김»·«사라짐» 이 아니다
    was, now = ({x.split("=")[0]: x.split("=")[1] for x in ("" if half_fw else d["rdp_firewall"]).split("|") if "=" in x} for d in (a, b))
    out += [f"Set-NetFirewallRule -Name '{n}' -Enabled {was[n]}" if n in was else f"# 확인 필요: 방화벽 규칙 {n} 이 새로 생김"
            for n in sorted(now) if was.get(n) != now[n]]
    out += [f"# 확인 필요: 방화벽 규칙 {n} 이 사라짐" for n in sorted(set(was) - set(now))]
    for rel in sorted(set(a["files"]) | set(b["files"])):
        if rel not in a["files"] or rel not in b["files"]:         # 계정 폴더 목록은 창의 CLAUDE_CONFIG_DIR 에 따라 다르다 — 안 본 것을 «없었음» 으로 읽으면 원래 있던 설정을 지운다
            out.append(f"# 확인 필요: {rel} 을 설치 {'전' if rel not in a['files'] else '후'} 저장본이 보지 않음 — 원래 있던 파일인지 알 수 없음")
        elif a["files"][rel] != b["files"][rel] and "읽지 못함" not in (a["files"][rel], b["files"][rel]):
            out.append(f"# 확인 필요: {rel} 이 {'새로 생김' if a['files'][rel] is None else '바뀜'} (키가 든 파일이라 사본이 없음 — 지우거나 덮으면 되돌릴 수 없음)" if Path(rel).name == HASH_ONLY else
                       f"Remove-Item -LiteralPath {home_(rel)}" if a["files"][rel] is None else put(a_dir / "files" / slot(rel), rel))
    shut = tuple({k.removeprefix("/") for d in (a, b) for k, v in d["commands"].items() if k.endswith("/") and v == "읽지 못함"})
    for rel in sorted(x for x in set(a["commands"]) | set(b["commands"]) if not (shut and x.startswith(shut))):
        if a["commands"].get(rel) != b["commands"].get(rel) and "읽지 못함" not in (a["commands"].get(rel), b["commands"].get(rel)):
            out.append(f"Remove-Item -LiteralPath {home_('.claude/commands/' + rel)}" if rel not in a["commands"] else put(a_dir / "commands" / rel, ".claude/commands/" + rel))
    for k, was_ in a["names"].items():
        now = b["names"][k]
        if k == "MCP 서버":
            was_, now = ([x for x in xs if not x.startswith(tuple(blind))] for xs in (was_, now))
        if was_ != now and "읽지 못함" not in (was_, now):
            out.append(f"# 확인 필요: {k} · 새로 생김 {sorted(set(now) - set(was_))} · 사라짐 {sorted(set(was_) - set(now))}")
    if a["defender"] != b["defender"]:
        out.append("# 확인 필요: Defender 예외가 바뀜 " + " ".join(f"(전: {a['defender']} · 후: {b['defender']})".split()))
    if a["git_longpaths"] != b["git_longpaths"] and "읽지 못함" not in (a["git_longpaths"], b["git_longpaths"]):
        out.append(f"git config --file {home_('.gitconfig')} " + (f"core.longpaths {a['git_longpaths']}" if a["git_longpaths"] else "--unset core.longpaths"))
    return out if len(out) > 1 else []


if __name__ == "__main__":
    if sys.argv[1] == "save":
        there = Path(sys.argv[2]).exists()
        try:
            save(*sys.argv[2:4])
        except BaseException:
            if not there and Path(sys.argv[2]).exists():
                print(f"저장이 끝나지 않음: {sys.argv[2]} 에 설정 파일 사본이 남아 있음 — 비교에 쓰지 말고 지운 뒤 다시 저장", file=sys.stderr)
            raise
    else:
        for d in sys.argv[2:4]:
            if not (Path(d) / "state.json").is_file():
                sys.exit(f"거부: {d} 에 state.json 이 없음 — 저장이 끝나지 않은 폴더")
        a, b = (json.loads((Path(d) / "state.json").read_text(encoding="utf-8")) for d in sys.argv[2:4])
        lines = undo(sys.argv[2], a, b)
        print("\n".join(lines) or "바뀐 것 없음")
