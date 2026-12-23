"""R375 996f622c — 정적 spawn 후보(AST 지도) × 이미 남아 있는 실기록 대조 → «실제 호출 그래프» (2026-12-23).

읽기 전용. 새로 띄우는 프로세스 = git 3개(rev-parse · diff --name-only · cat-file --batch 1개) 뿐.
생산 코드 import 없음 (등록표는 ast.literal_eval 로만 읽음).

분류 (spawn 지점 205개 각각):
  observed     = 그 spawn 줄이 실제로 실행됐다는 기록이 있음 (프로세스가 생긴 결과가 로그에 남음)
  static_only  = 그 함수가 든 파일(훅·스크립트)의 실행 기록은 있으나 spawn 줄 실행 기록은 없음
  unknown      = 그 파일의 실행 기록 자체가 관측원에 없음 (이유 기록)

사용: python -X utf8 996f622c_observed_graph_20261223.py <kit 루트> <결과 json>
"""
from __future__ import annotations

import ast
import collections
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2])
EV = ROOT / ".ai-collab" / "evidence" / "R375"
AST_JSON = EV / "996f622c_spawn_ast_map_20261217.json"
TRACE_JSON = EV / "996f622c_runtime_child_trace_20261218.json"
LOGS = ROOT / ".claude" / "logs"
STATE = ROOT / ".claude" / "state"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SPAWN_ATTRS = {"run", "Popen", "check_output", "call", "check_call"}


def git(*args, inp=None) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, input=inp, capture_output=True,
                          creationflags=NOWIN, timeout=120).stdout


def jsonl(p: Path):
    if not p.exists():
        return
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue


# ---------- 1. 정적 후보 + 버전별 원문 범위 ----------
AST = json.loads(AST_JSON.read_text(encoding="utf-8"))
SPAWNS = AST["spawns"]
HEAD = git("rev-parse", "HEAD").decode().strip()
SNAP = git("log", "-1", "--format=%H", "--", str(AST_JSON.relative_to(ROOT)).replace("\\", "/")).decode().strip()
WT_DIRTY = set(git("diff", "--name-only", "HEAD").decode("utf-8", "replace").split())
files = sorted({s["file"] for s in SPAWNS})
specs = [f"{rev}:{f}" for f in files for rev in (SNAP, HEAD)]
raw = git("cat-file", "--batch", inp=("\n".join(specs) + "\n").encode())
blobs, pos = {}, 0
for spec in specs:
    nl = raw.index(b"\n", pos)
    hdr = raw[pos:nl].decode()
    pos = nl + 1
    if hdr.endswith("missing"):
        blobs[spec] = None
        continue
    size = int(hdr.split()[2])
    blobs[spec] = (hdr.split()[0], raw[pos:pos + size].decode("utf-8", "replace"))
    pos += size + 1


def func_index(src: str):
    """함수 이름 → [(시작, 끝, 본문 해시, spawn 호출 줄 목록)] (같은 이름 여러 개 가능)."""
    out = collections.defaultdict(list)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            seg = ast.get_source_segment(src, n) or ""
            calls = sorted({c.lineno for c in ast.walk(n) if isinstance(c, ast.Call)
                            and isinstance(c.func, ast.Attribute) and c.func.attr in SPAWN_ATTRS})
            out[n.name].append((n.lineno, n.end_lineno, hashlib.sha1(seg.encode()).hexdigest()[:12], calls))
    return out


IDX = {}
for f in files:
    for rev in (SNAP, HEAD):
        b = blobs.get(f"{rev}:{f}")
        IDX[(rev, f)] = (b[0][:12], func_index(b[1])) if b else (None, {})


def version_map(s):
    sb, sidx = IDX[(SNAP, s["file"])]
    hb, hidx = IDX[(HEAD, s["file"])]
    snap_def = next((d for d in sidx.get(s["func"], []) if d[0] <= s["line"] <= d[1]), None)
    rec = {"snapshot": {"rev": SNAP[:8], "blob": sb, "line": s["line"],
                        "func_range": [snap_def[0], snap_def[1]] if snap_def else None},
           "head": {"rev": HEAD[:8], "blob": hb}, "worktree_modified": s["file"] in WT_DIRTY}
    if s["func"] == "<module>":
        rec["status"] = "module_level"   # 함수 밖 최상위 줄 — 함수 단위 매핑 불가 (blob 해시만)
        return rec
    if not snap_def:
        rec["status"] = "snapshot_line_not_in_func"
        return rec
    cands = hidx.get(s["func"], [])
    head_def = next((d for d in cands if d[2] == snap_def[2]), None) or (cands[0] if len(cands) == 1 else None)
    if not head_def:
        rec["status"] = "missing_at_head" if not cands else "ambiguous_at_head"
        return rec
    k = snap_def[3].index(s["line"]) if s["line"] in snap_def[3] else None
    head_line = head_def[3][k] if k is not None and k < len(head_def[3]) else None
    rec["head"].update({"func_range": [head_def[0], head_def[1]], "line": head_line})
    rec["status"] = ("same_text_same_lines" if head_def[2] == snap_def[2] and head_def[0] == snap_def[0]
                     else "same_text_moved" if head_def[2] == snap_def[2] else "text_changed")
    return rec


# ---------- 2. 관측원 ----------
src_summary = {}

# 2a. hook-resource.jsonl(+.1): 디스패처가 실행한 훅 이름 · outcome=spawn = 원본 .sh 를 자식으로 띄움
hook_runs, hook_spawns, hr_ts = collections.Counter(), collections.Counter(), []
for fn in ("hook-resource.jsonl.1", "hook-resource.jsonl"):
    for r in jsonl(LOGS / fn):
        hr_ts.append(r.get("at") or 0)
        for c in r.get("calls") or []:
            name = c.get("name", "")
            base = name.replace("[spawn]", "")
            hook_runs[base] += 1
            if c.get("outcome") == "spawn":
                hook_spawns[base] += 1
hr_win = [dt.datetime.fromtimestamp(min(hr_ts)).isoformat(timespec="seconds"),
          dt.datetime.fromtimestamp(max(hr_ts)).isoformat(timespec="seconds")] if hr_ts else None
src_summary["hook_resource"] = {"rows": len(hr_ts), "window": hr_win, "hook_names": len(hook_runs),
                                "spawn_outcomes": dict(hook_spawns)}

# 2b. 등록표 (tool-dispatch PRE/POST/SUB · prompt-dispatch HOOKS) — 이름 → 모듈 파일 [확인: 등록표 원문]
def literal_tables(path: Path, names):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in names:
            try:
                out[n.targets[0].id] = ast.literal_eval(n.value)
            except ValueError:
                pass
    return out


name2file = {}
td = literal_tables(ROOT / ".claude/hooks/tool-dispatch.py", {"PRE", "POST", "SUB"})
for rows in td.values():
    for row in rows:
        p = f".claude/hooks/tool/{row[1]}.py"
        if (ROOT / p).exists():
            name2file.setdefault(row[0], p)
pd_ = literal_tables(ROOT / ".claude/hooks/prompt-dispatch.py", {"HOOKS"})
for row in pd_.get("HOOKS", []):
    name2file.setdefault(row[0], f".claude/hooks/prompt/{row[1]}.py")

# 2c. trace-events.jsonl UserPromptSubmit detail (느린 훅 상위 5개만 기록됨) + hook-trace.log 이름
prompt_runs, te_ts = collections.Counter(), []
for r in jsonl(LOGS / "trace-events.jsonl"):
    te_ts.append(r.get("ts") or 0)
    if r.get("kind") == "hook" and r.get("step") == "UserPromptSubmit":
        try:
            prompt_runs.update(json.loads(r.get("detail") or "{}").keys())
        except ValueError:
            pass
ht = LOGS / "hook-trace.log"
if ht.exists():
    for line in ht.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\[[^\]]+\] ([\w-]+) -> ", line)
        if m:
            prompt_runs[m.group(1)] += 1
src_summary["trace_events_prompt"] = {"rows": len(te_ts), "window": [
    dt.datetime.fromtimestamp(min(te_ts)).isoformat(timespec="seconds"),
    dt.datetime.fromtimestamp(max(te_ts)).isoformat(timespec="seconds")] if te_ts else None,
    "hook_names": len(prompt_runs), "note": "detail 은 느린 훅 상위 5개만 — 빠진 훅 = 실행 안 됨 아님"}

file_entry = collections.defaultdict(lambda: collections.Counter())   # 파일 → {관측원: 횟수}
for name, n in list(hook_runs.items()) + list(prompt_runs.items()):
    f = name2file.get(name)
    if f:
        file_entry[f]["hook_dispatch_log"] += n
# 디스패처 자신: hook-resource 행 = tool-dispatch.py 실행 (pre/post/sub)
file_entry[".claude/hooks/tool-dispatch.py"]["hook_resource_rows"] += len(hr_ts)

# 2d. sessions.db 도구 호출 (Bash·PowerShell 명령줄에 kit 스크립트 경로 · 세션 cwd = kit)
# 실행만 센다: `python [-X utf8|-u|-I|-B …] <경로>.py` (grep·cat·sed 로 언급만 한 것은 제외)
RX_SCRIPT = re.compile(r"\bpython[w3]?(?:\.exe)?[\"']?\s+(?:-[A-Za-z]+(?:\s+utf8)?\s+)*[\"']?"
                       r"[^\s\"']*?((?:\.claude|plugins|setup)[/\\][\w./\\-]+?\.py)\b")
db_hits, db_rows, db_win = collections.Counter(), 0, None
try:
    con = sqlite3.connect(f"file:{STATE / 'sessions.db'}?mode=ro", uri=True)
    q = ("select t.ts, t.input_brief from tool_calls t join sessions s on s.session_id=t.session_id "
         "where t.tool_name in ('Bash','PowerShell') and s.cwd like ?")
    tsl = []
    for ts, brief in con.execute(q, ("%orchestration_v1%",)):
        db_rows += 1
        tsl.append(ts or "")
        try:
            cmd = json.loads(brief).get("command", "") if brief else ""
        except ValueError:
            cmd = brief or ""
        for m in set(RX_SCRIPT.findall(cmd)):
            p = m.replace("\\", "/")
            while p.startswith("./"):
                p = p[2:]
            if "/tests/" in p or p.startswith(".ai-collab"):
                continue
            db_hits[p] += 1
    con.close()
    tsl = sorted(t for t in tsl if t)
    db_win = [tsl[0], tsl[-1]] if tsl else None
except sqlite3.Error as e:
    src_summary["sessions_db_error"] = str(e)
for p, n in db_hits.items():
    file_entry[p]["sessions_db_command"] += n
src_summary["sessions_db"] = {"bash_ps_rows_kit": db_rows, "window": db_win, "script_files_seen": len(db_hits),
                              "note": "input_brief 는 요약일 수 있음 · 다른 스크립트·훅이 내부에서 부른 실행은 안 보임"}

# 2e. 실행 기록 jsonl (진입 근거)
mt = list(jsonl(LOGS / "merge-to-target-runs.jsonl"))
if mt:
    file_entry[".claude/scripts/merge-to-target.py"]["merge_to_target_runs"] += len(mt)
rgh = list(jsonl(LOGS / "regression-gate-history.jsonl"))
iso_rows = [r for r in rgh if (r.get("run") or {}).get("isolated") is True]
inpy_rows = [r for r in rgh if (r.get("run") or {}).get("in_pytest") is True]
if rgh:
    file_entry[".claude/scripts/lib/independent_verifier.py"]["regression_gate_history"] += len(rgh)
if iso_rows:
    file_entry[".claude/scripts/gate-isolated.py"]["regression_gate_history_isolated"] += len(iso_rows)
src_summary["regression_gate_history"] = {"rows": len(rgh), "run_isolated_true": len(iso_rows),
                                          "run_in_pytest_true": len(inpy_rows),
                                          "run_field_missing": sum(1 for r in rgh if not r.get("run"))}

# 2f. 회귀 게이트 결과 regression-gate.*.json — gate_timing.pytest_processes (independent_verifier 가 띄운 pytest 수)
gate_files, gate_with_pytest, pytest_total = 0, 0, 0
for p in STATE.glob("regression-gate.*.json"):
    gate_files += 1
    try:
        g = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        continue
    n = (g.get("gate_timing") or {}).get("pytest_processes")
    if isinstance(n, int) and n > 0:
        gate_with_pytest += 1
        pytest_total += n
src_summary["regression_gate_json"] = {"files": gate_files, "with_pytest_processes": gate_with_pytest,
                                       "pytest_processes_sum": pytest_total,
                                       "note": "pytest_processes 필드가 없는 옛 결과 파일은 세지 않음"}

# 2g. consoleless-spawn.jsonl — 콘솔 없는 부모가 child_creationflags 를 부른 위치 (CREATE_NO_WINDOW 반환)
cl = list(jsonl(LOGS / "consoleless-spawn.jsonl"))
cl_prod = [r for r in cl if not (r.get("script") in ("-c", "?") and str(r.get("caller", "")).startswith("<"))]
cl_parent = collections.Counter("pytest" if "pytest" in (r.get("parent") or "") else
                                "xdist 일꾼(-u -c exec)" if "exec(eval(sys.stdin" in (r.get("parent") or "") else
                                "부모 미기록" for r in cl)
src_summary["consoleless_spawn"] = {"rows": len(cl), "window": [cl[0]["at"], cl[-1]["at"]] if cl else None,
                                    "production_callers": len(cl_prod), "parents": dict(cl_parent)}

# 2h. 12-18 실행 추적 (훅 진입점 4건 · 자식 트리·창)
tr = json.loads(TRACE_JSON.read_text(encoding="utf-8"))
trace_cases = []
for c in tr["cases"]:
    exe = collections.Counter(t["exe"] for t in c["tree"])
    sh = collections.Counter(os.path.basename(t["cmd"].split()[-1]) for t in c["tree"]
                             if t["exe"] == "bash.exe" and t.get("depth") == 1 and t["cmd"])
    trace_cases.append({"case": c["case"], "children": c["children"], "exe": dict(exe),
                        "depth1_bash_scripts": dict(sh), "max_depth": max((t["depth"] or 0) for t in c["tree"]),
                        "any_window_children": c["any_window_children"],
                        "visible_window_children": c["visible_window_children"]})
src_summary["runtime_trace_20261218"] = {"cases": len(trace_cases), "poll_ms": tr.get("poll_ms")}

# 2i. sec-scan.log — gitleaks 완료 줄 (pre-commit-secrets.sh → gitleaks 손자 프로세스 실행 결과)
sec_done, sec_by_date, cur = 0, collections.Counter(), None
sp = LOGS / "sec-scan.log"
if sp.exists():
    for line in sp.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\[(\d{4}-\d{2}-\d{2})_", line)
        if m:
            cur = m.group(1)
        if "scan completed" in line:
            sec_done += 1
            sec_by_date[cur or "날짜 미상"] += 1
src_summary["sec_scan_log"] = {"gitleaks_scan_completed": sec_done,
                               "by_date_last3": dict(sorted(sec_by_date.items())[-3:])}

# ---------- 3. spawn 지점별 직접 실행 근거 ----------
DIRECT = {
    (".claude/hooks/tool-dispatch.py", "_spawn_start"): {
        "evidence": [f"hook-resource outcome=spawn {sum(hook_spawns.values())}회 ({hr_win[0] if hr_win else '?'} ~ "
                     f"{hr_win[1] if hr_win else '?'}) · {dict(hook_spawns)}",
                     "12-18 실행 추적: 커밋 판정 경우 깊이 1 bash 3개 = secret-scan.sh·pre-commit-secrets.sh·"
                     "pre-commit-full-check.sh (이 함수가 띄우는 원본 .sh)"],
        "ok": sum(hook_spawns.values()) > 0},
    (".claude/scripts/gate-isolated.py", "_default_runner"): {
        "evidence": [f"regression-gate-history.jsonl run.isolated=true {len(iso_rows)}행 — 이 함수가 띄운 "
                     "independent_verifier.py regression-gate 자식이 ORCH_GATE_HISTORY_DIR 를 받아 메인 저장소 로그에 씀"],
        "ok": len(iso_rows) > 0},
    (".claude/scripts/lib/independent_verifier.py", "_run_with_peak"): {
        "evidence": [f"regression-gate.*.json {gate_with_pytest}개에 gate_timing.pytest_processes 합 {pytest_total} "
                     "(_pytest_run → _run_with_peak 가 pytest 를 띄운 횟수 기록)"],
        "ok": pytest_total > 0},
}

UNKNOWN_REASON = {
    "scheduler": "예약 작업(Task Scheduler·주기 루프) 실행 — 이 저장소 관측원에 프로세스 생성 기록 없음 (스케줄러 이력은 OS 쪽)",
    "launcher": "실행기 — 호출한 쪽 기록만 있고 이 함수 단위 기록 없음",
    "mcp": "MCP 서버 기동 — Claude Code 가 띄우며 kit 로그에 생성 기록 없음",
    "propagation": "전파·설치 — 실행 기록원 없음 (merge-to-target 외)",
    "statusline": "상태줄 — 렌더마다 실행되나 렌더·자식 생성 기록 jsonl 없음 (band-*.tmp 는 쓰기 흔적일 뿐 생성 주체 미기록)",
    "window_guard": "cli_sentinel — 실행 기록원 없음",
    "capture": "화면 녹화 — 실행 기록원 없음",
    "hook": "디스패처 기록(hook-resource·prompt 등록표)에 이 모듈 이름이 없음 — Stop 경로 import(update_notice)·옛 최상위 훅·plugins 복사본",
    "script": "명령줄·실행 기록에 이 파일 실행 흔적 없음 (다른 스크립트가 import 해서 부르는 라이브러리일 수 있음 · 함수 단위 기록 없음)",
}

sites = []
for s in SPAWNS:
    key = (s["file"], s["func"])
    ent = dict(file_entry.get(s["file"], {}))
    d = DIRECT.get(key)
    if d and d["ok"]:
        cls, why = "observed", d["evidence"]
    elif ent:
        cls, why = "static_only", ["파일 진입 기록 " + ", ".join(f"{k} {v}" for k, v in ent.items()) +
                                   " · 이 spawn 줄 실행 기록 없음"]
    else:
        cls, why = "unknown", [UNKNOWN_REASON.get(s["scope"], "관측원 없음")]
    sites.append({"file": s["file"], "func": s["func"], "line_snapshot": s["line"], "api": s["api"],
                  "scope": s["scope"], "flag_kind": s["flag_kind"], "creationflags": s["creationflags"],
                  "env": (s.get("inherit") or {}).get("env"), "class": cls, "why": why,
                  "file_entry_sources": ent, "version": version_map(s)})

cls_count = collections.Counter(x["class"] for x in sites)
by_scope = collections.defaultdict(collections.Counter)
for x in sites:
    by_scope[x["scope"]][x["class"]] += 1
vstat = collections.Counter(x["version"]["status"] for x in sites)

# ---------- 4. 간접 호출 체인 (정적 후보 → 관측 대조) ----------
obs_keys = {f"{x['file']}:{x['func']}" for x in sites if x["class"] == "observed"}
entry_files = set(file_entry)


def chain_class(chain):
    term, first = chain[-1], chain[0]
    if term in obs_keys:
        return "terminal_observed"
    if first.split(":")[0] in entry_files:
        return "entry_file_observed_only"
    return "unknown"


wc = collections.Counter(chain_class(c["chain"]) for c in AST["wrapper_chains"])
pc = collections.Counter(chain_class(c["chain"]) for c in AST["unspecified_spawn_parent_chains"])
obs_chain_examples = [c["chain"] for c in AST["wrapper_chains"] if chain_class(c["chain"]) == "terminal_observed"][:10]

# ---------- 5. 상속 (창 숨김·콘솔·환경 변수) — 관측 근거 있는 것만 [확인] ----------
commit_case = next((c for c in trace_cases if "commit" in c["case"]), None)
inherit = [
    {"edge": "tool-dispatch._spawn_start → bash(.sh) → bash → gitleaks/git (깊이 4)",
     "tag": "[확인]" if commit_case and commit_case["any_window_children"] == 0 else "[미확인]",
     "what": "창 숨김 상속 (자손이 창을 만들지 않음)",
     "evidence": f"12-18 실행 추적 커밋 판정 1회: 자손 {commit_case['children'] if commit_case else '?'}개 · "
                 f"창 소유 {commit_case['any_window_children'] if commit_case else '?'} · 보이는 창 "
                 f"{commit_case['visible_window_children'] if commit_case else '?'} · 최대 깊이 "
                 f"{commit_case['max_depth'] if commit_case else '?'}"},
    {"edge": "tool-dispatch._spawn_start → bash 자손",
     "tag": "[확인]" if commit_case and commit_case["exe"].get("conhost.exe", 0) == 1 else "[미확인]",
     "what": "콘솔 상속 (자손이 새 콘솔을 만들지 않고 훅 프로세스의 숨은 콘솔 1개를 공유)",
     "evidence": f"같은 추적: 자손 {commit_case['children'] if commit_case else '?'}개 중 conhost "
                 f"{commit_case['exe'].get('conhost.exe', 0) if commit_case else '?'}개(깊이 1 · 훅 프로세스 소유) — "
                 "child_creationflags() 가 콘솔 있음 → 0(상속) 을 반환한 결과와 일치"},
    {"edge": "tool-dispatch._spawn_start (운영 · hook-resource 기간)",
     "tag": "[추정]",
     "what": "운영 중에도 creationflags=0(콘솔 상속) 경로",
     "evidence": f"hook-resource spawn {sum(hook_spawns.values())}회 기간에 consoleless-spawn.jsonl 운영 호출 위치 "
                 f"{len(cl_prod)}건 (콘솔 없는 부모였다면 CREATE_NO_WINDOW 반환과 함께 기록됨) · 기록 실패는 조용히 무시되므로 [추정]"},
    {"edge": "gate-isolated._default_runner → independent_verifier.py regression-gate",
     "tag": "[확인]" if iso_rows else "[미확인]",
     "what": "환경 변수 전달 (부모 os.environ 복사 − git 위치 변수 + ORCH_GATE_HISTORY_DIR 추가 → 자식이 받음)",
     "evidence": f"regression-gate-history.jsonl run.isolated=true {len(iso_rows)}행 (자식이 os.environ 에서 "
                 "ORCH_GATE_HISTORY_DIR 를 읽어 기록한 값) · 창: creationflags=CREATE_NO_WINDOW 상수 [정적]"},
    {"edge": "pytest → (시험 안) regression-gate 자식",
     "tag": "[확인]" if inpy_rows else "[미확인 · 0행]",
     "what": "환경 변수 상속 (PYTEST_CURRENT_TEST)",
     "evidence": f"regression-gate-history.jsonl run.in_pytest=true {len(inpy_rows)}행"},
    {"edge": "pytest·xdist 일꾼 → 시험 자식(python -c) (누가 pytest 를 띄웠는지는 기록 없음 — 게이트·손 실행 구분 불가)",
     "tag": "[확인]",
     "what": "콘솔 없는 손자에서 child_creationflags 가 CREATE_NO_WINDOW 경로를 탐 (시험 경로만)",
     "evidence": f"consoleless-spawn.jsonl {len(cl)}행 전부 script=-c · caller=<string>:1 · 부모 {dict(cl_parent)}"},
    {"edge": "그 밖의 spawn 지점 (_spawn_start·_default_runner·_run_with_peak 외)",
     "tag": "UNKNOWN",
     "what": "창 숨김·환경 변수 상속",
     "evidence": "자식 프로세스 환경·플래그를 남기는 관측원 없음 — 정적 지도의 flag_kind·env 인자는 후보일 뿐"},
]

res = {
    "generated": dt.datetime.now().isoformat(timespec="seconds"), "head": HEAD, "ast_snapshot_commit": SNAP,
    "inputs": {"ast_map": str(AST_JSON.relative_to(ROOT)).replace("\\", "/"),
               "runtime_trace": str(TRACE_JSON.relative_to(ROOT)).replace("\\", "/")},
    "before": {"spawn_sites": len(SPAWNS), "classification": "전부 정적 후보 (관측 대조 없음)",
               "wrapper_chains_depth2plus": AST["wrapper_chains_depth_2_plus"],
               "unspecified_parent_chains": AST["unspecified_spawn_parent_chain_count"],
               "version_branches": AST["version_branch_count"]},
    "after": {"sites": dict(cls_count), "by_scope": {k: dict(v) for k, v in by_scope.items()},
              "wrapper_chains": dict(wc), "unspecified_parent_chains": dict(pc),
              "version_mapping": dict(vstat)},
    "observed_chain_examples": obs_chain_examples,
    "sources": src_summary, "runtime_trace_cases": trace_cases, "inheritance": inherit,
    "limits": [
        "observed 는 «그 spawn 줄이 한 번 이상 실행됐다» 만 뜻함 — 모든 분기·인자 조합의 실행이 아님",
        "static_only 는 파일 진입만 보임 — spawn 줄이 조건부라 실행 안 됐을 수도, 됐는데 기록원이 없을 수도 있음",
        "hook-resource 는 순환(5MB) 때문에 최근 약 14시간만 남음 · trace-events prompt detail 은 상위 5개 훅만",
        "sessions.db 는 Claude 가 직접 친 명령만 — 스크립트가 내부에서 부른 다른 스크립트는 안 보임",
        "creationflags 실제 값은 어느 기록에도 직접 남지 않음 (consoleless 기록 = CREATE_NO_WINDOW 반환 지점만)",
        "OS/버전 분기 108개는 이 PC(Windows · Python 3.14) 한 가지 경로만 관측 가능 — 반대 분기는 전부 UNKNOWN",
        "버전 매핑은 함수 단위(같은 이름 + 본문 해시) · 같은 함수 안 spawn 호출 순번으로 HEAD 줄을 찾음 — 순번이 바뀌면 head.line=None",
    ],
    "sites": sites,
}
OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"after": res["after"], "sources": src_summary}, ensure_ascii=False, indent=1))
