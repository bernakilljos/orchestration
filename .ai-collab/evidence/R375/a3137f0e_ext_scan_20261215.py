"""R375 a3137f0e 보완 스캔 (2026-12-15) — 기존 a3137f0e_env_scan.py(VCS·셸·경로 786지점)가 덮지 않은
외부 명령 · AI 도구(CLI·API) · DB · 설정 훅 의존을 같은 파일 집합(+ settings.json 훅)에서 찾고,
자체 GitHub 협업 의존(보존 목록)을 코드에서 뽑는다. 읽기 전용 · 경로는 저장소 상대.

사용: python -X utf8 a3137f0e_ext_scan_20261215.py [저장소 루트] > 결과.json
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[2]
EXTS = {".py", ".sh", ".ps1", ".bat", ".cmd"}
DIRS = [".claude/hooks", ".claude/scripts", "plugins", "setup"]
SKIP = ("/tests/", "/test_", "/test-", "/backups/", "/node_modules/", "/.ai-collab/", "/_archive/", "/archive/")

EXT_CMDS = ["npm", "npx", "node", "gh", "schtasks", "code", "ffmpeg", "ffprobe", "tesseract", "dot",
            "winget", "choco", "docker", "curl", "wget", "ollama", "playwright", "pip", "uv", "sqlite3",
            "psql", "mysql", "reg", "netsh", "icacls", "wmic", "tasklist", "taskkill"]
AI_CLIS = ["claude", "codex", "gemini"]
AI_API = re.compile(r"^\s*(?:from|import)\s+(anthropic|openai|google\.generativeai|google\.genai|ollama|chromadb)\b"
                    r"|api\.anthropic\.com|api\.openai\.com|generativelanguage\.googleapis\.com|localhost:11434")
DB_RX = re.compile(r"sqlite3\.connect|\b(orca|sessions|improvement|approval)\.db\b|\bpsycopg|\bpymysql\b")
GUARD_RX = re.compile(r"shutil\.which|command -v|\bwhere(\.exe)?\b|Get-Command|FileNotFoundError|except\s|"
                      r"\|\|\s*(true|exit|return)|returncode|errorlevel|2>\s*/dev/null|-ErrorAction")
COMMENT = re.compile(r"^\s*(#|rem\b|::|@rem\b|//)", re.I)
MSG = re.compile(r"(?i)^\s*(echo\b|printf\b|@echo\b|write-host\b|write-output\b|print\()")


def cmd_rx(name):
    n = re.escape(name) + r"(?:\.exe|\.cmd)?"
    # 파이썬: 실행 인자 목록 첫 원소(["npm", ...]) · which/Get-Command 탐지 · os.system/run 문자열 첫 단어
    py = re.compile(r"(?<![\w\])])\[\s*[\"']" + n + r"[\"']\s*[,\]]|(?:which|find_spec|Find-Cmd|Get-Command)\(?\s*[\"']" + n + r"[\"']"
                    r"|(?:system|run|Popen|check_output|check_call|call)\(\s*[fr]?[\"']" + n + r"\s"
                    r"|^\s*def\s+\w*" + re.escape(name) + r"\w*\([^)]*=\s*[\"']" + n + r"[\"']")   # 탐지 함수 기본 인자 (render-motion._ffmpeg)
    # 셸: 문장 시작(줄 처음·; && || | $( ` then do if ! exec call start) 의 명령 이름
    sh = re.compile(r"(?:^\s*@?|[;&|`]\s*|\$\(\s*|\b(?:then|do|if|exec|call|else|!)\s+|&\s*[\"']?)" + n + r"[\"']?(?:\s+[-\w@/.%$\"']|\s*$)"
                    r"|\b(?:command\s+-v|which|type\s+-p|where)\s+" + n + r"\b|\bfor\s+\w+\s+in\b[^;]*\s" + n + r"(?=[\s;])")
    sub = re.compile(r"\$\(\s*" + n + r"\s")   # echo 줄 안 명령 치환
    return py, sh, sub
EXT_RX = {n: cmd_rx(n) for n in EXT_CMDS}
AI_RX = {n: cmd_rx(n) for n in AI_CLIS}


def files():
    out = []
    for d in DIRS:
        b = ROOT / d
        if not b.exists():
            continue
        for p in b.rglob("*"):
            r = "/" + p.relative_to(ROOT).as_posix()
            if p.is_file() and p.suffix.lower() in EXTS and not any(s in r for s in SKIP):
                out.append(p)
    return sorted(out)


def func_at(lines, i, lang):
    rx = re.compile(r"^\s*(?:async\s+)?def\s+(\w+)") if lang == ".py" else \
        re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{?|^\s*function\s+([A-Za-z_][\w-]*)|^:([A-Za-z_]\w*)")
    for j in range(i, -1, -1):
        m = rx.match(lines[j])
        if m:
            return next(g for g in m.groups() if g)
    return "<module>"


def scan():
    pts = []
    for p in files():
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = src.splitlines()
        rel = p.relative_to(ROOT).as_posix()
        in_doc = False
        for i, ln in enumerate(lines):
            if p.suffix == ".py" and ln.count('"""') % 2 == 1:
                in_doc = not in_doc
                continue
            if in_doc or COMMENT.match(ln) or "cat <<" in ln:
                continue
            hits = []
            k = 0 if p.suffix == ".py" else 1
            if MSG.match(ln):
                k = 2
            for n, rx in EXT_RX.items():
                if rx[k].search(ln):
                    hits.append(("ext_cmd", n))
            for n, rx in AI_RX.items():
                if rx[k].search(ln):
                    hits.append(("ai_cli", n))
            m = AI_API.search(ln)
            if m:
                hits.append(("ai_api", (m.group(1) or m.group(0)).split(".")[0]))
            m = DB_RX.search(ln)
            if m:
                hits.append(("db", m.group(0)))
            if not hits:
                continue
            win = "\n".join(lines[max(0, i - 6): i + 4])
            for cls, name in hits:
                pts.append({"file": rel, "line": i + 1, "func": func_at(lines, i, p.suffix), "class": cls,
                            "target": name, "guarded": bool(GUARD_RX.search(win)), "code": ln.strip()[:140]})
    return pts


def settings_hooks():
    out = []
    for sp in [ROOT / ".claude/settings.json"]:
        if not sp.exists():
            continue
        d = json.loads(sp.read_text(encoding="utf-8"))
        for ev, groups in (d.get("hooks") or {}).items():
            for g in groups:
                for h in g.get("hooks", []):
                    c = h.get("command", "")
                    exe = re.findall(r"(?:^|\s)(python3?|bash|node|powershell|pwsh|cmd)(?:\.exe)?\b", c)
                    out.append({"event": ev, "matcher": g.get("matcher", ""), "interpreter": sorted(set(exe)),
                                "uses_project_dir": "CLAUDE_PROJECT_DIR" in c, "command": c[:160]})
    return out


GH_RX = re.compile(r"git\b[^\n]{0,40}\b(push|fetch|pull|ls-remote|merge --ff-only)\b|origin/main|\.ai-collab/|"
                   r"github\.com|ORIGIN|credential\.")


def github_preserve(pts_files):
    rows = defaultdict(set)
    for p in files():
        rel = p.relative_to(ROOT).as_posix()
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, ln in enumerate(lines):
            if COMMENT.match(ln) or MSG.match(ln):
                continue
            m = GH_RX.search(ln)
            if m:
                rows[rel].add((func_at(lines, i, p.suffix), m.group(1) or m.group(0)))
    return [{"file": f, "uses": sorted({u for _, u in v}), "funcs": sorted({fn for fn, _ in v})[:12]}
            for f, v in sorted(rows.items())]


def main():
    pts = scan()
    hooks = settings_hooks()
    gh = github_preserve(pts)
    by = Counter((p["class"], p["target"]) for p in pts)
    unguarded = Counter((p["class"], p["target"]) for p in pts if not p["guarded"])
    print(json.dumps({
        "root": ".", "files_scanned": len(files()), "points": len(pts),
        "by_class": dict(Counter(p["class"] for p in pts)),
        "by_target": {f"{c}:{t}": n for (c, t), n in sorted(by.items())},
        "unguarded_by_target": {f"{c}:{t}": n for (c, t), n in sorted(unguarded.items())},
        "settings_hooks": {"count": len(hooks), "interpreters": dict(Counter(i for h in hooks for i in h["interpreter"])),
                           "without_project_dir": [h for h in hooks if not h["uses_project_dir"]]},
        "github_preserve": gh, "points_detail": pts,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
