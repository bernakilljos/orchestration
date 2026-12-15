"""R375 996f622c «간접호출_버전_자식상속_원문범위매핑» (2026-12-15) — 12-13 근사치(180+·20+)를 AST 정확 집계로 대체.

파이썬: subprocess.run/Popen/call/check_call/check_output · os.system/startfile/popen 호출마다
  파일:줄·함수 · 창 플래그 인자(creationflags/startupinfo 식) · 자식 상속 관련 인자(close_fds·start_new_session·
  DETACHED/NEW_PROCESS_GROUP·stdin/stdout) · shell=True · 같은 함수/모듈의 버전·OS 분기(os.name·sys.platform·
  sys.version_info·platform.) · 원문 범위 분류(경로 기준).
간접 호출: spawn 을 직접 하는 함수(wrapper) 를 다른 함수가 부르는 지점 — 모듈 안 이름 호출 + `from X import f`/`X.f` 1단계.
셸 스크립트(.bat/.cmd/.ps1/.sh): start(/b·/min 여부)·Start-Process(-WindowStyle Hidden·-NoNewWindow)·cmd /k·schtasks /create.
읽기 전용 · 경로 저장소 상대.  사용: python -X utf8 996f622c_spawn_ast_map_20261215.py > 결과.json
"""
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[2]
DIRS = [".claude/hooks", ".claude/scripts", "plugins", "setup"]
SKIP = ("/tests/", "/test_", "/test-", "/backups/", "/node_modules/", "/_archive/", "/archive/")
SPAWN = {("subprocess", f) for f in ("run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput")} | \
        {("os", f) for f in ("system", "startfile", "popen", "spawnl", "spawnv", "execv", "execvp")}
VER_RX = re.compile(r"os\.name|sys\.platform|sys\.version_info|platform\.(system|release|version)|IS_WIN|_WIN\b")

SCOPES = [  # 원문 범위: 창 방지/wrapper/Hook/launcher/스케줄러/전파/캡처/MCP/statusline/Windows shell
    ("statusline", re.compile(r"statusline")),
    ("mcp", re.compile(r"mcp")),
    ("capture", re.compile(r"screenshot|capture|playwright|render-|verify-image|smoke-test")),
    ("propagation", re.compile(r"merge-to-target|install-to|sync-|propagat|deploy|install")),
    ("scheduler", re.compile(r"schtask|scheduler|watchdog|cron|daily-|orca-10min|loop")),
    ("launcher", re.compile(r"-auto|launch|claude-terminal|worker|broker|runner|dispatch")),
    ("window_guard", re.compile(r"_common\.py|visible-window|win_spawn|consoleless|cli_sentinel")),
    ("hook", re.compile(r"^\.claude/hooks/|/hooks/")),
]


def scope_of(rel):
    for name, rx in SCOPES:
        if rx.search(rel):
            return name
    return "script"


def files(exts):
    out = []
    for d in DIRS:
        b = ROOT / d
        if b.exists():
            for p in b.rglob("*"):
                r = "/" + p.relative_to(ROOT).as_posix()
                if p.is_file() and p.suffix.lower() in exts and not any(s in r for s in SKIP):
                    out.append(p)
    return sorted(out)


def dotted(n):
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
    return ".".join(reversed(parts))


class V(ast.NodeVisitor):
    def __init__(self, src, rel):
        self.src, self.rel = src, rel
        self.stack, self.calls, self.spawns, self.aliases = [], [], [], {}

    def visit_Import(self, n):
        for a in n.names:
            self.aliases[a.asname or a.name] = a.name

    def visit_ImportFrom(self, n):
        for a in n.names:
            self.aliases[a.asname or a.name] = f"{n.module}.{a.name}" if n.module else a.name

    def _fn(self, n):
        self.stack.append(n)
        self.generic_visit(n)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _fn

    def visit_Call(self, n):
        d = dotted(n.func)
        head, _, tail = d.rpartition(".")
        head = self.aliases.get(head, head)
        if not head and d in self.aliases:          # from subprocess import run
            head, _, tail = self.aliases[d].rpartition(".")
        fn = self.stack[-1] if self.stack else None
        fname = fn.name if fn else "<module>"
        if (head, tail) in SPAWN:
            kw = {k.arg: ast.get_source_segment(self.src, k.value) or "?" for k in n.keywords if k.arg}
            body = ast.get_source_segment(self.src, fn) if fn else self.src
            flag = kw.get("creationflags")
            self.spawns.append({
                "file": self.rel, "line": n.lineno, "func": fname, "api": f"{head}.{tail}", "scope": scope_of(self.rel),
                "creationflags": flag, "startupinfo": kw.get("startupinfo"),
                "flag_kind": ("none" if flag is None and "startupinfo" not in kw and "**" not in (ast.get_source_segment(self.src, n) or "")
                              else "kwargs_spread" if flag is None and "startupinfo" not in kw
                              else "dynamic_helper" if flag and re.search(r"creationflags\(|_cf\(|_nowin|NO_WINDOW_FLAGS|_flags\(", flag)
                              else "constant" if flag else "startupinfo_only"),
                "shell_true": kw.get("shell") == "True",
                "inherit": {k: kw[k] for k in ("close_fds", "start_new_session", "stdin", "stdout", "stderr", "env") if k in kw},
                "detached": bool(flag and re.search(r"DETACHED|NEW_PROCESS_GROUP|BREAKAWAY", flag)),
                "version_guard": bool(VER_RX.search(body or "")),
                "timeout": "timeout" in kw,
            })
        elif d and fn is not None:
            self.calls.append((fname, d, self.aliases.get(d.split(".")[0], d.split(".")[0]), n.lineno))
        self.generic_visit(n)


SH = {
    "start_visible": re.compile(r"(?i)(^|[\s&|(])start\s+(?!.*(/b\b|/min\b|//b\b))"),
    "start_hidden": re.compile(r"(?i)(^|[\s&|(])start\s+.*(/b\b|/min\b|//b\b)"),
    "cmd_k": re.compile(r"(?i)\bcmd(\.exe)?\s+/k\b"),
    "start_process_hidden": re.compile(r"(?i)Start-Process\b.*(-WindowStyle\s+Hidden|-NoNewWindow)"),
    "start_process_visible": re.compile(r"(?i)Start-Process\b(?!.*(-WindowStyle\s+Hidden|-NoNewWindow))"),
    "schtasks_create": re.compile(r"(?i)\bschtasks(\.exe)?\s+/create\b"),
    "ps_hidden": re.compile(r"(?i)powershell(\.exe)?\s.*-WindowStyle\s+Hidden"),
}
COMMENT = re.compile(r"(?i)^\s*(#|rem\b|::|@rem\b)")
ECHO = re.compile(r"(?i)^\s*@?(echo|write-host|printf)\b")


def main():
    spawns, wrappers, calls = [], defaultdict(set), []
    for p in files({".py"}):
        rel = p.relative_to(ROOT).as_posix()
        src = p.read_text(encoding="utf-8", errors="replace")
        try:
            t = ast.parse(src)
        except SyntaxError:
            continue
        v = V(src, rel)
        v.visit(t)
        spawns += v.spawns
        for s in v.spawns:
            if s["func"] != "<module>":
                wrappers[(rel, s["func"])].add(s["flag_kind"])
        calls += [(rel,) + c for c in v.calls]
    # 간접 호출: wrapper 이름을 다른 함수가 부르는 지점 (같은 모듈 · 또는 모듈 이름으로 import 한 것)
    by_name = defaultdict(list)
    for (rel, fn), kinds in wrappers.items():
        by_name[fn].append((rel, kinds))
    indirect = []
    for rel, caller, d, root, line in calls:
        name = d.rsplit(".", 1)[-1]
        for wrel, kinds in by_name.get(name, []):
            mod = Path(wrel).stem.replace("-", "_")
            same = wrel == rel and "." not in d
            imported = mod in root or mod in d
            if (same or imported) and not (wrel == rel and caller == name):
                indirect.append({"file": rel, "line": line, "caller": caller, "wrapper": f"{wrel}:{name}",
                                 "wrapper_flags": sorted(kinds), "scope": scope_of(rel)})
    sh = []
    for p in files({".bat", ".cmd", ".ps1", ".sh"}):
        rel = p.relative_to(ROOT).as_posix()
        for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if COMMENT.match(ln) or ECHO.match(ln):
                continue
            for k, rx in SH.items():
                if rx.search(ln) and not (k.startswith("start_") and p.suffix == ".ps1" and "Start-Process" not in ln and k in ("start_visible", "start_hidden")):
                    sh.append({"file": rel, "line": i, "kind": k, "scope": scope_of(rel), "code": ln.strip()[:140]})
    out = {
        "py_files": len(files({".py"})), "spawn_sites": len(spawns),
        "by_api": dict(Counter(s["api"] for s in spawns)),
        "by_flag_kind": dict(Counter(s["flag_kind"] for s in spawns)),
        "by_scope_flag": {f"{a}|{b}": n for (a, b), n in sorted(Counter((s["scope"], s["flag_kind"]) for s in spawns).items())},
        "shell_true": [f"{s['file']}:{s['line']}" for s in spawns if s["shell_true"]],
        "detached": [f"{s['file']}:{s['line']}" for s in spawns if s["detached"]],
        "start_new_session": [f"{s['file']}:{s['line']}" for s in spawns if "start_new_session" in s["inherit"]],
        "version_guarded": sum(s["version_guard"] for s in spawns),
        "no_timeout_run": sum(1 for s in spawns if not s["timeout"] and s["api"] in ("subprocess.run", "subprocess.check_output", "subprocess.call")),
        "wrappers": len(wrappers), "indirect_calls": len(indirect),
        "indirect_by_wrapper_flag": dict(Counter("|".join(x["wrapper_flags"]) for x in indirect)),
        "shell_by_kind": dict(Counter(x["kind"] for x in sh)),
        "spawns": spawns, "indirect": indirect, "shell": sh,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
