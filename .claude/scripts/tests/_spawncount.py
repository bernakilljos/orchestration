"""R824 계측 플러그인: 시험 파일별 하위 프로세스 생성 횟수·종류 (pytest -p tests._spawncount).

시험 코드는 바꾸지 않는다 — subprocess.Popen.__init__ 만 감싸 세고, 결과를 SPAWNCOUNT_OUT(JSON lines) 에 일꾼별로 덧붙인다.
수집만 하고 판정·차단하지 않는다 (계측 전용 · 게이트 기본 실행에는 안 들어감).
"""
from __future__ import annotations

import json
import os
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

_CUR = {"file": None}
_CNT: dict[str, Counter] = defaultdict(Counter)
_DUR: Counter = Counter()
_orig = subprocess.Popen.__init__


def _kind(args) -> str:
    try:
        a = args if isinstance(args, (list, tuple)) else str(args).split()
        exe = Path(str(a[0])).name.lower()
        if exe.startswith("git"):
            rest, i = [str(x) for x in a[1:]], 0
            while i < len(rest) and rest[i].startswith("-"):
                i += 2 if rest[i] in ("-C", "-c") else 1
            return "git " + (rest[i][:20] if i < len(rest) else "?")
        return exe.replace(".exe", "")
    except Exception:
        return "?"


def _wrapped(self, args, *a, **k):
    f = _CUR["file"]
    if f:
        _CNT[f][_kind(args)] += 1
    return _orig(self, args, *a, **k)


def pytest_configure(config):
    subprocess.Popen.__init__ = _wrapped


def pytest_runtest_logstart(nodeid, location):
    _CUR["file"] = nodeid.split("::")[0]


def pytest_runtest_logreport(report):
    if report.when in ("setup", "call", "teardown"):
        _DUR[report.nodeid.split("::")[0]] += report.duration


def pytest_unconfigure(config):
    subprocess.Popen.__init__ = _orig
    out = os.environ.get("SPAWNCOUNT_OUT")
    if not out:
        return
    with open(out, "a", encoding="utf-8") as fh:
        for f in set(_CNT) | set(_DUR):
            fh.write(json.dumps({"file": f, "sec": round(_DUR[f], 2), "spawn": dict(_CNT[f])}, ensure_ascii=False) + "\n")
