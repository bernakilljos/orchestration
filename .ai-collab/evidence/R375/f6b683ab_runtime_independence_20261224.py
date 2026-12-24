"""R375@f6b683ab 2단계 — 하한 파일 실행 독립성 입증 (정적 판정 f6b683ab_floor_independence_20261224.json 후속).

실행: 각 파일 단독 · 쌍(앞뒤 순서 둘 다) · 전체 정순/역순 — 시험 결과(통과/실패 이름 집합)가 조합에 따라 달라지면 독립 아님.
게이트(gate-isolated) 가 돌지 않을 때만 실행 (일꾼 경합 방지) · 시간 제한 넉넉하게 (memory: 7200초).
출력: 같은 폴더 f6b683ab_runtime_independence_20261224.json (끝나면 덮어씀) · 실행마다 .runs.jsonl 에 한 줄씩 보존 (12-25 · 같은 코드 지문이면 이어서)
"""
from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
TESTS = KIT / ".claude" / "scripts" / "tests"
OUT = Path(__file__).with_suffix(".json")
FLOOR = Path(__file__).with_name("f6b683ab_floor_independence_20261224.json")
TIMEOUT = 7200


def _gate_running() -> bool:
    """도는 게이트 = lib/contract_tests._gate_in_flight 와 같은 기준 (주인 pid 살아 있음 · pid 재사용 아님 · 3시간 이내 ·
    그 트리 결과 파일 아직 없음). 표식 파일만 있고 주인이 죽은 찌꺼기는 도는 게이트가 아님 (12-24 실측: 표식 18 중 살아 있는 것 1).
    판정 불가(psutil 없음) = 도는 중으로 봄 (측정을 오염시키지 않는 쪽)."""
    try:
        import psutil
    except ImportError:
        return True
    st, now = KIT / ".claude" / "state", time.time()
    for f in st.glob("gate-isolated*.running.json"):
        try:
            info = json.loads(f.read_text(encoding="utf-8"))
            tree, pid, started = str(info.get("tree") or ""), int(info.get("pid") or 0), float(info.get("started") or 0)
            if not tree or not pid or now - started > 3 * 3600 or not psutil.pid_exists(pid):
                continue
            if psutil.Process(pid).create_time() > started + 5:
                continue
            res = st / f"regression-gate.{tree[:12]}.json"
            if res.is_file() and res.stat().st_mtime >= started:
                continue
            return True
        except (OSError, ValueError, TypeError, psutil.Error):
            continue
    return False


PART = Path(__file__).with_suffix(".runs.jsonl")


def _code_key() -> str:
    """재사용 조건 = 같은 시험 코드 (HEAD 커밋 + 스테이징 트리) — 코드가 바뀌면 앞 실행은 버리고 새로."""
    def g(*a):
        try:
            return subprocess.run(["git", *a], cwd=str(KIT), capture_output=True, text=True, timeout=60).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return g("rev-parse", "HEAD")[:12] + ":" + g("write-tree")[:12]


def _load_done(key: str) -> dict:
    """앞서 끝난 실행(같은 코드 지문) — 끊긴 마지막 줄·다른 지문 줄은 무시."""
    done = {}
    if PART.is_file():
        for ln in PART.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.pop("key", None) == key:
                done[tuple(r["files"])] = r
    return done


def _run(files: list[str]) -> dict:
    t0 = time.time()
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", *[str(TESTS / f) for f in files]]
    env = {k: v for k, v in os.environ.items() if k != "ORCHESTRATION_ROOT"}
    p = subprocess.run(cmd, cwd=str(KIT), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=TIMEOUT, env=env)
    out = p.stdout + p.stderr
    passed = sorted(set(re.findall(r"^PASSED (\S+)", out, re.M)))
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) (\S+)", out, re.M)))
    return {"files": files, "rc": p.returncode, "sec": round(time.time() - t0, 1),
            "passed": len(passed), "failed": failed, "_passed_ids": passed}


def main() -> int:
    if _gate_running() and "--force" not in sys.argv:
        print("[중단] 격리 게이트 실행 중 (gate-isolated*.running.json) — 끝난 뒤 실행")
        return 2
    files = [f for f in json.loads(FLOOR.read_text(encoding="utf-8")) if (TESTS / f).is_file()]
    if len(files) < 2:
        print("[중단] 대상 파일 %d개 (2개 미만 · 측정 불가)" % len(files))
        return 2
    plan = [[f] for f in files] + [[a, b] for a, b in itertools.permutations(files, 2)] + [files, list(reversed(files))]
    # 12-25 실측 결함: 결과를 끝에 한 번만 저장해 게이트와 겹쳐 멈추자 몇 시간 실행분 소실 · 게이트 검사를 시작 때만 해 뒤에 시작한
    #   게이트와 겹침 → 실행 하나마다 줄 단위 append (같은 시험 코드 지문일 때만 재사용) · 실행 하나 시작 전마다 게이트 검사
    key = _code_key()
    done = _load_done(key)
    runs = []
    for combo in plan:
        hit = done.get(tuple(combo))
        if hit is not None:
            runs.append(hit)
            continue
        if _gate_running() and "--force" not in sys.argv:
            print("[중단] 실행 도중 격리 게이트 시작됨 — 끝난 실행 %d/%d 는 %s 에 보존 · 게이트 뒤 다시 실행하면 이어서" % (len(runs), len(plan), PART.name))
            return 3
        r = _run(combo)
        with open(PART, "a", encoding="utf-8") as fh:   # 한 줄 = 한 번 write (끊겨도 앞 줄은 온전)
            fh.write(json.dumps({"key": key, **r}, ensure_ascii=False) + "\n")
        runs.append(r)
    # 판정: 시험 하나(nodeid)의 결과가 실행 조합마다 같은가
    verdict: dict[str, set] = {}
    for r in runs:
        for nid in r["_passed_ids"]:
            verdict.setdefault(nid, set()).add("pass")
        for nid in r["failed"]:
            verdict.setdefault(nid, set()).add("fail")
    unstable = sorted(n for n, s in verdict.items() if len(s) > 1)
    always_fail = sorted(n for n, s in verdict.items() if s == {"fail"})
    for r in runs:
        r.pop("_passed_ids")
    res = {"measured_at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": files, "runs": len(runs),
           "nodeids": len(verdict), "order_dependent": unstable, "always_fail": always_fail,
           "independent": not unstable, "detail": runs}
    tmp = OUT.with_name(OUT.name + ".%d.part" % os.getpid())     # 임시 이름 → 이름 바꾸기 (반쯤 쓴 결과 남기지 않음)
    try:
        tmp.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, OUT)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    print("[결과] 실행 %d · 시험 %d · 조합 따라 결과 바뀜 %d · 늘 실패 %d → %s"
          % (len(runs), len(verdict), len(unstable), len(always_fail), "독립" if not unstable else "독립 아님"))
    return 0 if not unstable else 1


if __name__ == "__main__":
    sys.exit(main())
