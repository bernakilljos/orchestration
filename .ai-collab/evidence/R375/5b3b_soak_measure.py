"""R375@5b3bc151 장시간 반복 측정 (격리 층) — 훅 진입점을 N회 반복하며 RSS 추세·핸들·자식 프로세스·큐 증가와 회수를 기록.

격리: 분리 worktree(git worktree add --detach) 에서 실행 → .claude/state·logs 는 빈 상태에서 시작하고 운영 저장소 상태를 건드리지 않는다.
운영 변경·권한 상승·설치 없음. 네트워크 사용 없음 (훅이 시도하는 원격 조회는 그대로 두되 측정 대상 아님).

사용: python 5b3b_soak_measure.py <worktree> <N> <out.jsonl>
"""
import json
import os
import statistics
import subprocess
import sys
import time

import psutil

WT, N, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3]
PY = sys.executable

ENTRIES = {
    "prompt-dispatch": ([PY, "-X", "utf8", os.path.join(WT, ".claude", "hooks", "prompt-dispatch.py")],
                        lambda i: {"session_id": "soak-5b3b-%04d" % (i // 10), "prompt": "측정용 질문 %d: 지금 상태는 어때?" % i,
                                   "cwd": WT, "hook_event_name": "UserPromptSubmit"}),
    "tool-dispatch-pre": ([PY, "-X", "utf8", os.path.join(WT, ".claude", "hooks", "tool-dispatch.py"), "pre"],
                          lambda i: {"session_id": "soak-5b3b", "tool_name": "Bash", "cwd": WT, "hook_event_name": "PreToolUse",
                                     "tool_input": {"command": "git status --short", "description": "soak"}}),
}


def tree_size(root):
    total = files = 0
    for base in (os.path.join(root, ".claude", "state"), os.path.join(root, ".claude", "logs")):
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                try:
                    total += os.path.getsize(os.path.join(dp, f))
                    files += 1
                except OSError:
                    pass
    return total, files


def run_once(cmd, payload, env):
    t0 = time.perf_counter()
    p = psutil.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=WT,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    seen_children = set()
    peak_rss = peak_priv = peak_handles = 0
    p.stdin.write(json.dumps(payload).encode()); p.stdin.close()
    while p.poll() is None:
        try:
            mi = p.memory_full_info()
            peak_rss = max(peak_rss, mi.rss); peak_priv = max(peak_priv, getattr(mi, "private", mi.uss))
            peak_handles = max(peak_handles, p.num_handles())
            for c in p.children(recursive=True):
                seen_children.add((c.pid, c.create_time()))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        time.sleep(0.02)
    p.stdout.read(); p.stderr.read()
    wall = (time.perf_counter() - t0) * 1000
    alive = []
    for pid, ct in seen_children:  # 부모 종료 뒤 남은 자식 (pid 재사용 방지: 생성 시각 대조)
        try:
            q = psutil.Process(pid)
            if q.create_time() == ct and q.is_running():
                alive.append(pid)
        except psutil.NoSuchProcess:
            pass
    return {"wall_ms": round(wall), "rc": p.returncode, "peak_rss_mb": round(peak_rss / 2**20, 1),
            "peak_private_mb": round(peak_priv / 2**20, 1), "peak_handles": peak_handles,
            "children_seen": len(seen_children), "children_alive_after_exit": alive}


def main():
    env = {**os.environ, "CLAUDE_PROJECT_DIR": WT, "PYTHONIOENCODING": "utf-8"}
    me = psutil.Process()
    rows = []
    with open(OUT, "w", encoding="utf-8") as fo:
        for name, (cmd, mk) in ENTRIES.items():
            for i in range(N):
                b0, f0 = tree_size(WT)
                r = run_once(cmd, mk(i), env)
                b1, f1 = tree_size(WT)
                r.update(entry=name, i=i, state_bytes_delta=b1 - b0, state_files=f1, measurer_rss_mb=round(me.memory_info().rss / 2**20, 1))
                rows.append(r); fo.write(json.dumps(r, ensure_ascii=False) + "\n"); fo.flush()
        # 회수 확인: 마지막 실행 30초 뒤에도 남은 자식이 있는가
        time.sleep(30)
        leftovers = []
        for r in rows:
            for pid in r["children_alive_after_exit"]:
                if psutil.pid_exists(pid):
                    leftovers.append(pid)
        summary = {"entry_summary": {}}
        for name in ENTRIES:
            rs = [r for r in rows if r["entry"] == name]
            k = max(1, len(rs) // 4)
            first, last = rs[:k], rs[-k:]
            ws = sorted(r["wall_ms"] for r in rs)
            summary["entry_summary"][name] = {
                "n": len(rs), "rc_nonzero": sum(1 for r in rs if r["rc"] not in (0, 2)),
                "wall_p50": statistics.median(ws), "wall_p95": ws[int(0.95 * (len(ws) - 1))], "wall_max": ws[-1],
                "peak_rss_first_q_mb": round(statistics.mean(r["peak_rss_mb"] for r in first), 1),
                "peak_rss_last_q_mb": round(statistics.mean(r["peak_rss_mb"] for r in last), 1),
                "peak_handles_first_q": round(statistics.mean(r["peak_handles"] for r in first), 1),
                "peak_handles_last_q": round(statistics.mean(r["peak_handles"] for r in last), 1),
                "children_seen_total": sum(r["children_seen"] for r in rs),
                "children_alive_right_after": sum(len(r["children_alive_after_exit"]) for r in rs),
                "state_bytes_growth_total": sum(r["state_bytes_delta"] for r in rs),
                "state_files_end": rs[-1]["state_files"],
            }
        summary["leftover_children_after_30s"] = sorted(set(leftovers))
        fo.write(json.dumps({"summary": summary}, ensure_ascii=False) + "\n")
        print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
