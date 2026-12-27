#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R375 ce4fcf09 «16GB 동일 작업량 비교» 실측 스크립트 (2026-12-27).

같은 시험 묶음(같은 nodeid 집합)을 일꾼 수만 바꿔 차례로 돌리고, 판마다 아래를 기록한다.
- 걸린 시간 · 결과(통과·실패 수) · 실행된 nodeid 집합 지문 (판끼리 같아야 비교가 유효)
- 0.5초마다 표본: 시스템 CPU% · 물리 메모리 사용% · commit(가상 메모리 합계) · pytest 프로세스 트리 RSS 합계
- 일꾼 수 결정 근거: 동적 판은 게이트와 같은 함수(independent_verifier._gate_workers)가 낸 값과 사유 원문

측정값을 못 얻은 칸은 0 이 아니라 "UNKNOWN" 으로 남긴다 (미측정 ≠ 정상).
사용:  python -X utf8 ce4fcf09_same_workload_20261227.py <결과 json 경로> [고정 일꾼 수 …]
       기본 고정 일꾼 = 0(직렬) 2 3 · 동적 판은 항상 추가.
다른 무거운 작업(게이트·pytest)이 돌 때 재면 비교가 무효이므로, 시작 전 부하를 함께 기록하고 기준 넘으면 중단한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
sys.path.insert(0, str(SCRIPTS / "lib"))

# 같은 작업량 = agent_registry 를 쓰는 계약 시험 묶음 (게이트 영향 단계에서 실제로 도는 파일들)
TEST_FILES = [
    "tests/test_7ef56c5b_real_kill_isolation_20261225.py", "tests/test_7ef56c5b_run_dag_upper_stop_20261219.py",
    "tests/test_7ef56c5b_wave_isolation_20261219.py", "tests/test_873b4541_resource_conflict_20261221.py",
    "tests/test_873b4541_resume_ops_20261221.py", "tests/test_873b4541_review_resume_20261221.py",
    "tests/test_a4ca50f0_git_index_alias_20261221.py", "tests/test_a4ca50f0_git_resource_unknown_20261223.py",
    "tests/test_b14ada78_server_db_resources_20261222.py", "tests/test_paths_no_direct_handling_20261224.py",
    "tests/test_phase12_self_heal_ops.py", "tests/test_phase17_ops_fixes.py",
    "tests/test_q03_frontmatter_comment_20261223.py", "tests/test_q03_manifest_real_20261223.py",
    "tests/test_q03_registry_roles_20261223.py", "tests/test_q03_rendered_md_20261223.py",
    "tests/test_q03_role_contract_20261223.py", "tests/test_q03_sdk_roles_20261223.py",
    "tests/test_q04_lifecycle_20261224.py", "tests/test_q04_sdk_contract_20261214.py",
    "tests/test_q04_toolchain_detect_20261224.py", "tests/test_r375j_memory_admission.py",
    "tests/test_r794_manifest_consumer_20261220.py", "tests/test_r795_spawn_least_privilege_20261220.py",
]
START_CPU_MAX = 25.0      # 시작 전 시스템 CPU% 가 이보다 높으면 비교 무효 → 중단 (다른 작업이 돎)


def _psutil():
    try:
        import psutil  # noqa: PLC0415
        return psutil
    except Exception:  # noqa: BLE001 — 없으면 표본 칸이 UNKNOWN
        return None


def _commit(ps):
    """Windows commit 근사 = 물리 사용 + 페이지 파일 사용 (psutil 이 commit charge 를 직접 주지 않음)."""
    try:
        vm, sw = ps.virtual_memory(), ps.swap_memory()
        return round((vm.used + sw.used) / 2**30, 2)
    except Exception:  # noqa: BLE001
        return "UNKNOWN"


def _tree_rss(ps, pid):
    try:
        p = ps.Process(pid)
        procs = [p] + p.children(recursive=True)
    except Exception:  # noqa: BLE001
        return "UNKNOWN"
    tot = 0
    for q in procs:
        try:
            tot += q.memory_info().rss
        except Exception:  # noqa: BLE001 — 끝난 자식은 건너뜀
            pass
    return round(tot / 2**20, 1)


def _sampler(ps, pid, out, stop):
    while not stop.is_set():
        row = {"t": round(time.monotonic(), 2)}
        if ps is None:
            row.update(cpu="UNKNOWN", mem_pct="UNKNOWN", commit_gb="UNKNOWN", tree_mb="UNKNOWN")
        else:
            try:
                row["cpu"] = ps.cpu_percent(interval=None)
            except Exception:  # noqa: BLE001
                row["cpu"] = "UNKNOWN"
            try:
                row["mem_pct"] = ps.virtual_memory().percent
            except Exception:  # noqa: BLE001
                row["mem_pct"] = "UNKNOWN"
            row["commit_gb"] = _commit(ps)
            row["tree_mb"] = _tree_rss(ps, pid)
        out.append(row)
        stop.wait(0.5)


def _peak(rows, key):
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return max(vals) if vals else "UNKNOWN"


def _mean(rows, key):
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return round(sum(vals) / len(vals), 1) if vals else "UNKNOWN"


def _dynamic_workers():
    try:
        import independent_verifier as iv  # noqa: PLC0415
        files = [str(SCRIPTS / f) for f in TEST_FILES]
        w = iv._gate_workers(SCRIPTS, files)
        try:
            why = iv._gate_workers_reason()
        except Exception as e:  # noqa: BLE001
            why = f"사유 조회 실패 UNKNOWN ({type(e).__name__})"
        return w, why
    except Exception as e:  # noqa: BLE001 — 동적 판 결정 실패 = UNKNOWN (조용히 다른 값으로 바꾸지 않음)
        return None, f"동적 일꾼 결정 실패 UNKNOWN ({type(e).__name__}: {e})"


def _run(workers, tag, ps):
    import tempfile  # noqa: PLC0415
    report = Path(tempfile.gettempdir()) / f"ce4fcf09_{tag}_{os.getpid()}"   # 저장소 밖 임시 파일
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rN",
           f"--junitxml={report}.xml", *TEST_FILES]
    if workers and workers > 1:
        cmd[6:6] = ["-n", str(workers), "--dist", "loadfile"]
    rows, stop = [], threading.Event()
    if ps is not None:
        try:
            ps.cpu_percent(interval=None)
        except Exception:  # noqa: BLE001
            pass
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=str(SCRIPTS), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    th = threading.Thread(target=_sampler, args=(ps, proc.pid, rows, stop), daemon=True)
    th.start()
    out, _ = proc.communicate()
    sec = round(time.monotonic() - t0, 2)
    stop.set()
    th.join(timeout=5)
    ids, outcome = [], {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    xml = Path(f"{report}.xml")
    try:
        import xml.etree.ElementTree as ET  # noqa: PLC0415
        for tc in ET.parse(xml).getroot().iter("testcase"):
            ids.append(f"{tc.get('classname')}::{tc.get('name')}")
            kinds = {c.tag for c in tc}
            k = "failed" if "failure" in kinds else "error" if "error" in kinds else "skipped" if "skipped" in kinds else "passed"
            outcome[k] += 1
    except Exception as e:  # noqa: BLE001
        outcome = f"결과 파일 읽기 실패 UNKNOWN ({type(e).__name__})"
    finally:
        try:
            xml.unlink()
        except OSError:
            pass
    return {
        "tag": tag, "workers": workers, "rc": proc.returncode, "sec": sec, "outcome": outcome,
        "nodeid_count": len(ids), "nodeid_sha": hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:16],
        "cpu_mean": _mean(rows, "cpu"), "cpu_peak": _peak(rows, "cpu"), "mem_pct_peak": _peak(rows, "mem_pct"),
        "commit_gb_peak": _peak(rows, "commit_gb"), "tree_mb_peak": _peak(rows, "tree_mb"), "samples": len(rows),
        "tail": out[-400:],
    }


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    dest = Path(argv[0])
    fixed = [int(x) for x in argv[1:]] or [0, 2, 3]
    ps = _psutil()
    pre = {"cpu_1s": "UNKNOWN", "mem_pct": "UNKNOWN", "commit_gb": "UNKNOWN", "total_gb": "UNKNOWN"}
    if ps is not None:
        pre = {"cpu_1s": ps.cpu_percent(interval=1.0), "mem_pct": ps.virtual_memory().percent,
               "commit_gb": _commit(ps), "total_gb": round(ps.virtual_memory().total / 2**30, 1),
               "logical_cpus": ps.cpu_count()}
        if pre["cpu_1s"] > START_CPU_MAX:
            print(f"시작 전 CPU {pre['cpu_1s']}% > {START_CPU_MAX}% — 다른 작업이 돌아 비교 무효 · 중단")
            return 3
    dyn, dyn_why = _dynamic_workers()
    runs = []
    for w in fixed:
        runs.append(_run(w, f"fixed{w}", ps))
    if dyn is not None:
        runs.append(_run(dyn, "dynamic", ps))
    shas = {r["nodeid_sha"] for r in runs}
    res = {"key": "R375@ce4fcf092c7f898a", "criterion": "16GB동일작업량비교", "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "before": pre, "dynamic_workers": dyn if dyn is not None else "UNKNOWN", "dynamic_reason": dyn_why,
           "same_nodeid_set": len(shas) == 1, "runs": runs}
    dest.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in runs:
        print(r["tag"], r["workers"], r["sec"], r["outcome"], r["cpu_mean"], r["mem_pct_peak"], r["tree_mb_peak"])
    print("같은 nodeid 집합:", res["same_nodeid_set"], "· 동적 일꾼:", res["dynamic_workers"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
