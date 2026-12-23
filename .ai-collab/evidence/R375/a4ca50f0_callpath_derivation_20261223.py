"""R375 a4ca50f07cd98f13 잔여 — 실제 운영 호출 경로 인벤토리 + 실기록 명령에 대한 자원 도출 실행 (2026-12-23).

실행: python -B .ai-collab/evidence/R375/a4ca50f0_callpath_derivation_20261223.py
- 읽기 전용: 소스는 AST 파싱만 · sessions.db 는 file:?mode=ro 로만 연다 · 대상(IFRS·ICMAI)은 해시·텍스트만 읽음.
- 자원 도출은 실제 agent_registry.derive_resources / _resource_sets / _conflicts 실행 (모델 호출·DAG 실행 없음 · 유료 호출 0).
- 감사 훅으로 운영 .claude/state 쓰기 열기 기록 → 0 이어야 함.
"""
import ast
import collections
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = (ROOT / ".claude" / "state").resolve()
OUT = Path(__file__).with_suffix("")
TARGETS = [Path(x.strip()) for x in (STATE / "merge-targets.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
op_writes = []


def _audit(ev, args):
    if ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        mode = str(args[1] or "") if len(args) > 1 else ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        if any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)):
            try:
                p = str(Path(os.fsdecode(args[0])).resolve())
                if p.lower().startswith(str(STATE).lower()):
                    op_writes.append(p)
            except Exception:
                pass
    if ev == "sqlite3.connect" and args:
        db = str(args[0])
        if "mode=ro" not in db and str(STATE).lower().replace("\\", "/") in db.lower().replace("\\", "/"):
            op_writes.append("sqlite-rw:" + db)


sys.addaudithook(_audit)
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import agent_registry as ar  # noqa: E402

NAMES = {"derive_resources", "_resource_sets", "_conflict_free", "_conflicts", "wave_states", "run_dag", "resume_dag",
         "reserve_memory", "admission_now", "memory_admission"}
SKIP = ("/tests/", "/worktrees/", "/.ai-collab/", "/node_modules/", "/__pycache__/", "/.git/", "/.repair-sandbox/")


def scan_py(base: Path):
    refs = collections.defaultdict(list)
    n = 0
    for sub in (".claude/scripts", ".claude/hooks", "plugins"):
        d = base / sub
        if not d.is_dir():
            continue
        for p in d.rglob("*.py"):
            rp = "/" + p.relative_to(base).as_posix()
            if any(s in rp for s in SKIP):
                continue
            n += 1
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                name = None
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                    if any(m and m.split(".")[-1] == "agent_registry" for m in mods):
                        refs["import agent_registry"].append(f"{rp[1:]}:{node.lineno}")
                if name in NAMES:
                    refs[name].append(f"{rp[1:]}:{node.lineno}")
    return n, {k: sorted(set(v)) for k, v in refs.items()}


def text_refs(base: Path, pat: str):
    rx = re.compile(pat)
    hits = []
    for sub in (".claude/scripts", ".claude/hooks", "plugins", "setup"):
        d = base / sub
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() not in (".sh", ".bat", ".cmd", ".ps1", ".json", ".md"):
                continue
            rp = "/" + p.relative_to(base).as_posix()
            if any(s in rp for s in SKIP) or not p.is_file():
                continue
            try:
                for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{rp[1:]}:{i}")
            except OSError:
                pass
    for s in (base / ".claude" / "settings.json",):
        if s.is_file():
            for i, line in enumerate(s.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    hits.append(f".claude/settings.json:{i}")
    return hits


res = {}
n, refs = scan_py(ROOT)
res["kit_py_files_scanned"] = n
res["kit_refs"] = refs
res["kit_text_refs_agent_registry"] = text_refs(ROOT, r"agent_registry")
# 검토가 지정한 호출부 범주별로 agent_registry·자원 도출 사용 여부
CATS = {
    "Stop/도구 디스패처": [".claude/hooks/tool-dispatch.py", ".claude/hooks/stop-request-ledger-gate.sh"],
    "admission": [".claude/scripts/lib/repair_sandbox.py", ".claude/scripts/lib/broker.py"],
    "dispatch": [".claude/scripts/route.py", ".claude/scripts/orca-dispatch.sh", ".claude/scripts/lib/router.py"],
    "작업 상태": [".claude/scripts/request-ledger.py"],
    "전파": [".claude/scripts/merge-to-target.py"],
}
cat_rows = []
for cat, files in CATS.items():
    for f in files:
        p = ROOT / f
        if not p.exists():
            cat_rows.append({"category": cat, "file": f, "exists": False})
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        cat_rows.append({"category": cat, "file": f, "exists": True,
                         "mentions_agent_registry": "agent_registry" in txt,
                         "calls_derive_or_conflict": bool(re.search(r"derive_resources|_resource_sets|_conflict_free|run_dag|resume_dag", txt))})
res["caller_categories"] = cat_rows
# 대상 프로젝트
tg = []
kit_ar = hashlib.sha256((ROOT / ".claude/scripts/lib/agent_registry.py").read_bytes()).hexdigest()[:16]
for t in TARGETS:
    p = t / ".claude/scripts/lib/agent_registry.py"
    row = {"target": t.name, "agent_registry_exists": p.is_file()}
    if p.is_file():
        row["sha16"] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        row["same_as_kit_worktree"] = row["sha16"] == kit_ar
        row["has_derive_resources"] = "def derive_resources" in p.read_text(encoding="utf-8", errors="replace")
        tn, trefs = scan_py(t)
        row["py_scanned"] = tn
        row["callers_outside_agent_registry"] = {k: [x for x in v if "agent_registry.py" not in x]
                                                 for k, v in trefs.items() if k in ("run_dag", "resume_dag", "derive_resources", "import agent_registry")}
        row["text_refs_agent_registry"] = text_refs(t, r"agent_registry")
    tg.append(row)
res["targets"] = tg

# 실기록 명령 (sessions.db · 읽기 전용) 에 자원 도출 실행
db = STATE / "sessions.db"
c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
cwd_of = dict(c.execute("select session_id, cwd from sessions"))
rows = c.execute("select session_id, ts, input_brief from tool_calls where tool_name='Bash' and input_brief is not null "
                 "order by id desc limit 3000").fetchall()
c.close()
kinds = collections.Counter()
mode_kinds = collections.Counter()
with_res = 0
amb = []
tasks = []
for sid, ts, brief in rows:
    try:
        cmd = json.loads(brief).get("command") if brief.strip().startswith("{") else brief
    except Exception:
        cmd = brief
    cmd = str(cmd or "")
    d = ar.derive_resources({"command": cmd})
    if d:
        with_res += 1
    for k, m in d.items():
        kk = k.split(":", 1)[0] if not k.startswith("git:index") else "git:index"
        kinds[kk] += 1
        mode_kinds[f"{kk}:{m}"] += 1
    if re.search(r"-C\s+\"?\$|\$\{?\w+\}?[\\/][\w.-]*\.db\b|\$\w+\.db", cmd):
        amb.append({"cmd_head": cmd[:120], "derived": d})
    tasks.append({"sid": sid, "ts": ts, "command": cmd, "cwd": cwd_of.get(sid) or str(ROOT)})
res["corpus"] = {"bash_calls": len(rows), "with_derived_resources": with_res,
                 "resource_kinds": dict(kinds.most_common()), "kind_mode": dict(mode_kinds.most_common()),
                 "variable_path_examples": amb[:8], "variable_path_count": len(amb)}


def _ts(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


# 서로 다른 세션이 60초 안에 낸 명령 쌍 → _conflicts (실제 DAG 였다면 같은 wave 금지였을 쌍)
tl = sorted([(t, _ts(t["ts"])) for t in tasks if _ts(t["ts"])], key=lambda x: x[1])
pairs = conf = 0
conf_kinds = collections.Counter()
examples = []
for i, (a, ta) in enumerate(tl):
    for b, tb in tl[i + 1:]:
        if tb - ta > 60:
            break
        if a["sid"] == b["sid"]:
            continue
        pairs += 1
        A = {"command": a["command"], "cwd": a["cwd"]}
        B = {"command": b["command"], "cwd": b["cwd"]}
        if ar._conflicts(A, B):
            conf += 1
            _, aw = ar._resource_sets(A)
            br, bw = ar._resource_sets(B)
            shared = sorted((aw & (bw | br)) | (ar._resource_sets(A)[0] & bw))
            for s in shared:
                conf_kinds[s.split("@")[0].split(":")[0] if "@" in s else s.split(":")[0]] += 1
            if len(examples) < 6:
                examples.append({"a": a["command"][:90], "b": b["command"][:90], "shared": shared[:4]})
res["cross_session_pairs_60s"] = {"pairs": pairs, "conflicting": conf, "shared_kinds": dict(conf_kinds), "examples": examples}

# 경로 별칭 정체 — 실제 kit·대상 저장소에서 git:index 정규화 실행
alias = {}
for label, t in [("plain", {"command": "git add x"}), ("dash_C_dot", {"command": "git -C . add x"}),
                 ("dash_C_abs", {"command": f'git -C "{ROOT}" add x'}),
                 ("other_repo", {"command": f'git -C "{TARGETS[0]}" add x' if TARGETS else "git add x"})]:
    t["cwd"] = str(ROOT)
    alias[label] = sorted(ar._resource_sets(t)[1])
res["git_index_identity"] = alias
# 불명확 자원 반례 — 실기록에 실제로 나오는 모양 (cd <저장소> && git … · -C "$변수")
KIT, OTHER = str(ROOT), str(TARGETS[0]) if TARGETS else str(ROOT.parent)
B = {"command": "git add y", "cwd": KIT}
probes = {
    "cd_other_repo_then_git_add (작업 cwd=대상 · 실제 저장소=kit)":
        {"command": f"cd {KIT.replace(chr(92), '/')} && git add z", "cwd": OTHER},
    "dash_C_variable (cwd=대상 · 변수 값=kit)":
        {"command": f'K={KIT.replace(chr(92), "/")}; git -C "$K" add x', "cwd": OTHER},
}
res["ambiguous_probes"] = {k: {"derived": ar.derive_resources(v), "identity_w": sorted(ar._resource_sets(v)[1]),
                               "conflict_with_kit_git_add": ar._conflicts(v, B)} for k, v in probes.items()}
res["operational_state_writes"] = sorted(set(op_writes))

callers = [x for k in ("run_dag", "resume_dag") for x in refs.get(k, []) if "agent_registry.py" not in x]
res["checks"] = {
    "운영 코드에서 run_dag/resume_dag 호출부 (agent_registry 밖)": callers,
    "지정 범주 파일 중 자원 도출 사용": [r["file"] for r in cat_rows if r.get("calls_derive_or_conflict")],
    "별칭 3종 같은 정체": alias["plain"] == alias["dash_C_dot"] == alias["dash_C_abs"],
    "다른 저장소 다른 정체": alias["other_repo"] != alias["plain"],
    "운영 state 쓰기 0": not res["operational_state_writes"],
    "불명확 자원(cd·변수 경로) 충돌 검출": all(v["conflict_with_kit_git_add"] for v in res["ambiguous_probes"].values()),
}
OUT.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(res["checks"], ensure_ascii=False, indent=1))
print("corpus", json.dumps({k: res["corpus"][k] for k in ("bash_calls", "with_derived_resources", "resource_kinds", "variable_path_count")}, ensure_ascii=False))
print("pairs", json.dumps(res["cross_session_pairs_60s"], ensure_ascii=False)[:1200])
print("targets", json.dumps(tg, ensure_ascii=False)[:1500])
print("cats", json.dumps(cat_rows, ensure_ascii=False))
