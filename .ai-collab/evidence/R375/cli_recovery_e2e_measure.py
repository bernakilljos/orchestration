"""R375 P0-CLI-RECOVERY 실측: 실제 감시 프로세스(external-watchdog.py --sessions)를 격리 프로젝트에 띄우고
가짜 CLI(잠자는 python · 세션 파일·도구 중 기록) 를 종료 → 감지 시간 · 감시 프로세스 CPU/RSS · 기록 1건(중복 0) 측정.
사용: python -X utf8 cli_recovery_e2e_measure.py <kit 루트> <출력 json>"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
import psutil

kit, out = Path(sys.argv[1]), Path(sys.argv[2])
tmp = Path(tempfile.mkdtemp(prefix="clisent-"))
root, cfg = tmp / "proj", tmp / "cfg"
(root / ".claude" / "scripts" / "lib").mkdir(parents=True)
(root / ".claude" / "state").mkdir(parents=True)
for f in ("external-watchdog.py",):
    (root / ".claude" / "scripts" / f).write_bytes((kit / ".claude" / "scripts" / f).read_bytes())
for f in ("cli_sentinel.py", "proc_lock.py"):
    (root / ".claude" / "scripts" / "lib" / f).write_bytes((kit / ".claude" / "scripts" / "lib" / f).read_bytes())
(cfg / "sessions").mkdir(parents=True)
dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
sid = "e2e00000-0000-0000-0000-000000000000"
sys.path.insert(0, str(root / ".claude" / "scripts" / "lib"))
import proc_lock
(cfg / "sessions" / f"{dummy.pid}.json").write_text(json.dumps({"pid": dummy.pid, "sessionId": sid, "cwd": str(root),
    "procStart": proc_lock.proc_start(dummy.pid), "kind": "headless", "status": "busy"}), encoding="utf-8")
jl = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root)) / f"{sid}.jsonl"
jl.parent.mkdir(parents=True)
jl.write_text(json.dumps({"type": "user", "message": {"content": "x"}}) + "\n" +
              json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}) + "\n", encoding="utf-8")
env = dict(os.environ, ORCHESTRATION_ROOT=str(root), CLAUDE_CONFIG_DIR=str(cfg))
d = subprocess.Popen([sys.executable, "-X", "utf8", str(root / ".claude" / "scripts" / "external-watchdog.py"), "--sessions"],
                     env=env, creationflags=0x08000000)
dp = psutil.Process(d.pid)
st = root / ".claude" / "state" / "cli-sentinel.json"
t0 = time.time()
while time.time() - t0 < 30 and not (st.exists() and sid in st.read_text(encoding="utf-8")):
    time.sleep(0.2)
tracked_after = round(time.time() - t0, 2)
cpu, rss = [], []
dp.cpu_percent(None)
for _ in range(60):                       # 60초 평상시 감시 부하
    time.sleep(1)
    cpu.append(dp.cpu_percent(None) / psutil.cpu_count())
    rss.append(dp.memory_info().rss / 2**20)
dummy.kill(); dummy.wait()
(cfg / "sessions" / f"{dummy.pid}.json").unlink()
k = time.time()
crash = root / ".claude" / "state" / "cli-crashes.jsonl"
while time.time() - k < 60 and not crash.exists():
    time.sleep(0.1)
detect = round(time.time() - k, 2) if crash.exists() else None
time.sleep(25)                            # 같은 종료 재기록 여부 (중복 0)
lines = crash.read_text(encoding="utf-8").splitlines() if crash.exists() else []
d.kill(); d.wait()
res = {"tracked_within_sec": tracked_after, "detect_sec": detect, "crash_records": len(lines),
       "record": json.loads(lines[0]) if lines else None,
       "sentinel_cpu_avg_pct_of_machine": round(sum(cpu) / len(cpu), 3), "sentinel_cpu_max_pct": round(max(cpu), 3),
       "sentinel_rss_mb_max": round(max(rss), 1), "samples": len(cpu), "python": sys.version.split()[0]}
out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False))
