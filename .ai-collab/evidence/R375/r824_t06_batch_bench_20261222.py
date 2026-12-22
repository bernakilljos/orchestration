# -*- coding: utf-8 -*-
"""R824 1068c8be t06 Batch I/O + t03 후속(같은 큰 문서 반복 디코드 수) — 읽기 전용 추적 래퍼.

사용:
  python -X utf8 r824_t06_batch_bench_20261222.py trace <결과.json> <stdin 문자열|-> <스크립트> [인자…]
  python -X utf8 r824_t06_batch_bench_20261222.py spawn     # git 프로세스 1회 기동 비용 · 묶음 대비
  python -X utf8 r824_t06_batch_bench_20261222.py sqlite    # 임시 DB: 건별 commit vs 한 트랜잭션

trace 는 대상 스크립트를 같은 프로세스에서 실행하되 **모든 쓰기를 거부**한다(감사 훅이 PermissionError):
  쓰기 모드 open(잠금 파일 *.lock 제외) · os.rename/replace/remove/mkdir/rmdir/truncate · sqlite3.connect · git 읽기 명령 외 프로세스.
  (임시 폴더 안 쓰기는 허용) → 운영 파일은 바뀌지 않는다. 대신 «쓰기가 실패한 흐름» 이므로 횟수는 하한값.
"""
import io
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TMP = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
GIT_RO = {"rev-parse", "log", "status", "branch", "blame", "show", "cat-file", "diff", "ls-files", "rev-list",
          "for-each-ref", "merge-base", "ls-tree", "diff-tree", "diff-index", "name-rev", "describe", "symbolic-ref",
          "show-ref", "remote", "config", "check-ignore", "hash-object", "worktree", "var", "version", "--version"}


def _load():
    try:
        import psutil
        return {"cpu_pct": psutil.cpu_percent(0.3), "mem_pct": psutil.virtual_memory().percent}
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)}


def _rel(p) -> str:
    try:
        s = os.fspath(p)
        if isinstance(s, bytes):
            s = s.decode("utf-8", "replace")
        a = os.path.abspath(s)
        try:
            return Path(a).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return a.replace("\\", "/")
    except Exception:  # noqa: BLE001
        return repr(p)


def _in_tmp(p) -> bool:
    try:
        return os.path.normcase(os.path.realpath(os.fspath(p))).startswith(TMP)
    except Exception:  # noqa: BLE001
        return False


def _git_sub(argv):
    """git 하위 명령 이름 (‑C <dir> · ‑c k=v 건너뜀)."""
    it = iter(argv[1:])
    for a in it:
        if a in ("-C", "-c"):
            next(it, None)
            continue
        if a.startswith("-") and a != "--version":
            continue
        return a
    return ""


def trace(out_path: str, stdin_text: str, script: str, args: list) -> int:
    T = {"open_read": {}, "open_write_denied": {}, "denied": [], "spawn": [], "sqlite_denied": [],
         "read_text": {}, "read_bytes": {}, "json_loads": {"n": 0, "ms": 0.0, "bytes": 0}, "stat": 0, "listdir": 0}
    armed = [False]

    def hook(ev, a):
        if not armed[0]:
            return
        if ev == "open":
            path, mode, flags = a
            if isinstance(path, int):
                return
            w = False
            if isinstance(mode, str):
                w = any(c in mode for c in "wax+")
            elif isinstance(flags, int):
                w = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            if w:
                if _in_tmp(path) or os.fspath(path) in (os.devnull, "nul", "NUL"):
                    return
                if str(os.fspath(path)).endswith(".lock"):       # 잠금 파일(일시·내용 없음)은 허용 — 막으면 잠금 대기 60초로 흐름이 달라짐
                    T["lock_ops"] = T.get("lock_ops", 0) + 1
                    return
                k = _rel(path)
                T["open_write_denied"][k] = T["open_write_denied"].get(k, 0) + 1
                raise PermissionError(13, "r824 trace: 쓰기 거부(읽기 전용 측정)", os.fspath(path))
            k = _rel(path)
            T["open_read"][k] = T["open_read"].get(k, 0) + 1
        elif ev in ("os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.truncate", "os.chmod", "os.utime",
                    "os.link", "os.symlink", "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree"):
            tgt = a[1] if ev in ("os.rename", "shutil.move", "shutil.copyfile", "shutil.copytree", "os.link", "os.symlink") else a[0]
            if _in_tmp(tgt):
                return
            if ev == "os.remove" and str(tgt).endswith(".lock"):
                return
            if ev == "os.mkdir" and os.path.isdir(tgt):         # 이미 있는 폴더 = 어차피 FileExistsError (원래 흐름 유지)
                return
            T["denied"].append([ev, _rel(tgt)])
            raise PermissionError(13, "r824 trace: %s 거부" % ev, str(tgt))
        elif ev == "sqlite3.connect":
            if _in_tmp(a[0]) or str(a[0]).startswith("file:") and "mode=ro" in str(a[0]):
                return
            T["sqlite_denied"].append(_rel(a[0]))
            raise PermissionError(13, "r824 trace: sqlite 연결 거부", str(a[0]))
        elif ev == "subprocess.Popen":
            # Windows 는 인자 목록이 명령줄 문자열 하나로 넘어온다 → 공백으로 나눔 (따옴표 안 공백은 근사)
            argv = [str(x) for x in a[1]] if isinstance(a[1], (list, tuple)) else str(a[1]).replace('"', "").split()
            exe = os.path.basename(argv[0]).lower() if argv else ""
            sub = _git_sub(argv) if exe in ("git", "git.exe") else ""
            ok = exe in ("git", "git.exe") and sub in GIT_RO
            T["spawn"].append({"exe": exe, "sub": sub, "argv": " ".join(argv)[:160], "allowed": ok})
            if not ok:
                raise PermissionError(13, "r824 trace: 프로세스 거부", " ".join(argv)[:80])
        elif ev == "os.listdir" or ev == "os.scandir":
            T["listdir"] += 1

    sys.addaudithook(hook)
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"         # git status 가 index 를 다시 쓰지 않게

    # 읽기·파싱 계수 (메서드 감싸기 · 동작 동일)
    _rt, _rb, _jl, _st = Path.read_text, Path.read_bytes, json.loads, os.stat

    def read_text(self, *a, **k):
        t = time.perf_counter()
        v = _rt(self, *a, **k)
        e = T["read_text"].setdefault(_rel(self), {"n": 0, "ms": 0.0, "chars": 0})
        e["n"] += 1
        e["ms"] += (time.perf_counter() - t) * 1000
        e["chars"] = len(v)
        return v

    def read_bytes(self, *a, **k):
        v = _rb(self, *a, **k)
        e = T["read_bytes"].setdefault(_rel(self), {"n": 0, "bytes": 0})
        e["n"] += 1
        e["bytes"] = len(v)
        return v

    def jloads(s, *a, **k):
        t = time.perf_counter()
        v = _jl(s, *a, **k)
        T["json_loads"]["n"] += 1
        T["json_loads"]["ms"] += (time.perf_counter() - t) * 1000
        T["json_loads"]["bytes"] += len(s) if hasattr(s, "__len__") else 0
        return v

    def stat(*a, **k):
        T["stat"] += 1
        return _st(*a, **k)

    Path.read_text, Path.read_bytes, json.loads, os.stat = read_text, read_bytes, jloads, stat
    _run = subprocess.run
    spawn_ms = []

    def run(*a, **k):
        t = time.perf_counter()
        try:
            return _run(*a, **k)
        finally:
            spawn_ms.append((time.perf_counter() - t) * 1000)

    subprocess.run = run

    import runpy
    old = (sys.argv, sys.stdin, sys.stdout, sys.stderr)
    sys.argv = [script] + list(args)
    sys.stdin = io.StringIO(stdin_text)
    cap_out, cap_err = io.StringIO(), io.StringIO()
    sys.stdout, sys.stderr = cap_out, cap_err
    load0 = _load()
    rc, t0 = None, time.perf_counter()
    armed[0] = True
    try:
        runpy.run_path(script, run_name="__main__")
        rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) or e.code is None else 1
    except BaseException as e:  # noqa: BLE001
        rc = "EXC %r" % (e,)
    armed[0] = False
    wall = (time.perf_counter() - t0) * 1000
    sys.argv, sys.stdin, sys.stdout, sys.stderr = old
    Path.read_text, Path.read_bytes, json.loads, os.stat, subprocess.run = _rt, _rb, _jl, _st, _run

    def top(d, n=12):
        return sorted(d.items(), key=lambda kv: -(kv[1] if isinstance(kv[1], int) else kv[1]["n"]))[:n]

    big = {}
    for k, v in T["open_read"].items():
        try:
            sz = (ROOT / k).stat().st_size if not os.path.isabs(k) else os.path.getsize(k)
        except OSError:
            sz = -1
        if sz >= 100_000:
            big[k] = {"opens": v, "size": sz, "read_text": T["read_text"].get(k, {}).get("n", 0),
                      "read_text_ms": round(T["read_text"].get(k, {}).get("ms", 0.0), 1)}
    git = [s for s in T["spawn"] if s["exe"].startswith("git")]
    subs = {}
    for s in git:
        subs[s["sub"]] = subs.get(s["sub"], 0) + 1
    res = {
        "cmd": " ".join([Path(script).name] + list(args)), "rc": rc, "wall_ms": round(wall, 1),
        "load_start": load0, "load_end": _load(),
        "open_read_total": sum(T["open_read"].values()), "open_read_distinct": len(T["open_read"]),
        "big_files_100KB_plus": dict(sorted(big.items(), key=lambda kv: -kv[1]["size"])),
        "repeat_opens_top": top({k: v for k, v in T["open_read"].items() if v > 1}),
        "git_spawn_total": len(git), "git_by_sub": subs, "spawn_denied": [s for s in T["spawn"] if not s["allowed"]],
        "subprocess_run_ms_total": round(sum(spawn_ms), 1), "subprocess_run_ms_median": round(statistics.median(spawn_ms), 1) if spawn_ms else 0,
        "json_loads": {k: round(v, 1) if isinstance(v, float) else v for k, v in T["json_loads"].items()},
        "os_stat_calls_via_os.stat": T["stat"], "listdir_scandir": T["listdir"],
        "write_open_denied": T["open_write_denied"], "other_denied": T["denied"][:20], "sqlite_denied": T["sqlite_denied"],
        "lock_ops": T.get("lock_ops", 0), "stdout_chars": len(cap_out.getvalue()), "stderr_head": cap_err.getvalue()[:300],
    }
    Path(out_path).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("cmd", "rc", "wall_ms", "open_read_total", "git_spawn_total")}, ensure_ascii=False))
    return 0


def spawn() -> int:
    """git 1회 기동 비용 vs 묶음(cat-file --batch) — 같은 blob 30개(HEAD 의 .claude/rules/*.md)."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    ls = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "HEAD", ".claude/rules/"], capture_output=True, text=True, env=env).stdout.splitlines()
    shas = [ln.split()[2] for ln in ls if ln.split()[1] == "blob"][:30]
    print("load_start", _load(), "blobs", len(shas))
    res = {"each(cat-file blob ×N)": [], "batch(cat-file --batch 1회)": [], "noop(git --version 1회)": []}
    ref = None
    for rnd in range(5):                              # 1회차 = cold 근사 · 이후 warm · 순서 교차
        order = list(res) if rnd % 2 == 0 else list(res)[::-1]
        for name in order:
            t = time.perf_counter()
            if name.startswith("each"):
                out = b"".join(subprocess.run(["git", "-C", str(ROOT), "cat-file", "blob", s], capture_output=True, env=env).stdout for s in shas)
            elif name.startswith("batch"):
                raw = subprocess.run(["git", "-C", str(ROOT), "cat-file", "--batch"], input=("\n".join(shas) + "\n").encode(), capture_output=True, env=env).stdout
                out, pos = b"", 0
                while pos < len(raw):
                    nl = raw.index(b"\n", pos)
                    n = int(raw[pos:nl].split()[2])
                    out += raw[nl + 1:nl + 1 + n]
                    pos = nl + 1 + n + 1
            else:
                subprocess.run(["git", "--version"], capture_output=True, env=env)
                out = None
            res[name].append((time.perf_counter() - t) * 1000)
            if out is not None:
                ref = ref or out
                assert out == ref, "묶음 결과 불일치"
    for k, v in res.items():
        print(f"{k}\t1회차 {v[0]:.0f}ms\t중앙 {statistics.median(v):.0f}ms\t최소~최대 {min(v):.0f}~{max(v):.0f}ms")
    print("결과 동등: each == batch (바이트 일치)")
    print("load_end", _load())
    return 0


def sqlite() -> int:
    """임시 DB(임시 폴더) — 200행: 건별 commit vs 한 트랜잭션 (journal_mode=WAL · synchronous 기본)."""
    import sqlite3
    print("load_start", _load())
    res = {"건별 commit ×200": [], "한 트랜잭션 200행": []}
    with tempfile.TemporaryDirectory(prefix="r824sq-") as d:
        for rnd in range(5):
            for name in (list(res) if rnd % 2 == 0 else list(res)[::-1]):
                db = os.path.join(d, f"{rnd}-{len(name)}.db")
                c = sqlite3.connect(db)
                c.execute("PRAGMA journal_mode=WAL")
                c.execute("CREATE TABLE t(a INTEGER, b TEXT)")
                c.commit()
                t = time.perf_counter()
                if name.startswith("건별"):
                    for i in range(200):
                        c.execute("INSERT INTO t VALUES(?,?)", (i, "x" * 100))
                        c.commit()
                else:
                    c.execute("BEGIN IMMEDIATE")
                    for i in range(200):
                        c.execute("INSERT INTO t VALUES(?,?)", (i, "x" * 100))
                    c.commit()
                res[name].append((time.perf_counter() - t) * 1000)
                assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 200
                c.close()
    for k, v in res.items():
        print(f"{k}\t1회차 {v[0]:.1f}ms\t중앙 {statistics.median(v):.1f}ms\t최소~최대 {min(v):.1f}~{max(v):.1f}ms")
    print("load_end", _load())
    return 0


if __name__ == "__main__":
    m = sys.argv[1] if len(sys.argv) > 1 else ""
    if m == "trace":
        sys.exit(trace(sys.argv[2], "" if sys.argv[3] == "-" else sys.argv[3], sys.argv[4], sys.argv[5:]))
    sys.exit(spawn() if m == "spawn" else sqlite() if m == "sqlite" else 2)
