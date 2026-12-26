"""ba92800a 부하 없는 전후 비교 (게이트가 끝난 뒤 단독으로 1회 실행).

옛 판(지연 생성 전) 과 새 판 시험 파일을 같은 조건에서 번갈아 N회 돌려 setup 시간 합계·wall 을 잰다.
- 옛 판은 저장소 tests/ 에 임시 이름(_ab_old_*.py)으로 복사해 ROOT 계산을 같게 하고, 끝나면 그 파일만 지운다.
- CPU 가 시작 때 30% 를 넘으면 측정하지 않고 사유를 남긴다 (부하 중 측정 = 비교 무효).
- 결과는 같은 폴더 ba92800a_unloaded_ab_20261227.json 에 덧붙인다 (덮어쓰기 X · 계측 3축 ② 보존).
사용: python -X utf8 ba92800a_unloaded_ab_20261227.py <옛 판 폴더> [반복 수 · 기본 4 · 홀수면 짝수로 올림]
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / ".claude" / "scripts" / "tests"
OUT = Path(__file__).with_suffix(".json")
PAIRS = [("test_target_product_only_20261226.py", "test_target_product_only.pre_lazy.py"),
         ("test_target_round2_five_kinds_20261226.py", "test_target_round2_five_kinds.pre_lazy.py")]
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_RE_DUR = re.compile(r"^\s*([0-9.]+)s\s+(setup|call|teardown)\s+(\S+)", re.M)


def _cpu() -> float:
    try:
        import psutil
        return psutil.cpu_percent(interval=2.0)
    except Exception:
        return -1.0


def _run(path: Path) -> dict:
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "--durations=0", "--durations-min=0", str(path)],
                       capture_output=True, timeout=1800, stdin=subprocess.DEVNULL, creationflags=NW, cwd=str(ROOT))
    wall = time.perf_counter() - t0
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    agg = {"setup": 0.0, "call": 0.0, "teardown": 0.0}
    for sec, phase, _ in _RE_DUR.findall(out):
        agg[phase] += float(sec)
    return {"rc": r.returncode, "wall_s": round(wall, 2), **{k: round(v, 2) for k, v in agg.items()},
            "tail": out.strip().splitlines()[-1:] }


def _keep_corrupt(reason: str) -> bool:
    """손상본 보존 · 102차 C4: 초 단위 이름은 같은 초에 덮어써짐 → 나노초+pid · 103차: 옮기기 실패(잠김)도 예외로 rec 를 잃지 않음 → False"""
    dst = OUT.with_name(f"{OUT.name}.corrupt-{time.strftime('%Y%m%d%H%M%S')}-{time.time_ns() % 10**9:09d}-{os.getpid()}")
    try:
        os.replace(OUT, dst)
    except OSError as e:
        print(f"[경고] 기존 결과 파일 {reason} · 손상본을 옮기지 못함({type(e).__name__}) — 건드리지 않고 이번 결과는 따로 저장", file=sys.stderr)
        return False
    print(f"[경고] 기존 결과 파일 {reason} → {dst.name} 로 보존", file=sys.stderr)
    return True


def _pid_alive(pid: int):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return None                                     # 미측정 = 살아 있다고 보고 지우지 않음


def _take_lock(lock: Path):
    """배타 잠금 (102차 C2) · 103차 C-c: 강제 종료가 남긴 잠금이 영구히 남아 매번 60초 대기 → 내용에 pid·시각 · 주인이 죽었으면 회수"""
    t0 = time.monotonic()
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.time():.0f}".encode())
            return fd
        except (FileExistsError, PermissionError):     # 104차: Windows 는 지워지는 중인 잠금에 PermissionError
            try:
                pid = int(lock.read_text(encoding="utf-8").split()[0])
            except (OSError, ValueError, IndexError):
                pid = None                              # 막 만들어 아직 안 씀 · 읽기 실패 = 회수 근거 없음
            if pid is not None and _pid_alive(pid) is False:
                try:
                    stale = lock.with_name(f"{lock.name}.stale-{pid}-{time.time_ns()}")
                    os.replace(lock, stale)             # 다른 회수자와 겹쳐도 한 쪽만 옮김 (원자적 이름 바꾸기)
                    stale.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            if time.monotonic() - t0 > 60:
                return None                             # 주인이 살아 있음 = 대체 파일로 저장 (조용히 버리지 않음)
            time.sleep(0.2)


def _pending(rec: dict, why: str) -> Path:
    alt = OUT.with_name(f"{OUT.name}.pending-{os.getpid()}-{time.time_ns()}.json")
    tmp = alt.with_name(alt.name + ".part")
    tmp.write_text(json.dumps([rec], ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, alt)                                # 103차: 반쪽 JSON 이 .pending 이름으로 남지 않게
    print(f"[경고] {why} — 이번 결과는 {alt.name} 에 따로 저장", file=sys.stderr)
    return alt


def _save(rec: dict) -> Path:
    """101차 R5·R6 · 102차 C1~C3 · 103차 C-a·C-b: 손상·목록 아님·동시 실행·잠김(읽기·옮기기·교체)에도 이번 결과를 잃지 않음"""
    lock = OUT.with_name(OUT.name + ".lock")
    fd = _take_lock(lock)
    tmp = OUT.with_name(f"{OUT.name}.{os.getpid()}.tmp")
    try:
        if fd is None:
            return _pending(rec, "결과 파일 잠금을 60초 안에 얻지 못함")
        hist = []
        if OUT.exists():
            try:
                hist = json.loads(OUT.read_text(encoding="utf-8"))
            except ValueError:
                hist = None
            except OSError as e:                        # 103차 C-b: 읽기 잠금 = 손상 아님 → 건드리지 않고 따로 저장
                return _pending(rec, f"기존 결과 파일을 읽지 못함({type(e).__name__})")
            if not isinstance(hist, list):              # 102차 C1: 목록 아님 · 해석 실패
                if not _keep_corrupt("형식이 목록이 아니거나 해석 실패"):
                    return _pending(rec, "손상본을 옮기지 못함")
                hist = []
        merged = []
        for pf in sorted(OUT.parent.glob(OUT.name + ".pending-*.json")):   # 104차: 따로 저장했던 결과를 본 파일로 합침 (교체 성공 뒤 삭제)
            try:
                rows = json.loads(pf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue                                 # 읽을 수 없는 것은 그대로 둠
            if isinstance(rows, list):
                hist.extend(rows)
                merged.append(pf)
        hist.append(rec)
        tmp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
        for i in range(5):                              # 102차 C3: 결과 파일이 열려 있으면 PermissionError
            try:
                os.replace(tmp, OUT)                    # 임시 이름 → 이름 바꾸기 → (finally) 잠금 삭제
                for pf in merged:
                    pf.unlink(missing_ok=True)
                return OUT
            except PermissionError:
                time.sleep(0.5 * (i + 1))
        return _pending(rec, "결과 파일 교체가 5회 거부됨")
    except OSError as e:
        return _pending(rec, f"저장 중 오류({type(e).__name__})")
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if fd is not None:
            os.close(fd)
            lock.unlink(missing_ok=True)


def _sweep_stale_copies() -> list:
    """102차 C5 · 103차: 강제 종료로 남은 자기 산출물(_ab_old_<pid>_* 사본 · __pycache__ 의 그 pyc · 결과 .<pid>.tmp) 을
    살아 있지 않은 pid 것만 지움 (남의 실행 중 사본 보존 · psutil 없으면 지우지 않음)"""
    gone = []
    cands = [(p, r"_ab_old_(\d+)_") for p in TESTS.glob("_ab_old_*_*")]
    cands += [(p, r"_ab_old_(\d+)_") for p in (TESTS / "__pycache__").glob("_ab_old_*_*")]
    cands += [(p, re.escape(OUT.name) + r"\.(\d+)\.tmp$") for p in OUT.parent.glob(OUT.name + ".*.tmp")]
    cands += [(p, re.escape(OUT.name) + r"\.lock\.stale-(\d+)-") for p in OUT.parent.glob(OUT.name + ".lock.stale-*")]       # 104차
    cands += [(p, re.escape(OUT.name) + r"\.pending-(\d+)-\d+\.json\.part$") for p in OUT.parent.glob(OUT.name + ".pending-*.json.part")]
    for p, rx in cands:
        m = re.match(rx, p.name)
        if m and int(m.group(1)) != os.getpid() and _pid_alive(int(m.group(1))) is False:
            p.unlink(missing_ok=True)
            gone.append(p.name)
    return gone


def main() -> int:
    old_dir = Path(sys.argv[1])
    reps = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    reps += reps % 2                                    # 102차 C7: 홀수면 old 먼저가 2/3 → 짝수로 올려 순서 균형
    cpu = _cpu()
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "cpu_start_pct": cpu, "reps": reps, "rows": []}
    swept = _sweep_stale_copies()
    if swept:
        rec["swept_stale_copies"] = swept
    interrupted = False
    if cpu < 0 or cpu > 30:
        rec["skipped"] = f"시작 CPU {cpu}% (30% 초과 또는 미측정) - 부하 중 측정은 비교 무효"
    else:
        try:
            for new_name, old_name in PAIRS:
                tmp = TESTS / f"_ab_old_{os.getpid()}_{new_name}"     # 101차: 실행마다 다른 이름 = 남의 사본을 지우지 않음
                try:
                    tmp.write_bytes((old_dir / old_name).read_bytes())
                    for i in range(reps):
                        order = (("old", tmp), ("new", TESTS / new_name))
                        for kind, p in (order if i % 2 == 0 else order[::-1]):   # 101차: 번갈아 순서 바꿈(ABBA) = 순서 편향 줄임
                            rec["rows"].append({"file": new_name, "kind": kind, "rep": i + 1, **_run(p)})
                finally:
                    tmp.unlink(missing_ok=True)            # 자기가 만든 임시 사본만
                    for pyc in (TESTS / "__pycache__").glob(tmp.stem + ".*.pyc"):   # 103차: 그 사본의 pyc 도
                        pyc.unlink(missing_ok=True)
        except KeyboardInterrupt:                          # 102차 C5: 중단이면 이미 잰 행이 사라졌음
            rec["error"] = "KeyboardInterrupt: 사용자 중단"
            interrupted = True
        except Exception as e:                             # 101차 R6: 측정 중 예외여도 이미 잰 행은 저장
            rec["error"] = f"{type(e).__name__}: {e}"[:300]
    print(json.dumps(rec, ensure_ascii=False, indent=2))   # 103차: 저장 전에 먼저 출력 (저장이 어떻게 되든 화면에 남음)
    where = _save(rec)
    print(f"저장: {where}", file=sys.stderr)
    if interrupted:
        return 130
    return 1 if "error" in rec else 0


if __name__ == "__main__":
    raise SystemExit(main())
