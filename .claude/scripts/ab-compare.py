#!/usr/bin/env python
"""ab-compare.py — 같은 조건 A/B 성능 비교 (R375 개선 29 · 2026-12-01).

종전: 회차마다 scratchpad 임시 스크립트로 판별 2회씩만 재서 «차이 없음/있음» 을 단정했다 (표본 부족 · 재사용 불가).
이 도구:
  - 두 git 판(rev)을 격리 폴더로 추출(git archive · 작업 트리 불변)하거나 기존 폴더 두 개를 그대로 비교
  - ABBA 순서로 번갈아 실행 (시간대 추세·앞 회차 잔여 부하를 양쪽에 고르게)
  - 회차 결과를 끝날 때마다 jsonl 에 append (D16 · 중간에 끊겨도 보존 · 같은 --raw 로 다시 돌리면 표본이 늘어남)
  - 프로세스 트리 CPU(사용자+커널 · 자식 포함) · 트리 최대 RSS · 시스템 메모리 % — 시스템 전체 CPU 는 비교 근거로 쓰지 않음
  - 메모리 ≥ AB_MEM_WAIT_PCT(기본 80 · STD-MEMORY-001) 이면 시작 전 대기 (상한 후 «대기 초과» 기록 · 결과 꾸미지 않음)
  - 요약: 판별 n·중앙값·p95 · 중앙값 차이(B−A)의 부트스트랩 95% 구간 · 0 을 포함하면 «잡음 범위», 아니면 «차이 있음»
  - 결과가 실패(rc≠0)한 회차는 시간 비교에서 제외하고 개수만 보고

사용:
  python ab-compare.py --rev-a b950ca6f --rev-b HEAD --cmd "python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_x.py" --rounds 4 --raw ab.jsonl
  python ab-compare.py --dir-a <폴더A> --dir-b <폴더B> --cmd "..." --rounds 3 --raw ab.jsonl
  python ab-compare.py --summary ab.jsonl          (실행 없이 원자료 요약만)
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import shlex
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

_PATHS = (".claude/scripts", ".claude/hooks", "plugins")


def _env_float(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, ""))
        return v if v > 0 else default
    except ValueError:
        return default


def extract(repo: Path, rev: str, dest: Path, paths=_PATHS) -> Path:
    """git archive 로 rev 의 지정 경로를 dest 에 풀기 (이미 있으면 재사용 · 저장소 작업 트리 불변)."""
    if (dest / ".ab-rev").is_file() and (dest / ".ab-rev").read_text(encoding="utf-8").strip() == rev:
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    have = [p for p in paths if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", "%s:%s" % (rev, p)],
                                                capture_output=True).returncode == 0]
    data = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", rev, *have],
                          capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        tf.extractall(dest, filter="data")
    (dest / ".ab-rev").write_text(rev, encoding="utf-8")
    return dest


def _mem_pct():
    try:
        import psutil
        return psutil.virtual_memory().percent
    except Exception:  # noqa: BLE001 — psutil 없으면 미측정
        return None


def wait_memory(limit_pct: float, max_wait: float, poll: float = 15.0) -> dict:
    t0 = time.time()
    while True:
        m = _mem_pct()
        if m is None or m < limit_pct:
            return {"mem_wait_sec": round(time.time() - t0, 1), "mem_start_pct": m}
        if time.time() - t0 >= max_wait:
            return {"mem_wait_sec": round(time.time() - t0, 1), "mem_start_pct": m, "mem_wait_exceeded": True}
        time.sleep(poll)


def run_once(cmd: list, cwd: Path, timeout: float, poll: float = 0.5, stdin_bytes: bytes | None = None) -> dict:
    """명령 1회 — wall · 트리 CPU(마지막으로 본 PID 별 누적값 합) · 트리 최대 RSS · rc.
    62차: stdin_bytes 를 주면 표준 입력으로 넘김 (상태줄·pre 같은 stdin 작업도 같은 트리 CPU·RSS 계측)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "CLAUDE_PROJECT_DIR": str(cwd)}
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.PIPE if stdin_bytes is not None else None,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if stdin_bytes is not None:
        def _feed():
            try:
                p.stdin.write(stdin_bytes)
                p.stdin.close()
            except OSError:
                pass
        import threading as _thr
        _thr.Thread(target=_feed, daemon=True).start()
    cpu, peak, timed_out = {}, 0, False
    try:
        import psutil
        root = psutil.Process(p.pid)
    except Exception:  # noqa: BLE001
        root = None
    out_chunks = []
    import threading
    th = threading.Thread(target=lambda: out_chunks.append(p.stdout.read()), daemon=True)
    th.start()
    while p.poll() is None:
        if time.time() - t0 > timeout:
            timed_out = True
            try:
                import psutil
                for c in psutil.Process(p.pid).children(recursive=True):
                    c.kill()
            except Exception:  # noqa: BLE001
                pass
            p.kill()
            break
        if root is not None:
            try:
                procs = [root] + root.children(recursive=True)
                rss = 0
                for q in procs:
                    try:
                        ct = q.cpu_times()
                        cpu[q.pid] = ct.user + ct.system
                        rss += q.memory_info().rss
                    except Exception:  # noqa: BLE001 — 사라진 자식은 마지막 값 유지
                        pass
                peak = max(peak, rss)
            except Exception:  # noqa: BLE001
                pass
        try:
            p.wait(timeout=poll)      # 끝나면 즉시 깨어남 (sleep 이면 wall 이 poll 단위로 뭉개짐 · 실측 0.05초·0.3초 둘 다 0.5초)
        except subprocess.TimeoutExpired:
            pass
    p.wait()
    th.join(timeout=5)
    text = (out_chunks[0] if out_chunks else b"").decode("utf-8", "replace").strip()
    return {"wall": round(time.time() - t0, 2), "tree_cpu_sec": round(sum(cpu.values()), 2) if root else None,
            "peak_tree_rss_mb": round(peak / 2 ** 20) if root else None, "rc": None if timed_out else p.returncode,
            "timed_out": timed_out, "tail": text.splitlines()[-1][:200] if text else ""}


def abba(rounds: int) -> list:
    """ABBA 순서 — rounds 회 = 판별 rounds 회 (짝수 라운드는 AB, 홀수는 BA)."""
    seq = []
    for i in range(rounds):
        seq += [("A", i), ("B", i)] if i % 2 == 0 else [("B", i), ("A", i)]
    return seq


def _pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def bootstrap_median_diff(a, b, iters=4000, seed=7):
    """중앙값 차이(B−A)의 부트스트랩 95% 구간 — 표본이 작아도 정규분포 가정 없음 (각 2개 이상 필요)."""
    if len(a) < 2 or len(b) < 2:
        return None
    rnd = random.Random(seed)
    ds = sorted(statistics.median(rnd.choices(b, k=len(b))) - statistics.median(rnd.choices(a, k=len(a))) for _ in range(iters))
    return [round(ds[int(0.025 * iters)], 3), round(ds[int(0.975 * iters) - 1], 3)]


def summarize(rows: list, metric: str = "wall") -> dict:
    out = {"metric": metric}
    ok = {"A": [], "B": []}
    failed = {"A": 0, "B": 0}
    for r in rows:
        v = r.get("v")
        if v not in ok:
            continue
        if r.get("rc") != 0 or r.get(metric) is None or r.get("mem_wait_exceeded"):
            failed[v] += 1
            continue
        ok[v].append(float(r[metric]))
    for v in ("A", "B"):
        xs = ok[v]
        out[v] = {"n": len(xs), "failed": failed[v], "median": round(statistics.median(xs), 3) if xs else None,
                  "p95": round(_pct(xs, 0.95), 3) if xs else None, "min": min(xs) if xs else None, "max": max(xs) if xs else None}
    ci = bootstrap_median_diff(ok["A"], ok["B"])
    out["median_diff_b_minus_a"] = (round(out["B"]["median"] - out["A"]["median"], 3)
                                    if out["A"]["median"] is not None and out["B"]["median"] is not None else None)
    out["ci95"] = ci
    if ci is None:
        out["verdict"] = "표본 부족 (판별 성공 2회 이상 필요) — UNKNOWN"
    elif ci[0] <= 0 <= ci[1]:
        out["verdict"] = "잡음 범위 (95% 구간이 0 포함)"
    else:
        out["verdict"] = "B 가 느림" if ci[0] > 0 else "B 가 빠름"
    return out


def load_raw(path: Path) -> list:
    rows = []
    if path.is_file():
        for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue        # 끊긴 마지막 줄 등은 건너뜀
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="같은 조건 A/B 성능 비교 (ABBA · 원자료 append · 부트스트랩 구간)")
    ap.add_argument("--rev-a")
    ap.add_argument("--rev-b")
    ap.add_argument("--dir-a")
    ap.add_argument("--dir-b")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--cmd", help="두 폴더에서 같은 명령 (폴더가 cwd)")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--raw", default="", help="회차 원자료 jsonl (append · 같은 파일로 다시 돌리면 표본 확대)")
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("--cooldown", type=float, default=_env_float("AB_COOLDOWN_SEC", 30))
    ap.add_argument("--summary", default="", help="실행 없이 jsonl 요약")
    ap.add_argument("--metric", default="wall", choices=["wall", "tree_cpu_sec", "peak_tree_rss_mb"])
    a = ap.parse_args(argv)
    if a.summary:
        rows = load_raw(Path(a.summary))
        print(json.dumps({m: summarize(rows, m) for m in ("wall", "tree_cpu_sec", "peak_tree_rss_mb")},
                         ensure_ascii=False, indent=1))
        return 0
    if not a.cmd or a.rounds < 1:
        print(json.dumps({"ok": False, "why": "--cmd 와 --rounds(1 이상) 필요"}, ensure_ascii=False))
        return 2
    repo = Path(a.repo).resolve()
    work = Path(tempfile.gettempdir()) / "ab-compare"
    if a.dir_a and a.dir_b:
        dirs = {"A": Path(a.dir_a), "B": Path(a.dir_b)}
        labels = {"A": str(dirs["A"]), "B": str(dirs["B"])}
    elif a.rev_a and a.rev_b:
        revs = {}
        for v, r in (("A", a.rev_a), ("B", a.rev_b)):
            revs[v] = subprocess.run(["git", "-C", str(repo), "rev-parse", r], capture_output=True, text=True,
                                     check=True).stdout.strip()
        dirs = {v: extract(repo, revs[v], work / revs[v][:12]) for v in ("A", "B")}
        labels = revs
    else:
        print(json.dumps({"ok": False, "why": "--rev-a/--rev-b 또는 --dir-a/--dir-b 필요"}, ensure_ascii=False))
        return 2
    raw = Path(a.raw) if a.raw else work / ("ab-%d.jsonl" % int(time.time()))
    raw.parent.mkdir(parents=True, exist_ok=True)
    cmd = shlex.split(a.cmd.replace("\\", "/") if os.name == "nt" else a.cmd)   # Windows 경로 역슬래시는 / 로 (posix 분리 시 소실 방지)
    prior = load_raw(raw)
    base_round = 1 + max([r.get("i", -1) for r in prior if r.get("cmd") == a.cmd] or [-1])
    mem_limit = _env_float("AB_MEM_WAIT_PCT", 80)
    for v, i in abba(a.rounds):
        mw = wait_memory(mem_limit, max_wait=_env_float("AB_MEM_MAX_WAIT_SEC", 900))
        r = {"v": v, "i": base_round + i, "label": labels[v], "cmd": a.cmd, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **mw}
        if not mw.get("mem_wait_exceeded"):
            r.update(run_once(cmd, dirs[v], a.timeout))
        r["mem_end_pct"] = _mem_pct()
        with raw.open("a", encoding="utf-8") as f:       # 회차마다 즉시 보존
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(json.dumps(r, ensure_ascii=False), flush=True)
        time.sleep(a.cooldown)
    rows = [r for r in load_raw(raw) if r.get("cmd") == a.cmd]
    res = {"raw": str(raw), "rows": len(rows), "wall": summarize(rows, "wall"), "tree_cpu_sec": summarize(rows, "tree_cpu_sec"),
           "peak_tree_rss_mb": summarize(rows, "peak_tree_rss_mb")}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
