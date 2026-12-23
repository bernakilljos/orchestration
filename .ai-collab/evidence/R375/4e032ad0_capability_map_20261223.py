"""R375 4e032ad0424c35ff — 등록 대상(merge-targets.txt)별 capability → 실제 호출·로드 매핑 실행 (2026-12-23).

실행: python -B .ai-collab/evidence/R375/4e032ad0_capability_map_20261223.py
- 대상 = .claude/state/merge-targets.txt 에 등록된 프로젝트만 (동적 · 하드코딩 없음) + 기준 kit.
- 읽기 전용: settings.json 파싱 · 파일 해시 · .py 는 메모리 compile · .sh 는 bash -n · DB 는 file:?mode=ro · 비밀 값은 읽지 않음(이름·존재·해시만).
- 업데이트/repair 경로: merge-to-target.py 를 «미리보기»(--apply 없음)로 대상의 임시 복사본에 실행 ·
  감사 훅이 kit .claude/state·실제 대상 아래 쓰기 시도를 기록하고 막는다(PermissionError) → 미리보기가 쓰기 없이 끝나는지 실측.
"""
import ast
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_suffix("")
STATE = (ROOT / ".claude" / "state").resolve()
TARGETS = [Path(x.strip()) for x in (STATE / "merge-targets.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
TMP = Path(tempfile.mkdtemp(prefix="r4e03_"))
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASH = shutil.which("bash")
SCRIPT_RX = re.compile(r"(?:\.claude|plugins)/[\w./-]+?\.(?:sh|py|ps1|bat|cmd|js)\b")
# kit 기준 = git HEAD 트리 (전파는 커밋된 판만 보냄 · 작업본 미커밋 편집과 구분)
_lt = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "-r", "HEAD", "--", ".claude", "plugins"], capture_output=True, text=True,
                     encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
KIT_TREE = {ln.split("\t", 1)[1]: ln.split()[2] for ln in _lt.splitlines() if "\t" in ln and ln.split()[1] == "blob"}


_CF = subprocess.Popen(["git", "-C", str(ROOT), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def head_bytes(sha: str) -> bytes:
    _CF.stdin.write((sha + "\n").encode())
    _CF.stdin.flush()
    hdr = _CF.stdout.readline().split()
    n = int(hdr[2])
    data = _CF.stdout.read(n)
    _CF.stdout.read(1)
    return data


def eol_only(p: Path, sha: str) -> bool:
    """내용이 줄바꿈(CRLF↔LF)만 다른지 — 다르면 False."""
    try:
        return p.read_bytes().replace(b"\r\n", b"\n") == head_bytes(sha).replace(b"\r\n", b"\n")
    except Exception:  # noqa: BLE001
        return False


def gitsha(p: Path):
    try:
        b = p.read_bytes()
    except OSError:
        return None
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()



def sha16(p: Path):
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def ver(cmd):
    exe = shutil.which(cmd[0])
    if not exe:
        return {"found": False}
    try:
        q = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                           creationflags=NOWIN)
        return {"found": True, "path_dir_kind": "PATH", "out": (q.stdout or q.stderr).strip().splitlines()[0][:120], "rc": q.returncode}
    except Exception as e:  # noqa: BLE001
        return {"found": True, "error": type(e).__name__}


def syntax(p: Path):
    if p.suffix == ".py":
        try:
            compile(p.read_text(encoding="utf-8", errors="strict"), str(p), "exec", dont_inherit=True)
            return "ok"
        except SyntaxError as e:
            return f"SyntaxError:{e.lineno}"
        except UnicodeDecodeError:
            return "utf8-decode-error"
    if p.suffix == ".sh" and BASH:
        q = subprocess.run([BASH, "-n", str(p)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, creationflags=NOWIN)
        return "ok" if q.returncode == 0 else f"bash-n rc {q.returncode}: {q.stderr.strip()[:120]}"
    return "not-checked"


def settings_map(base: Path):
    s = base / ".claude" / "settings.json"
    if not s.is_file():
        return {"exists": False}
    d = json.loads(s.read_text(encoding="utf-8"))
    hooks = d.get("hooks") or {}
    ev_rows, files, dup = {}, {}, []
    for ev, groups in hooks.items():
        seen = Counter()
        n = 0
        for g in groups or []:
            for h in g.get("hooks") or []:
                cmd = str(h.get("command") or "")
                n += 1
                seen[(g.get("matcher"), cmd)] += 1
                for m in SCRIPT_RX.findall(cmd.replace("\\", "/")):
                    files.setdefault(m, set()).add(ev)
        dup += [f"{ev}:{k[0]}:{k[1][:60]}" for k, c in seen.items() if c > 1]
        ev_rows[ev] = n
    fmap = []
    for rel, evs in sorted(files.items()):
        p = base / rel
        fmap.append({"file": rel, "events": sorted(evs), "exists": p.is_file(), "sha16": sha16(p) if p.is_file() else None,
                     "same_as_kit_head": (gitsha(p) == KIT_TREE.get(rel)) if p.is_file() and rel in KIT_TREE else None,
                     "same_ignoring_eol": (gitsha(p) == KIT_TREE.get(rel) or eol_only(p, KIT_TREE[rel])) if p.is_file() and rel in KIT_TREE else None,
                     "syntax": syntax(p) if p.is_file() else None})
    sl = (d.get("statusLine") or {}).get("command")
    slf = [base / m for m in SCRIPT_RX.findall(str(sl or "").replace("\\", "/"))]
    noop = sum(1 for gs in hooks.values() for g in gs or [] for h in g.get("hooks") or [] if str(h.get("command") or "").strip() == "true")
    return {"exists": True, "events": ev_rows, "noop_true_commands": noop, "hook_entries": sum(ev_rows.values()), "duplicate_entries": dup,
            "hook_files": fmap, "statusline": {"command_files": [str(x.relative_to(base)) for x in slf],
                                                "exists": all(x.is_file() for x in slf) if slf else None,
                                                "syntax": [syntax(x) for x in slf if x.is_file()]},
            "permissions_allow_n": len(((d.get("permissions") or {}).get("allow")) or []),
            "env_keys": sorted((d.get("env") or {}).keys()),
            "enabled_plugins": sorted((d.get("enabledPlugins") or {}).keys())}


def asset_diff(base: Path):
    out = {}
    for sub in ("rules", "skills", "commands", "agents", "hooks", "scripts/lib", "templates"):
        kd, td = ROOT / ".claude" / sub, base / ".claude" / sub
        if not kd.is_dir() and not td.is_dir():
            continue
        def files(d):
            if not d.is_dir():
                return {}
            return {p.relative_to(d).as_posix(): p for p in d.rglob("*") if p.is_file()
                    and "__pycache__" not in p.parts and "tests" not in p.parts and not p.name.endswith((".pyc", ".lock"))}
        pre = f".claude/{sub}/"
        kf = {r[len(pre):]: r for r in KIT_TREE if r.startswith(pre) and "/tests/" not in r and "__pycache__" not in r}
        tf = files(td)
        diff = [r for r in kf.keys() & tf.keys() if gitsha(tf[r]) != KIT_TREE[kf[r]]]
        real = [r for r in diff if not eol_only(tf[r], KIT_TREE[kf[r]])]
        out[sub] = {"kit": len(kf), "target": len(tf), "missing_in_target": sorted(kf.keys() - tf.keys())[:15],
                    "missing_n": len(kf.keys() - tf.keys()), "extra_in_target_n": len(tf.keys() - kf.keys()),
                    "content_diff_n": len(diff), "content_diff_eol_only_n": len(diff) - len(real),
                    "content_diff_real_n": len(real), "content_diff_real": sorted(real)[:15]}
    return out


def import_check(base: Path):
    lib = base / ".claude/scripts/lib"
    local = {p.stem for p in (ROOT / ".claude/scripts/lib").glob("*.py")}
    have = {p.stem for p in lib.glob("*.py")} if lib.is_dir() else set()
    missing = Counter()
    n = 0
    for d in (base / ".claude/scripts", base / ".claude/hooks"):
        for p in d.rglob("*.py") if d.is_dir() else []:
            if "__pycache__" in p.parts or "tests" in p.parts:
                continue
            n += 1
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                missing[f"SYNTAX:{p.relative_to(base).as_posix()}"] += 1
                continue
            for node in ast.walk(tree):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
                for m in names:
                    top = m.split(".")[0]
                    if top in local and top not in have:
                        missing[top] += 1
    return {"py_files": n, "kit_lib_modules": len(local), "target_lib_modules": len(have),
            "imports_of_kit_lib_missing_in_target": dict(missing)}


def db_map(base: Path, kit_tables=None):
    p = base / ".claude/state/orca.db"
    if not p.is_file():
        return {"exists": False}
    try:
        c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=2)
        tabs = sorted(r[0] for r in c.execute("select name from sqlite_master where type='table'"))
        uv = c.execute("pragma user_version").fetchone()[0]
        c.close()
    except sqlite3.Error as e:
        return {"exists": True, "error": f"{type(e).__name__}: {e}"}
    out = {"exists": True, "tables": len(tabs), "user_version": uv}
    if kit_tables is not None:
        out["missing_vs_kit"] = sorted(set(kit_tables) - set(tabs))
        out["extra_vs_kit_n"] = len(set(tabs) - set(kit_tables))
    out["_tables"] = tabs
    return out


def secrets_preserved(base: Path):
    out = {}
    for rel in (".env", ".claude/settings.local.json", ".mcp.json", "CLAUDE.md"):
        p, k = base / rel, ROOT / rel
        out[rel] = {"exists": p.is_file(), "same_as_kit": (sha16(p) == sha16(k)) if p.is_file() and k.is_file() else None}
    m = base / ".mcp.json"
    if m.is_file():
        try:
            out[".mcp.json"]["servers"] = sorted((json.loads(m.read_text(encoding="utf-8")).get("mcpServers") or {}).keys())
        except Exception as e:  # noqa: BLE001
            out[".mcp.json"]["servers"] = f"parse {type(e).__name__}"
    return out


res = {"tmp": str(TMP), "targets_registered": [t.name for t in TARGETS]}
res["runtimes"] = {k: ver(v) for k, v in {
    "python": [sys.executable.replace("\\", "/").split("/")[-1].replace(".exe", ""), "--version"],
    "git": ["git", "--version"], "bash": ["bash", "--version"], "node": ["node", "--version"], "npm": ["npm", "--version"],
    "svn": ["svn", "--version", "--quiet"], "powershell": ["powershell", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"],
    "claude": ["claude", "--version"]}.items()}
res["runtimes"]["python"]["this_interpreter"] = sys.version.split()[0]
kit_db = db_map(ROOT)
kit_tables = kit_db.pop("_tables", [])
res["kit"] = {"settings": settings_map(ROOT), "db": kit_db}
try:
    q = subprocess.run(["schtasks", "/query", "/fo", "csv", "/v", "/nh"], capture_output=True, text=True, encoding="mbcs",
                       errors="replace", timeout=90, creationflags=NOWIN)
    sched = q.stdout.splitlines()
except Exception:  # noqa: BLE001
    sched = []
res["targets"] = {}
for t in TARGETS:
    row = {"exists": t.is_dir()}
    if not t.is_dir():
        res["targets"][t.name] = row
        continue
    row["settings"] = settings_map(t)
    row["assets"] = asset_diff(t)
    row["imports"] = import_check(t)
    db = db_map(t, kit_tables)
    db.pop("_tables", None)
    row["db"] = db
    row["preserved"] = secrets_preserved(t)
    row["scheduler_rows_referencing_target"] = sum(1 for x in sched if str(t).lower() in x.lower())
    res["targets"][t.name] = row
res["scheduler_rows_referencing_kit"] = sum(1 for x in sched if str(ROOT).lower() in x.lower())

# 업데이트/repair 미리보기 — 대상 임시 복사본에 merge-to-target (쓰기 시도 차단·기록)
SITE = TMP / "site"
SITE.mkdir()
SITE.joinpath("sitecustomize.py").write_text(r'''
import os, sys, json, threading
from urllib.parse import unquote
_LOG = os.environ["R4E_LOG"]
_FORBID = [x.lower().replace("\\", "/").rstrip("/") + "/" for x in os.environ["R4E_FORBID"].split(os.pathsep) if x]
_busy = threading.local()
def _hook(ev, args):
    if getattr(_busy, "on", False): return
    p = None
    try:
        if ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
            mode = str(args[1] or "") if len(args) > 1 else ""
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            if any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)):
                p = os.path.realpath(os.path.abspath(os.fsdecode(args[0])))
        elif ev == "sqlite3.connect" and args:
            s = args[0] if isinstance(args[0], str) else os.fsdecode(args[0])
            if "mode=ro" not in unquote(s.partition("?")[2]).lower() and s != ":memory:":
                s2 = unquote(s[5:].partition("?")[0]) if s.lower().startswith("file:") else s
                if len(s2) > 2 and s2[0] == "/" and s2[2] == ":": s2 = s2[1:]
                p = os.path.realpath(os.path.abspath(s2))
        elif ev in ("os.remove", "os.rename", "os.replace", "os.mkdir", "shutil.rmtree", "os.rmdir") and args:
            p = os.path.realpath(os.path.abspath(os.fsdecode(args[0])))
    except Exception:
        return
    if p:
        q = p.lower().replace("\\", "/")
        if any(q.startswith(f) for f in _FORBID):
            _busy.on = True
            try:
                with open(_LOG, "a", encoding="utf-8") as fh: fh.write(json.dumps({"ev": ev, "path": q}) + "\n")
            finally:
                _busy.on = False
            raise PermissionError("r4e03 감사: 금지 경로 쓰기 차단 " + q)
sys.addaudithook(_hook)
''', encoding="utf-8")


def ignore_big(d, names):
    out = []
    for n in names:
        p = Path(d) / n
        if n in ("worktrees", "__pycache__", "node_modules", ".repair-sandbox"):
            out.append(n)
        elif p.is_file():
            try:
                if p.stat().st_size > 20 * 1024 * 1024:
                    out.append(n)
            except OSError:
                out.append(n)
    return out


prev = []
for t in TARGETS[:1]:                     # 미리보기는 대상 1곳 복사본만 (무거움 · 다른 회귀 시험 진행 중)
    copy = TMP / f"copy_{t.name}"
    t0 = time.time()
    shutil.copytree(t / ".claude", copy / ".claude", ignore=ignore_big, dirs_exist_ok=True)
    for f in ("CLAUDE.md",):
        if (t / f).is_file():
            shutil.copy2(t / f, copy / f)
    log = TMP / f"blocked_{t.name}.jsonl"
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_RUN_CONTEXT", "PYTEST_CURRENT_TEST", "CLAUDE_PROJECT_DIR")}
    env.update(R4E_LOG=str(log), R4E_FORBID=os.pathsep.join([str(STATE)] + [str(x) for x in TARGETS]),
               PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONPATH=str(SITE))
    t1 = time.time()
    try:
        q = subprocess.run([sys.executable, "-B", str(ROOT / ".claude/scripts/merge-to-target.py"), str(copy)], cwd=str(TMP),
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200,
                           creationflags=NOWIN)
        rc, so, se = q.returncode, q.stdout, q.stderr
    except subprocess.TimeoutExpired:
        rc, so, se = "timeout", "", ""
    blocked = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    prev.append({"target": t.name, "copy_sec": round(t1 - t0, 1), "sec": round(time.time() - t1, 1), "rc": rc,
                 "stdout_lines": len(so.splitlines()), "stdout_tail": so.strip().splitlines()[-15:],
                 "stderr_tail": se.strip().splitlines()[-8:], "blocked_writes": sorted({b["path"] for b in blocked})[:20],
                 "blocked_n": len(blocked)})
res["update_preview"] = prev

checks = {}
for name, row in res["targets"].items():
    if not row.get("exists"):
        checks[f"{name}: 대상 폴더 존재"] = False
        continue
    hf = row["settings"].get("hook_files") or []
    checks[f"{name}: 훅 등록 파일 전부 존재"] = all(h["exists"] for h in hf)
    checks[f"{name}: 훅 파일 문법(py compile·bash -n) 전부 ok"] = all(h["syntax"] in ("ok", "not-checked") for h in hf if h["exists"])
    checks[f"{name}: 훅 파일 kit HEAD 와 동일 (줄바꿈 차이 무시)"] = all(h["same_ignoring_eol"] is not False for h in hf if h["exists"])
    checks[f"{name}: 자산 내용 차이 (줄바꿈 제외) 0"] = all(v["content_diff_real_n"] == 0 for v in row["assets"].values())
    checks[f"{name}: 빈 true 훅 0 (kit 4f4a5b3b 제거분)"] = row["settings"].get("noop_true_commands") == 0
    checks[f"{name}: 같은 이벤트 중복 등록 0"] = not row["settings"].get("duplicate_entries")
    checks[f"{name}: 상태줄 wrapper 존재·문법 ok"] = bool(row["settings"]["statusline"]["exists"]) and all(
        x == "ok" for x in row["settings"]["statusline"]["syntax"])
    checks[f"{name}: kit lib import 누락 0"] = not row["imports"]["imports_of_kit_lib_missing_in_target"]
    checks[f"{name}: orca.db kit 표 누락 0"] = not (row["db"].get("missing_vs_kit") or []) if row["db"].get("exists") else False
    checks[f"{name}: .env·settings.local 이 kit 사본 아님(보존)"] = all(v["same_as_kit"] is not True for k, v in row["preserved"].items()
                                                                if k in (".env", ".claude/settings.local.json"))
for p in prev:
    checks[f"{p['target']}: 업데이트 미리보기 rc 0"] = p["rc"] == 0
    checks[f"{p['target']}: 업데이트 미리보기 금지 경로 쓰기 시도 0"] = p["blocked_n"] == 0
res["checks"] = checks
res["all_pass"] = all(checks.values())
OUT.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)
print("runtimes", json.dumps({k: v.get("out") for k, v in res["runtimes"].items()}, ensure_ascii=False))
print("preview", json.dumps(prev, ensure_ascii=False)[:1500])
print("all_pass", res["all_pass"], "tmp", TMP)
