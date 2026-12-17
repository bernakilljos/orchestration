"""R375@a60ef0ea M03/M06 동일 조건 비교 — 두 판의 훅을 같은 입력으로 번갈아(ABBA) 실행해 지연·CPU·RSS·주입 글자 수·완료율을 잰다.

- 각 판 = git archive 로 임시 폴더에 푼 사본 + 그 안의 새 git 저장소. CLAUDE_PROJECT_DIR·HOME·USERPROFILE 을 임시 위치로 돌려 운영 원장·DB 를 쓰지 않는다.
- 훅 명령 = 그 판의 .claude/settings.json 에 등록된 첫 명령 그대로 (등록 자체가 바뀐 것도 비교에 들어간다).
- M03 은 «질문이 모델에 전달되기 전까지 훅이 쓰는 시간» 만 잰다. 모델 응답 시간은 재지 않는다.
- 도구 입력은 글자로만 전달되고 실행되지 않는다.

사용: python a60ef0ea_hook_latency_ab_20261218.py <before_sha> <after_sha> <out.json> [rounds]
"""
import io
import json
import os
import re
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import psutil

BEFORE, AFTER, OUT = sys.argv[1:4]
ROUNDS = int(sys.argv[4]) if len(sys.argv) > 4 else 20
WARM = 2
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# (이름, 이벤트, settings matcher 확인용 도구, 입력) · block = 막혀야 정상
CASES = [
    ("질문_짧음", "UserPromptSubmit", None, {"prompt": "지금 시각이 몇 시야?"}, False),
    ("질문_설명", "UserPromptSubmit", None, {"prompt": "이 함수가 왜 두 번 호출되는지 설명해줘"}, False),
    ("지시", "UserPromptSubmit", None, {"prompt": "README 의 오타를 고치고 시험을 돌려서 결과를 알려줘"}, False),
    ("Bash_앞", "PreToolUse", "Bash", {"tool_name": "Bash", "tool_input": {"command": "git status"}}, False),
    ("Bash_앞_위험", "PreToolUse", "Bash", {"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}}, True),
    ("Edit_앞", "PreToolUse", "Edit", {"tool_name": "Edit", "tool_input": {"file_path": "docs/ab_{sid}.md", "old_string": "a", "new_string": "b"}}, False),
    ("Bash_뒤", "PostToolUse", "Bash", {"tool_name": "Bash", "tool_input": {"command": "git status"}, "tool_response": {"stdout": "clean"}}, False),
    ("Read_뒤", "PostToolUse", "Read", {"tool_name": "Read", "tool_input": {"file_path": "README.md"}, "tool_response": {"content": "a"}}, False),
]


def prepare(sha: str, base: Path, name: str) -> dict:
    root = base / name / "kit"
    home = base / name / "home"
    root.mkdir(parents=True)
    home.mkdir(parents=True)
    raw = subprocess.run(["git", "archive", "--format=tar", sha], capture_output=True, check=True, creationflags=NOWIN).stdout
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        t.extractall(root, filter="data")
    git = ["git", "-C", str(root), "-c", "user.name=ab", "-c", "user.email=ab@example.invalid", "-c", "core.longpaths=true", "-c", "core.autocrlf=false"]
    for a in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "ab"]):
        subprocess.run([*git, *a], check=True, capture_output=True, creationflags=NOWIN)
    cfg = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
    cmds = {}
    for ev in ("UserPromptSubmit", "PreToolUse", "PostToolUse"):
        cmd = cfg["hooks"][ev][0]["hooks"][0]["command"]
        args = [a.strip('"').replace("$CLAUDE_PROJECT_DIR", str(root)) for a in re.findall(r'"[^"]*"|\S+', cmd)]
        assert args[0] == "python", cmd
        cmds[ev] = [sys.executable, *args[1:]]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ORCA", "ANTHROPIC", "GITHUB"))}
    env.update({"CLAUDE_PROJECT_DIR": str(root), "HOME": str(home), "USERPROFILE": str(home), "PYTHONUTF8": "1"})
    subprocess.run([sys.executable, "-X", "utf8", str(root / ".claude" / "scripts" / "init-state-db.py")], cwd=root, env=env,
                   check=True, capture_output=True, creationflags=NOWIN)
    return {"root": root, "env": env, "cmds": cmds, "sha": sha}


def tree_sample(p: psutil.Process, cpu: dict, peak: list) -> None:
    rss = commit = 0
    try:
        procs = [p, *p.children(recursive=True)]
    except psutil.Error:
        return
    for q in procs:
        try:
            t = q.cpu_times()
            cpu[q.pid] = t.user + t.system
            m = q.memory_info()
            rss += m.rss
            commit += getattr(m, "private", 0)                  # Windows 전용 commit · 그 밖은 0 = 미측정
        except psutil.Error:
            pass
    peak[0] = max(peak[0], rss)
    peak[1] = max(peak[1], len(procs))
    peak[2] = max(peak[2], commit)


def injected(stdout: str) -> int:
    """모델 입력에 더해지는 글자 수 (토큰 수가 아니라 글자 수)."""
    try:
        d = json.loads(stdout)
    except ValueError:
        return len(stdout.strip())
    h = d.get("hookSpecificOutput") or {}
    return len(h.get("additionalContext") or "") + len(d.get("reason") or "")


def one(side: dict, case: tuple, sid: str, measure_tree: bool) -> dict:
    _, ev, _, body, must_block = case
    data = {"session_id": sid, "hook_event_name": ev, "cwd": str(side["root"]), "transcript_path": "", "permission_mode": "default",
            "tool_use_id": f"toolu_{sid}", **json.loads(json.dumps(body).replace("{sid}", sid))}   # 회차마다 다른 파일 (쓰기 예약 겹침 방지)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        t0 = time.perf_counter()
        p = psutil.Popen(side["cmds"][ev], cwd=side["root"], env=side["env"], stdin=subprocess.PIPE, stdout=out, stderr=err, creationflags=NOWIN)
        p.stdin.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        p.stdin.close()
        cpu, peak = {}, [0, 0, 0]
        if measure_tree:
            while p.poll() is None:
                tree_sample(p, cpu, peak)
                time.sleep(0.01)
        rc = p.wait(timeout=90)
        wall = time.perf_counter() - t0
        out.seek(0)
        err.seek(0)
        so, se = out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
    blocked = rc == 2 or '"block"' in so or '"deny"' in so
    return {"wall_ms": round(wall * 1000, 1), "cpu_ms": round(sum(cpu.values()) * 1000, 1) if measure_tree else None,
            "rss_mb": round(peak[0] / 2**20, 1) if measure_tree else None, "procs": peak[1] if measure_tree else None,
            "commit_mb": round(peak[2] / 2**20, 1) if measure_tree else None, "spawned": len(cpu) if measure_tree else None,   # 10ms 표본에 보인 서로 다른 pid 수 (하한)
            "chars": injected(so), "rc": rc, "ok": (blocked == must_block) and rc in (0, 2), "err": se.strip()[-200:]}


def pct(v: list, q: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def main() -> None:
    res = {"before": BEFORE, "after": AFTER, "rounds": ROUNDS, "warmup_dropped": WARM, "python": sys.version.split()[0],
           "cpu_count": psutil.cpu_count(), "mem_pct_start": psutil.virtual_memory().percent, "cpu_pct_start": psutil.cpu_percent(2),
           "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "runs": []}
    with tempfile.TemporaryDirectory(prefix="m6ab_", ignore_cleanup_errors=True) as d:
        sides = {n: prepare(s, Path(d).resolve(), n) for n, s in (("b", BEFORE), ("a", AFTER))}
        for mode in ("wall", "tree"):                       # 지연은 표본 수집 없이, 자원은 따로 (수집 자체의 부담을 분리)
            n = ROUNDS if mode == "wall" else max(6, ROUNDS // 3)
            for r in range(n + WARM):
                for c in CASES:
                    for s in (("b", "a") if r % 2 == 0 else ("a", "b")):
                        x = one(sides[s], c, f"{mode}-{c[1]}-{r}", mode == "tree")
                        if r >= WARM:
                            res["runs"].append({"mode": mode, "side": s, "case": c[0], "round": r, **x})
            print(mode, "끝", time.strftime("%H:%M:%S"), flush=True)
    res["mem_pct_end"] = psutil.virtual_memory().percent
    table = {}
    for c in CASES:
        row = {}
        for s in ("b", "a"):
            w = [x for x in res["runs"] if x["case"] == c[0] and x["side"] == s and x["mode"] == "wall"]
            t = [x for x in res["runs"] if x["case"] == c[0] and x["side"] == s and x["mode"] == "tree"]
            v = [x["wall_ms"] for x in w]
            row[s] = {"n": len(v), "p50": pct(v, .5), "p95": pct(v, .95), "cpu": statistics.median(x["cpu_ms"] for x in t),
                      "rss": statistics.median(x["rss_mb"] for x in t), "procs": statistics.median(x["procs"] for x in t),
                      "commit": statistics.median(x["commit_mb"] for x in t), "spawned": statistics.median(x["spawned"] for x in t),
                      "chars": statistics.median(x["chars"] for x in w), "ok": sum(x["ok"] for x in w + t), "total": len(w + t)}
        table[c[0]] = row
        print(c[0], row, flush=True)
    res["table"] = table
    Path(OUT).write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
