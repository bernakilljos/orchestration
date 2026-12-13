#!/usr/bin/env python
r"""R375 02e1b556 — 장애/퍼징 하네스 (격리 fixture).

대상 (실제 kit 코드 · 임시 폴더에 복사한 격리 트리에서 실행):
  .claude/hooks/prompt-dispatch.py        stdin JSON
  .claude/hooks/tool-dispatch.py          stdin JSON + 인자
  .claude/scripts/request-ledger.py       원장 JSON 파일 (CLAUDE_PROJECT_DIR)
  .claude/scripts/auto-save-next-actions.py   next-actions.md (CLAUDE_PROJECT_DIR)
  .claude/scripts/lib/state_db.py         sqlite (ORCHESTRATION_ROOT)

격리: 실제 저장소의 .claude/state · .ai-collab 는 읽기(해시)만 · 모든 실행은 임시 폴더 아래 트리 사본.
  환경 변수 CLAUDE_PROJECT_DIR · ORCHESTRATION_ROOT = 임시 폴더 · USERPROFILE/HOME = 임시 가짜 홈 ·
  HTTP(S)_PROXY = 닫힌 로컬 포트 (사고로 나가는 네트워크 즉시 실패) · ORCA_TEST_MODE=1 (원장 운영 쓰기 차단 가드).
네트워크 단절 모의 = 보류(사용자 지시).

사용: python -X utf8 02e1b556_fuzz_harness.py [--seed N] [--only 접두어,...] [--keep]
결과: 같은 폴더 02e1b556_fuzz_result.md (실제 실행 출력으로만 생성 · 사용자 경로는 치환).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
RESULT_MD = HERE / "02e1b556_fuzz_result.md"
SEED_DEFAULT = 20261213
CREATE_NO_WINDOW = 0x08000000
PY = sys.executable
LONG_PREFIX = "\\" * 2 + "?" + "\\"     # 확장 경로 접두어 (260자 초과 경로 읽기·정리용)
REPL_CHAR = chr(0xFFFD)

WATCH = [
    REPO / ".claude" / "state" / "request-ledger.json",
    REPO / ".claude" / "state" / "request-ledger.prev.json",
    REPO / ".claude" / "state" / "orca.db",
    REPO / ".claude" / "state" / "orca.db-wal",
    REPO / ".claude" / "state" / "orca.db-shm",
    REPO / ".claude" / "state" / "next-actions.md",
    REPO / ".ai-collab" / "state.json",
]

RESULTS: list = []
LAUNCHED: list = []
CTX: dict = {}
ONLY: list = []


# ───────────────────────── 공용 ─────────────────────────
def want(cid: str) -> bool:
    return not ONLY or any(cid.startswith(o) for o in ONLY)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def snap(p: Path) -> dict:
    try:
        st = p.stat()
        return {"exists": True, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha": sha(p.read_bytes())[:16]}
    except FileNotFoundError:
        return {"exists": False}
    except OSError as e:
        return {"exists": True, "err": type(e).__name__}


def lp(p) -> str:
    s = str(p)
    if s.startswith(LONG_PREFIX):
        return s
    # os.path.abspath 는 끝이 nul·con 인 경로를 장치 경로로 바꾼다 → 절대 경로는 그대로 붙임
    return LONG_PREFIX + (s if os.path.isabs(s) else os.path.join(os.getcwd(), s))


def first_line(b) -> str:
    if isinstance(b, bytes):
        b = b.decode("utf-8", "replace")
    for ln in (b or "").splitlines():
        if ln.strip():
            return ln.strip()[:180]
    return ""


def utf8_strict(b: bytes) -> bool:
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                       creationflags=CREATE_NO_WINDOW, timeout=20)
    except Exception:  # noqa: BLE001
        pass


def run(cmd, stdin: bytes = b"", env=None, cwd=None, timeout: float = 150.0) -> dict:
    t0 = time.perf_counter()
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW)
    except Exception as e:  # noqa: BLE001
        return {"rc": "SPAWN-FAIL", "out": b"", "err": f"{type(e).__name__}: {e}".encode("utf-8", "replace"), "ms": 0.0}
    LAUNCHED.append(p.pid)
    try:
        out, err = p.communicate(stdin, timeout=timeout)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        out, err = p.communicate()
        rc = "HARNESS-TIMEOUT"
    return {"rc": rc, "out": out, "err": err, "ms": (time.perf_counter() - t0) * 1000}


def start_bg(cmd, env=None, cwd=None):
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW)
    LAUNCHED.append(p.pid)
    return p


def wait_line(p, marker: str, timeout: float = 30.0) -> bool:
    box = {"ok": False}

    def _rd():
        for ln in iter(p.stdout.readline, b""):
            if marker.encode() in ln:
                box["ok"] = True
                return
    th = threading.Thread(target=_rd, daemon=True)
    th.start()
    th.join(timeout)
    return box["ok"]


def finish_bg(p, timeout: float = 90.0):
    try:
        p.wait(timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        p.wait(10)


def json_ok(b: bytes) -> bool:
    try:
        json.loads(b.decode("utf-8"))
        return True
    except Exception:  # noqa: BLE001
        return False


def preview(b: bytes, n: int = 40) -> str:
    return b[:n].hex() + ("..." if len(b) > n else "")


def record(cid, target, axis, inp, expect, ref, res, verdict, recovered="해당없음", note=""):
    # 입력 미리보기(hex)·해시에도 사용자 경로가 들어가지 않게 — 경로 문자열을 치환한 뒤 인코딩
    S = CTX.get("san") or sanitizer()
    CTX["san"] = S
    if isinstance(inp, str):
        inp = S(inp).encode("utf-8", "surrogatepass")
    else:
        try:
            inp = S(inp.decode("utf-8")).encode("utf-8")
        except UnicodeDecodeError:
            pass
    RESULTS.append({
        "id": cid, "target": target, "axis": axis, "input_sha": sha(inp)[:12], "input_len": len(inp),
        "input_hex": preview(inp), "expect": expect, "ref": ref,
        "rc": res.get("rc") if res else None, "ms": round(res.get("ms", 0.0)) if res else None,
        "stderr1": first_line(res.get("err", b"")) if res else "",
        "stdout1": first_line(res.get("out", b""))[:120] if res else "",
        "verdict": verdict, "recovered": recovered, "note": note,
    })
    line = f"[{verdict}] {cid} rc={RESULTS[-1]['rc']} ms={RESULTS[-1]['ms']} {note[:140]}"
    print(line.encode("utf-8", "replace").decode("utf-8"), flush=True)


def base_env(proj: Path, extra: dict | None = None) -> dict:
    e = {k: v for k, v in os.environ.items()
         if not k.upper().startswith(("CLAUDE_", "ORCA_", "ORCH_", "PYTEST", "LEDGER_", "PROMPT_", "TOOL_DISPATCH"))}
    e.update({
        "CLAUDE_PROJECT_DIR": str(proj), "ORCHESTRATION_ROOT": str(proj),
        "USERPROFILE": str(CTX["home"]), "HOME": str(CTX["home"]),
        "ORCA_TEST_MODE": "1", "PROMPT_DISPATCH_NO_SPAWN": "1",
        "CLAUDE_CODE_SESSION_ID": "fuzz02e1b556abcd",
        "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "",
        "PYTHONDONTWRITEBYTECODE": "1", "FUZZ_PY": PY.replace("\\", "/"), "FUZZ_MARK": CTX["mark"],
    })
    if extra:
        e.update(extra)
    return e


def log_delta(path: Path, before: int) -> list:
    try:
        with open(path, "rb") as f:
            f.seek(before)
            return f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def log_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def hook_errors(lines: list) -> list:
    return [ln.split("]", 1)[-1].strip()[:160] for ln in lines if re.search(r"\b(ERROR|TIMEOUT|SKIP|SPAWN) ", ln)]


# ───────────────────────── fixture ─────────────────────────
WRAP_PD = r'''
import importlib.util, os, sys, time, types
pd, mode = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(os.path.dirname(pd), "prompt"))
spec = importlib.util.spec_from_file_location("pd_fuzz", pd)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def slow(ctx):
    time.sleep(30)
    return "late"
if mode == "aux":
    names = ["detect_efficiency"]
elif mode == "req":
    names = ["ledger_auto_register"]
else:
    names = [mn for n, mn in m.HOOKS if n not in m.REQUIRED_HOOKS]
for n in names:
    fm = types.ModuleType(n)
    fm.run = slow
    sys.modules[n] = fm
sys.exit(m.main([]))
'''

WRAP_TD = r'''
import importlib.util, os, sys, time, types
td, mode, event = sys.argv[1], sys.argv[2], sys.argv[3]
spec = importlib.util.spec_from_file_location("td_fuzz", td)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
from _common import Spawn
orig = m._load_module
def slow(ctx):
    time.sleep(30)
FAKE = {
    "req_slow": ("block_dangerous_bash", lambda ctx: slow(ctx)),
    "aux_slow": ("log_bash_command", lambda ctx: slow(ctx)),
    "aux_spawn": ("block_screen_capture", lambda ctx: Spawn("_fuzz/slow.sh")),
    "req_spawn": ("block_file_deletion", lambda ctx: Spawn("_fuzz/slow.sh")),
}
target, fn = FAKE[mode]
def fake(modname):
    if modname == target:
        return types.SimpleNamespace(run=fn)
    return orig(modname)
m._load_module = fake
sys.exit(m.main([event]))
'''

SLOW_SH = '#!/usr/bin/env bash\n"$FUZZ_PY" -c "import time; time.sleep(60)" "$FUZZ_MARK"\n'

WRAP_RL = r'''
import importlib.util, os, sys, time
rl, mode = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("request_ledger_fuzz", rl)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
orig = m._atomic_write
calls = {"n": 0}
def patched(path, raw):
    calls["n"] += 1
    if mode == "kill_before_replace" and calls["n"] == 1:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        with open(tmp, "wb") as f:
            f.write(raw[: max(1, len(raw) // 2)])
        print("READY", flush=True)
        time.sleep(60)
    if mode == "kill_before_backup" and calls["n"] == 2:
        print("READY", flush=True)
        time.sleep(60)
    return orig(path, raw)
m._atomic_write = patched
sys.argv = [rl] + sys.argv[3:]
try:
    sys.exit(m.main())
except m.LedgerError as e:
    print("LedgerError", e, file=sys.stderr)
    sys.exit(3)
'''

WRAP_NA = r'''
import importlib.util, os, sys, time
na, mode = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("na_fuzz", na)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
_os = os
class P:
    def __getattr__(self, k):
        return getattr(_os, k)
    def replace(self, a, b):
        if _os.path.abspath(str(b)) == _os.path.abspath(str(m.OUT)):
            print("READY", flush=True)
            time.sleep(60)
        return _os.replace(a, b)
m.os = P()
argv = [na] + sys.argv[3:]
sys.exit(m.main(argv))
'''

HOLDER = r'''
import msvcrt, os, sys, time
path, secs, mode = sys.argv[1], float(sys.argv[2]), sys.argv[3]
fd = os.open(path, os.O_RDWR | os.O_CREAT)
n = 1 if mode == "byte0" else max(1, os.path.getsize(path))
os.lseek(fd, 0, 0)
msvcrt.locking(fd, msvcrt.LK_NBLCK, n)
print("LOCKED", flush=True)
time.sleep(secs)
os.lseek(fd, 0, 0)
msvcrt.locking(fd, msvcrt.LK_UNLCK, n)
os.close(fd)
print("RELEASED", flush=True)
'''

WRAP_SD = r'''
import json, os, sqlite3, sys, time
lib, mode = sys.argv[1], sys.argv[2]
arg = sys.argv[3] if len(sys.argv) > 3 else ""
sys.path.insert(0, lib)
out = {}
t0 = time.perf_counter()
SETUP = ("CREATE TABLE IF NOT EXISTS fuzz_t(id INTEGER PRIMARY KEY, v TEXT)",)
def val(kind):
    if kind == "surrogate":
        return "x" + chr(0xD800) + "y"
    if kind == "big":
        return "\uac00" * 350000
    if kind == "nul":
        return "a\x00b"
    return "plain-" + kind
try:
    import state_db as sd
    db = sd.get_db_path()
    if mode == "bounded":
        out["res"] = sd.bounded_insert(db, "fuzz", [("INSERT INTO fuzz_t(v) VALUES (?)", [val(arg)])], setup=SETUP)
    elif mode == "touchdb":
        c = sd.get_db(); c.execute(SETUP[0]); c.commit(); c.close(); out["res"] = "ok"
    elif mode == "init":
        sd.init_schema(); out["res"] = "ok"
    elif mode == "getdb_insert":
        with sd.tx() as c:
            c.execute(SETUP[0]); c.execute("INSERT INTO fuzz_t(v) VALUES (?)", ["tx-" + arg])
        out["res"] = "ok"
    elif mode == "drain":
        out["res"] = sd.spool_drain(db, budget=5.0)
    elif mode == "count":
        c = sqlite3.connect(str(db), timeout=5)
        out["integrity"] = c.execute("PRAGMA integrity_check").fetchone()[0]
        try:
            out["rows"] = c.execute("SELECT COUNT(*) FROM fuzz_t").fetchone()[0]
            out["vals"] = [str(r[0])[:20] for r in c.execute("SELECT v FROM fuzz_t ORDER BY id")]
        except sqlite3.OperationalError as e:
            out["rows"] = None; out["rows_err"] = str(e)
        c.close()
    elif mode == "hold":
        c = sqlite3.connect(str(db), timeout=5)
        c.execute("BEGIN EXCLUSIVE")
        print("LOCKED", flush=True)
        time.sleep(float(arg))
        c.rollback(); c.close()
        out["res"] = "released"
    elif mode == "bulk_kill":
        with sd.tx() as c:
            c.execute(SETUP[0])
            for i in range(2000000):
                c.execute("INSERT INTO fuzz_t(v) VALUES (?)", ["bulk-%d" % i])
                if i == 2000:
                    print("READY", flush=True)
        out["res"] = "finished"
except BaseException as e:
    out["exc"] = type(e).__name__ + ": " + str(e)[:200]
out["ms"] = round((time.perf_counter() - t0) * 1000)
print(json.dumps(out, ensure_ascii=True), flush=True)
'''


def build_fixture(base: Path) -> Path:
    tree = base / "tree"
    ign = shutil.ignore_patterns("__pycache__", "tests", "*.bak*", "*.pyc", "node_modules")
    for sub in ("hooks", "scripts", "config", "rules"):
        src = REPO / ".claude" / sub
        if src.is_dir():
            shutil.copytree(src, tree / ".claude" / sub, ignore=ign)
    for f in ("settings.json", "orca-workers-config.json"):
        if (REPO / ".claude" / f).is_file():
            shutil.copy2(REPO / ".claude" / f, tree / ".claude" / f)
    if (REPO / "CLAUDE.md").is_file():
        shutil.copy2(REPO / "CLAUDE.md", tree / "CLAUDE.md")
    for d in ("plugins", ".claude/state", ".claude/logs", "_fuzz"):
        (tree / d).mkdir(parents=True, exist_ok=True)
    fz = tree / "_fuzz"
    for name, body in (("pd_wrap.py", WRAP_PD), ("td_wrap.py", WRAP_TD), ("rl_wrap.py", WRAP_RL),
                       ("na_wrap.py", WRAP_NA), ("holder.py", HOLDER), ("sd_wrap.py", WRAP_SD)):
        (fz / name).write_text(body, encoding="utf-8")
    (fz / "slow.sh").write_bytes(SLOW_SH.encode("utf-8"))
    return tree


def case_dir(cid: str, kind: str = "plain") -> Path:
    """케이스별 프로젝트 폴더 — kind: plain·space·long·nul·con (특수 경로는 확장 접두어로 폴더만 미리 만든다)."""
    b = CTX["base"] / "cases"
    if kind == "space":
        p = b / cid / "경로 공백 테스트 폴더"
    elif kind == "long":
        p = b / cid / ("L" * 90) / ("가" * 90) / ("M" * 90)
    elif kind in ("nul", "con"):
        p = b / cid / kind
    else:
        p = b / cid
    os.makedirs(lp(p), exist_ok=True)
    os.makedirs(lp(Path(lp(p)) / "plugins"), exist_ok=True)
    return p


# ───────────────────────── 입력 생성 (고정 seed) ─────────────────────────
def rng_for(cid: str) -> random.Random:
    return random.Random(f"{CTX['seed']}:{cid}")


def rand_text(r: random.Random, n: int) -> str:
    pool = "abcXYZ 012 가나다라마바사 테스트 작업 지시 ·—\t"
    return "".join(r.choice(pool) for _ in range(n))


def payload_prompt(prompt) -> dict:
    return {"session_id": "fuzz02e1b556abcd", "hook_event_name": "UserPromptSubmit",
            "cwd": str(CTX["tree"]), "prompt": prompt}


def payload_tool(tool: str, ti: dict, event: str = "PreToolUse") -> dict:
    return {"session_id": "fuzz02e1b556abcd", "hook_event_name": event, "tool_name": tool,
            "tool_input": ti, "tool_use_id": "toolu_fuzz02e1b556", "cwd": str(CTX["tree"])}


def stdin_variants(base_obj: dict, key_path: tuple, cid: str) -> list:
    """(sub_id, 설명, bytes) — 손상 JSON·인코딩·길이 축."""
    r = rng_for(cid)
    good = json.dumps(base_obj, ensure_ascii=False).encode("utf-8")
    cut = r.randint(len(good) // 3, len(good) - 2)

    def with_text(t: str, ensure_ascii=False) -> bytes:
        o = json.loads(json.dumps(base_obj))
        cur = o
        for k in key_path[:-1]:
            cur = cur[k]
        cur[key_path[-1]] = t
        return json.dumps(o, ensure_ascii=ensure_ascii).encode("utf-8")
    marker = "FUZZTXT가나"
    raw_mark = with_text(marker)
    mb = marker.encode("utf-8")
    nul = raw_mark.replace(mb, b"A\x00B\x00C")
    bad8 = raw_mark.replace(mb, b"\xff\xfe\x80\xc3(")
    cp = raw_mark.replace(mb, "한글 지시 테스트".encode("cp949"))
    cesu = raw_mark.replace(mb, b"\xed\xa0\x80z")
    sur = with_text("x" + chr(0xD800) + "y 고립서로게이트", ensure_ascii=True)   # 유효 JSON · 이스케이프된 고립 서로게이트
    big = with_text(rand_text(r, 1_000_000))
    return [
        ("valid", "정상 JSON", good),
        ("trunc", f"잘린 JSON ({cut}/{len(good)}B)", good[:cut]),
        ("bom", "UTF-8 BOM + 정상 JSON", b"\xef\xbb\xbf" + good),
        ("nul", "문자열 안 NUL 바이트", nul),
        ("bad8", "비 UTF-8 바이트 (ff fe 80 c3 28)", bad8),
        ("cp949", "cp949 인코딩 한글", cp),
        ("cesu", "원시 서로게이트 바이트 ed a0 80", cesu),
        ("surr", "JSON 이스케이프 고립 서로게이트", sur),
        ("big1m", f"1MB 문자열 ({len(big)}B)", big),
        ("empty", "빈 stdin", b""),
        ("nondict", "JSON 배열 [1,2]", b"[1,2]"),
        ("nullv", "JSON null", b"null"),
    ]


# ───────────────────────── 1. prompt-dispatch ─────────────────────────
def pd_cmd():
    return [PY, str(CTX["tree"] / ".claude" / "hooks" / "prompt-dispatch.py")]


def pd_log() -> Path:
    return CTX["tree"] / ".claude" / "logs" / "prompt-dispatch.log"


def cases_pd():
    tree = CTX["tree"]
    env = base_env(tree)
    base_errs = None
    for sub, desc, data in stdin_variants(payload_prompt("FUZZTXT가나"), ("prompt",), "PD-stdin"):
        cid = f"PD-{sub}"
        if not want(cid):
            continue
        b0 = log_size(pd_log())
        res = run(pd_cmd(), data, env, cwd=str(tree), timeout=60)
        errs = hook_errors(log_delta(pd_log(), b0))
        if sub == "valid":
            base_errs = set(e.split(":")[0] for e in errs)
        out_ok = (res["out"] == b"") or json_ok(res["out"])
        tb = b"Traceback" in res["err"]
        new_errs = [e for e in errs if base_errs is None or e.split(":")[0] not in base_errs]
        ok = res["rc"] == 0 and out_ok and not tb
        verdict = "PASS" if ok and not new_errs else ("관찰" if ok else "FAIL")
        note = (f"{desc} · stdout JSON={'유효' if out_ok else '무효'} · Traceback={'있음' if tb else '없음'}"
                + (f" · 훅 문제 {len(errs)}건(기준 대비 신규 {len(new_errs)}): " + " | ".join(new_errs[:3]) if errs else ""))
        record(cid, "prompt-dispatch.py", "stdin " + sub, data, "rc 0 · stdout 비었거나 유효 JSON · 훅 예외는 격리",
               "prompt-dispatch.py:179,83-91,229-247 · _common.py:31-38", res, verdict, note=note)

    for kind in ("space", "long", "nul", "con"):
        cid = f"PD-path-{kind}"
        if not want(cid):
            continue
        proj = case_dir(cid, kind)
        data = json.dumps(payload_prompt("경로 퍼징 지시 테스트"), ensure_ascii=False).encode("utf-8")
        b0 = log_size(pd_log())
        res = run(pd_cmd(), data, base_env(proj), cwd=str(tree), timeout=60)
        errs = hook_errors(log_delta(pd_log(), b0))
        ledger = Path(lp(Path(lp(proj)) / ".claude" / "state" / "request-ledger.json"))
        ok = res["rc"] == 0 and (res["out"] == b"" or json_ok(res["out"])) and b"Traceback" not in res["err"]
        note = f"원장 생성={'예' if ledger.exists() else '아니오'} · 훅 문제 {len(errs)}건: " + " | ".join(errs[:3])
        record(cid, "prompt-dispatch.py", "CLAUDE_PROJECT_DIR " + kind, str(proj),
               "rc 0 · 출력 유효 · 경로 실패는 훅 안에서 격리", "prompt-dispatch.py:83-91 · _common.py:40", res,
               "PASS" if ok and not errs else ("관찰" if ok else "FAIL"), note=note)

    wrap = str(tree / "_fuzz" / "pd_wrap.py")
    pd = str(tree / ".claude" / "hooks" / "prompt-dispatch.py")
    data = json.dumps(payload_prompt("타임아웃 모의 지시"), ensure_ascii=False).encode("utf-8")
    specs = [
        ("PD-timeout-aux", "aux", "보조 훅 detect-efficiency sleep 30",
         lambda r, o, lg: 5500 <= r["ms"] <= 11500 and r["rc"] == 0 and any("TIMEOUT detect-efficiency" in x for x in lg),
         "6~11.5초 안에 rc 0 · 로그 TIMEOUT detect-efficiency", "prompt-dispatch.py:59,194,206-208,273-276"),
        ("PD-timeout-req", "req", "필수 훅 ledger-auto-register sleep 30",
         lambda r, o, lg: r["rc"] == 0 and "필수 훅 실패 · ledger-auto-register" in o and r["ms"] <= 13000,
         "rc 0 · 출력에 [필수 훅 실패 · ledger-auto-register] · 13초 이내", "prompt-dispatch.py:67-70,191-192,209-219"),
        ("PD-timeout-allaux", "allaux", "보조 훅 전부 sleep 30",
         lambda r, o, lg: r["rc"] == 0 and r["ms"] <= 22000 and any("SKIP" in x for x in lg),
         "전체 상한 12초로 남은 훅 SKIP · 22초 이내 rc 0", "prompt-dispatch.py:60,187,193-198"),
    ]
    for cid, mode, desc, chk, expect, ref in specs:
        if not want(cid):
            continue
        b0 = log_size(pd_log())
        res = run([PY, wrap, pd, mode], data, env, cwd=str(tree), timeout=90)
        lg = log_delta(pd_log(), b0)
        o = res["out"].decode("utf-8", "replace")
        ok = chk(res, o, lg)
        record(cid, "prompt-dispatch.py", "timeout " + desc, data, expect, ref, res, "PASS" if ok else "FAIL",
               note="로그: " + " | ".join(hook_errors(lg)[:3]) + f" · 필수실패문구={'필수 훅 실패' in o}")

    cid = "PD-kill-restart"
    if want(cid):
        r = rng_for(cid)
        big = json.dumps(payload_prompt(rand_text(r, 300_000)), ensure_ascii=False).encode("utf-8")
        delay = round(r.uniform(0.3, 1.2), 2)
        p = subprocess.Popen(pd_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, cwd=str(tree), creationflags=CREATE_NO_WINDOW)
        LAUNCHED.append(p.pid)
        try:
            p.stdin.write(big)
            p.stdin.close()
        except OSError:
            pass
        time.sleep(delay)
        kill_tree(p.pid)
        p.wait(10)
        res = run(pd_cmd(), json.dumps(payload_prompt("재시작 확인"), ensure_ascii=False).encode(), env, cwd=str(tree))
        bad = [f.name for f in (tree / ".claude" / "state").rglob("*.json") if not json_ok(f.read_bytes())]
        ok = res["rc"] == 0 and not bad
        record(cid, "prompt-dispatch.py", f"중단 {delay}s 뒤 kill → 재실행", big, "재실행 rc 0 · 상태 JSON 전부 파싱 가능",
               "request-ledger.py:287-310 · prompt-dispatch.py:158-161", res, "PASS" if ok else "FAIL",
               recovered="예" if ok else "아니오", note=f"파싱 불가 상태 파일 {len(bad)}개 {bad[:3]}")


# ───────────────────────── 2. tool-dispatch ─────────────────────────
def td_cmd(*args):
    return [PY, str(CTX["tree"] / ".claude" / "hooks" / "tool-dispatch.py"), *args]


def td_log() -> Path:
    return CTX["tree"] / ".claude" / "logs" / "tool-dispatch.log"


def cases_td():
    tree = CTX["tree"]
    env = base_env(tree)
    base_errs = None
    for sub, desc, data in stdin_variants(payload_tool("Bash", {"command": "echo FUZZTXT가나"}),
                                          ("tool_input", "command"), "TD-stdin"):
        cid = f"TD-{sub}"
        if not want(cid):
            continue
        b0 = log_size(td_log())
        res = run(td_cmd("pre"), data, env, cwd=str(tree), timeout=90)
        errs = hook_errors(log_delta(td_log(), b0))
        if sub == "valid":
            base_errs = set(e.split(":")[0] for e in errs)
        tb = b"Traceback" in res["err"]
        out_ok = res["out"] == b"" or json_ok(res["out"])
        new_errs = [e for e in errs if base_errs is None or e.split(":")[0] not in base_errs]
        e_txt = res["err"].decode("utf-8", "replace")
        blocked_by_fail = "판정을 내지 못함" in e_txt
        ok = res["rc"] == 0 and out_ok and not tb
        if res["rc"] == 2 and blocked_by_fail:
            verdict = "FAIL"
        else:
            verdict = "PASS" if ok and not new_errs else ("관찰" if ok or res["rc"] == 2 else "FAIL")
        note = (f"{desc} · stdout JSON={'유효' if out_ok else '무효'} · 필수검사 판정불가 차단={'예' if blocked_by_fail else '아니오'}"
                + (f" · 훅 문제 {len(errs)}건(신규 {len(new_errs)}): " + " | ".join(new_errs[:3]) if errs else ""))
        record(cid, "tool-dispatch.py pre", "stdin " + sub, data,
               "echo 는 rc 0 · 손상 입력은 matcher 불일치로 rc 0 · Traceback 없음",
               "tool-dispatch.py:666-673,112-136,738-745", res, verdict, note=note)

    good = json.dumps(payload_tool("Bash", {"command": "echo hi"}), ensure_ascii=False).encode()
    argsets = [("TD-arg-none", []), ("TD-arg-bogus", ["bogus"]), ("TD-arg-korean-long", ["사전" * 8000]),
               ("TD-arg-pre-debug", ["pre", "--debug-per-hook", "x" * 100])]
    for cid, a in argsets:
        if not want(cid):
            continue
        res = run(td_cmd(*a), good, env, cwd=str(tree), timeout=90)
        tb = b"Traceback" in res["err"]
        if cid == "TD-arg-pre-debug":
            ok = res["rc"] == 0 and json_ok(res["out"]) and not tb
            exp = "--debug-per-hook → 훅별 JSON 출력 rc 0"
        else:
            ok = res["rc"] == 0 and b"usage" in res["err"] and not tb
            exp = "usage 안내 stderr · rc 0"
        record(cid, "tool-dispatch.py", "인자 " + cid.split("arg-")[1], " ".join(a)[:2000], exp,
               "tool-dispatch.py:654-661,728-736", res, "PASS" if ok else "FAIL")

    paths = {
        "space": tree / "경로 공백 폴더" / "파일 이름 테스트.md",
        "long": tree / ("P" * 100) / ("가" * 100) / ("Q" * 80) / "long.md",
        "nul": tree / "nul",
        "con": tree / "sub" / "con.txt",
        "relative-dotdot": Path("..") / "tree" / "x.md",
    }
    for kind, fp in paths.items():
        cid = f"TD-path-{kind}"
        if not want(cid):
            continue
        data = json.dumps(payload_tool("Edit", {"file_path": str(fp), "old_string": "a", "new_string": "b가"}),
                          ensure_ascii=False).encode("utf-8")
        b0 = log_size(td_log())
        res = run(td_cmd("pre"), data, env, cwd=str(tree), timeout=120)
        errs = hook_errors(log_delta(td_log(), b0))
        ok = res["rc"] in (0, 2) and b"Traceback" not in res["err"]
        record(cid, "tool-dispatch.py pre Edit", "file_path " + kind, str(fp),
               "rc 0/2 (정책 차단 허용) · 예외 격리 · 시간 상한 안", "tool-dispatch.py:183-193,681-712", res,
               "PASS" if ok and not errs else ("관찰" if ok else "FAIL"),
               note=f"stderr={first_line(res['err'])[:60]} · 훅 문제 {len(errs)}건: " + " | ".join(errs[:3]))
    for kind in ("space", "long"):
        cid = f"TD-post-path-{kind}"
        if not want(cid):
            continue
        fp = paths[kind]
        os.makedirs(lp(fp.parent), exist_ok=True)
        with open(lp(fp), "w", encoding="utf-8") as f:
            f.write("# 제목\n\n본문 b가\n")
        before = Path(lp(fp)).read_bytes()
        data = json.dumps(payload_tool("Edit", {"file_path": str(fp), "old_string": "a", "new_string": "b가"},
                                       "PostToolUse"), ensure_ascii=False).encode("utf-8")
        b0 = log_size(td_log())
        res = run(td_cmd("post"), data, env, cwd=str(tree), timeout=120)
        errs = hook_errors(log_delta(td_log(), b0))
        after = Path(lp(fp)).read_bytes()
        ok = res["rc"] == 0 and b"Traceback" not in res["err"]
        record(cid, "tool-dispatch.py post Edit", "file_path " + kind, str(fp), "rc 0 · 예외 격리",
               "tool-dispatch.py:681-712,738-745", res, "PASS" if ok and not errs else ("관찰" if ok else "FAIL"),
               note=f"파일 변경={'예' if after != before else '아니오'} · 훅 문제 {len(errs)}건: " + " | ".join(errs[:3]))

    wrap = str(tree / "_fuzz" / "td_wrap.py")
    td = str(tree / ".claude" / "hooks" / "tool-dispatch.py")
    data = json.dumps(payload_tool("Bash", {"command": "echo timeout-mock"}), ensure_ascii=False).encode()
    specs = [
        ("TD-timeout-req", "req_slow", "필수 block_dangerous_bash sleep 30",
         lambda r, e: r["rc"] == 2 and "block_dangerous_bash" in e and "판정을 내지 못함" in e and 5500 <= r["ms"] <= 13000,
         "rc 2 · 필수 검사 block_dangerous_bash 판정 불가 차단 · 6~13초", "tool-dispatch.py:112-136,691,698-700"),
        ("TD-timeout-aux", "aux_slow", "보조 log_bash_command sleep 30",
         lambda r, e: r["rc"] == 0 and 5500 <= r["ms"] <= 13000, "rc 0 (보조는 로그만) · 6~13초", "tool-dispatch.py:691,698-701"),
        ("TD-spawn-aux", "aux_spawn", "보조 훅 Spawn → 느린 가짜 실행 파일 (bash → python sleep 60)",
         lambda r, e: r["rc"] == 0 and r["ms"] <= 15000, "rc 0 · 3초 상한 뒤 프로세스 트리 종료 · 15초 이내 · 잔존 0",
         "tool-dispatch.py:262-292,295-321,714-723"),
        ("TD-spawn-req", "req_spawn", "필수 block-file-deletion Spawn → 느린 가짜 실행 파일",
         lambda r, e: r["rc"] == 2 and "block-file-deletion" in e and r["ms"] <= 15000,
         "rc 2 (SPAWN TIMEOUT → 판정 불가 차단) · 15초 이내 · 잔존 0", "tool-dispatch.py:112-136,312-321,720-722"),
    ]
    for cid, mode, desc, chk, expect, ref in specs:
        if not want(cid):
            continue
        b0 = log_size(td_log())
        res = run([PY, wrap, td, mode, "pre"], data, env, cwd=str(tree), timeout=120)
        e = res["err"].decode("utf-8", "replace")
        lg = log_delta(td_log(), b0)
        ok = chk(res, e)
        resid = ""
        if "spawn" in mode:
            time.sleep(2.0)
            rs = residue(CTX["mark"])
            resid = f" · 느린 자식 잔존 {len(rs)}개 {rs[:2]}"
            ok = ok and not rs
        record(cid, "tool-dispatch.py pre", "timeout " + desc, data, expect, ref, res, "PASS" if ok else "FAIL",
               note="로그: " + " | ".join(hook_errors(lg)[:3]) + resid)

    cid = "TD-kill-restart"
    if want(cid):
        r = rng_for(cid)
        delay = round(r.uniform(0.3, 1.0), 2)
        big = json.dumps(payload_tool("Bash", {"command": "echo " + rand_text(r, 200_000)}), ensure_ascii=False).encode()
        p = subprocess.Popen(td_cmd("pre"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, cwd=str(tree), creationflags=CREATE_NO_WINDOW)
        LAUNCHED.append(p.pid)
        try:
            p.stdin.write(big)
            p.stdin.close()
        except OSError:
            pass
        time.sleep(delay)
        kill_tree(p.pid)
        p.wait(10)
        res = run(td_cmd("pre"), good, env, cwd=str(tree))
        bad = [f.name for f in (tree / ".claude" / "state").rglob("*.json") if not json_ok(f.read_bytes())]
        badl = []
        rl = tree / ".claude" / "logs" / "hook-resource.jsonl"
        if rl.exists():
            badl = [ln[:40] for ln in rl.read_bytes().splitlines() if ln.strip() and not json_ok(ln)]
        ok = res["rc"] == 0 and not bad
        record(cid, "tool-dispatch.py pre", f"중단 {delay}s 뒤 kill → 재실행", big, "재실행 rc 0 · 상태 JSON 파싱 가능",
               "tool-dispatch.py:243-259", res, "PASS" if ok and not badl else ("관찰" if ok else "FAIL"),
               recovered="예" if ok else "아니오",
               note=f"파싱 불가 상태 {len(bad)} · hook-resource.jsonl 깨진 줄 {len(badl)}")


# ───────────────────────── 3. request-ledger ─────────────────────────
def rl_cmd(*a):
    return [PY, str(CTX["tree"] / ".claude" / "scripts" / "request-ledger.py"), *a]


def mk_ledger(ids) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    return {"session_id": "fuzz02e1b556abcd", "created_at": now,
            "requests": [{"id": i, "desc": f"기존 요청 {i}", "status": "pending", "ts": now, "idempotency_key": "k-" + i,
                          "session_id": "fuzz02e1b556abcd"} for i in ids]}


def ledger_paths(proj: Path):
    st = Path(lp(proj)) / ".claude" / "state"
    return st / "request-ledger.json", st / "request-ledger.prev.json", st / "request-ledger.json.lock"


def read_ids(p: Path):
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return [r["id"] for r in d["requests"]]
    except Exception:  # noqa: BLE001
        return None


def read_keys(p: Path):
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return [r.get("idempotency_key", "") for r in d["requests"]]
    except Exception:  # noqa: BLE001
        return None


def cases_rl():
    tree = CTX["tree"]

    def prep(cid, content, prev, kind="plain"):
        proj = case_dir(cid, kind)
        led, prv, _lk = ledger_paths(proj)
        os.makedirs(led.parent, exist_ok=True)
        if content is not None:
            led.write_bytes(content)
        if prev is not None:
            prv.write_bytes(prev)
        return proj, led, prv

    j12 = json.dumps(mk_ledger(["R1", "R2"]), ensure_ascii=False, indent=2).encode("utf-8")
    j1 = json.dumps(mk_ledger(["R1"]), ensure_ascii=False, indent=2).encode("utf-8")

    cid = "RL-baseline"
    if want(cid):
        proj, led, _ = prep(cid, None, None)
        res = run(rl_cmd("add", "기본 등록 테스트"), b"", base_env(proj))
        ids = read_ids(led)
        record(cid, "request-ledger.py", "기준 add", "기본 등록 테스트", "rc 0 · 원장 1건", "request-ledger.py:388-424",
               res, "PASS" if res["rc"] == 0 and ids == ["R1"] else "FAIL", note=f"ids={ids}")

    corrupt = [
        ("trunc", "잘린 원장", j12[: len(j12) // 2]),
        ("bom", "UTF-8 BOM 원장 (R1,R2)", b"\xef\xbb\xbf" + j12),
        ("nul", "끝에 NUL 512B (전원 장애형 · R1,R2)", j12 + b"\x00" * 512),
        ("zero-nul", "전부 NUL 4KB", b"\x00" * 4096),
        ("bad8", "R2 설명에 비 UTF-8 바이트", j12.replace("기존 요청 R2".encode(), b"\xff\xfe\x80")),
        ("cp949", "cp949 인코딩 원장 (R1,R2)", json.dumps(mk_ledger(["R1", "R2"]), ensure_ascii=False).encode("cp949")),
        ("notdict", "JSON 배열", b"[1,2,3]"),
    ]
    holds_r2 = {"bom", "nul", "bad8", "cp949"}
    for sub, desc, content in corrupt:
        cid = f"RL-corrupt-{sub}"
        if want(cid):
            proj, led, prv = prep(cid, content, None)
            res = run(rl_cmd("add", "손상 원장 위 등록"), b"", base_env(proj))
            st = run(rl_cmd("status"), b"", base_env(proj))
            kept = led.read_bytes() == content
            ok = res["rc"] == 3 and kept
            record(cid, "request-ledger.py", "원장 " + desc + " · prev 없음", content,
                   "add rc 3 (저장 거부) · 원장 바이트 보존", "request-ledger.py:143-162,1942-1947", res,
                   "PASS" if ok else "FAIL", recovered="보존" if kept else "변경됨",
                   note=f"원장 보존={kept} · status rc={st['rc']} [{first_line(st['err'])[:60]}]")
        cid = f"RL-corrupt-{sub}-prev"
        if want(cid):
            proj, led, prv = prep(cid, content, j1)
            res = run(rl_cmd("add", "손상 원장 + prev 위 등록"), b"", base_env(proj))
            ids = read_ids(led)
            keys = read_keys(led)
            # 원래 항목 식별 = idempotency_key (ID 는 복구 뒤 새 항목이 재사용할 수 있음)
            lost = [] if keys is None else [k for k in ("k-R1", "k-R2") if k not in keys]
            if sub in holds_r2:
                if res["rc"] == 0 and "k-R2" in lost:
                    verdict = "FAIL"
                else:
                    verdict = "PASS" if res["rc"] in (0, 3) and ids is not None else "FAIL"
            else:
                verdict = "PASS" if res["rc"] == 0 and ids is not None and "R1" in ids else "FAIL"
            record(cid, "request-ledger.py", "원장 " + desc + " · prev(R1) 있음", content,
                   "prev 로 복구해 읽고 저장 · 손상 원장에만 있던 항목(R2)은 사라지면 안 됨",
                   "request-ledger.py:136-162,268-273", res, verdict,
                   recovered="예" if ids else "아니오", note=f"저장 후 ids={ids} · 유실={lost}")

    cid = "RL-big1m"
    if want(cid):
        n = 2600
        big = json.dumps(mk_ledger([f"R{i}" for i in range(1, n + 1)]), ensure_ascii=False, indent=2).encode()
        proj, led, prv = prep(cid, big, None)
        res = run(rl_cmd("add", "큰 원장 등록"), b"", base_env(proj))
        ids = read_ids(led)
        ok = res["rc"] == 0 and ids is not None and len(ids) == n + 1
        record(cid, "request-ledger.py", f"1MB 원장 ({len(big)}B · {n}건)", big, "rc 0 · n+1건",
               "request-ledger.py:260-285", res, "PASS" if ok else "FAIL", note=f"건수={None if ids is None else len(ids)}")

    descs = [("RL-desc-30k", "가" * 30000), ("RL-desc-ctrl", "제어\x01\x07\x1b문자"),
             ("RL-desc-surrogate", "고립" + chr(0xD800) + "서로게이트")]
    for cid, d in descs:
        if not want(cid):
            continue
        proj, led, prv = prep(cid, None, None)
        res = run(rl_cmd("add", d), b"", base_env(proj))
        ids = read_ids(led)
        saved = ids is not None and len(ids) == 1
        if res["rc"] == 0 and not saved:
            verdict, note = "FAIL", "rc 0 인데 저장 안 됨 (호출자는 성공으로 봄)"
        elif res["rc"] == 0 and saved:
            verdict, note = "PASS", "저장됨"
        elif res["rc"] == "SPAWN-FAIL":
            verdict, note = "미측정", "인자 전달 불가 (프로세스 생성 실패)"
        else:
            verdict, note = "PASS", "실패를 rc 로 알림"
        stored = ""
        if saved:
            dd = json.loads(led.read_text(encoding="utf-8"))["requests"][0]["desc"]
            stored = f" · 저장 desc 길이 {len(dd)}"
        record(cid, "request-ledger.py", "add 인자 " + cid.split("desc-")[1], d,
               "저장 성공 rc 0 (desc 200자 절단) 또는 실패면 rc≠0", "request-ledger.py:412,277-280,1942-1950", res,
               verdict, note=note + stored + f" · ids={ids}")

    for kind in ("space", "long", "nul", "con"):
        cid = f"RL-path-{kind}"
        if not want(cid):
            continue
        proj = case_dir(cid, kind)
        led, prv, lk = ledger_paths(proj)
        res = run(rl_cmd("add", "경로 퍼징 등록"), b"", base_env(proj))
        ids = read_ids(led)
        if res["rc"] == 0 and ids == ["R1"]:
            verdict = "PASS"
        elif res["rc"] != 0 and ids is None:
            verdict = "관찰"
        else:
            verdict = "FAIL"
        record(cid, "request-ledger.py", "CLAUDE_PROJECT_DIR " + kind, str(proj),
               "저장 성공 rc 0 · 실패면 rc≠0 (rc 0 + 미저장 = 결함)", "request-ledger.py:43-44,95-96,262", res, verdict,
               note=f"ids={ids}")

    holder = str(tree / "_fuzz" / "holder.py")
    lock_specs = [
        ("RL-lock-short", "lockfile", 3.0, "잠금 파일 3초 점유 중 add → 대기 후 저장",
         lambda res, ids: res["rc"] == 0 and ids == ["R1", "R2", "R3"] and res["ms"] >= 1500, "request-ledger.py:96-115"),
        ("RL-lock-long", "lockfile", 40.0, "잠금 파일 40초 점유 중 add → 30초 뒤 rc 3",
         lambda res, ids: res["rc"] == 3 and ids == ["R1", "R2"] and 28000 <= res["ms"] <= 40000,
         "request-ledger.py:108-111,1945-1947"),
        ("RL-lock-ledger-noprev", "ledger", 15.0, "원장 파일 자체 전체 바이트 잠금 · prev 없음",
         lambda res, ids: res["rc"] == 3, "request-ledger.py:143-162"),
        ("RL-lock-ledger-prev", "ledger", 15.0, "원장 파일 자체 전체 바이트 잠금 · prev(R1) 있음",
         lambda res, ids: res["rc"] in (0, 3) and ids is not None and "k-R2" in (CTX.get("last_keys") or []),
         "request-ledger.py:143-162,268-273,287-310"),
    ]
    for cid, what, secs, desc, chk, ref in lock_specs:
        if not want(cid):
            continue
        proj, led, prv = prep(cid, j12, j1 if cid.endswith("-prev") else None)
        _l, _p, lk = ledger_paths(proj)
        if what == "lockfile":
            lk.write_bytes(b"")
        target = lk if what == "lockfile" else led
        before = led.read_bytes()
        h = start_bg([PY, holder, str(target), str(secs), "byte0" if what == "lockfile" else "whole"], env=base_env(proj))
        if not wait_line(h, "LOCKED", 20):
            kill_tree(h.pid)
            record(cid, "request-ledger.py", "파일 잠금 " + desc, str(target), "잠금 보유 프로세스 시작", ref,
                   None, "미측정", note="잠금 보유 프로세스가 LOCKED 를 내지 못함")
            continue
        res = run(rl_cmd("add", "잠금 중 등록"), b"", base_env(proj), timeout=90)
        finish_bg(h, secs + 30)
        ids = read_ids(led)
        CTX["last_keys"] = read_keys(led)
        ok = chk(res, ids)
        preserved = led.read_bytes() == before
        after_unlock = run(rl_cmd("add", "잠금 해제 뒤 등록"), b"", base_env(proj))
        ids2 = read_ids(led)
        rec = "예" if after_unlock["rc"] == 0 and ids2 is not None and len(ids2) == len(ids or []) + 1 else "아니오"
        record(cid, "request-ledger.py", "파일 잠금 " + desc, str(target), "잠금 중 결과는 비고 기준 · 해제 뒤 add 정상", ref,
               res, "PASS" if ok else "FAIL", recovered=rec,
               note=f"잠금 중 ids={ids} · 잠금 중 원장 바이트 보존={preserved} · 해제 뒤 add rc={after_unlock['rc']} ids={ids2}")

    wrap = str(tree / "_fuzz" / "rl_wrap.py")
    rlp = str(tree / ".claude" / "scripts" / "request-ledger.py")
    for cid, mode, desc in (("RL-kill-before-replace", "kill_before_replace", "임시 파일 반쯤 쓴 뒤 교체 전 kill"),
                            ("RL-kill-before-backup", "kill_before_backup", "원장 교체 뒤 prev 쓰기 전 kill")):
        if not want(cid):
            continue
        proj, led, prv = prep(cid, j12, j12)
        p = start_bg([PY, wrap, rlp, mode, "add", "중단될 등록"], env=base_env(proj))
        t0 = time.perf_counter()
        ready = wait_line(p, "READY", 30)
        kill_tree(p.pid)
        p.wait(10)
        kms = (time.perf_counter() - t0) * 1000
        ids_k = read_ids(led)
        tmps = [x.name for x in led.parent.glob("request-ledger.json.*.tmp")]
        res = run(rl_cmd("add", "재시작 등록"), b"", base_env(proj))
        ids = read_ids(led)
        prev_ids = read_ids(prv)
        ok_k = ready and (ids_k == ["R1", "R2"] if mode == "kill_before_replace" else ids_k == ["R1", "R2", "R3"])
        ok = ok_k and res["rc"] == 0 and ids is not None and ids[-1] in ("R3", "R4") and json_ok(led.read_bytes())
        record(cid, "request-ledger.py", "중단·재시작 " + desc, "add 중단될 등록",
               "kill 직후 원장 유효(이전 또는 새 완전본) · 재실행 rc 0", "request-ledger.py:260-310", res,
               "PASS" if ok else ("미측정" if not ready else "FAIL"), recovered="예" if ok else "아니오",
               note=f"READY={ready} ({kms:.0f}ms) · kill 직후 ids={ids_k} · 남은 임시 파일={tmps} · 재실행 후 ids={ids} · prev={prev_ids}")


# ───────────────────────── 4. auto-save-next-actions ─────────────────────────
def na_cmd(*a):
    return [PY, str(CTX["tree"] / ".claude" / "scripts" / "auto-save-next-actions.py"), *a]


def na_out(proj: Path) -> Path:
    return Path(lp(proj)) / ".claude" / "state" / "next-actions.md"


def rtext(p: Path) -> str:
    try:
        return p.read_bytes().decode("utf-8", "replace")
    except OSError:
        return ""


def cases_na():
    tree = CTX["tree"]

    def prep(cid, content, kind="plain"):
        proj = case_dir(cid, kind)
        o = na_out(proj)
        os.makedirs(o.parent, exist_ok=True)
        if content is not None:
            o.write_bytes(content)
        return proj, o

    cid = "NA-baseline"
    if want(cid):
        proj, o = prep(cid, None)
        res = run(na_cmd("manual-add", "작업 A 기본"), b"", base_env(proj))
        record(cid, "auto-save-next-actions.py", "기준 manual-add", "작업 A 기본", "rc 0 · 수동 지시 1줄",
               "auto-save-next-actions.py:664-684", res, "PASS" if res["rc"] == 0 and "작업 A 기본" in rtext(o) else "FAIL")

    existing = [
        ("cp949", "cp949 인코딩 기존 수동 지시", "- 기존 지시 한글 유지\n".encode("cp949"), "기존 지시 한글 유지"),
        ("bom", "BOM 기존 파일", b"\xef\xbb\xbf" + "- BOM 지시 유지\n".encode(), "BOM 지시 유지"),
        ("nul", "NUL 섞인 기존 파일", "- 널 지시".encode() + b"\x00\x00" + "유지\n".encode(), "널 지시"),
        ("bad8", "UTF-8·cp949 모두 아닌 바이트", b"- \xff\xfe\xfd \xc0\x80 \xe0\x80\n" + "- 정상 지시 유지\n".encode(), "정상 지시 유지"),
        ("big1m", "1MB 기존 수동 지시", ("- " + "가" * 340000 + "\n").encode(), "가" * 1000),
    ]
    for sub, desc, content, keep in existing:
        cid = f"NA-existing-{sub}"
        if not want(cid):
            continue
        proj, o = prep(cid, content)
        res = run(na_cmd("manual-add", "새 지시 B"), b"", base_env(proj))
        after = o.read_bytes() if o.exists() else b""
        t = after.decode("utf-8", "replace")
        kept_text = keep in t and "새 지시 B" in t
        if sub == "bad8":
            raw_kept = b"\xff\xfe\xfd \xc0\x80 \xe0\x80" in after
            verdict = "PASS" if kept_text and raw_kept else ("FAIL" if res["rc"] == 0 else "관찰")
            note = f"원 바이트 보존={raw_kept} · 결과 U+FFFD {t.count(REPL_CHAR)}개 · 정상 줄 보존={keep in t}"
        else:
            verdict = "PASS" if res["rc"] == 0 and kept_text else "FAIL"
            note = f"기존 지시 보존={keep[:10] in t} · 새 지시={'새 지시 B' in t} · 결과 UTF-8 유효={utf8_strict(after)}"
        record(cid, "auto-save-next-actions.py", "기존 파일 " + desc, content,
               "rc 0 · 기존 수동 지시 보존 (자동 갱신은 수동 지시를 고치지 않음 · 파일 docstring 14-15행)",
               "auto-save-next-actions.py:14-15,94-100,121-138,411-456", res, verdict, note=note)

    goals = [
        ("trunc", b'[{"id": "g1", "status": "AC', "rc 0 · JSON 아님 — 기존 유지",
         lambda res, t: res["rc"] == 0 and "JSON" in first_line(res["err"])),
        ("dict", b'{"a": 1}', "형식 오류를 rc·메시지로 알림 · 기존 보존", None),
        ("intlist", b"[1, 2]", "형식 오류를 rc·메시지로 알림 · 기존 보존", None),
        ("surr", b'[{"id": "g\\ud800", "status": "ACTIVE"}]', "고립 서로게이트 · 저장 또는 명시 실패 · 임시 파일 잔존 없음", None),
        ("cp949", '[{"id": "목표", "status": "ACTIVE"}]'.encode("cp949"), "decode replace 후 저장 rc 0",
         lambda res, t: res["rc"] == 0),
        ("big1m", json.dumps([{"id": f"g{i}", "status": "ACTIVE", "t": "가" * 100} for i in range(3000)],
                             ensure_ascii=False).encode(), "rc 0 · goals 블록 저장",
         lambda res, t: res["rc"] == 0 and "AUTO:goals" in t),
    ]
    for sub, data, exp, chk in goals:
        cid = f"NA-goals-{sub}"
        if not want(cid):
            continue
        proj, o = prep(cid, "- 기존 수동 지시 G\n".encode())
        res = run(na_cmd("goals"), data, base_env(proj))
        t = rtext(o)
        tmps = [x.name for x in o.parent.glob("next-actions.md.tmp.*")]
        kept = "기존 수동 지시 G" in t
        fatal = "fatal" in res["err"].decode("utf-8", "replace")
        if chk is not None:
            verdict = "PASS" if chk(res, t) and kept and not tmps else "FAIL"
        elif sub == "surr":
            saved = "AUTO:goals" in t
            if saved and not tmps:
                verdict = "PASS"
            elif res["rc"] == 0 and not saved:
                verdict = "FAIL"
            else:
                verdict = "관찰"
        else:
            verdict = "PASS" if (res["rc"] != 0 or not fatal) and kept else ("관찰" if kept else "FAIL")
        record(cid, "auto-save-next-actions.py goals", "stdin " + sub, data, exp,
               "auto-save-next-actions.py:631-653,438-443,694-705", res, verdict,
               note=f"기존 보존={kept} · fatal={fatal} · goals 블록={'AUTO:goals' in t} · 남은 tmp={tmps}")

    cid = "NA-collab-bytes"
    if want(cid):
        proj, o = prep(cid, None)
        data = b"collab \x00 \xff\xfe " + "한글".encode("cp949") + b" \xed\xa0\x80 end"
        res = run(na_cmd("collab"), data, base_env(proj))
        after = o.read_bytes() if o.exists() else b""
        ok = res["rc"] == 0 and b"AUTO:collab" in after and utf8_strict(after)
        record(cid, "auto-save-next-actions.py collab", "stdin NUL·비UTF8·cp949·서로게이트 바이트", data,
               "rc 0 · decode replace 후 UTF-8 저장", "auto-save-next-actions.py:662-663", res,
               "PASS" if ok else "FAIL", note=f"collab 블록={b'AUTO:collab' in after} · UTF-8 유효={utf8_strict(after)}")

    cid = "NA-manual-surrogate"
    if want(cid):
        proj, o = prep(cid, "- 기존 S\n".encode())
        res = run(na_cmd("manual-add", "고립" + chr(0xD800) + "지시"), b"", base_env(proj))
        t = rtext(o)
        side = sorted(x.name for x in o.parent.iterdir() if x.name.startswith("next-actions") and x.name not in
                      ("next-actions.md", "next-actions.md.lock", "next-actions.saved.json"))
        saved = "고립" in t
        if res["rc"] == "SPAWN-FAIL":
            verdict = "미측정"
        else:
            verdict = "PASS" if (res["rc"] == 0 and saved) or (res["rc"] != 0 and "기존 S" in t) else "FAIL"
        record(cid, "auto-save-next-actions.py", "manual-add 고립 서로게이트 인자", "고립" + chr(0xD800) + "지시",
               "저장 rc 0 또는 실패 rc≠0 + 기존 보존", "auto-save-next-actions.py:664-684,694-705", res, verdict,
               note=f"저장={saved} · 기존 보존={'기존 S' in t} · 부속 파일={side[:4]}")

    for kind in ("space", "long", "nul", "con"):
        cid = f"NA-path-{kind}"
        if not want(cid):
            continue
        proj = case_dir(cid, kind)
        o = na_out(proj)
        res = run(na_cmd("manual-add", "경로 퍼징 지시"), b"", base_env(proj))
        saved = o.exists() and "경로 퍼징 지시" in rtext(o)
        if res["rc"] == 0 and saved:
            verdict = "PASS"
        elif res["rc"] != 0 and not saved:
            verdict = "관찰"
        else:
            verdict = "FAIL"
        record(cid, "auto-save-next-actions.py", "CLAUDE_PROJECT_DIR " + kind, str(proj),
               "저장 rc 0 · 실패면 rc 1 (rc 0 + 미저장 = 결함)", "auto-save-next-actions.py:46-48,419-425", res, verdict,
               note=f"저장={saved}")

    holder = str(tree / "_fuzz" / "holder.py")
    for cid, what, secs, desc, ref in (
            ("NA-lock-short", "lockfile", 3.0, "잠금 파일 3초 점유 → 대기 후 저장", "auto-save-next-actions.py:181-198"),
            ("NA-lock-long", "lockfile", 35.0, "잠금 파일 35초 점유 → 30초 뒤 rc 1 · 의도 보류 · 해제 뒤 복구",
             "auto-save-next-actions.py:423-425,668-674,342-408"),
            ("NA-lock-file", "file", 8.0, "next-actions.md 전체 바이트 잠금 → 읽기 실패 · 의도 보류 · 해제 뒤 복구",
             "auto-save-next-actions.py:77-91,428-433")):
        if not want(cid):
            continue
        proj, o = prep(cid, "- 기존 L\n".encode())
        lk = o.with_name(o.name + ".lock")
        lk.write_bytes(b"")
        target = lk if what == "lockfile" else o
        h = start_bg([PY, holder, str(target), str(secs), "byte0" if what == "lockfile" else "whole"], env=base_env(proj))
        if not wait_line(h, "LOCKED", 20):
            kill_tree(h.pid)
            record(cid, "auto-save-next-actions.py", "파일 잠금 " + desc, str(target), "잠금 보유 시작", ref, None, "미측정",
                   note="LOCKED 없음")
            continue
        res = run(na_cmd("manual-add", "잠금 중 지시 X"), b"", base_env(proj), timeout=90)
        finish_bg(h, secs + 30)
        t1 = rtext(o)
        res2 = run(na_cmd("manual-add", "해제 뒤 지시 Y"), b"", base_env(proj))
        t2 = rtext(o)
        x_cnt = t2.count("잠금 중 지시 X")
        if what == "lockfile" and secs < 10:
            ok = res["rc"] == 0 and res["ms"] >= 1500 and x_cnt == 1
        else:
            ok = res["rc"] == 1 and "기존 L" in t1 and res2["rc"] == 0 and x_cnt == 1 and "해제 뒤 지시 Y" in t2
        record(cid, "auto-save-next-actions.py", "파일 잠금 " + desc, str(target), "비고 기준", ref, res,
               "PASS" if ok else "FAIL", recovered="예" if x_cnt == 1 else "아니오",
               note=f"잠금 중 기존 보존={'기존 L' in t1} · 해제 뒤 rc={res2['rc']} · X 반영 {x_cnt}회 · Y={'해제 뒤 지시 Y' in t2}")

    cid = "NA-kill-before-replace"
    if want(cid):
        proj, o = prep(cid, "- 기존 K\n".encode())
        before = o.read_bytes()
        p = start_bg([PY, str(tree / "_fuzz" / "na_wrap.py"),
                      str(tree / ".claude" / "scripts" / "auto-save-next-actions.py"), "kill", "manual-add", "중단될 지시 Z"],
                     env=base_env(proj))
        ready = wait_line(p, "READY", 30)
        kill_tree(p.pid)
        p.wait(10)
        intact = o.read_bytes() == before
        res = run(na_cmd("manual-add", "재시작 지시 W"), b"", base_env(proj))
        t = rtext(o)
        z = t.count("중단될 지시 Z")
        ok = ready and intact and res["rc"] == 0 and z == 1 and "재시작 지시 W" in t and "기존 K" in t
        record(cid, "auto-save-next-actions.py", "중단·재시작 (정본 교체 직전 kill)", "manual-add 중단될 지시 Z",
               "kill 직후 정본 그대로 · 재실행 때 선기록 의도로 Z 정확히 1회 반영", "auto-save-next-actions.py:668-684,342-408",
               res, "PASS" if ok else ("미측정" if not ready else "FAIL"), recovered="예" if z == 1 else "아니오",
               note=f"READY={ready} · kill 직후 정본 보존={intact} · Z 반영 {z}회 · W={'재시작 지시 W' in t}")


# ───────────────────────── 5. state_db ─────────────────────────
def sd(proj: Path, mode: str, arg: str = "", timeout=120):
    res = run([PY, str(CTX["tree"] / "_fuzz" / "sd_wrap.py"), str(CTX["tree"] / ".claude" / "scripts" / "lib"), mode, arg],
              b"", base_env(proj), timeout=timeout)
    js = {}
    for ln in res["out"].decode("utf-8", "replace").splitlines()[::-1]:
        if ln.startswith("{"):
            try:
                js = json.loads(ln)
                break
            except ValueError:
                pass
    return res, js


def sd_bg(proj: Path, mode: str, arg: str = ""):
    return start_bg([PY, str(CTX["tree"] / "_fuzz" / "sd_wrap.py"), str(CTX["tree"] / ".claude" / "scripts" / "lib"),
                     mode, arg], env=base_env(proj))


def db_of(proj: Path) -> Path:
    return Path(lp(proj)) / ".claude" / "state" / "orca.db"


def cases_sd():
    cid = "SD-baseline"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        res, js = sd(proj, "bounded", "base")
        _r, cnt = sd(proj, "count")
        ok = str(js.get("res", "")).startswith("ok") and cnt.get("rows") == 1 and cnt.get("integrity") == "ok"
        record(cid, "state_db.py", "기준 bounded_insert", "plain-base", "'ok' · 1행 · integrity ok",
               "state_db.py:984-1015", res, "PASS" if ok else "FAIL", note=f"{js} · {cnt}")

    corrupt = [("garbage", "쓰레기 바이트 4KB"), ("trunc", "정상 DB(init_schema) 절반 절단"),
               ("zero", "0바이트 파일"), ("hdrnul", "정상 DB 앞 100바이트 NUL")]
    for sub, desc in corrupt:
        cid = f"SD-corrupt-{sub}"
        if not want(cid):
            continue
        proj = case_dir(cid)
        dbp = db_of(proj)
        if sub in ("trunc", "hdrnul"):
            sd(proj, "init")
            sd(proj, "touchdb")
            sd(proj, "bounded", "seed1")
            raw = dbp.read_bytes()
            data = raw[: max(512, len(raw) // 2)] if sub == "trunc" else b"\x00" * 100 + raw[100:]
        elif sub == "garbage":
            data = bytes(rng_for(cid).getrandbits(8) for _ in range(4096))
        else:
            data = b""
        os.makedirs(dbp.parent, exist_ok=True)
        for side in ("-wal", "-shm"):
            try:
                os.remove(str(dbp) + side)
            except OSError:
                pass
        dbp.write_bytes(data)
        res, js = sd(proj, "bounded", "after-corrupt")
        r2, js2 = sd(proj, "getdb_insert", "after-corrupt")
        kept = dbp.read_bytes() == data
        sdir = dbp.parent / "hook-db-spool.d"
        spool = list(sdir.glob("*.json")) if sdir.exists() else []
        out = str(js.get("res", js.get("exc", "")))
        if sub == "zero":
            verdict = "PASS" if out.startswith("ok") else "FAIL"
            exp = "0바이트 = 빈 DB 로 취급 → 'ok'"
        else:
            exp = "손상 DB 를 덮어쓰지 않고 'spooled' (이벤트 보존)"
            if out == "spooled" and kept:
                verdict = "PASS"
            elif out.startswith("ok"):
                verdict = "관찰"
            else:
                verdict = "FAIL"
        record(cid, "state_db.py", "DB " + desc, data, exp, "state_db.py:984-1012,198-240,42-50", res, verdict,
               recovered="보존" if kept else "변경",
               note=f"bounded={out} · 스풀 {len(spool)}건 · get_db+tx={js2.get('res') or js2.get('exc', '')[:80]} · DB 바이트 보존={kept}")

    cid = "SD-lock-bounded"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        h = sd_bg(proj, "hold", "6")
        if wait_line(h, "LOCKED", 20):
            res, js = sd(proj, "bounded", "during-lock")
            finish_bg(h, 30)
            rd, jd = sd(proj, "drain")
            _r, cnt = sd(proj, "count")
            vals = cnt.get("vals") or []
            ok = js.get("res") == "spooled" and vals.count("plain-during-lock") == 1
            record(cid, "state_db.py", "다른 프로세스 BEGIN EXCLUSIVE 6초 중 bounded_insert → 해제 뒤 spool_drain",
                   "plain-during-lock", "0.5초 예산 안 'spooled' · drain 후 정확히 1행",
                   "state_db.py:76-85,93-128,1004-1012,1155-1218", res, "PASS" if ok else "FAIL",
                   recovered="예" if vals.count("plain-during-lock") == 1 else "아니오",
                   note=f"bounded={js} · drain={jd.get('res') or jd.get('exc')} · 행={vals}")
        else:
            kill_tree(h.pid)
            record(cid, "state_db.py", "잠금", "", "", "", None, "미측정", note="LOCKED 없음")

    cid = "SD-lock-getdb"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        h = sd_bg(proj, "hold", "12")
        if wait_line(h, "LOCKED", 20):
            res, js = sd(proj, "getdb_insert", "during-lock")
            finish_bg(h, 30)
            exc = js.get("exc", "")
            ok = "locked" in exc and 3500 <= js.get("ms", 0) <= 12000
            record(cid, "state_db.py", "BEGIN EXCLUSIVE 12초 중 get_db()+tx()", "tx-during-lock",
                   "busy_timeout 5초 뒤 database is locked (무한 대기 X)", "state_db.py:42-66", res,
                   "PASS" if ok else "FAIL", note=f"{js}")
        else:
            kill_tree(h.pid)
            record(cid, "state_db.py", "잠금", "", "", "", None, "미측정", note="LOCKED 없음")

    for cid, kind, desc in (("SD-val-surrogate", "surrogate", "고립 서로게이트 값"), ("SD-val-big", "big", "1MB 값"),
                            ("SD-val-nul", "nul", "NUL 포함 값")):
        if not want(cid):
            continue
        proj = case_dir(cid)
        sd(proj, "touchdb")
        res, js = sd(proj, "bounded", kind)
        _r, cnt = sd(proj, "count")
        out = str(js.get("res", js.get("exc", "")))
        log = db_of(proj).parent.parent / "logs" / "hook-db-spool.log"
        diag = first_line(log.read_bytes()) if log.exists() else ""
        if out.startswith("ok"):
            verdict = "PASS"
        elif out.startswith("spool-fail") and diag:
            verdict = "관찰"
        else:
            verdict = "FAIL"
        record(cid, "state_db.py", "bounded_insert " + desc, kind, "저장 'ok' · 실패면 스풀 · 둘 다 안 되면 진단 기록",
               "state_db.py:984-1012,198-240", res, verdict, note=f"결과={out} · 행={cnt.get('rows')} · 진단=[{diag[:90]}]")

    cid = "SD-lock-big"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        h = sd_bg(proj, "hold", "6")
        if wait_line(h, "LOCKED", 20):
            res, js = sd(proj, "bounded", "big")
            finish_bg(h, 30)
            log = db_of(proj).parent.parent / "logs" / "hook-db-spool.log"
            diag = first_line(log.read_bytes()) if log.exists() else ""
            out = str(js.get("res", js.get("exc")))
            verdict = "관찰" if out == "spool-fail:too-large" and diag else ("PASS" if out == "spooled" else "FAIL")
            record(cid, "state_db.py", "잠금 중 1MB 값 bounded_insert", "big", "스풀 상한 64KB 초과 → 미보관이면 진단 기록",
                   "state_db.py:141-142,223-226", res, verdict, note=f"결과={out} · 진단=[{diag[:90]}]")
        else:
            kill_tree(h.pid)
            record(cid, "state_db.py", "잠금", "", "", "", None, "미측정", note="LOCKED 없음")

    for kind in ("space", "long", "nul", "con"):
        cid = f"SD-path-{kind}"
        if not want(cid):
            continue
        proj = case_dir(cid, kind)
        r0, j0 = sd(proj, "touchdb")
        res, js = sd(proj, "bounded", "path")
        out = str(js.get("res", js.get("exc", "")))
        exists = db_of(proj).exists()
        verdict = "PASS" if out.startswith("ok") and exists else ("관찰" if out and not out.startswith("ok") else "FAIL")
        record(cid, "state_db.py", "ORCHESTRATION_ROOT " + kind, str(proj), "DB 생성·'ok' 또는 명시 실패",
               "state_db.py:20-39,42-50,984-990", res, verdict,
               note=f"get_db={j0.get('res') or j0.get('exc', '')[:80]} · bounded={out[:80]} · DB 존재={exists}")

    cid = "SD-kill-bulk"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        sd(proj, "bounded", "before-kill")
        p = sd_bg(proj, "bulk_kill")
        ready = wait_line(p, "READY", 30)
        time.sleep(rng_for(cid).uniform(0.1, 0.5))
        kill_tree(p.pid)
        p.wait(10)
        res, cnt = sd(proj, "count")
        r2, js2 = sd(proj, "bounded", "after-kill")
        _r, cnt2 = sd(proj, "count")
        ok = ready and cnt.get("integrity") == "ok" and cnt.get("rows") == 1 \
            and str(js2.get("res", "")).startswith("ok") and cnt2.get("rows") == 2
        record(cid, "state_db.py", "tx() 대량 INSERT 도중 kill → 재실행", "bulk", "integrity ok · 미커밋 롤백(1행) · 이후 기록 정상",
               "state_db.py:53-66,42-50", res, "PASS" if ok else ("미측정" if not ready else "FAIL"),
               recovered="예" if ok else "아니오",
               note=f"READY={ready} · kill 직후 integrity={cnt.get('integrity')} rows={cnt.get('rows')} · 재기록 {js2.get('res')} · 이후 행 {cnt2.get('rows')}")

    cid = "SD-spool-corrupt"
    if want(cid):
        proj = case_dir(cid)
        sd(proj, "touchdb")
        sd(proj, "bounded", "keep-row")
        d = db_of(proj).parent / "hook-db-spool.d"
        d.mkdir(parents=True, exist_ok=True)
        bad = [b'{"id": "trunc', json.dumps({"id": "e1", "ops": [["DROP TABLE fuzz_t", []]]}).encode(), b"\xff\xfe\x00garbage"]
        base_ns = time.time_ns()
        for i, b in enumerate(bad):
            (d / f"{base_ns + i:020d}-1-{i:012x}.json").write_bytes(b)
        res, js = sd(proj, "drain")
        left = [x.name[-20:] for x in d.glob("*.json")]
        held = [str(x.relative_to(d))[-40:] for x in d.rglob("*") if x.is_file() and x.parent != d]
        _r, cnt = sd(proj, "count")
        ok = "exc" not in js and cnt.get("integrity") == "ok" and cnt.get("rows") == 1
        record(cid, "state_db.py", "손상 스풀 3건(잘림·DROP 문·비UTF8) → spool_drain", b"".join(bad),
               "예외 없음 · 손상 건 보존(held 등) · DROP 미실행(fuzz_t 1행 유지)", "state_db.py:147-166,253-276,1155-1218", res,
               "PASS" if ok else "FAIL",
               note=f"drain={js.get('res') or js.get('exc')} · 남은 스풀={left} · 보존={held[:4]} · fuzz_t 행={cnt.get('rows')}")


# ───────────────────────── 잔존 프로세스 ─────────────────────────
def residue(mark: str) -> list:
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' -and $_.ProcessId -ne $PID } | "
          "ForEach-Object { \"$($_.ProcessId) $($_.Name)\" }" % mark)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           creationflags=CREATE_NO_WINDOW, timeout=90)
        rows = [x.strip() for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()]
    except Exception as e:  # noqa: BLE001
        return [f"조회 실패 {type(e).__name__}"]
    me = str(os.getpid())
    return [x for x in rows if not x.startswith(me + " ")]


# ───────────────────────── 보고서 ─────────────────────────
def sanitizer():
    reps = []
    for p in {tempfile.gettempdir(), str(Path(tempfile.gettempdir()).resolve())}:
        reps.append((p, "%TEMP%"))
    reps.append((str(Path.home()), "%USERPROFILE%"))
    reps.append((str(REPO), "<REPO>"))
    user = os.environ.get("USERNAME") or Path.home().name
    out = []
    for a, b in reps:
        for v in {a, a.replace("\\", "/"), a.replace("\\", "\\\\")}:
            out.append((v, b))
    out.sort(key=lambda x: -len(x[0]))

    def _s(s: str) -> str:
        for a, b in out:
            s = re.sub(re.escape(a), lambda _m: b, s, flags=re.I)
        if user:
            s = re.sub(re.escape(user), "%USERNAME%", s, flags=re.I)
        return s
    return _s


def md_cell(s) -> str:
    s = "" if s is None else str(s)
    s = s.replace("|", "\\|").replace("\n", " ").replace("\r", " ")
    return "".join(ch if (ord(ch) >= 32 and not 0xD800 <= ord(ch) <= 0xDFFF and ch != REPL_CHAR) else "?" for ch in s)


def write_md(meta: dict) -> None:
    S = sanitizer()
    L = []
    cnt = {}
    for r in RESULTS:
        cnt[r["verdict"]] = cnt.get(r["verdict"], 0) + 1
    L.append("# R375 02e1b556 — 장애/퍼징 결과 (격리 fixture · 하네스 실행 출력으로 자동 생성)")
    L.append("")
    L.append(f"- 생성: {meta['finished']} · 하네스: `.ai-collab/evidence/R375/02e1b556_fuzz_harness.py` · seed `{meta['seed']}`"
             + (f" · 부분 실행 --only {meta['only']}" if meta["only"] else ""))
    L.append(f"- 재현: `python -X utf8 .ai-collab/evidence/R375/02e1b556_fuzz_harness.py --seed {meta['seed']}` "
             "(케이스 하나: `--only <케이스ID 접두어>` · 입력은 seed·케이스 ID 로 결정적 재생성 · `--keep` = fixture 보존)")
    L.append(f"- 환경: Python {platform.python_version()} · {platform.platform()} · 소요 {meta['elapsed_s']:.0f}초")
    L.append(f"- py_compile (하네스 자신 · 실행 시작 시 · pyc 는 임시 폴더로): rc={meta['py_compile_rc']} {meta['py_compile_err']}")
    L.append(f"- 실행 케이스 {len(RESULTS)}건 · " + " · ".join(f"{k} {v}" for k, v in sorted(cnt.items())))
    L.append("- 판정: PASS = 코드 근거 기대와 일치 · FAIL = 불일치(결함 후보) · 관찰 = 계약(rc·출력)은 지켰으나 기록할 동작"
             "(훅 내부 예외 격리·명시 실패·손실성 복구 등) · 미측정 = 실행·측정 못 함")
    L.append("")
    L.append("## 격리 방법")
    L.append("- 실제 kit 의 `.claude/hooks`·`.claude/scripts`(tests·__pycache__·*.bak* 제외)·`config`·`rules`·`settings.json`·`CLAUDE.md` 를 "
             "`%TEMP%` 아래 fixture 트리로 복사 · 빈 `plugins/` 생성.")
    L.append("- prompt-dispatch·tool-dispatch 의 ROOT 는 스크립트 위치 기준(prompt-dispatch.py:30-31 · tool-dispatch.py:37-38)이라 사본 트리에서 실행. "
             "request-ledger·auto-save-next-actions 는 `CLAUDE_PROJECT_DIR`(request-ledger.py:43 · auto-save-next-actions.py:46), "
             "state_db 는 `ORCHESTRATION_ROOT`(state_db.py:28-31) 로 케이스별 임시 폴더 지정.")
    L.append("- 자식 환경: `USERPROFILE`/`HOME` = 임시 가짜 홈 · `HTTP(S)_PROXY=127.0.0.1:9` · `ORCA_TEST_MODE=1`(request-ledger.py:65-80 운영 쓰기 가드) · "
             "`PROMPT_DISPATCH_NO_SPAWN=1` · 모든 자식 CREATE_NO_WINDOW (보이는 창 없음).")
    L.append("- timeout 모의: 사본 트리 안 래퍼가 훅 모듈 하나를 `sleep 30` 가짜로 바꿔 실제 디스패처 `main()` 호출 (소스 수정 없음). "
             "느린 가짜 실행 파일 = `Spawn` 이 띄우는 bash 스크립트 → `python -c time.sleep(60)` (자식·손자 프로세스).")
    L.append("- MCP timeout: 5개 대상 코드에 MCP 클라이언트 호출 없음 (hooks/prompt·tool 의 `mcp` 문자열은 감정·패턴 사전뿐) → "
             "응답 없는 stdio 자식 프로세스(위 느린 가짜 실행 파일)로 같은 대기·종료 경로를 시험 (TD-spawn-*).")
    L.append("- 파일 잠금: 별도 프로세스가 `msvcrt.locking` 으로 잠금 파일 첫 바이트(대상과 같은 방식) 또는 대상 파일 전체 바이트를 잠근 채 대상 실행.")
    L.append("")
    L.append("## 실제 상태 파일 무변경 확인 (하네스가 실행 전후 직접 측정)")
    L.append("| 파일 | 전 (크기·mtime_ns·sha16) | 후 | 판정 |")
    L.append("|---|---|---|---|")
    for row in meta["watch"]:
        L.append("| " + " | ".join(md_cell(S(x)) for x in row) + " |")
    L.append("")
    L.append("## 케이스 결과")
    L.append("| ID | 대상 | 축 | 기대 (근거 파일:줄) | rc | ms | stderr 첫 줄 | 판정 | 복구 | 비고 | 입력 sha12·길이 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in RESULTS:
        L.append("| " + " | ".join(md_cell(S(str(x))) for x in (
            r["id"], r["target"], r["axis"], f"{r['expect']} ({r['ref']})", r["rc"], r["ms"], r["stderr1"][:140],
            r["verdict"], r["recovered"], r["note"][:320], f"{r['input_sha']}·{r['input_len']}B")) + " |")
    L.append("")
    L.append("## FAIL·관찰 케이스 입력 (앞 40바이트 hex · 전체는 seed 로 재생성)")
    for r in RESULTS:
        if r["verdict"] in ("FAIL", "관찰"):
            L.append(f"- `{r['id']}` [{r['verdict']}] 입력 hex `{r['input_hex']}` · stdout 첫 줄 [{md_cell(S(r['stdout1']))}] · "
                     f"stderr 첫 줄 [{md_cell(S(r['stderr1']))}]")
    L.append("")
    L.append("## 미측정·보류")
    L.append("- 네트워크 단절 모의: 보류(사용자 지시)")
    um = [r["id"] for r in RESULTS if r["verdict"] == "미측정"]
    L.append(f"- 실행했으나 측정 실패(미측정 판정): {um if um else '없음'}")
    L.append("")
    L.append("## 잔존 프로세스 (하네스가 띄운 것)")
    L.append(f"- fixture 표식이 명령줄에 있는 프로세스: 정리 전 {meta['residue_before']} · 정리 후 {meta['residue_after']}")
    L.append(f"- 하네스가 직접 띄운 프로세스 수: {meta['launched']} (모두 fixture 경로·표식이 든 명령줄)")
    L.append(f"- fixture 폴더 삭제: {meta['cleanup']}")
    RESULT_MD.write_text(S("\n".join(L) + "\n"), encoding="utf-8")


# ───────────────────────── main ─────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=SEED_DEFAULT)
    ap.add_argument("--only", default="")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    ONLY.extend([x.strip() for x in a.only.split(",") if x.strip()])
    t_start = time.time()
    pyc_tmp = tempfile.mkdtemp(prefix="fz02e1b556_pyc_")
    pc = subprocess.run([PY, "-X", "utf8", "-m", "py_compile", str(Path(__file__).resolve())], capture_output=True,
                        creationflags=CREATE_NO_WINDOW, env={**os.environ, "PYTHONPYCACHEPREFIX": pyc_tmp})
    shutil.rmtree(pyc_tmp, ignore_errors=True)
    before = {str(p): snap(p) for p in WATCH}
    base = Path(tempfile.mkdtemp(prefix="fz02e1b556_"))
    CTX.update(seed=a.seed, base=base, mark=base.name, home=base / "fakehome")
    (base / "fakehome").mkdir()
    print("fixture:", base.name, flush=True)
    CTX["tree"] = build_fixture(base)
    for fn in (cases_pd, cases_td, cases_rl, cases_na, cases_sd):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — 하네스 결함은 미측정으로 남기고 계속
            import traceback
            record(f"{fn.__name__}-HARNESS", fn.__name__, "하네스 예외", "", "", "", None, "미측정",
                   note=f"{type(e).__name__}: {e} @ {traceback.format_exc(limit=3).splitlines()[-3:]}")
    time.sleep(2)
    res_before = residue(CTX["mark"])
    for row in res_before:
        try:
            kill_tree(int(row.split()[0]))
        except ValueError:
            pass
    time.sleep(1)
    res_after = residue(CTX["mark"])
    after = {str(p): snap(p) for p in WATCH}

    def fmt(s):
        return "없음" if not s.get("exists") else f"{s.get('size')}B·{s.get('mtime_ns')}·{s.get('sha', s.get('err'))}"
    watch_rows = []
    for p in WATCH:
        b, f = before[str(p)], after[str(p)]
        v = "무변경" if b == f else "변경 — 하네스의 모든 쓰기는 %TEMP% fixture 안 → 다른 프로세스(동시 세션) 가능성"
        watch_rows.append((str(p.relative_to(REPO)), fmt(b), fmt(f), v))
    cleanup = "보존(--keep)"
    if not a.keep:
        try:
            shutil.rmtree(lp(base))
            cleanup = "삭제 완료"
        except OSError as e:
            cleanup = f"일부 실패 {type(e).__name__}: {e}"
    write_md({"seed": a.seed, "only": a.only, "finished": datetime.now().isoformat(timespec="seconds"),
              "elapsed_s": time.time() - t_start, "py_compile_rc": pc.returncode, "py_compile_err": first_line(pc.stderr),
              "watch": watch_rows, "residue_before": res_before or "0", "residue_after": res_after or "0",
              "launched": len(LAUNCHED), "cleanup": cleanup})
    print("result:", RESULT_MD.name, "cases:", len(RESULTS), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
