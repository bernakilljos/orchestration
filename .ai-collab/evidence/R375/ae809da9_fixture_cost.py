"""R375 ae809da97d237c7b 잔여 실측 (12-21): autouse·session 고정구 비용 · 중첩 pytest 실행 · scope 확대 시 오염 경계.

사용: python -X utf8 ae809da9_fixture_cost.py [시험 파일 수 상한=40] — 게이트·무거운 시험이 없을 때 단독 실행 (측정 오염 방지).
1) 정적: 시험 폴더의 autouse·session 고정구 목록, 하위 프로세스로 pytest 를 다시 부르는 시험(중첩) 목록.
2) 실측: 표본 시험 파일을 한 pytest 세션에서 돌리며 pytest_fixture_setup 을 감싸 고정구별 setup 시간·횟수를 모은다
   (공식 훅 · https://docs.pytest.org/en/stable/reference/reference.html#pytest.hookspec.pytest_fixture_setup).
3) scope 확대 경계: function→session 으로 넓히면 안 되는 고정구 = monkeypatch·tmp_path 등 함수 범위 고정구를 요구하거나
   전역 상태(os.environ·sys.path·모듈 속성)를 바꾸는 것 — 소스에서 판정해 «확대 불가 + 이유» 로 표시.
결과: 같은 폴더 ae809da9_fixture_cost_<날짜>.json (원문 경로·환경 값 없음)."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / ".claude" / "scripts" / "tests"
OUT = Path(__file__).with_name(f"ae809da9_fixture_cost_{time.strftime('%Y%m%d')}.json")
FUNC_ONLY = {"monkeypatch", "tmp_path", "tmpdir", "capsys", "capfd", "caplog", "request"}
GLOBAL_MUT = ("os.environ", "sys.path", "setattr", "setenv", "delenv", "chdir")


def static_scan() -> dict:
    fixtures, nested = [], []
    for p in sorted(TESTS.glob("*.py")):
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError, ValueError):
            continue
        if ("\"pytest\"" in src or "'pytest'" in src) and "subprocess" in src:
            nested.append(p.name)
        for n in ast.walk(tree):
            if not isinstance(n, ast.FunctionDef):
                continue
            for d in n.decorator_list:
                call = d if isinstance(d, ast.Call) else None
                kw = {k.arg: k.value for k in (call.keywords if call else [])}
                if not (call and "fixture" in ast.unparse(call.func)):
                    continue
                auto = isinstance(kw.get("autouse"), ast.Constant) and kw["autouse"].value is True
                scope = kw["scope"].value if isinstance(kw.get("scope"), ast.Constant) else "function"
                if not (auto or scope != "function"):
                    continue
                args = {a.arg for a in n.args.args}
                body = ast.unparse(n)
                why = sorted(args & FUNC_ONLY) + [g for g in GLOBAL_MUT if g in body]
                fixtures.append({"file": p.name, "name": n.name, "autouse": auto, "scope": scope,
                                 "widen_session": "불가" if why else "검토 가능", "why": why})
    return {"fixtures": fixtures, "nested_pytest_files": nested}


PLUGIN = '''
import time, json, os, pytest
_S = {}
@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    t = time.perf_counter()
    yield
    k = fixturedef.argname + "|" + fixturedef.scope
    a = _S.setdefault(k, [0, 0.0])
    a[0] += 1
    a[1] += time.perf_counter() - t
def pytest_sessionfinish(session, exitstatus):
    with open(os.environ["AE809_OUT"], "w", encoding="utf-8") as f:
        json.dump({k: {"n": v[0], "sec": round(v[1], 4)} for k, v in _S.items()}, f)
'''


def measure(limit: int) -> dict:
    files = sorted(TESTS.glob("test_*.py"), key=lambda p: p.stat().st_size)[:limit]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        (Path(d) / "ae809_timing.py").write_text(PLUGIN, encoding="utf-8")
        out = Path(d) / "out.json"
        env = {**os.environ, "AE809_OUT": str(out), "PYTHONPATH": d + os.pathsep + os.environ.get("PYTHONPATH", "")}
        t = time.perf_counter()
        r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "ae809_timing",
                            *[str(f) for f in files]], cwd=str(ROOT), env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=1800)
        wall = round(time.perf_counter() - t, 2)
        try:
            stats = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stats = {}
    top = sorted(stats.items(), key=lambda kv: -kv[1]["sec"])[:15]
    return {"files": len(files), "rc": r.returncode, "wall_sec": wall,
            "summary": (r.stdout.strip().splitlines() or [""])[-1],
            "fixture_setup_total_sec": round(sum(v["sec"] for v in stats.values()), 3), "top": dict(top)}


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    res = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0], "static": static_scan(),
           "measure": measure(limit)}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"out": OUT.name, "fixtures": len(res["static"]["fixtures"]),
                      "nested": len(res["static"]["nested_pytest_files"]), **{k: res["measure"][k] for k in
                                                                                ("files", "rc", "wall_sec", "fixture_setup_total_sec")}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
