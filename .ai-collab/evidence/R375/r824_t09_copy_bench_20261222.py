# -*- coding: utf-8 -*-
"""R824 1068c8be t09 Copy-on-write·복사 — 임시 폴더 안에서만 생성·삭제 (볼륨 변경·관리자 권한·하드링크 공유 없음).
호출부: tests/_gitkit.py:82 shutil.copytree(tpl, dst) (기본 copy2 · 시험 67파일 사용) · gate-isolated.py copyfile 3곳 ·
target-test-isolated.py copytree/copy2 · merge-to-target.py 7곳. 측정: fixture 만들기 3방식 · 큰 파일 1개 복사 3방식 · 5회 교차 중앙값.
탐지: 볼륨 파일시스템·블록 복제(reflink) 지원 플래그 (GetVolumeInformationW · 읽기 전용)."""
import ctypes, os, shutil, statistics, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
def volinfo(path):
    if os.name != "nt": return "(Windows 아님)"
    root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    fs = ctypes.create_unicode_buffer(64); flags = ctypes.c_ulong(0)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(root, None, 0, None, None, ctypes.byref(flags), fs, 64)
    if not ok: return f"{root} 조회 실패 {ctypes.GetLastError()}"
    return f"{root} fs={fs.value} flags=0x{flags.value:08X} block_refcounting(reflink)={bool(flags.value & 0x08000000)} hardlinks={bool(flags.value & 0x00400000)}"
print("부하 시작:", load())
print("볼륨(저장소):", volinfo(str(ROOT))); print("볼륨(임시):", volinfo(tempfile.gettempdir()))
print("shutil._USE_CP_COPY_FILE_RANGE/윈도 CopyFile2:", hasattr(shutil, "_copyfile2") or hasattr(__import__("_winapi"), "CopyFile2") if os.name == "nt" else "n/a", "· python", sys.version.split()[0])
base = tempfile.mkdtemp(prefix="r824cp-"); env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
def git(d, *a): subprocess.run(["git", "-C", d, *a], capture_output=True, env=env, check=True)
def init(dst):                                    # _gitkit._build 와 같은 순서: init + user 설정 2개
    os.makedirs(dst); git(dst, "init", "-q"); git(dst, "config", "user.name", "t"); git(dst, "config", "user.email", "t@t")
tpl = os.path.join(base, "tpl"); init(tpl)
nfiles = sum(len(f) for _, _, f in os.walk(tpl)); nbytes = sum(os.path.getsize(os.path.join(r, x)) for r, _, f in os.walk(tpl) for x in f)
print(f"템플릿: 파일 {nfiles}개 · {nbytes}B")
seq = [0]
def nd():
    seq[0] += 1; return os.path.join(base, f"d{seq[0]}")
cases = [("git init + config×2 (템플릿 없음)", lambda: init(nd())), ("copytree(copy2) [_gitkit 현행]", lambda: shutil.copytree(tpl, nd())),
         ("copytree(copy_function=copyfile)", lambda: shutil.copytree(tpl, nd(), copy_function=shutil.copyfile))]
res = {n: [] for n, _ in cases}
for rnd in range(5):
    for n, fn in (cases if rnd % 2 == 0 else cases[::-1]):
        t = time.perf_counter(); fn(); res[n].append((time.perf_counter() - t) * 1000)
for n, v in res.items(): print(f"  {n}\t1회차 {v[0]:.1f}ms\t중앙 {statistics.median(v):.1f}ms\t최소~최대 {min(v):.1f}~{max(v):.1f}ms")
# 복사본 동작 확인: 복사한 저장소에서 git 이 정상 동작 · 템플릿과 독립(쓰기 전파 없음)
d = nd(); shutil.copytree(tpl, d); Path(d, "a.txt").write_text("x"); git(d, "add", "-A"); git(d, "commit", "-q", "-m", "c")
print("  격리 확인: 복사본 커밋 뒤 템플릿 objects 파일 수 변화", sum(len(f) for _, _, f in os.walk(os.path.join(tpl, ".git", "objects"))), "(0 이어야 함)")
src = max((p for p in (ROOT / ".ai-collab/evidence/R375").iterdir() if p.is_file()), key=lambda p: p.stat().st_size)
one = [("copyfile [gate-isolated 현행]", shutil.copyfile), ("copy2 (CopyFile2·메타데이터)", shutil.copy2), ("copy", shutil.copy)]
r2 = {n: [] for n, _ in one}
for rnd in range(7):
    for n, fn in (one if rnd % 2 == 0 else one[::-1]):
        dst = os.path.join(base, f"f{rnd}{len(n)}.bin"); t = time.perf_counter(); fn(src, dst); r2[n].append((time.perf_counter() - t) * 1000)
        assert os.path.getsize(dst) == src.stat().st_size
print(f"파일 1개 {src.stat().st_size/2**20:.2f}MiB 복사")
for n, v in r2.items(): print(f"  {n}\t1회차 {v[0]:.2f}ms\t중앙 {statistics.median(v):.2f}ms\t최소~최대 {min(v):.2f}~{max(v):.2f}ms")
def _rm(fn, p, exc):
    os.chmod(p, 0o700); fn(p)
shutil.rmtree(base, onexc=_rm)
print("정리: 임시 폴더 삭제", not os.path.exists(base)); print("부하 끝:", load())
