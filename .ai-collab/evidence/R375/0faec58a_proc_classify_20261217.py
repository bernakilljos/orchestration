"""0faec58a: 현재 프로세스의 정상/중복 후보/고아 구분 (읽기 전용 1회 · 명령줄 원문은 출력하지 않음)."""
import hashlib, time
from collections import Counter, defaultdict
import psutil
NAMES = {"claude.exe", "node.exe", "python.exe", "pythonw.exe", "bash.exe", "code.exe", "powershell.exe", "git.exe", "cmd.exe"}
t = time.perf_counter(); P = {}; denied = 0
for p in psutil.process_iter():
    try:
        with p.oneshot():
            P[p.pid] = (p.name().lower(), p.ppid(), p.create_time(), tuple(p.cmdline()))
    except psutil.AccessDenied:
        denied += 1
    except psutil.NoSuchProcess:
        pass
T = {k: v for k, v in P.items() if v[0] in NAMES}
orphan = {}
for pid, (n, pp, c, cl) in T.items():
    par = P.get(pp)
    if par is None and psutil.pid_exists(pp): continue            # 부모 조회 거부 = 미상 (아래 unknown)
    if par is None or par[2] > c: orphan[pid] = "부모 없음" if par is None else "부모 PID 재사용"
unknown = [pid for pid, v in T.items() if v[1] not in P and psutil.pid_exists(v[1])]
g = defaultdict(list)
for pid, (n, pp, c, cl) in T.items():
    if cl and n != "code.exe": g[(n, pp, hashlib.sha256("\0".join(cl).encode("utf-8", "replace")).hexdigest()[:10])].append(pid)
dup = {k: v for k, v in g.items() if len(v) > 1}
print("전체", len(P), "대상", len(T), "조회 거부", denied, "측정초", round(time.perf_counter() - t, 2))
print("대상 이름별", dict(Counter(v[0] for v in T.values())))
print("고아", len(orphan), dict(Counter((T[p][0], w) for p, w in orphan.items())))
print("고아 수명(분)", sorted((T[p][0], round((time.time() - T[p][2]) / 60)) for p in orphan))
print("부모 미상", len(unknown))
print("중복 후보(같은 부모·같은 명령줄)", [(k[0], len(v)) for k, v in dup.items()])
dupset = {p for v in dup.values() for p in v}
print("정상", len(set(T) - set(orphan) - dupset - set(unknown)))
