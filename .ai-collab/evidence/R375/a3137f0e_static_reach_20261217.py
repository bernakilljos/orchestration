"""a3137f0e 보완: 미증명 지점의 파일이 실제 진입점에서 «실행 코드» 로 이어지는지 구문 분석으로 확인 (읽기 전용).

간선으로 인정: Python import·동적 적재·프로세스 실행 호출의 인자(AST) · 셸/배치의 실행 줄(주석·echo 제외) · settings.json 훅 · CI 단계 ·
명령 문서(plugins/*/commands)의 실행 블록. 문자열 언급·문서·주석·docstring 은 인정하지 않는다.
결과 = 정적 실행 경로 존재(파일 단위). 그 줄이 실제 실행됐다는 뜻은 아님 (조건 분기·동적 이름은 UNKNOWN)."""
import ast
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EXT = (".py", ".sh", ".bat", ".cmd", ".ps1", ".vbs", ".js")
SPAWN = {"run", "Popen", "call", "check_output", "check_call", "system", "spec_from_file_location", "import_module", "run_path",
         "run_tree", "_run", "spawn", "_spawn", "SourceFileLoader", "execv", "execvp", "startfile"}
REF = re.compile(r"[\w.-]+\.(?:py|sh|bat|cmd|ps1|vbs|js)\b")
SHELL_RUN = re.compile(r"(?:^|[\s;&|(\"'@])(?:bash|sh|python3?|py|pythonw|node|source|call|nohup|start|cmd|powershell|pwsh|wscript|cscript|exec|\.)(?:\.exe)?[\"']?\s"
                       r"|\$\{?(?:PY|PYTHON|PYBIN|BASH|PY_BIN)\w*\}?|%\w*PY\w*%", re.I)


def main():
    files = [f for f in subprocess.run(["git", "-c", "core.quotepath=off", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                                       encoding="utf-8").stdout.split("\n") if f]
    code = [f for f in files if f.endswith(EXT)]
    by_name = defaultdict(list)
    for f in code:
        by_name[f.rsplit("/", 1)[-1]].append(f)

    def pick(name, src):
        c = by_name.get(name) or []
        if len(c) <= 1:
            return c
        d = src.rsplit("/", 1)[0]
        near = [x for x in c if x.rsplit("/", 1)[0] == d]
        return near or [x for x in c if x.startswith(".claude/")] or c

    edges, unparsed, roots = defaultdict(dict), [], {}

    def add(src, names, kind, line):
        for n in names:
            for t in pick(n, src):
                if t != src:
                    edges[src].setdefault(t, (kind, line))

    def read(f):
        return (ROOT / f).read_text(encoding="utf-8", errors="replace")

    def py(f):
        try:
            tree = ast.parse(read(f))
        except SyntaxError:
            unparsed.append(f)
            return
        src_text = read(f)
        modstr = defaultdict(set)
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.For, ast.comprehension)):
                val = n.value if isinstance(n, ast.Assign) else n.iter
                got = {x.value.split(".")[-1] + ".py" for x in ast.walk(val)
                       if isinstance(x, ast.Constant) and isinstance(x.value, str) and re.fullmatch(r"[A-Za-z_][\w.]*", x.value)}
                for y in ast.walk(val):
                    if isinstance(y, ast.Name):
                        got |= modstr.get(y.id, set())
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    for x in ast.walk(t):
                        if isinstance(x, ast.Name):
                            modstr[x.id] |= got
        consts = defaultdict(set)                                # 변수 이름 → 그 변수에 담긴 파일 이름들 (모듈 전체 합집합)
        def names_in(node):
            out = set()
            for x in ast.walk(node):
                if isinstance(x, ast.Constant) and isinstance(x.value, str) and len(x.value) < 300:
                    out |= set(REF.findall(x.value))
                elif isinstance(x, ast.Name):
                    out |= consts.get(x.id, set())
                elif isinstance(x, ast.Attribute):
                    out |= consts.get(x.attr, set())
            return out
        for _ in range(3):                                       # 변수 → 변수 전달
            for n in ast.walk(tree):
                if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                    v = names_in(n.value)
                    tg = n.targets if isinstance(n, ast.Assign) else [n.target]
                elif isinstance(n, (ast.For, ast.comprehension)):      # 목록을 돌며 실행하는 표(디스패처)
                    v, tg = names_in(n.iter), [n.target]
                else:
                    continue
                for t in tg:
                    for x in ast.walk(t):
                        k = x.id if isinstance(x, ast.Name) else x.attr if isinstance(x, ast.Attribute) else None
                        if k and v:
                            consts[k] |= v
        wrappers = {fn.name for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.args.args
                    and any(isinstance(c, ast.Call) and (getattr(c.func, "attr", None) or getattr(c.func, "id", None)) in SPAWN
                            and {x.id for x in ast.walk(c) if isinstance(x, ast.Name)} & {a.arg for a in fn.args.args}
                            for c in ast.walk(fn))}                    # 받은 이름을 실행하는 같은 파일 안 래퍼 함수
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                add(f, [a.name.split(".")[-1] + ".py" for a in n.names], "import", n.lineno)
            elif isinstance(n, ast.ImportFrom):
                add(f, [(n.module or "").split(".")[-1] + ".py"] + [a.name + ".py" for a in n.names], "import", n.lineno)
            elif isinstance(n, ast.Call):
                fn = n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id if isinstance(n.func, ast.Name) else ""
                if fn == "import_module" or (fn in wrappers and "import_module" in src_text):   # 모듈 이름 표로 적재하는 디스패처
                    mods = {x.value.split(".")[-1] + ".py" for a in n.args for x in ast.walk(a)
                            if isinstance(x, ast.Constant) and isinstance(x.value, str) and re.fullmatch(r"[\w.]+", x.value)}
                    for a in n.args:
                        for x in ast.walk(a):
                            if isinstance(x, ast.Name):
                                mods |= modstr.get(x.id, set())
                    add(f, mods, "모듈 이름 적재", n.lineno)
                if fn in SPAWN or fn in wrappers:
                    add(f, names_in(n), "실행·적재 호출(%s)" % fn, n.lineno)

    def shell(f, text, kind="셸 실행 줄"):
        var = defaultdict(set)                                   # 셸 변수에 담긴 스크립트 이름 (SCRIPT=…/x.sh → bash "$SCRIPT")
        for i, ln in enumerate(text.split("\n"), 1):
            s = ln.strip()
            if not s or s.startswith(("#", "::", "'", "//")) or (re.match(r"(?i)@?(rem|echo|printf)\b", s) and "$(" not in s):
                continue
            m = re.match(r"(?i)(?:local |export |set \"?)?([A-Za-z_]\w*)=(.*)$", s)
            if m and REF.search(m.group(2)) and "$(" not in m.group(2):
                var[m.group(1)] |= set(REF.findall(m.group(2)))
                continue
            names = REF.findall(s) + [x for v in re.findall(r"\$\{?([A-Za-z_]\w*)|[%!]([A-Za-z_]\w*)[%!]", s) for x in var.get(v[0] or v[1], ())]
            if names and (SHELL_RUN.search(s + " ") or re.match(r"[\"']?[\w./$%{}~-]*\.(sh|bat|cmd)\b", s)):
                add(f, names, kind, i)

    for f in code:
        if "/tests/" in f:
            continue                                             # 시험에서 부르는 것은 운영 호출로 세지 않음
        if f.endswith(".py"):
            py(f)
        else:
            shell(f, read(f))
    for f in files:
        if f in (".claude/settings.json", "setup/templates/settings.template.json") or f.startswith(".github/workflows/"):
            roots[f] = "훅 등록" if f.endswith(".json") else "CI 단계"
            if f.endswith(".json"):
                add(f, REF.findall(" ".join(re.findall(r'"command":\s*"((?:[^"\\]|\\.)*)"', read(f)))), "훅 등록", 0)
            else:
                shell(f, read(f), "CI 단계")
        elif re.match(r"plugins/[^/]+/(commands|skills)/.*\.md$|\.claude/commands/.*\.md$", f):
            roots[f] = "명령 문서 실행 블록"
            for b in re.findall(r"```(?:bash|sh|powershell|bat|cmd)?\n(.*?)```|!`([^`]+)`", read(f), re.S):
                shell(f, b[0] or b[1], "명령 문서 실행 블록")
        elif re.match(r"setup/[^/]+\.(bat|sh|cmd)$|[^/]+\.(bat|cmd|sh)$", f):
            roots[f] = "사용자가 직접 실행하는 설치·실행 파일"
        elif re.match(r"\.claude/scripts/[^/]*(pre-commit|pre-push|post-merge)[^/]*$", f):
            roots[f] = "git 훅"

    prev = {r: None for r in roots}
    q = deque(roots)
    while q:
        a = q.popleft()
        for b, e in edges.get(a, {}).items():
            if b not in prev:
                prev[b] = (a, *e)
                q.append(b)

    def path(f):
        out = []
        while prev.get(f):
            a, k, ln = prev[f]
            out.append("%s:%d (%s)" % (a, ln, k))
            f = a
        return out[::-1]

    sys.path.insert(0, str(HERE))
    from a3137f0e_env_ledger_20261217 import SOURCE, classify_row
    rows = json.loads(SOURCE.read_text(encoding="utf-8"))["rows"]
    ok = ("invocation_proven", "direct_entry_proven")
    res, per = Counter(), {}
    for r in rows:
        c, f = classify_row(r), r.get("file", "")
        if c in ok:
            res["기존 증명"] += 1
            continue
        if f not in set(files):
            st = "파일 없음(이후 삭제·이동)"
        elif f in roots:
            st = "진입점 자체"
        elif f in prev:
            st = "정적 실행 경로 확인"
        elif "/tests/" in f:
            st = "시험 전용"
        else:
            st = "경로 없음(수동 실행·동적 호출·고아 후보)"
        res[st] += 1
        e = per.setdefault(f, {"status": st, "rows": 0, "was": Counter(), "path": path(f) if st == "정적 실행 경로 확인" else []})
        e["rows"] += 1
        e["was"][c] += 1
    out = {"points": len(rows), "result": dict(res), "graph": {"nodes": len(code), "edges": sum(len(v) for v in edges.values()),
           "roots": dict(Counter(roots.values())), "unparsed": unparsed},
           "files": {k: {**v, "was": dict(v["was"])} for k, v in sorted(per.items())}}
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in out.items() if k != "files"}, ensure_ascii=False, indent=1))
    for k, v in out["files"].items():
        if v["status"] != "정적 실행 경로 확인":
            print(v["status"], v["rows"], k)


if __name__ == "__main__":
    main()
