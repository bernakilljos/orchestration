#!/usr/bin/env python
"""mcp-direct-launch — 사용자 범위 MCP 중 `cmd /c npx [-y] <패키지> …` 로 등록된 서버를 `node <진입 파일> …` 로 바꾼다.

R357 (2026-11-23 실측 · sequential-thinking 같은 서버 비교):
  cmd /c npx -y  = 프로세스 7개 (cmd·conhost·npx·cmd·node(npx-cli)·cmd·node) · 트리 private 157~181MB
  node 직접      = 프로세스 4개 · 57MB  → 서버 1개당 약 100MB · 세션 동안 계속 떠 있는 npx-cli node 가 사라짐
  또 npx -y 는 시작할 때마다 패키지 저장소를 확인해 세션 시작 경합 때 «30초 연결 시간 초과» 가 났다 (이번 세션 5개).

방식:
  1) 패키지를 고정 위치에 설치 — npx 캐시(_npx/<해시>) 는 이름이 바뀌고 지워질 수 있어 경로로 쓰지 않는다
     위치 = %LOCALAPPDATA%\\orca-mcp (Windows) · ~/.local/share/orca-mcp (그 밖) · ORCH_MCP_DIR 로 변경
  2) package.json 의 bin 으로 진입 파일을 찾고, 실제 MCP initialize 응답을 받은 서버만 바꾼다 (실패 = 그대로 둠)
  3) 인자·환경 변수·type 등 나머지 설정은 그대로 · 이전 등록은 .claude/state/mcp-direct-backup.json 에 보관
  4) 등록 변경은 공식 CLI 로만 (claude mcp remove -s user → claude mcp add-json -s user) · ~/.claude.json 직접 쓰기 X
  변경은 다음 세션부터 적용된다 (지금 떠 있는 서버는 그대로).
  5) 0faec58a (12-11 실측): PATH 의 node 가 Volta 같은 중계 프로그램이면 서버마다 «중계 node(8MB) → cmd → 실제 node» 3개가 뜬다
     → 등록 명령 = 실제 node (`node -p process.execPath` 로 그때그때 확인 · 코드에 경로 X) · 이미 직접 실행인 등록도 실제 node 로 맞춤
     · node 버전이 바뀌어 등록 경로가 사라지면 --auto 가 하루 대기 없이 바로 다시 맞춤

범위: 사용자(user) + 이 저장소의 local · 프로젝트 공유 .mcp.json 은 건드리지 않음
사용: python mcp-direct-launch.py --check | --apply [--only 이름,…] | --rollback [이름,…] | --auto (24시간에 1번 --apply)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / ".claude" / "logs" / "mcp-direct.log"
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import claude_env  # noqa: E402
import orch_names  # noqa: E402  정본 이름 맵·레거시 alias (단일 출처)


def _acct() -> str:
    """기본 계정 = 빈 글자(종전 파일 이름 그대로) · CLAUDE_CONFIG_DIR 계정 = 경로 지문 — 같은 서버 이름의 백업·하루 1번 표시가 섞이지 않게."""
    p = os.path.normcase(os.path.abspath(claude_env.user_json()))
    return "" if p == os.path.normcase(os.path.abspath(Path.home() / ".claude.json")) else "-" + hashlib.sha256(p.encode("utf-8")).hexdigest()[:8]


BACKUP = ROOT / ".claude" / "state" / f"mcp-direct-backup{_acct()}.json"
MARK = ROOT / ".claude" / "state" / f"mcp-direct-last{_acct()}.txt"
NOWIN = 0x08000000 if os.name == "nt" else 0


def base_dir() -> Path:
    _mcp_env = orch_names.env_get("ORCH_MCP_DIR")
    if _mcp_env:
        return Path(_mcp_env)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / orch_names.mcp_dir_name()
    return Path.home() / ".local" / "share" / orch_names.mcp_dir_name()


def log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def servers() -> list:
    """[(범위, 이름, 설정)] — 사용자 범위 + 이 저장소의 local 범위 (~/.claude.json projects[<저장소>].mcpServers)."""
    p = claude_env.user_json()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for n, e in (d.get("mcpServers") or {}).items():
        out.append(("user", n, e))
    want = os.path.normcase(os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or str(ROOT)))
    for key, proj in (d.get("projects") or {}).items():
        if isinstance(proj, dict) and os.path.normcase(os.path.abspath(key)) == want:
            for n, e in (proj.get("mcpServers") or {}).items():
                out.append(("local", n, e))
    return out


def parse_npx(entry: dict):
    """(패키지 지정, 패키지 이름, 나머지 인자) 또는 None — cmd /c npx [-y] pkg … · npx [-y] pkg …"""
    cmd = str(entry.get("command") or "")
    args = [str(a) for a in (entry.get("args") or [])]
    base = os.path.basename(cmd).lower()
    if base in ("cmd", "cmd.exe") and len(args) >= 2 and args[0].lower() == "/c" and args[1].lower() in ("npx", "npx.cmd"):
        rest = args[2:]
    elif base in ("npx", "npx.cmd"):
        rest = args
    else:
        return None
    while rest and rest[0] in ("-y", "--yes"):
        rest = rest[1:]
    if not rest or rest[0].startswith("-"):
        return None
    spec = rest[0]
    name = spec
    if spec.startswith("@"):
        at = spec.find("@", 1)
        name = spec if at < 0 else spec[:at]
    elif "@" in spec:
        name = spec.split("@", 1)[0]
    return spec, name, rest[1:]


def entry_file(base: Path, name: str):
    pj = base / "node_modules" / Path(*name.split("/")) / "package.json"
    try:
        d = json.loads(pj.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    b = d.get("bin")
    if isinstance(b, dict) and b:
        short = name.split("/")[-1]
        rel = b.get(short) or next(iter(b.values()))
    elif isinstance(b, str):
        rel = b
    else:
        rel = d.get("main")
    if not rel:
        return None
    f = (pj.parent / rel).resolve()
    return f if f.is_file() else None


def _kill_own_tree(pid: int):
    """트리 종료 정본 = 훅 공용 _common.kill_own_tree · 못 읽으면 None (taskkill 로 이어짐)."""
    try:
        d = str(ROOT / ".claude" / "hooks" / "prompt")
        if d not in sys.path:
            sys.path.append(d)
        from _common import kill_own_tree
        return kill_own_tree(pid)
    except Exception:  # noqa: BLE001
        return None


def _kill_tree(p) -> None:
    """띄운 프로세스와 그 하위 전부 종료 (Windows = taskkill /T · 그 밖 = 직계 kill) — probe·_run_tree 공용."""
    try:
        if os.name == "nt":
            if _kill_own_tree(p.pid):        # 12-28: 부하 때 taskkill 이 늦으면 손자(node)가 남던 것 → 이 프로세스 안에서 먼저 종료
                return
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=NOWIN, timeout=15)
        else:
            p.kill()
    except Exception:  # noqa: BLE001
        pass


def _run_tree(argv: list, timeout: float, cwd=None) -> subprocess.CompletedProcess:
    """R375 cfe06603 (12-11): subprocess.run(timeout) 은 기한이 지나면 직계(cmd.exe)만 죽이고, Windows 에선 이어서 communicate()
    를 기한 없이 다시 부른다 → npm.cmd 아래 손자 node 가 출력 통로를 쥐고 있으면 기한이 무효(무한 대기) · 손자도 남음.
    여기선 기한이 지나면 트리째 종료하고 짧게만 더 기다린 뒤 TimeoutExpired 를 그대로 올린다 (호출자는 실패로 기록)."""
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                         text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)   # 인자 고정 (호출자가 창 플래그를 넣을 수 없게)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def npm_install(base: Path, specs: list) -> bool:
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        log("npm 없음 — 설치 건너뜀")
        return False
    base.mkdir(parents=True, exist_ok=True)
    if not (base / "package.json").exists():
        (base / "package.json").write_text('{"name":"orca-mcp","private":true}\n', encoding="utf-8")
    try:
        p = _run_tree([npm, "install", "--prefix", str(base), "--no-audit", "--no-fund", "--loglevel=error", *specs],
                      600)
    except Exception as e:  # noqa: BLE001
        log("npm install 실패: %s" % e)
        return False
    if p.returncode != 0:
        log("npm install rc=%s %s" % (p.returncode, (p.stderr or "")[-400:]))
    return p.returncode == 0


def probe(cmd: list, env: dict | None, timeout: float = 30.0) -> bool:
    """MCP initialize 요청에 result 가 오면 True (서버 트리는 끝나면 정리)."""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env={**os.environ, **(env or {})}, creationflags=NOWIN)
    except Exception:  # noqa: BLE001
        return False
    req = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
           "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "orca-probe", "version": "1"}}}
    ok = {"v": False}

    def rd():
        try:
            p.stdin.write((json.dumps(req) + "\n").encode())
            p.stdin.flush()
            t_end = time.time() + timeout
            while time.time() < t_end:
                line = p.stdout.readline()
                if not line:
                    return
                try:
                    msg = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue          # 서버가 stdout 에 다른 줄을 먼저 쓰는 경우
                if msg.get("id") == 1 and "result" in msg:
                    ok["v"] = True
                    return
        except Exception:  # noqa: BLE001
            return
    th = threading.Thread(target=rd, daemon=True)
    th.start()
    th.join(timeout)
    _kill_tree(p)
    return ok["v"]


def real_node():
    """실제 node 실행 파일 — PATH 의 node 가 중계 프로그램(Volta 등)이어도 node 자신이 알려 주는 process.execPath · 확인 실패 = PATH 의 것."""
    n = shutil.which("node") or shutil.which("node.exe")
    if not n:
        return None
    try:
        p = _run_tree([n, "-p", "process.execPath"], 30)
        real = (p.stdout or "").strip().splitlines()[-1] if p.returncode == 0 and (p.stdout or "").strip() else ""
    except Exception:  # noqa: BLE001
        real = ""
    return real if real and os.path.isfile(real) else n


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def retarget_plan(node_exe, only=None):
    """이미 직접 실행(진입 파일이 orca-mcp 안)인데 등록 명령이 실제 node 가 아닌 것 → [(범위, 이름, 설정)]."""
    if not node_exe:
        return []
    base = os.path.normcase(os.path.abspath(base_dir()))
    out = []
    for scope, name, e in servers():
        if only and name not in only or not isinstance(e, dict):
            continue
        args = [str(a) for a in (e.get("args") or [])]
        cmd = str(e.get("command") or "")
        if not args or not os.path.basename(cmd).lower() in ("node", "node.exe"):
            continue
        if not os.path.normcase(os.path.abspath(args[0])).startswith(base + os.sep):
            continue
        if os.path.isabs(cmd) and _same_path(cmd, node_exe):
            continue
        out.append((scope, name, e))
    return out


def _missing_command() -> bool:
    """직접 실행 등록 중 명령 파일이 사라진 것 (node 버전 변경) — 하루 대기 없이 다시 맞춘다."""
    base = os.path.normcase(os.path.abspath(base_dir()))
    for _s, _n, e in servers():
        if not isinstance(e, dict):
            continue
        cmd, args = str(e.get("command") or ""), [str(a) for a in (e.get("args") or [])]
        if os.path.isabs(cmd) and args and os.path.normcase(os.path.abspath(args[0])).startswith(base + os.sep) and not os.path.isfile(cmd):
            return True
    return False


def claude_cli():
    return shutil.which("claude.exe") or shutil.which("claude") or shutil.which("claude.cmd")


def reregister(name: str, new: dict, scope: str = "user") -> bool:
    cli = claude_cli()
    if not cli:
        log("claude CLI 없음 — %s 재등록 못 함" % name)
        return False
    cwd = os.environ.get("CLAUDE_PROJECT_DIR") or str(ROOT)   # local 범위는 저장소 폴더 기준
    r1 = _run_tree([cli, "mcp", "remove", name, "-s", scope], 120, cwd=cwd)   # claude.cmd 중계여도 기한 = 트리째 (cfe06603)
    r2 = _run_tree([cli, "mcp", "add-json", name, json.dumps(new, ensure_ascii=False), "-s", scope], 120, cwd=cwd)
    if r2.returncode != 0:
        log("%s add-json 실패 rc=%s %s · remove rc=%s" % (name, r2.returncode, (r2.stderr or r2.stdout)[-300:], r1.returncode))
        return False
    return True


def load_backup() -> dict:
    try:
        return json.loads(BACKUP.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def save_backup(b: dict) -> None:
    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    tmp = BACKUP.with_suffix(".tmp")
    tmp.write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, BACKUP)


def plan(only=None):
    out = []
    for scope, name, e in servers():
        if only and name not in only or not isinstance(e, dict):
            continue
        r = parse_npx(e)
        if r:
            out.append((scope, name, e, *r))
    return out


def cmd_check(only=None) -> int:
    base = base_dir()
    rows = plan(only)
    if not rows:
        print("바꿀 대상 없음 (cmd /c npx 로 등록된 사용자 범위 MCP 0개)")
    for scope, name, e, spec, pkg, rest in rows:
        f = entry_file(base, pkg)
        print("%-6s %-22s %-45s → %s" % (scope, name, spec, ("node " + str(f)) if f else "(아직 설치 안 됨)"))
    return 0


def cmd_apply(only=None) -> int:
    base = base_dir()
    rows = plan(only)
    node = real_node()
    again = retarget_plan(node, only)
    if not rows and not again:
        log("apply: 대상 없음")
        print("대상 없음")
        return 0
    if not node:
        log("node 없음 — 중단")
        print("node 없음")
        return 1
    if rows:
        npm_install(base, sorted({spec for _s, _n, _e, spec, _p, _r in rows}))
    bk = load_backup()
    changed = 0
    for scope, name, e in again:
        new = dict(e)
        new["command"] = node
        if not probe([node] + [str(a) for a in e.get("args") or []], e.get("env") if isinstance(e.get("env"), dict) else None):
            log("%s: 실제 node 로 initialize 응답 없음 — 그대로 둠" % name)
            print("%-22s 그대로 (실제 node 응답 없음)" % name)
            continue
        bk.setdefault(name, {"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "scope": scope, "entry": e})   # 최초(npx) 등록 보존
        save_backup(bk)
        if reregister(name, new, scope):
            changed += 1
            log("%s: 명령 %s → %s (중계 node 제거)" % (name, e.get("command"), node))
            print("%-22s 바꿈 → %s" % (name, node))
    for scope, name, e, spec, pkg, rest in rows:
        f = entry_file(base, pkg)
        if not f:
            log("%s: 진입 파일 못 찾음 (%s) — 그대로 둠" % (name, pkg))
            print("%-22s 그대로 (진입 파일 없음)" % name)
            continue
        new = dict(e)
        new["command"] = node
        new["args"] = [str(f)] + rest
        if not probe([node, str(f)] + rest, e.get("env") if isinstance(e.get("env"), dict) else None):
            log("%s: 직접 실행 initialize 응답 없음 — 그대로 둠" % name)
            print("%-22s 그대로 (직접 실행 응답 없음)" % name)
            continue
        bk[name] = {"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "scope": scope, "entry": e}
        save_backup(bk)
        if reregister(name, new, scope):
            changed += 1
            log("%s: %s → node %s" % (name, " ".join([str(e.get("command"))] + [str(a) for a in e.get("args") or []]), f))
            print("%-22s 바꿈 → node %s" % (name, f))
        else:
            print("%-22s 실패 (로그 참고)" % name)
    return 0 if changed or not (rows or again) else 1


def cmd_rollback(only=None) -> int:
    bk = load_backup()
    n = 0
    for name, rec in list(bk.items()):
        if only and name not in only:
            continue
        if reregister(name, rec["entry"], rec.get("scope", "user")):
            log("%s: 되돌림" % name)
            del bk[name]
            n += 1
    save_backup(bk)
    print("되돌림 %d개" % n)
    return 0


def main(argv) -> int:
    only = None
    if "--only" in argv:
        i = argv.index("--only")
        only = set(argv[i + 1].split(",")) if i + 1 < len(argv) else None
    if "--rollback" in argv:
        i = argv.index("--rollback")
        names = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("-") else ""
        return cmd_rollback(set(names.split(",")) if names else None)
    if "--apply" in argv:
        return cmd_apply(only)
    if "--auto" in argv:
        try:
            if time.time() - MARK.stat().st_mtime < 86400 and not _missing_command():
                return 0
        except OSError:
            pass
        MARK.parent.mkdir(parents=True, exist_ok=True)
        MARK.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        if not plan() and not retarget_plan(real_node()):
            return 0
        return cmd_apply()
    return cmd_check(only)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
