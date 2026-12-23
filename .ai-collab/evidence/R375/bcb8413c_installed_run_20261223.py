"""R375 bcb8413c0a48b0ca 잔여 — 설치판(IFRS·ICMAI) 실제 FTS 검색·상태줄 응답·broker gc 실행 (2026-12-23).

실행: python -B .ai-collab/evidence/R375/bcb8413c_installed_run_20261223.py
- 대상 설치본 코드를 그 위치에서 import/실행하되, 데이터는 전부 임시 폴더:
  1) FTS: 대상의 improvement_db 로 임시 DB 생성·검색·FTS5 integrity-check · 대상 훅 inject_experience._improvement_lines 를
     (a) 임시 root (b) 실제 대상 root(DB 없으면 connect_light 가 만들지 않음 · 읽기만) 로 호출
  2) 상태줄: 대상 .claude 를 임시 폴더로 복사(20MB 초과 파일·worktrees 제외) → 복사본의 statusline-wrapper.sh 를 stdin JSON 으로 3회 실행
  3) broker: 대상 broker.gc 를 임시 broker_root(임시 bare 미러·처리 기록 GC_KEEP_SEC+1일 전) 에 force 실행
  4) 이 PC 의 broker 실행 여부: 프로세스 명령줄 · 작업 스케줄러 목록(읽기 전용 schtasks /query)
- 모든 자식 python 에 감사 훅(sitecustomize)을 넣어 대상 root·kit .claude/state 아래 쓰기 open·쓰기 sqlite 연결을 기록 → 0 이어야 함.
- 대상 파일·설정 수정 없음 · 외부 전송 없음.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_suffix("")
STATE = (ROOT / ".claude" / "state").resolve()
TARGETS = [Path(x.strip()) for x in (STATE / "merge-targets.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
TMP = Path(tempfile.mkdtemp(prefix="bcb8413c_"))
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BAD_CHAR = chr(0xFFFD)
SITE = TMP / "site"
SITE.mkdir()
SITE.joinpath("sitecustomize.py").write_text(r'''
import os, sys, json, threading
from urllib.parse import unquote
_LOG = os.path.join(os.environ["BCB_AUDIT_DIR"], "audit-%d.jsonl" % os.getpid())
_FORBID = [x.lower().replace("\\", "/").rstrip("/") + "/" for x in os.environ["BCB_FORBID"].split(os.pathsep) if x]
_busy = threading.local()
def _hook(ev, args):
    if getattr(_busy, "on", False): return
    try:
        p = None
        if ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
            mode = str(args[1] or "") if len(args) > 1 else ""
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            if any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)):
                p = os.path.realpath(os.path.abspath(os.fsdecode(args[0])))
        elif ev == "sqlite3.connect" and args:
            s = args[0] if isinstance(args[0], str) else os.fsdecode(args[0])
            ql = unquote(s.partition("?")[2]).lower()
            if "mode=ro" not in ql and "immutable=1" not in ql and s != ":memory:":
                s2 = unquote(s[5:].partition("?")[0]) if s.lower().startswith("file:") else s
                if len(s2) > 2 and s2[0] == "/" and s2[2] == ":": s2 = s2[1:]
                p = os.path.realpath(os.path.abspath(s2))
        if p:
            q = p.lower().replace("\\", "/")
            if any(q.startswith(f) for f in _FORBID):
                _busy.on = True
                try:
                    with open(_LOG, "a", encoding="utf-8") as fh: fh.write(json.dumps({"ev": ev, "path": q}) + "\n")
                finally:
                    _busy.on = False
    except Exception:
        pass
sys.addaudithook(_hook)
''', encoding="utf-8")


def env_for(tag, extra=None):
    d = TMP / "audit" / tag
    d.mkdir(parents=True, exist_ok=True)
    e = {k: v for k, v in os.environ.items() if k not in ("ORCH_RUN_CONTEXT", "PYTEST_CURRENT_TEST", "ORCHESTRATION_ROOT",
                                                          "CLAUDE_PROJECT_DIR")}
    e.update(BCB_AUDIT_DIR=str(d), BCB_FORBID=os.pathsep.join([str(t) for t in TARGETS] + [str(STATE)]),
             PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", PYTHONPATH=str(SITE),
             ORCH_MEM_ADMISSION_STATE=str(TMP / f"adm_{tag}.json"))
    e.update(extra or {})
    return e


def audit(tag):
    out = []
    for f in (TMP / "audit" / tag).glob("*.jsonl"):
        out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return {"processes": len(list((TMP / "audit" / tag).glob("*.jsonl"))), "forbidden_writes": sorted({x["path"] for x in out})}


FTS_PROBE = r'''
import sys, json, time, os
from pathlib import Path
tgt, tmp = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(tgt / ".claude/scripts/lib"))
sys.path.insert(0, str(tgt / ".claude/hooks"))
sys.path.insert(0, str(tgt / ".claude/hooks/prompt"))   # prompt-dispatch 와 같은 import 경로 (_common)
import improvement_db as idb
assert Path(idb.__file__).resolve().is_relative_to(tgt.resolve()), idb.__file__
out = {"module": str(Path(idb.__file__).resolve()), "schema_version": idb.SCHEMA_VERSION,
       "real_target_db_exists": idb.db_path(tgt).is_file()}
root = tmp / "root"
p = idb.db_path(root)
c = idb.connect(p)
rows = [("회귀 시험 메모리 압박 시 병렬 축소", "commit 80% 이상이면 단일 실행", "a6593ddf"),
        ("상태줄 렌더 중복 파일 열기 제거", "audit open 중복 78~87회", "98a3f122"),
        ("git maintenance prefetch scheduling", "background maintenance for large repos", "08e85b61")]
ids = []
for t, h, sha in rows:
    iid, why = idb.add_improvement(c, t, hypothesis=h, conditions="probe")
    ids.append(iid)
    r = idb.set_result(c, iid, "verified", after_ref="outcome:bcb8413c-probe", effect="probe", evidence_sha=sha)
    assert r == "", r
c.commit()
qs = {"ko": "회귀 시험 중 메모리 압박이면 병렬을 줄여야 하나", "en": "git maintenance prefetch", "none": "전혀 관계없는 요리 레시피 질문입니다"}
res = {}
for k, q in qs.items():
    t0 = time.perf_counter()
    r = idb.search(c, q, env=idb.target_id(root), k=2)
    res[k] = {"ms": round((time.perf_counter() - t0) * 1000, 2), "recommend_ids": [x["id"] for x in r.get("recommend") or []],
              "titles": [x["title"] for x in r.get("recommend") or []], "retrieval_id": r.get("retrieval_id")}
out["search"] = res
try:
    c.execute("INSERT INTO improvements_fts(improvements_fts) VALUES('integrity-check')")
    out["fts_integrity_check"] = "ok"
except Exception as e:
    out["fts_integrity_check"] = f"{type(e).__name__}: {e}"
out["fts_rows"] = c.execute("SELECT count(*) FROM improvements_fts").fetchone()[0]
out["ids"] = ids
c.close()
from prompt import inject_experience as ie
assert Path(ie.__file__).resolve().is_relative_to(tgt.resolve()), ie.__file__
t0 = time.perf_counter()
lines_tmp = ie._improvement_lines(qs["ko"], root)
out["hook_tmp_root"] = {"ms": round((time.perf_counter() - t0) * 1000, 2), "lines": lines_tmp}
t0 = time.perf_counter()
lines_real = ie._improvement_lines(qs["ko"], tgt)
out["hook_real_target"] = {"ms": round((time.perf_counter() - t0) * 1000, 2), "lines": lines_real,
                           "db_created": idb.db_path(tgt).is_file()}
print(json.dumps(out, ensure_ascii=False))
'''

BROKER_PROBE = r'''
import sys, json, os, time, subprocess, shutil
from pathlib import Path
tgt, br = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(tgt / ".claude/scripts/lib"))
import broker
assert Path(broker.__file__).resolve().is_relative_to(tgt.resolve()), broker.__file__
git = shutil.which("git")
m = br / "mirror" / "probe.git"
m.parent.mkdir(parents=True)
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
def run(*a, **k):
    return subprocess.run([git, "-C", str(m)] + list(a), capture_output=True, text=True, check=True, creationflags=NW, **k)
subprocess.run([git, "init", "-q", "--bare", str(m)], check=True, capture_output=True, creationflags=NW)
blob = run("hash-object", "-w", "--stdin", input="probe\n").stdout.strip()
tree = run("mktree", input=f"100644 blob {blob}\tprobe.txt\n").stdout.strip()
env = dict(os.environ, GIT_AUTHOR_NAME="probe", GIT_AUTHOR_EMAIL="probe@invalid", GIT_COMMITTER_NAME="probe",
           GIT_COMMITTER_EMAIL="probe@invalid")
commit = run("commit-tree", tree, "-m", "probe", env=env).stdout.strip()
for rid in ("RPROBEOLD", "RPROBENEW"):
    run("update-ref", f"refs/incoming/{rid}", commit)
run("update-ref", "refs/remote-tip/x", commit)
(br / "processed").mkdir()
old = br / "processed" / "RPROBEOLD.json"
old.write_text("{}")
t_old = time.time() - broker.GC_KEEP_SEC - 86400
os.utime(old, (t_old, t_old))
(br / "processed" / "RPROBENEW.json").write_text("{}")
(br / "work").mkdir()
stale = br / "work" / "x.bundle"
stale.write_text("x")
os.utime(stale, (time.time() - 7200, time.time() - 7200))
before = run("for-each-ref", "--format=%(refname)").stdout.split()
cm = {"measured": True, "percent": 60.0, "free_gb": 8.0, "phys_free_gb": 6.0, "phys_percent": 55.0,
      "phys_total_gb": 15.7, "ts": time.time()}
t0 = time.time()
r = broker.gc(br, cm=cm, force=True)
sec = round(time.time() - t0, 2)
after = run("for-each-ref", "--format=%(refname)").stdout.split()
r2 = broker.gc(br, cm=dict(cm, ts=time.time()))          # 하루 1회 stamp
r3 = broker.gc(br, cm=dict(cm, percent=85.0, ts=time.time()), force=True)   # 메모리 압박 = 미룸
print(json.dumps({"module": str(Path(broker.__file__).resolve()), "gc": r, "sec": sec, "refs_before": before,
                  "refs_after": after, "stale_bundle_left": stale.exists(), "stamp": (br / "gc.stamp").exists(),
                  "second_call": r2, "pressure_call": r3,
                  "orchestration_root_env": os.environ.get("ORCHESTRATION_ROOT")}, ensure_ascii=False))
'''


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


def jtail(s):
    for line in reversed((s or "").strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError("no json")


res = {"tmp": str(TMP), "targets": {}}
bash = shutil.which("bash")
for t in TARGETS:
    row = {}
    tag = t.name
    # 1) FTS
    p = subprocess.run([sys.executable, "-B", "-c", FTS_PROBE, str(t), str(TMP / f"fts_{tag}")], env=env_for(f"fts_{tag}"),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, creationflags=NOWIN)
    row["fts"] = {"rc": p.returncode, "stderr_tail": p.stderr[-600:]}
    try:
        row["fts"].update(jtail(p.stdout))
    except Exception:
        row["fts"]["stdout_tail"] = p.stdout[-600:]
    row["fts"]["audit"] = audit(f"fts_{tag}")
    # 2) 상태줄 (복사본)
    copy = TMP / f"copy_{tag}"
    t0 = time.time()
    shutil.copytree(t / ".claude", copy / ".claude", ignore=ignore_big, dirs_exist_ok=True)
    row["copy_sec"] = round(time.time() - t0, 1)
    stdin = json.dumps({"session_id": "bcb8413c-probe", "cwd": str(copy), "transcript_path": "",
                        "workspace": {"current_dir": str(copy), "project_dir": str(copy)},
                        "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"}, "version": "probe",
                        "output_style": {"name": "default"}})
    runs = []
    for i in range(3):
        e = env_for(f"sl_{tag}", {"CLAUDE_PROJECT_DIR": str(copy)})
        t0 = time.perf_counter()
        # Claude Code 와 같은 호출: 복사본 settings.json 의 statusLine.command 그대로 · $CLAUDE_PROJECT_DIR = 복사본 (Windows 경로)
        sl_cmd = json.loads((copy / ".claude/settings.json").read_text(encoding="utf-8"))["statusLine"]["command"]
        q = subprocess.run([bash, "-c", sl_cmd], input=stdin, cwd=str(copy), env=e,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=NOWIN)
        ms = round((time.perf_counter() - t0) * 1000)
        lines = q.stdout.splitlines()
        runs.append({"command": sl_cmd, "rc": q.returncode, "ms": ms, "lines": len(lines), "fallback_fix_kit": "[FIX] kit" in q.stdout,
                     "replacement_chars": q.stdout.count(BAD_CHAR), "stderr_tail": q.stderr[-300:],
                     "first_lines": [x[:80] for x in lines[:12]] if i == 0 else None})
    row["statusline"] = {"runs": runs, "audit": audit(f"sl_{tag}")}
    # 3) broker gc
    br = TMP / f"broker_{tag}"
    p = subprocess.run([sys.executable, "-B", "-c", BROKER_PROBE, str(t), str(br)], env=env_for(f"br_{tag}"),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, creationflags=NOWIN)
    row["broker"] = {"rc": p.returncode, "stderr_tail": p.stderr[-800:]}
    try:
        row["broker"].update(jtail(p.stdout))
    except Exception:
        row["broker"]["stdout_tail"] = p.stdout[-600:]
    row["broker"]["audit"] = audit(f"br_{tag}")
    res["targets"][tag] = row

# 4) broker 실행 여부 (이 PC)
procs = []
for pr in psutil.process_iter(["pid", "cmdline"]):
    c = " ".join(pr.info.get("cmdline") or [])
    if ("broker.py" in c or "broker-loop" in c) and "bcb8413c" not in c:
        procs.append(c[:200])
try:
    q = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"], capture_output=True, text=True, encoding="mbcs",
                       errors="replace", timeout=60, creationflags=NOWIN)
    tasks = [x for x in q.stdout.splitlines() if "broker" in x.lower()]
    res["schtasks_rc"] = q.returncode
    res["schtasks_rows"] = len(q.stdout.splitlines())
except Exception as e:  # noqa: BLE001
    tasks = [f"조회 실패 {type(e).__name__}"]
res["broker_processes"] = procs
res["broker_scheduled_tasks"] = tasks

checks = {}
for tag, row in res["targets"].items():
    f = row["fts"]
    s = f.get("search") or {}
    checks[f"{tag}: FTS 한글 질의 추천 ≥1"] = bool(s.get("ko", {}).get("recommend_ids"))
    checks[f"{tag}: FTS 영어 질의 추천 ≥1"] = bool(s.get("en", {}).get("recommend_ids"))
    checks[f"{tag}: FTS 무관 질의 추천 0"] = not s.get("none", {}).get("recommend_ids")
    checks[f"{tag}: FTS integrity-check ok"] = f.get("fts_integrity_check") == "ok"
    checks[f"{tag}: 훅(임시 root) 개선 줄 출력"] = len((f.get("hook_tmp_root") or {}).get("lines") or []) >= 2
    checks[f"{tag}: 훅(실제 대상) DB 새로 안 만듦"] = (f.get("hook_real_target") or {}).get("db_created") is False
    checks[f"{tag}: 상태줄 3회 rc 0 · 폴백 없음 · 깨짐 0"] = all(r["rc"] == 0 and not r["fallback_fix_kit"] and r["lines"] > 0
                                                         and r["replacement_chars"] == 0 for r in row["statusline"]["runs"])
    b = row["broker"]
    checks[f"{tag}: broker gc 실행 · 오래된 ref 1 삭제"] = (b.get("gc") or {}).get("ran") is True and (b.get("gc") or {}).get("removed_refs") == 1
    checks[f"{tag}: broker 새 ref 보존"] = "refs/incoming/RPROBENEW" in (b.get("refs_after") or [])
    checks[f"{tag}: broker 하루 1회·압박 미룸"] = (b.get("second_call") or {}).get("ran") is False and (b.get("pressure_call") or {}).get("ran") is False
    for part in ("fts", "statusline", "broker"):
        checks[f"{tag}: {part} 대상·kit state 쓰기 0"] = not row[part]["audit"]["forbidden_writes"]
res["checks"] = checks
res["all_pass"] = all(checks.values())
OUT.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)
print("broker procs", len(procs), "tasks", tasks[:5])
print("all_pass", res["all_pass"], "tmp", TMP)
