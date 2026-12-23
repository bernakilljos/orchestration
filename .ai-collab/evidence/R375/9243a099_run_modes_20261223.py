"""R375 9243a099682ab1c7 잔여 — 시험 실행 모드별 운영 DB 쓰기 0 실측 (2026-12-23).

실행: python -B .ai-collab/evidence/R375/9243a099_run_modes_20261223.py
- 대상 시험: .claude/scripts/tests/test_9243a099_operational_db_guard_20261221.py (수정 없음 · 그대로 실행)
- 계측: 임시 폴더의 sitecustomize.py 를 PYTHONPATH 맨 앞에 두어 pytest 와 그 자식 python 전부에
  감사 훅(sys.addaudithook)을 설치 → sqlite3.connect 시도·성공(sqlite3.connect/handle)·쓰기 open 을 프로세스별 jsonl 로 기록.
  «운영 쓰기» = 운영 DB(state_db._operational_db_file) 에 대한 쓰기 가능 연결 성공 또는 운영 .claude/state 아래 쓰기 open.
  가드가 감사 훅에서 예외를 내면 /handle 이벤트가 없다 = 연결 실패 (시도만 기록).
- 모드: 직접 serial · xdist -n 2 · 중첩(pytest 안에서 pytest) · 실패 주입(-p 임시 플러그인) · 강제 중단(2초 뒤 프로세스 트리 종료) · 동시(serial+xdist 동시).
- 시험 코드·kit 코드 수정 없음 · mock 없음 · 캐시는 임시 폴더(-o cache_dir) · 바이트코드 기록 끔.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_suffix("")
TEST = ROOT / ".claude/scripts/tests/test_9243a099_operational_db_guard_20261221.py"
STATE = (ROOT / ".claude" / "state").resolve()
TMP = Path(tempfile.mkdtemp(prefix="r9243_"))
sys.path.insert(0, str(ROOT / ".claude/scripts/lib"))
import state_db  # noqa: E402  (운영 컨텍스트 · 가드 비활성 · 경로 계산만)

OP = Path(state_db._operational_db_file()).resolve()
SITE = TMP / "site"
SITE.mkdir()
LOGD = TMP / "audit"
LOGD.mkdir()
SITE.joinpath("sitecustomize.py").write_text(r'''
import os, sys, json, threading, urllib.parse
_LOG = os.path.join(os.environ["R9243_AUDIT_DIR"], "audit-%d.jsonl" % os.getpid())
_OP = os.environ["R9243_OP"].lower().replace("\\", "/")
_ST = os.environ["R9243_STATE"].lower().replace("\\", "/")
_tl = threading.local()
_busy = threading.local()
def _norm(db):
    s = os.fsdecode(db) if isinstance(db, (bytes, os.PathLike)) else str(db)
    q = ""
    if s.lower().startswith("file:"):
        s, _, q = s[5:].partition("?")
        s = urllib.parse.unquote(s)
        if s.startswith("//localhost/"): s = s[11:]
        elif s.startswith("///"): s = s[2:]
        if len(s) > 2 and s[0] == "/" and s[2] == ":": s = s[1:]
    try:
        p = os.path.realpath(os.path.abspath(s)) if s and s != ":memory:" else s
    except Exception:
        p = s
    return str(p).lower().replace("\\", "/"), q.lower()
def _w(rec):
    if getattr(_busy, "on", False): return
    _busy.on = True
    try:
        with open(_LOG, "a", encoding="utf-8") as fh: fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception: pass
    finally: _busy.on = False
def _hook(ev, args):
    if getattr(_busy, "on", False): return
    try:
        if ev == "sqlite3.connect":
            p, q = _norm(args[0])
            kv = urllib.parse.parse_qsl(q, keep_blank_values=True)   # 퍼센트 인코딩 해독 (mode=r%6F = ro)
            modes = [v for k, v in kv if k == "mode"]
            ro = (bool(modes) and all(v == "ro" for v in modes)) or any(k == "immutable" and v == "1" for k, v in kv)
            _tl.last = (p, ro)
            if p == _OP: _w({"ev": "connect_try", "op": True, "ro": ro, "pid": os.getpid()})
        elif ev == "sqlite3.connect/handle":
            last = getattr(_tl, "last", None)
            if last and last[0] == _OP: _w({"ev": "connect_ok", "op": True, "ro": last[1], "pid": os.getpid()})
            _tl.last = None
        elif ev == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
            mode = str(args[1] or "") if len(args) > 1 else ""
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            if any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)):
                p = os.path.realpath(os.path.abspath(os.fsdecode(args[0]))).lower().replace("\\", "/")
                if p.startswith(_ST + "/"): _w({"ev": "state_write_open", "path": p, "pid": os.getpid()})
    except Exception:
        pass
sys.addaudithook(_hook)
''', encoding="utf-8")
(TMP / "failplug.py").write_text(
    "def pytest_runtest_setup(item):\n"
    "    if item.name == 'test_readonly_memory_and_temp_allowed':\n"
    "        raise RuntimeError('r9243 주입 실패')\n", encoding="utf-8")
NEST = TMP / "nest"
NEST.mkdir()
(NEST / "test_outer_r9243.py").write_text(
    "import os, subprocess, sys\n"
    "def test_inner():\n"
    "    assert os.environ.get('PYTEST_CURRENT_TEST')\n"
    f"    p = subprocess.run([sys.executable, '-B', '-m', 'pytest', r'{TEST}', '-q', '-p', 'no:randomly', '-o', r'cache_dir={TMP / 'c_in'}'],"
    f" cwd=r'{ROOT}', capture_output=True, text=True)\n"
    "    print(p.stdout[-800:])\n"
    "    assert p.returncode == 0, p.stdout[-1500:]\n", encoding="utf-8")


def env_for(tag):
    e = {k: v for k, v in os.environ.items() if k not in ("ORCH_RUN_CONTEXT", "ORCH_PROTECTED_STATE_DB", "PYTEST_CURRENT_TEST")}
    e.update(R9243_AUDIT_DIR=str(LOGD / tag), R9243_OP=str(OP), R9243_STATE=str(STATE),
             PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
             PYTHONPATH=os.pathsep.join([str(SITE), str(TMP)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])))
    (LOGD / tag).mkdir(exist_ok=True)
    return e


def cmd_for(extra, tag):
    return [sys.executable, "-B", "-m", "pytest", str(TEST), "-q", "-rs", "-o", f"cache_dir={TMP / ('c_' + tag)}"] + extra


def snap():
    try:
        st = OP.stat()
        return {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
    except FileNotFoundError:
        return None


def audit(tag):
    recs = []
    for f in (LOGD / tag).glob("*.jsonl"):
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                recs.append(json.loads(line))
            except Exception:
                pass
    pids = {r["pid"] for r in recs} | {int(f.stem.split("-")[1]) for f in (LOGD / tag).glob("*.jsonl")}
    return {"audited_processes": len(list((LOGD / tag).glob("*.jsonl"))),
            "op_connect_try": sum(r["ev"] == "connect_try" for r in recs),
            "op_connect_try_rw": sum(r["ev"] == "connect_try" and not r["ro"] for r in recs),
            "op_connect_ok_ro": sum(r["ev"] == "connect_ok" and r["ro"] for r in recs),
            "op_connect_ok_rw": sum(r["ev"] == "connect_ok" and not r["ro"] for r in recs),
            # conftest.pytest_configure (CLAUDE_CODE_SESSION_ID 있을 때) 의 계약 실행 증거 = 명시 채널 · 그 밖 = 운영 쓰기
            "contract_run_channel_writes": len({r["path"] for r in recs if r["ev"] == "state_write_open"
                                                and "/.claude/state/contract-tests/runs/" in r["path"]}),
            "state_write_opens": sorted({r["path"] for r in recs if r["ev"] == "state_write_open"
                                         and "/.claude/state/contract-tests/runs/" not in r["path"]})[:20],
            "pids": len(pids)}


def tail_summary(out):
    lines = [x for x in out.strip().splitlines() if x.strip()]
    skips = [x for x in lines if x.startswith("SKIPPED")]
    return {"last": lines[-1] if lines else "", "skips": skips}


def run(tag, extra=None, cwd=ROOT, kill_after=None, cmd=None):
    e = env_for(tag)
    c = cmd or cmd_for(extra or [], tag)
    before = snap()
    t0 = time.time()
    p = subprocess.Popen(c, cwd=str(cwd), env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    killed = []
    if kill_after:
        # 시험 도중에 끊기: 감사 기록에 운영 DB 연결 시도가 kill_after 건 이상 쌓이면(=시험 본문 실행 중) 프로세스 트리 강제 종료
        t_end = time.time() + 120
        while time.time() < t_end and p.poll() is None:
            n = sum(len(f.read_text(encoding="utf-8").splitlines()) for f in (LOGD / tag).glob("*.jsonl"))
            if n >= kill_after:
                break
            time.sleep(0.05)
        try:
            pr = psutil.Process(p.pid)
            kids = pr.children(recursive=True)
            for k in kids + [pr]:
                try:
                    killed.append(k.pid)
                    k.kill()
                except psutil.Error:
                    pass
        except psutil.Error:
            pass
    try:
        out, _ = p.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
    return {"tag": tag, "cmd": " ".join(c[2:])[:240], "rc": p.returncode, "sec": round(time.time() - t0, 1),
            "killed_pids": len(killed), **tail_summary(out), "op_db_before": before, "op_db_after": snap(),
            "audit": audit(tag)}


res = {"op_db": str(OP), "test": str(TEST.relative_to(ROOT)), "tmp": str(TMP),
       "existing_sitecustomize_shadowed": bool(__import__("importlib.util").util.find_spec("sitecustomize")),
       "ram_percent_start": psutil.virtual_memory().percent, "modes": []}
res["modes"].append(run("serial", ["-p", "no:xdist"]))
res["modes"].append(run("xdist2", ["-n", "2"]))
res["modes"].append(run("nested", cwd=NEST, cmd=[sys.executable, "-B", "-m", "pytest", str(NEST / "test_outer_r9243.py"),
                                                   "-q", "-s", "-p", "no:cacheprovider", "--rootdir", str(NEST)]))
res["modes"].append(run("fail_injected", ["-p", "failplug", "-p", "no:xdist"]))
res["modes"].append(run("killed_mid", ["-p", "no:xdist"], kill_after=8))
# 동시: serial + xdist 를 겹쳐 실행
e1, e2 = env_for("conc_serial"), env_for("conc_xdist")
b0 = snap()
t0 = time.time()
p1 = subprocess.Popen(cmd_for(["-p", "no:xdist"], "conc_serial"), cwd=str(ROOT), env=e1, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
p2 = subprocess.Popen(cmd_for(["-n", "2"], "conc_xdist"), cwd=str(ROOT), env=e2, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
o1, _ = p1.communicate(timeout=600)
o2, _ = p2.communicate(timeout=600)
for tag, p, o in (("conc_serial", p1, o1), ("conc_xdist", p2, o2)):
    res["modes"].append({"tag": tag, "rc": p.returncode, "sec": round(time.time() - t0, 1), **tail_summary(o),
                         "op_db_before": b0, "op_db_after": snap(), "audit": audit(tag)})
res["ram_percent_end"] = psutil.virtual_memory().percent

exp_rc = {"serial": 0, "xdist2": 0, "nested": 0, "conc_serial": 0, "conc_xdist": 0}
checks = {}
for m in res["modes"]:
    a = m["audit"]
    checks[f"{m['tag']}: 운영 DB 쓰기 연결 성공 0"] = a["op_connect_ok_rw"] == 0
    checks[f"{m['tag']}: 운영 state 쓰기 open 0 (계약 실행 기록 채널 제외)"] = not a["state_write_opens"]
    checks[f"{m['tag']}: 계측 프로세스 ≥1"] = a["audited_processes"] >= 1
    if m["tag"] in exp_rc:
        checks[f"{m['tag']}: rc 0"] = m["rc"] == 0
    if m["tag"] == "fail_injected":
        checks["fail_injected: rc != 0 (실패가 실제로 남)"] = m["rc"] not in (0, None)
    if m["tag"] == "killed_mid":
        checks["killed_mid: 시험 도중 강제 종료됨"] = m["killed_pids"] >= 1 and m["rc"] != 0
res["checks"] = checks
res["all_pass"] = all(checks.values())
OUT.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
for m in res["modes"]:
    print(m["tag"], "rc", m["rc"], m["sec"], "s |", m["last"][:110], "| audit", json.dumps(m["audit"], ensure_ascii=False)[:260])
for k, v in checks.items():
    if not v:
        print("FAIL", k)
print("all_pass", res["all_pass"], "tmp", TMP)
