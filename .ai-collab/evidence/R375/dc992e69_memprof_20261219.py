import sys, time, subprocess, psutil, json
files = sys.argv[1:]
def commit():
    vm = psutil.virtual_memory(); sw = psutil.swap_memory(); return vm.percent, round((vm.total-vm.available)/2**30,2)
before_py = {p.pid for p in psutil.process_iter(['name']) if (p.info['name'] or '').lower().startswith('python')}
c0 = commit()
t0 = time.time()
p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "3", *files], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
samples = []
pp = psutil.Process(p.pid)
while p.poll() is None:
    try:
        procs = [pp] + pp.children(recursive=True)
        rss = 0; n = 0; git = 0
        for q in procs:
            try:
                rss += q.memory_info().rss; n += 1
                if (q.name() or '').lower().startswith('git'): git += 1
            except psutil.Error: pass
        samples.append((round(time.time()-t0,1), round(rss/2**20), n, git))
    except psutil.Error: pass
    time.sleep(1)
dur = time.time()-t0
peak = max(samples, key=lambda s: s[1]) if samples else None
c1 = commit()
time.sleep(30)
c2 = commit()
after_py = [pr for pr in psutil.process_iter(['name','ppid','create_time']) if (pr.info['name'] or '').lower().startswith('python') and pr.pid not in before_py and pr.info['create_time'] > t0]
orph = [{"pid": pr.pid, "ppid": pr.info['ppid']} for pr in after_py if pr.pid != psutil.Process().pid]
q = sorted(s[1] for s in samples)
print(json.dumps({"rc": p.returncode, "sec": round(dur), "samples": len(samples), "peak_mb": peak[1] if peak else None, "peak_at_s": peak[0] if peak else None,
  "peak_procs": max(s[2] for s in samples), "peak_git": max(s[3] for s in samples), "rss_p50_mb": q[len(q)//2], "rss_p95_mb": q[int(len(q)*.95)],
  "mem_pct_before": c0[0], "mem_pct_end": c1[0], "mem_pct_after30s": c2[0], "used_gb_before": c0[1], "used_gb_after30s": c2[1],
  "orphans_after30s": orph}, ensure_ascii=False))
