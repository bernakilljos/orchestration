"""R375 ae809da97d237c7b 잔여 실측 (2026-12-23): session/autouse 고정구 비용 · 중첩 pytest 실행 · scope 확대 시 오염·경합.

kit 소스는 고치지 않는다 — 관측 플러그인(PYTEST_PLUGINS)과 임시 변형본(작업 폴더 안)만 쓴다.

사용 (작업 폴더 = 임시 폴더 · 결과는 <작업 폴더>/results/<이름>.json):
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py static  <작업폴더>
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py cost    <작업폴더> <이름> <반복> <RSS 0|1> <시험 파일...>
      같은 파일 묶음을 일꾼 0 / 일꾼 2 로 번갈아(ABAB) 반복 실행 → 고정구별 setup 횟수·시간(·RSS 증가)
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py nested  <작업폴더> <이름> <일꾼 0|2> <시험 파일...>
      하위 pytest 프로세스마다 conftest 적재·고정구 setup 을 다시 하는지 관측 (프로세스별 기록)
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py widen   <작업폴더> <이름> <일꾼 0|2> <시험 파일...>
      conftest 전역 autouse 를 function(대조)·module·session 으로 바꾼 임시 변형본(--noconftest + 플러그인)으로 실행 → 결과·오염 비교
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py widenfile <작업폴더> <이름> <일꾼 0|2> <시험 파일...>
      파일 단위 autouse(function) 를 module 로 바꾼 임시 변형 시험 파일로 실행 → 결과 비교 (대조 = 같은 방식·범위 그대로)
  python -X utf8 ae809da9_fixture_scope_cost_20261223.py collect <작업폴더> <출력.json>
      results/*.json 을 한 파일로 모음

관측 방법: pytest 공식 훅 pytest_fixture_setup(hookwrapper) 으로 고정구 1개 setup 을 감싼다
  (의존 고정구는 훅 호출 전에 풀리므로 시간은 그 고정구만의 값).
측정 못 한 것은 결과에 넣지 않는다(미측정). 경로·환경 값은 결과에 넣지 않고 파일 이름만 남긴다."""
from __future__ import annotations

import ast
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
TESTS = SCRIPTS / "tests"
CONFTEST = TESTS / "conftest.py"
FUNC_ONLY = {"monkeypatch", "tmp_path", "tmpdir", "capsys", "capfd", "caplog", "request"}

PROBE = r'''
import json, os, sys, time, pytest
_T0 = time.perf_counter()
_OUT = os.environ.get("AE80_OUT")
_RSS = os.environ.get("AE80_RSS") == "1"
_CHECK = os.environ.get("AE80_CHECK") == "1"
_DEPTH = int(os.environ.get("AE80_DEPTH", "0"))
os.environ["AE80_DEPTH"] = str(_DEPTH + 1)          # 자식 pytest 는 한 단계 깊게 기록
try:
    import psutil
    _P = psutil.Process()
except Exception:
    _P = None
def _rss():
    try:
        return _P.memory_info().rss if _P else 0
    except Exception:
        return 0
_S = {"fx": {}, "phase": {"setup": 0.0, "call": 0.0, "teardown": 0.0}, "tests": 0, "admission_sec": None,
      "configure_sec": None, "collect_sec": None, "kit_conftest": False, "conftest_plugin": None,
      "rss_import": _rss(), "viol": [], "pre_env": [], "worker": False}
_G = {"guard": None, "sb_ids": []}

def pytest_plugin_registered(plugin, manager):
    if hasattr(plugin, "_direct_admission") and hasattr(plugin, "_fixed_commit_memory") and not getattr(plugin, "_ae80_wrapped", False):
        _S["kit_conftest"] = True
        _S["conftest_plugin"] = getattr(plugin, "__name__", "?")
        orig = plugin._direct_admission
        def timed(config, _o=orig):
            t = time.perf_counter()
            try:
                return _o(config)
            finally:
                _S["admission_sec"] = round(time.perf_counter() - t, 4)
        plugin._direct_admission = timed
        plugin._ae80_wrapped = True

@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):                      # historic 훅이라 감쌀 수 없음 → 시작 시각만 · 끝은 sessionstart
    _G["t_conf"] = time.perf_counter()
    _S["worker"] = hasattr(config, "workerinput")

@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    _S["configure_sec"] = round(time.perf_counter() - _G.get("t_conf", _T0), 4)
    _S["rss_configured"] = _rss()
    _S["t_to_configured"] = round(time.perf_counter() - _T0, 4)

@pytest.hookimpl(hookwrapper=True)
def pytest_collection(session):
    t = time.perf_counter()
    yield
    _S["collect_sec"] = round(time.perf_counter() - t, 4)
    _S["rss_collected"] = _rss()

@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    r0 = _rss() if _RSS else 0
    t = time.perf_counter()
    yield
    dt = time.perf_counter() - t
    mod = getattr(fixturedef.func, "__module__", "") or ""
    k = "|".join((fixturedef.argname, fixturedef.scope, "builtin" if mod.startswith(("_pytest", "xdist", "pytest_")) else os.path.basename(str(fixturedef.baseid or "")) or "(전역)"))
    a = _S["fx"].setdefault(k, [0, 0.0, 0, 0.0])
    a[0] += 1
    a[1] += dt
    a[3] = max(a[3], dt)
    if _RSS:
        a[2] += max(0, _rss() - r0)

def _guard():
    if _G["guard"] is None:
        g = []
        try:
            import orch_names as n
            for s in ("MIN_COMMIT_FREE_GB", "MAX_COMMIT_PERCENT"):
                g += [n.env_name(s), n.legacy_env_name(s)]
            g += [n.legacy_env_name(s) for s in n.ENV_MIGRATED]
            import independent_verifier as iv
            g += [*iv.GATE_SCOPE_ENV, *iv.GATE_OPERATOR_ENV]
        except Exception:
            pass
        _G["guard"] = sorted(set(g))
    return _G["guard"]

@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    if _CHECK:                                       # 고정구가 서기 전: 앞 시험(또는 바깥)이 남긴 보호 대상 환경 변수
        left = [k for k in _guard() if k in os.environ]
        if left:
            _S["pre_env"].append([item.nodeid.split("/")[-1], left])
    t = time.perf_counter()
    yield
    _S["phase"]["setup"] += time.perf_counter() - t

@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    if _CHECK:                                       # 시험 본문 직전: 고정이 걸려 있는가 · 모듈 객체가 바뀌었는가
        sb = sys.modules.get("repair_sandbox")
        fn = getattr(sb, "commit_memory", None)
        code = getattr(fn, "__code__", None)
        fixed = bool(code and fn.__name__ == "<lambda>" and os.path.basename(code.co_filename) == "conftest.py")
        if sb is not None and id(sb) not in _G["sb_ids"]:
            _G["sb_ids"].append(id(sb))
        if not fixed:
            _S["viol"].append([item.nodeid.split("/")[-1], "commit_memory 고정 아님", len(_G["sb_ids"])])
    _S["tests"] += 1
    t = time.perf_counter()
    yield
    _S["phase"]["call"] += time.perf_counter() - t

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    t = time.perf_counter()
    yield
    _S["phase"]["teardown"] += time.perf_counter() - t

def pytest_sessionfinish(session, exitstatus):
    if not _OUT:
        return
    try:
        peak = getattr(_P.memory_info(), "peak_wset", 0) if _P else 0
    except Exception:
        peak = 0
    doc = dict(_S)
    doc.update(pid=os.getpid(), ppid=os.getppid(), depth=_DEPTH, exit=int(exitstatus),
               rootdir=os.path.basename(str(session.config.rootpath)), sb_module_objects=len(_G["sb_ids"]),
               args=[os.path.basename(str(a)) for a in (session.config.args or [])][:12],
               total_sec=round(time.perf_counter() - _T0, 4), rss_end=_rss(), rss_peak=peak,
               fx={k: {"n": v[0], "sec": round(v[1], 5), "rss": v[2], "max_sec": round(v[3], 5)} for k, v in _S["fx"].items()},
               phase={k: round(v, 4) for k, v in _S["phase"].items()})
    try:
        with open(os.path.join(_OUT, "p_%d.json" % os.getpid()), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
    except OSError:
        pass
'''

# conftest 를 플러그인으로 올린 임시 변형본: 전역 autouse 의 범위만 바꾼다 (function = 원문 그대로 = 대조)
VARIANT = r'''
import os as _ae_os
_ae_src = open(_ae_os.environ["AE80_CONFTEST"], encoding="utf-8").read()
_ae_scope = _ae_os.environ.get("AE80_SCOPE", "function")
_ae_old = "@pytest.fixture(autouse=True)\ndef _fixed_commit_memory(monkeypatch):\n"
assert _ae_src.count(_ae_old) == 1, "conftest 전역 autouse 정의를 찾지 못함"
if _ae_scope != "function":
    _ae_src = _ae_src.replace(_ae_old, (
        "@pytest.fixture(autouse=True, scope=%r)\n"
        "def _fixed_commit_memory():\n"
        "    monkeypatch = pytest.MonkeyPatch()\n"
        "    try:\n"
        "        _ae80_body(monkeypatch)\n"
        "        yield\n"
        "    finally:\n"
        "        monkeypatch.undo()\n\n\n"
        "def _ae80_body(monkeypatch):\n") % _ae_scope)
__file__ = _ae_os.environ["AE80_CONFTEST"]
exec(compile(_ae_src, __file__, "exec"), globals())
'''

STUB = r'''
import os as _ae_os
__file__ = {orig!r}
exec(compile(open({src!r}, encoding="utf-8").read(), __file__, "exec"), globals())
'''

WRAP = r'''

def _ae80_widen(_orig, _names):
    import inspect as _i
    def _w(tmp_path_factory):
        mp = pytest.MonkeyPatch()
        kw = {}
        if "monkeypatch" in _names:
            kw["monkeypatch"] = mp
        if "tmp_path" in _names:
            kw["tmp_path"] = tmp_path_factory.mktemp("ae80")
        try:
            r = _orig(**kw)
            if _i.isgenerator(r):
                v = next(r)
                yield v
                for _ in r:
                    pass
            else:
                yield r
        finally:
            mp.undo()
    return _w
'''


def _fixture_info(n):
    for d in n.decorator_list:
        call = d if isinstance(d, ast.Call) else None
        name = ast.unparse(call.func if call else d)
        if "fixture" not in name:
            continue
        kw = {k.arg: k.value for k in (call.keywords if call else [])}
        auto = isinstance(kw.get("autouse"), ast.Constant) and kw["autouse"].value is True
        scope = kw["scope"].value if isinstance(kw.get("scope"), ast.Constant) else "function"
        return d, auto, scope
    return None


def static_scan() -> dict:
    out, counts, nested = [], {"function_plain": 0}, []
    for p in sorted(TESTS.glob("*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError, ValueError):
            continue
        if ('"pytest"' in src or "'pytest'" in src) and "subprocess" in src:
            nested.append(p.name)
        for n in ast.walk(tree):
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            info = _fixture_info(n)
            if not info:
                continue
            _, auto, scope = info
            if not auto and scope == "function":
                counts["function_plain"] += 1
                continue
            args = sorted({a.arg for a in n.args.args})
            key = ("autouse_" if auto else "") + scope
            counts[key] = counts.get(key, 0) + 1
            out.append({"file": p.name, "name": n.name, "autouse": auto, "scope": scope, "args": args,
                        "func_only_deps": sorted(set(args) & FUNC_ONLY)})
    return {"fixtures": out, "counts": counts, "nested_candidates_static": nested}


def _load():
    try:
        import psutil
        other = 0
        for p in psutil.process_iter(["cmdline"]):
            try:
                c = " ".join(p.info["cmdline"] or [])
            except Exception:
                continue
            if "pytest" in c and "ae80" not in c:
                other += 1
        return {"ram_pct": psutil.virtual_memory().percent, "cpu_pct": psutil.cpu_percent(interval=0.5),
                "other_pytest_procs": other}
    except Exception:
        return {}


def run_pytest(work: Path, tag: str, files: list, workers: int, extra_env: dict | None = None,
               extra_args: list | None = None, cwd: Path = SCRIPTS, keep_session: bool = True) -> dict:
    (work / "plug").mkdir(parents=True, exist_ok=True)
    (work / "plug" / "ae80_probe.py").write_text(PROBE, encoding="utf-8")
    (work / "plug" / "ae80_variant.py").write_text(VARIANT, encoding="utf-8")
    out = work / "raw" / tag
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("p_*.json"):
        old.replace(out / (old.name + ".old"))
    env = dict(os.environ)
    env.pop("AE80_DEPTH", None)
    env.update({"AE80_OUT": str(out), "PYTEST_PLUGINS": "ae80_probe", "AE80_CONFTEST": str(CONFTEST),
                "PYTHONPATH": str(work / "plug") + os.pathsep + env.get("PYTHONPATH", "")})
    if not keep_session:
        env.pop("CLAUDE_CODE_SESSION_ID", None)      # 변형본 실행이 «계약 시험 실행 증거» 로 남지 않게
    env.update(extra_env or {})
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", *(extra_args or [])]
    if workers:
        cmd += ["-n", str(workers)]
    cmd += [str(f) for f in files]
    load = _load()
    if load.get("ram_pct", 0) >= 85:
        return {"tag": tag, "skipped": "RAM %.1f%% ≥ 85%% — 측정 중단" % load["ram_pct"], "load": load}
    t = time.perf_counter()
    r = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=3000, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    wall = round(time.perf_counter() - t, 2)
    procs = []
    for p in sorted(out.glob("p_*.json")):
        try:
            procs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    tail = [ln for ln in r.stdout.strip().splitlines() if ln.strip()][-1:] or [""]
    fails = [ln.split(" ", 1)[1].split(" - ")[0].split("/")[-1] for ln in r.stdout.splitlines()
             if ln.startswith(("FAILED ", "ERROR "))]
    return {"tag": tag, "workers": workers, "rc": r.returncode, "wall_sec": wall, "summary": tail[0].strip("= "),
            "failed": sorted(fails), "load_before": load, "procs": procs,
            "error_tail": [ln[:300] for ln in r.stdout.strip().splitlines()[-12:]] if r.returncode >= 2 else [],
            "stderr_tail": [ln for ln in r.stderr.strip().splitlines() if "직접 시험 자원 판정" in ln][-3:]}


def _agg(run: dict) -> dict:
    """한 실행의 프로세스 기록을 합친다 — 고정구별 횟수·시간, 단계 합, 프로세스 고정 비용."""
    fx, ph = {}, {"setup": 0.0, "call": 0.0, "teardown": 0.0}
    for p in run.get("procs", []):
        for k, v in p["fx"].items():
            a = fx.setdefault(k, {"n": 0, "sec": 0.0, "rss": 0, "procs": 0, "max_sec": 0.0})
            a["n"] += v["n"]
            a["sec"] += v["sec"]
            a["rss"] += v["rss"]
            a["procs"] += 1
            a["max_sec"] = max(a["max_sec"], v["max_sec"])
        for k in ph:
            ph[k] += p["phase"][k]
    top = [p for p in run.get("procs", []) if p["depth"] == 0 and not p["worker"]]
    return {"fx": fx, "phase": {k: round(v, 3) for k, v in ph.items()},
            "tests": sum(p["tests"] for p in run.get("procs", [])),
            "n_procs": len(run.get("procs", [])),
            "admission_sec": [p["admission_sec"] for p in top],
            "configure_sec": [p["configure_sec"] for p in run.get("procs", [])],
            "rss_peak_mb": [round(p["rss_peak"] / 2**20, 1) for p in run.get("procs", [])]}


def cmd_cost(work: Path, name: str, reps: int, rss: bool, files: list) -> dict:
    runs = []
    for i in range(reps):
        for w in (0, 2):
            r = run_pytest(work, f"{name}_n{w}_r{i}", files, w, {"AE80_RSS": "1" if rss else "0"})
            r["agg"] = _agg(r)
            r.pop("procs", None)
            runs.append(r)
            print(json.dumps({k: r.get(k) for k in ("tag", "rc", "wall_sec", "summary", "skipped")}, ensure_ascii=False), flush=True)
    table = {}
    for w in (0, 2):
        rs = [r for r in runs if r.get("workers") == w and "agg" in r and not r.get("skipped")]
        keys = sorted({k for r in rs for k in r["agg"]["fx"]})
        fx = {}
        for k in keys:
            vals = [r["agg"]["fx"].get(k) for r in rs if r["agg"]["fx"].get(k)]
            if not vals:
                continue
            fx[k] = {"n_med": statistics.median(v["n"] for v in vals),
                     "sec_med": round(statistics.median(v["sec"] for v in vals), 4),
                     "ms_per_setup_med": round(1000 * statistics.median(v["sec"] / v["n"] for v in vals), 3),
                     "max_ms": round(1000 * max(v["max_sec"] for v in vals), 2),
                     "procs_med": statistics.median(v["procs"] for v in vals),
                     "rss_kb_med": round(statistics.median(v["rss"] for v in vals) / 1024, 1) if rss else None}
        if rs:
            table[f"n{w}"] = {"runs": len(rs), "wall_med": statistics.median(r["wall_sec"] for r in rs),
                              "wall_all": [r["wall_sec"] for r in rs],
                              "tests": rs[0]["agg"]["tests"],
                              "phase_med": {p: round(statistics.median(r["agg"]["phase"][p] for r in rs), 3) for p in ("setup", "call", "teardown")},
                              "fixture_setup_total_med": round(statistics.median(sum(v["sec"] for v in r["agg"]["fx"].values()) for r in rs), 4),
                              "admission_sec": [a for r in rs for a in r["agg"]["admission_sec"]],
                              "rss_peak_mb": [r["agg"]["rss_peak_mb"] for r in rs], "fx": fx}
    return {"files": [Path(f).name for f in files], "reps": reps, "rss_mode": rss, "runs": runs, "table": table}


def cmd_nested(work: Path, name: str, workers: int, files: list) -> dict:
    r = run_pytest(work, f"{name}_n{workers}", files, workers)
    procs = r.pop("procs", [])
    rows = []
    for p in procs:
        own = {k: v for k, v in p["fx"].items() if not k.endswith("|builtin")}
        rows.append({"depth": p["depth"], "worker": p["worker"], "rootdir": p["rootdir"], "args": p["args"][:3],
                     "kit_conftest": p["kit_conftest"], "tests": p["tests"], "exit": p["exit"],
                     "admission_sec": p["admission_sec"], "configure_sec": p["configure_sec"],
                     "collect_sec": p["collect_sec"], "total_sec": p["total_sec"],
                     "fixed_commit_memory_n": sum(v["n"] for k, v in p["fx"].items() if k.startswith("_fixed_commit_memory|")),
                     "fixed_commit_memory_sec": round(sum(v["sec"] for k, v in p["fx"].items() if k.startswith("_fixed_commit_memory|")), 4),
                     "non_builtin_fixture_sec": round(sum(v["sec"] for v in own.values()), 4),
                     "all_fixture_sec": round(sum(v["sec"] for v in p["fx"].values()), 4),
                     "rss_peak_mb": round(p["rss_peak"] / 2**20, 1)})
    nest = [x for x in rows if x["depth"] >= 1 and not x["worker"]]
    summ = {"nested_procs_seen": len(nest),
            "nested_with_kit_conftest": sum(1 for x in nest if x["kit_conftest"]),
            "nested_fixed_commit_memory_setups": sum(x["fixed_commit_memory_n"] for x in nest),
            "nested_fixed_commit_memory_sec": round(sum(x["fixed_commit_memory_sec"] for x in nest), 4),
            "nested_all_fixture_sec": round(sum(x["all_fixture_sec"] for x in nest), 3),
            "nested_configure_sec": round(sum(x["configure_sec"] or 0 for x in nest), 3),
            "nested_collect_sec": round(sum(x["collect_sec"] or 0 for x in nest), 3),
            "nested_total_sec": round(sum(x["total_sec"] for x in nest), 2),
            "nested_tests": sum(x["tests"] for x in nest),
            "max_depth": max([x["depth"] for x in rows] or [0])}
    return {"files": [Path(f).name for f in files], **{k: r[k] for k in r if k != "procs"}, "summary_nested": summ, "procs": rows}


def _widen_summary(r: dict) -> dict:
    procs = r.pop("procs", [])
    fx = _agg({"procs": procs})["fx"]
    return {**r, "tests": sum(p["tests"] for p in procs),
            "fixed_commit_memory": {k: {"n": v["n"], "sec": round(v["sec"], 4), "procs": v["procs"]} for k, v in fx.items()
                                    if k.startswith("_fixed_commit_memory|")},
            "not_fixed_at_call": sorted({v[0] for p in procs for v in p["viol"]}),
            "pre_setup_guarded_env": sorted({(v[0], tuple(v[1])) for p in procs for v in p["pre_env"]}),
            "sb_module_objects_max": max([p["sb_module_objects"] for p in procs] or [0]),
            "fixture_setup_total_sec": round(sum(v["sec"] for v in fx.values()), 4),
            "non_builtin_fx": {k: {"n": v["n"], "sec": round(v["sec"], 4), "procs": v["procs"]} for k, v in fx.items()
                               if not k.endswith("|builtin")}}


def cmd_widen(work: Path, name: str, workers: int, files: list) -> dict:
    res = {"files": [Path(f).name for f in files], "workers": workers, "variants": {}}
    for scope in ("function", "module", "session"):
        r = run_pytest(work, f"{name}_{scope}_n{workers}", files, workers,
                       {"AE80_SCOPE": scope, "AE80_CHECK": "1"}, ["--noconftest", "-p", "ae80_variant"], keep_session=False)
        res["variants"][scope] = _widen_summary(r)
        print(json.dumps({k: r.get(k) for k in ("tag", "rc", "wall_sec", "summary", "failed", "skipped")}, ensure_ascii=False), flush=True)
    base = set(res["variants"]["function"].get("failed") or [])
    res["new_failures_vs_function"] = {s: sorted(set(res["variants"][s].get("failed") or []) - base) for s in ("module", "session")}
    return res


def _widen_file(src: str) -> tuple:
    """모듈 최상위의 autouse(function 범위) 고정구를 module 범위로 감싼 소스 — request 등 바꿀 수 없는 것은 그대로 둔다."""
    tree = ast.parse(src)
    changed, kept = [], []
    extra = []
    for n in tree.body:
        if not isinstance(n, ast.FunctionDef):
            continue
        info = _fixture_info(n)
        if not info or not info[1] or info[2] != "function":
            continue
        dec, _, _ = info
        args = [a.arg for a in n.args.args]
        if set(args) - {"monkeypatch", "tmp_path"}:
            kept.append(n.name)
            continue
        n.decorator_list.remove(dec)
        orig = n.name
        n.name = f"_ae80_orig_{orig}"
        extra.append(f"{orig} = pytest.fixture(autouse=True, scope='module', name={orig!r})(_ae80_widen({n.name}, {args!r}))")
        changed.append(orig)
    out = ast.unparse(tree)
    if "import pytest" not in src:
        out = "import pytest\n" + out
    return out + WRAP + "\n".join(extra) + "\n", changed, kept


def cmd_widenfile(work: Path, name: str, workers: int, files: list) -> dict:
    res = {"files": [Path(f).name for f in files], "workers": workers, "variants": {}, "changed": {}, "kept": {}}
    for mode in ("function", "module"):
        d = work / "vt" / f"{name}_{mode}"
        d.mkdir(parents=True, exist_ok=True)
        stubs = []
        for f in files:
            f = Path(f).resolve()
            src = f.read_text(encoding="utf-8")
            if mode == "module":
                src, ch, kp = _widen_file(src)
                res["changed"][f.name], res["kept"][f.name] = ch, kp
            (d / (f.stem + ".src.txt")).write_text(src, encoding="utf-8")
            stub = d / f.name
            stub.write_text(STUB.format(orig=str(f), src=str(d / (f.stem + ".src.txt"))), encoding="utf-8")
            stubs.append(stub)
        r = run_pytest(work, f"{name}_{mode}_n{workers}", stubs, workers, {"AE80_SCOPE": "function", "AE80_CHECK": "1"},
                       ["--noconftest", "-p", "ae80_variant", "-c", str(SCRIPTS / "pytest.ini"), "--rootdir", str(d),
                        "--import-mode=importlib"],   # 변형본의 __file__ 을 원본 경로로 두므로 경로 일치 검사 없는 방식
                       cwd=d, keep_session=False)
        res["variants"][mode] = _widen_summary(r)
        print(json.dumps({k: r.get(k) for k in ("tag", "rc", "wall_sec", "summary", "failed", "skipped")}, ensure_ascii=False), flush=True)
    base = set(res["variants"]["function"].get("failed") or [])
    res["new_failures_vs_function"] = sorted(set(res["variants"]["module"].get("failed") or []) - base)
    return res


def main() -> int:
    mode, work = sys.argv[1], Path(sys.argv[2]).resolve()
    (work / "results").mkdir(parents=True, exist_ok=True)
    rest = sys.argv[3:]
    if mode == "static":
        name, res = "static", static_scan()
    elif mode == "cost":
        name = rest[0]
        res = cmd_cost(work, name, int(rest[1]), rest[2] == "1", rest[3:])
    elif mode == "nested":
        name = rest[0]
        res = cmd_nested(work, name, int(rest[1]), rest[2:])
    elif mode == "widen":
        name = rest[0]
        res = cmd_widen(work, name, int(rest[1]), rest[2:])
    elif mode == "widenfile":
        name = rest[0]
        res = cmd_widenfile(work, name, int(rest[1]), rest[2:])
    elif mode == "collect":                       # results/*.json 을 한 파일로 (경로는 파일 이름만 남김)
        import re
        doc = {}
        for f in sorted((work / "results").glob("*.json")):
            txt = f.read_text(encoding="utf-8")
            txt = re.sub(r'(?:[A-Za-z]:|\.\.)(?:\\\\[^"\\\\]+)+\\\\', "", txt)   # 절대·상대 폴더 부분 제거
            doc[f.stem] = json.loads(txt)
        Path(rest[0]).write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print("저장:", Path(rest[0]).name, list(doc))
        return 0
    else:
        print(__doc__)
        return 2
    res = {"mode": mode, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0], **res}
    (work / "results" / f"{name}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", f"results/{name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
