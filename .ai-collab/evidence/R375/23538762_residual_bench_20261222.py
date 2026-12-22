"""R375 23538762 복사 잔여 — symlink·권한 속성·실패 복구·메타데이터 (임시 폴더만 · 운영 파일 쓰기 0).
관리자/볼륨 변경 없음. symlink 생성 권한 없으면 그 사실만 기록."""
import os, shutil, stat, statistics, tempfile, time, psutil
def load(): return {"cpu": psutil.cpu_percent(0.5), "ram": psutil.virtual_memory().percent}
print("load_start", load())
tmp = tempfile.mkdtemp(prefix="r375_23538762_")
try:
    src = os.path.join(tmp, "src"); os.makedirs(src)
    fa = os.path.join(src, "a.txt"); open(fa, "w").write("hello")
    old = time.time() - 86400 * 30; os.utime(fa, (old, old))
    os.chmod(fa, stat.S_IREAD)  # 읽기 전용 속성
    res = {}
    for name, fn in [("copyfile", shutil.copyfile), ("copy", shutil.copy), ("copy2", shutil.copy2)]:
        d = os.path.join(tmp, "d_" + name + ".txt"); fn(fa, d)
        sd = os.stat(d); ss = os.stat(fa)
        res[name] = {"mtime_보존": abs(sd.st_mtime - ss.st_mtime) < 2, "읽기전용_보존": not (sd.st_mode & stat.S_IWRITE), "내용동일": open(d).read() == "hello"}
    for k, v in res.items(): print("메타데이터", k, v)
    # 3회 중앙: copytree copy2 vs copyfile (작은 트리 30파일)
    os.chmod(fa, stat.S_IWRITE | stat.S_IREAD)
    for i in range(30): open(os.path.join(src, f"f{i}.txt"), "w").write("x" * 1000)
    def tree(cf, n):
        d = os.path.join(tmp, f"t{n}"); a = time.perf_counter(); shutil.copytree(src, d, copy_function=cf); return (time.perf_counter() - a) * 1000
    for name, cf in [("copy2", shutil.copy2), ("copyfile", shutil.copyfile)]:
        xs = [tree(cf, f"{name}{i}") for i in range(5)]
        print(f"copytree {name} 31파일\t1회차 {xs[0]:.1f}ms\t중앙 {statistics.median(xs):.1f}ms\t최소~최대 {min(xs):.1f}~{max(xs):.1f}ms")
    # symlink
    link = os.path.join(src, "lnk.txt")
    try:
        os.symlink(fa, link)
        print("symlink 생성: 가능")
        d1 = os.path.join(tmp, "sym_follow"); shutil.copytree(src, d1, symlinks=False)
        d2 = os.path.join(tmp, "sym_keep"); shutil.copytree(src, d2, symlinks=True)
        print("symlinks=False -> 사본은 링크?", os.path.islink(os.path.join(d1, "lnk.txt")), "(내용 복사)")
        print("symlinks=True  -> 사본은 링크?", os.path.islink(os.path.join(d2, "lnk.txt")))
    except OSError as e:
        print("symlink 생성: 불가 ->", type(e).__name__, e)
    # 실패 복구: 대상 파일이 열려 있는 상태(원본 읽기 불가 파일 포함 copytree)
    bad = os.path.join(src, "missing_target_link.txt")
    try:
        os.symlink(os.path.join(tmp, "nonexistent"), bad)
        d3 = os.path.join(tmp, "fail_case")
        try: shutil.copytree(src, d3, symlinks=False)
        except shutil.Error as e: print("실패 사례: shutil.Error 집계 (나머지 파일은 복사됨):", len(e.args[0]), "건 · 부분 사본 존재:", os.path.isdir(d3), "파일수", len(os.listdir(d3)))
    except OSError as e:
        print("깨진 링크 생성 불가 ->", type(e).__name__)
    # 실패 복구2: 목적지 폴더가 이미 있음
    try: shutil.copytree(src, os.path.join(tmp, "tcopy20"))
    except FileExistsError as e: print("목적지 존재 시: FileExistsError (덮어쓰기 안 함)")
    # 실패 복구3: 목적지 파일이 읽기 전용이면 복사 실패 + 기존 내용 보존?
    dst = os.path.join(tmp, "ro_dst.txt"); open(dst, "w").write("ORIGINAL"); os.chmod(dst, stat.S_IREAD)
    for name, fn in [("copyfile", shutil.copyfile), ("copy2", shutil.copy2)]:
        try: fn(fa, dst); print("읽기전용 목적지", name, "-> 성공(덮어씀)")
        except OSError as e: print("읽기전용 목적지", name, "->", type(e).__name__, "· 기존 내용 보존:", open(dst).read() == "ORIGINAL")
finally:
    for _r, _d, _fs in os.walk(tmp):
        for _f in _fs:
            try: os.chmod(os.path.join(_r, _f), stat.S_IWRITE | stat.S_IREAD)
            except OSError: pass
    shutil.rmtree(tmp, ignore_errors=True)
print("임시 폴더 정리:", not os.path.exists(tmp))
print("load_end", load())
