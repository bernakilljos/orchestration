# -*- coding: utf-8 -*-
"""R824 1068c8be t08 Content-addressable storage — 읽기 전용(신규 저장 엔진 없음 · git 객체 쓰기 없음).
호출부: ai-collab-report.py:68-147 ai-collab-gitcache.json(blob id 키) · contract_tests.py:327·588 git hash-object --stdin-paths ·
worker_git.py:60 경로마다 git hash-object · independent_verifier.py:1164 sha256[:16].
측정: ① 증거·게이트 결과 파일 간 중복(sha256) ② git hash-object(프로세스) vs 파이썬 sha1("blob N\\0"+본문) 동등성·시간 ③ blob 캐시 적중 시 절감."""
import glob, hashlib, json, os, statistics, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
print("부하 시작:", load())
for label, pat in (("증거 .ai-collab/evidence/**", str(ROOT / ".ai-collab/evidence/**/*")), ("게이트 결과 .claude/state/regression-gate*.json", str(ROOT / ".claude/state/regression-gate*.json"))):
    seen, tot, dup_b, dup_n, n = {}, 0, 0, 0, 0
    for p in glob.glob(pat, recursive=True):
        if not os.path.isfile(p): continue
        b = Path(p).read_bytes(); h = hashlib.sha256(b).digest(); n += 1; tot += len(b)
        if h in seen: dup_n += 1; dup_b += len(b)
        else: seen[h] = p
    print(f"① {label}: 파일 {n}개 · {tot/2**20:.1f}MiB · 내용 중복 {dup_n}개 · {dup_b/2**20:.2f}MiB ({dup_b/tot*100 if tot else 0:.1f}%)")
# ② 추적 파일 표본 40개: git hash-object 와 파이썬 계산 비교
names = subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=off", "ls-files", "--", ".claude/scripts/lib", ".claude/rules", "setup/modules"],
                       capture_output=True, text=True, encoding="utf-8", env=env).stdout.splitlines()
names = [n for n in names if (ROOT / n).is_file()][:40]
def py_raw(n):
    b = (ROOT / n).read_bytes(); return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
def py_lf(n):                                      # .gitattributes «* text=auto eol=lf» 근사: 텍스트면 CRLF→LF
    b = (ROOT / n).read_bytes()
    if b"\0" not in b[:8000]: b = b.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
def git_batch():
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.quotepath=off", "hash-object", "--stdin-paths"], input="\n".join(names) + "\n",
                          capture_output=True, text=True, encoding="utf-8", env=env).stdout.split()
def git_each(k=8):
    return [subprocess.run(["git", "-C", str(ROOT), "hash-object", "--", n], capture_output=True, text=True, env=env).stdout.strip() for n in names[:k]]
ref = git_batch()
raw_eq = sum(py_raw(n) == r for n, r in zip(names, ref)); lf_eq = sum(py_lf(n) == r for n, r in zip(names, ref))
crlf = sum(b"\r\n" in (ROOT / n).read_bytes() for n in names)
print(f"② 표본 {len(names)}개 (CRLF 든 작업본 {crlf}개): 파이썬 raw sha1 일치 {raw_eq}/{len(names)} · CRLF→LF 근사 일치 {lf_eq}/{len(names)}")
res = {"git hash-object --stdin-paths 1회 (40개) [contract_tests 현행]": [], "git hash-object 경로마다 ×8 [worker_git 현행 꼴]": [], "파이썬 sha1 (40개 · 필터 근사)": []}
for rnd in range(5):
    for k in (list(res) if rnd % 2 == 0 else list(res)[::-1]):
        t = time.perf_counter()
        git_batch() if "stdin" in k else git_each() if "마다" in k else [py_lf(n) for n in names]
        res[k].append((time.perf_counter() - t) * 1000)
for k, v in res.items(): print(f"  {k}\t1회차 {v[0]:.1f}ms\t중앙 {statistics.median(v):.1f}ms\t최소~최대 {min(v):.1f}~{max(v):.1f}ms")
# ③ blob 키 캐시: 적재 비용 vs 항목 수 (적중 1건 = git 프로세스 1회 절감)
gc = ROOT / ".claude/state/ai-collab-gitcache.json"
ts = []
for _ in range(5):
    t = time.perf_counter(); d = json.loads(gc.read_text(encoding="utf-8")); ts.append((time.perf_counter() - t) * 1000)
print(f"③ ai-collab-gitcache.json {gc.stat().st_size/1024:.0f}KiB · 항목 " + " ".join(f"{k}={len(v)}" for k, v in d.items() if isinstance(v, dict)) + f" · 적재 중앙 {statistics.median(ts):.1f}ms")
one = []
for _ in range(5):
    t = time.perf_counter(); subprocess.run(["git", "-C", str(ROOT), "cat-file", "-t", "HEAD"], capture_output=True, env=env); one.append((time.perf_counter() - t) * 1000)
print(f"   git 프로세스 1회 중앙 {statistics.median(one):.0f}ms → 캐시 적중 1건이면 적재 비용 회수 (적재 {statistics.median(ts):.1f}ms < 1회 {statistics.median(one):.0f}ms)")
print("부하 끝:", load())
