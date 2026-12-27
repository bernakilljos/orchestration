#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""R375 ce4fcf09 «16GB 동일 작업량 비교» 실측 스크립트 (2026-12-27).

같은 시험 묶음(같은 nodeid 집합)을 일꾼 수만 바꿔 차례로 돌리고, 판마다 아래를 기록한다.
- 걸린 시간 · 결과(통과·실패 수) · 실행된 nodeid 집합 지문 (판끼리 같아야 비교가 유효)
- 0.5초마다 표본: 시스템 CPU% · 물리 메모리 사용% · used_plus_swap_gb(물리 사용 + 페이지 파일 사용 · Windows commit charge 아님)
  · pytest 프로세스 트리 RSS 합계(공유 페이지 중복 = 과대 쪽 · 0.5초보다 짧은 정점은 놓침)
- 일꾼 수 결정 근거: 동적 판은 게이트와 같은 함수(independent_verifier._gate_workers)가 낸 값과 사유 원문

측정값을 못 얻은 칸은 0 이 아니라 "UNKNOWN" 으로 남긴다 (미측정 ≠ 정상).
한계(141차): 이 스크립트가 강제 종료되면 돌던 자식 pytest 와 %TEMP% 의 junit xml 은 정리되지 않는다 — 다음 실행은 판 전 부하 안정(_settle)에서 CPU 로 감지해 그 판을 무효로 표시한다.
한계(142차 D): 잠금은 파일 기반이라 «죽은 잠금 넘겨받기» 중 세 실행이 같은 순간 겹치면(옮김→재확인 사이) 두 실행이 함께 돌 수 있다 — 이 측정은 사람이 1회씩 단독으로 돌리는 도구라 허용 · 겹친 판은 _settle 부하 감지로 무효가 된다.
한계(144차 D8): psutil 이 없으면 주인 생존을 못 가려 비어 있지 않은 잠금은 산 것으로 본다(보수) — 강제 종료로 남은 잠금은 손으로 지워야 다시 돈다 · 그때 잔여 정리도 하지 않는다.
146차: 깨진 바이트 잠금·사본은 형식 불명(60초 유예)으로 · 잔여 정리 실패는 잠금을 쥔 채 죽지 않음 · 넘겨받기 경쟁에서 되돌림 링크가 안 되면 배타 생성으로 남의 잠금을 다시 세움.
144차: 배타 생성 뒤 쓰기 실패·임시 파일 쓰기 실패는 빈 잠금을 남기지 않고 실패 · 넘겨받기 경쟁에서 되돌리지 못한 남의 잠금 사본(.stale)은 지우지 않음 · 잔여 정리는 .stale 내용 주인이 살아 있으면 보존.
142차 C·E: 남은 <잠금>.<pid>.new·.stale 은 주인 pid 가 죽었으면 잠금을 잡은 뒤 지운다 · 하드링크를 못 쓰는 파일 시스템은 배타 생성으로 대신한다.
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
# 136차 D7: 같은 작업량에서 시간 상한(3초) 단정 시험은 뺌 — 병렬 판의 부하로 실패하면 그 판이 무효가 되어 비교 자체가 깨짐 (모든 판 같은 선택)
LOCK_EMPTY_GRACE_SEC = 60                               # 141차: 빈·깨진 잠금을 죽은 것으로 보기까지 (옛 판 강제 종료 잔여)
DESELECT_TIMING = ["-k", "not stays_linear and not finish_quickly and not linear_and_same_match and not kills_grandchild_tree and not hook_db_writes_bounded_under_lock and not record_edit_bounded_utc_normalized"]   # 138차 D6: 시간 상한 단정 시험 전부(127 정규식 선형·cfe0 손자 종료·r375 bounded 2개)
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
START_MEM_MAX = 80.0      # 134차 S4: 시작 전 물리 메모리% 상한 (16GB 에서 일꾼 3 메모리 부족 방지 · 메모리 admission 공용 값)
RUN_TIMEOUT_SEC = 1800    # 134차 S3: 한 판 상한 · 넘으면 그 판 트리만 끝내고 TIMEOUT 기록
SETTLE_WAIT_SEC = 60      # 134차 S4: 판 사이 CPU 가 START_CPU_MAX 아래로 내려올 때까지 최대 대기


def _psutil():
    try:
        import psutil  # noqa: PLC0415
        return psutil
    except Exception:  # noqa: BLE001 — 없으면 표본 칸이 UNKNOWN
        return None


def _commit(ps):
    """물리 사용 + 페이지 파일 사용 (134차 S6: Windows commit charge 아님 — psutil 이 직접 주지 않음 · 키 이름 used_plus_swap_gb)."""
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
            row.update(cpu="UNKNOWN", mem_pct="UNKNOWN", used_plus_swap_gb="UNKNOWN", tree_mb="UNKNOWN")
        else:
            try:
                row["cpu"] = ps.cpu_percent(interval=None)
            except Exception:  # noqa: BLE001
                row["cpu"] = "UNKNOWN"
            try:
                row["mem_pct"] = ps.virtual_memory().percent
            except Exception:  # noqa: BLE001
                row["mem_pct"] = "UNKNOWN"
            row["used_plus_swap_gb"] = _commit(ps)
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
           f"--junitxml={report}.xml", *DESELECT_TIMING, *TEST_FILES]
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
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=RUN_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:                   # 134차 S3: 멈춘 판에 영구 대기하지 않음 · 이 스크립트가 띄운 트리만 끝냄
        timed_out = True
        if ps is not None:
            try:
                for q in ps.Process(proc.pid).children(recursive=True):
                    q.kill()
            except Exception:  # noqa: BLE001 — 이미 끝난 자식
                pass
        elif os.name == "nt":                           # 135차 C4: psutil 없으면 이 판 트리만 taskkill /T (손자가 파이프를 잡아 영구 대기 방지)
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        proc.kill()
        try:
            out, _ = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            out = ""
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
        "tag": tag, "workers": workers, "rc": proc.returncode, "timed_out": timed_out, "sec": sec, "outcome": outcome,
        "nodeid_count": len(ids), "nodeid_sha": hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:16],
        "cpu_mean": _mean(rows, "cpu"), "cpu_peak": _peak(rows, "cpu"), "mem_pct_peak": _peak(rows, "mem_pct"),
        "used_plus_swap_gb_peak": _peak(rows, "used_plus_swap_gb"), "tree_mb_peak": _peak(rows, "tree_mb"), "samples": len(rows),
        "tail": out[-400:],
    }


def _replace_retry(src: Path, dst: Path) -> None:
    """136차 D8: Windows 에서 읽는 쪽이 dst 를 열고 있으면 PermissionError → 짧게 5번 재시도."""
    for i in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.5 * (i + 1))


def _write_atomic(dest: Path, obj) -> None:
    """134차 S1: 임시 이름에 다 쓴 뒤 이름 바꾸기 — 끊겨도 반쯤 쓴 json 이 남지 않음 (139차 F4: 이름에 pid 가 붙어 덮어쓰지 않으니 실패한 쓰기는 지우고, 강제 종료로 남은 것은 다음 실행 시작 때 지움)."""
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.tmp")   # 138차 D5: 동시 실행 둘이 같은 임시 이름을 덮지 않게
    try:                                                 # 140차 5: 쓰기·fsync·이름 바꾸기 어디서 실패해도 임시본을 남기지 않음
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, ensure_ascii=False, indent=1))
            fh.flush()
            os.fsync(fh.fileno())                        # 136차 D8: 정전 때 길이 0 파일 방지
        _replace_retry(tmp, dest)
        return
    except BaseException:
        tmp.unlink(missing_ok=True)                      # 139차 F4: 실패한 임시 파일을 남기지 않음
        raise


def _settle(ps):
    """134차 S4: 앞 판 잔여 부하가 다음 판을 오염시키지 않게 CPU 가 내려올 때까지 기다림 · 못 내려오면 그 값을 기록."""
    if ps is None:
        return "UNKNOWN"
    t0 = time.monotonic()
    cpu = ps.cpu_percent(interval=1.0)
    while cpu > START_CPU_MAX and time.monotonic() - t0 < SETTLE_WAIT_SEC:
        cpu = ps.cpu_percent(interval=2.0)
    mem = ps.virtual_memory().percent                    # 135차 C3: 판마다 메모리도 (시작 전에만 보던 것)
    return {"cpu_1s": cpu, "mem_pct": mem, "waited_sec": round(time.monotonic() - t0, 1),
            "settled": cpu <= START_CPU_MAX and mem <= START_MEM_MAX}


def _valid(runs):
    """비교가 유효한가 — 모든 판 rc 0 · 시간 초과 없음 · 실패 0 · 같은 nodeid 집합 · nodeid 수 0 아님 (134차: 실패해 일찍 끝난 판을 빠른 판으로 세지 않음)."""
    shas = {r["nodeid_sha"] for r in runs}
    ok = bool(runs) and len(shas) == 1 and all(
        r["rc"] == 0 and not r["timed_out"] and isinstance(r["outcome"], dict) and r["outcome"]["failed"] == 0
        and r["outcome"]["error"] == 0 and r["nodeid_count"] > 0
        and isinstance(r.get("settle_before"), dict) and r["settle_before"].get("settled") is True for r in runs)   # 135차 C2: 부하가 안 내려온 판은 비교 무효 · 136차 D5: 미측정(UNKNOWN)도 무효
    return ok, len(shas) == 1


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    dest = Path(argv[0])
    fixed = [int(x) for x in argv[1:]] or [0, 2, 3]
    ps = _psutil()
    dest.parent.mkdir(parents=True, exist_ok=True)
    lock = dest.with_name(dest.name + ".lock")           # 139차 F6: 같은 결과 파일에 두 실행이 동시에 쓰지 않게 (뒤 실행은 중단)
    got, why = _take_lock(lock, ps)                      # 141차: 사전 점검보다 먼저 (돌고 있는 실행의 부하로 rc 3 이 나던 것 → rc 5)
    if not got:
        print(f"{why} — {dest.name} 은 다른 실행 몫 · 중단")
        return 5
    try:
        try:
            _sweep_lock_leftovers(lock, ps)              # 146차 결함2: 잔여 정리 실패가 잠금을 쥔 채 죽지 않게 (try 안 · 실패는 알리고 계속)
        except Exception as e:  # noqa: BLE001
            print(f"잠금 잔여 정리 실패({e.__class__.__name__}) — 측정은 계속")
        pre = {"cpu_1s": "UNKNOWN", "mem_pct": "UNKNOWN", "used_plus_swap_gb": "UNKNOWN", "total_gb": "UNKNOWN"}
        if ps is not None:
            pre = {"cpu_1s": ps.cpu_percent(interval=1.0), "mem_pct": ps.virtual_memory().percent,
                   "used_plus_swap_gb": _commit(ps), "total_gb": round(ps.virtual_memory().total / 2**30, 1),
                   "logical_cpus": ps.cpu_count()}
            if pre["cpu_1s"] > START_CPU_MAX or pre["mem_pct"] > START_MEM_MAX:
                if dest.exists():                        # 139차 F5: 중단 때 남은 결과 파일은 이번 실행 것이 아님을 알림 (measured_at 으로 구분)
                    print(f"{dest.name} 은 이전 실행 결과(갱신 안 됨)")
            if pre["cpu_1s"] > START_CPU_MAX:
                print(f"시작 전 CPU {pre['cpu_1s']}% > {START_CPU_MAX}% — 다른 작업이 돌아 비교 무효 · 중단")
                return 3
            if pre["mem_pct"] > START_MEM_MAX:
                print(f"시작 전 메모리 {pre['mem_pct']}% > {START_MEM_MAX}% — 비교 무효 · 중단")
                return 3
        return _main_locked(dest, fixed, ps, pre)
    finally:
        try:
            if lock.read_text(encoding="utf-8", errors="replace").split()[:1] == [str(os.getpid())]:
                lock.unlink()
        except (OSError, IndexError):
            pass


def _sweep_lock_leftovers(lock: Path, ps) -> None:
    """142차 C: 강제 종료로 남은 잠금 임시 파일(<잠금>.<pid>.new·.stale) 중 주인 pid 가 죽은 것만 지운다 (잠금을 잡은 뒤 · psutil 없으면 손대지 않음)."""
    if ps is None:
        return
    for f in list(lock.parent.glob(lock.name + ".*.new")) + list(lock.parent.glob(lock.name + ".*.stale")):
        try:
            pid = int(f.name[len(lock.name) + 1:].split(".")[0])
        except ValueError:
            continue
        if f.name.endswith(".stale"):
            try:                                         # 144차 D9: .stale 은 옮겨진 잠금 사본 — 내용 주인이 살아 있으면 보존
                body = f.read_text(encoding="utf-8", errors="replace")
                if _lock_alive(body, ps, f.stat().st_mtime):
                    continue
            except OSError:
                continue
        elif pid == os.getpid() or ps.pid_exists(pid):
            continue
        try:
            f.unlink()
        except OSError:
            pass


def _lock_stamp(ps) -> str:
    """잠금 내용 = «pid 시작시각» (141차: pid 재사용 — 정전 뒤 다른 프로세스가 같은 pid 면 산 것으로 오인하던 것)."""
    ct = ""
    if ps is not None:
        try:
            ct = f"{ps.Process(os.getpid()).create_time():.3f}"
        except Exception:  # noqa: BLE001 — 시작 시각을 못 읽으면 pid 만 (보수: 산 것으로 볼 수 있음)
            ct = ""
    return f"{os.getpid()} {ct}".strip()


def _lock_alive(text: str, ps, mtime: float) -> bool:
    """잠금 주인이 살아 있나 — 모르면 산 것으로 봄 (보수)."""
    parts = text.split()
    if not parts:
        return time.time() - mtime < LOCK_EMPTY_GRACE_SEC   # 141차: 빈 잠금(옛 판 강제 종료) 은 잠깐 뒤 죽은 것으로 (영구 중단 방지)
    try:
        pid = int(parts[0])
    except ValueError:
        return time.time() - mtime < LOCK_EMPTY_GRACE_SEC
    if ps is None or pid <= 0:
        return True
    if not ps.pid_exists(pid):
        return False
    if len(parts) > 1:
        try:
            return abs(ps.Process(pid).create_time() - float(parts[1])) < 1.0   # 같은 pid 라도 시작 시각이 다르면 다른 프로세스
        except Exception:  # noqa: BLE001 — 조회 실패는 산 것으로 (보수)
            return True
    return True


def _take_lock(lock: Path, ps):
    """잠금을 잡는다 → (성공, 사유). 141차: 내용을 다 쓴 임시 파일을 링크로 만들어 빈 잠금·fd 누수가 없고,
    죽은 잠금은 고유 이름으로 옮긴 뒤 내용을 다시 확인해 넘겨받는다 (남의 산 잠금을 지우던 경쟁 제거)."""
    stamp = _lock_stamp(ps)
    tmp = lock.with_name(f"{lock.name}.{os.getpid()}.new")
    for _ in range(3):
        try:
            tmp.write_text(stamp, encoding="utf-8")
        except OSError as e:                             # 144차: 임시 파일 쓰기 실패(디스크 가득)는 링크 불가와 다름 → 반쯤 쓴 임시 파일 지우고 실패
            tmp.unlink(missing_ok=True)
            return False, f"잠금 임시 파일 쓰기 실패({e.__class__.__name__})"
        try:
            try:
                os.link(tmp, lock)                       # 이미 있으면 FileExistsError (Windows·POSIX 공통 · 내용이 찬 채로 나타남)
                return True, ""
            finally:
                tmp.unlink(missing_ok=True)
        except FileExistsError:
            pass
        except OSError:
            # 142차 E: 하드링크를 못 쓰는 파일 시스템 → 배타 생성으로 대신 (빈 잠금 틈은 _lock_alive 의 60초 유예가 처리)
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                fd = None
            except OSError as e:
                return False, f"잠금 만들기 실패({e.__class__.__name__})"
            if fd is not None:
                try:
                    os.write(fd, stamp.encode("utf-8"))
                except OSError as e:                     # 144차 D7a: 쓰기 실패 → 빈 잠금을 남기지 않음
                    os.close(fd)
                    lock.unlink(missing_ok=True)
                    return False, f"잠금 쓰기 실패({e.__class__.__name__})"
                os.close(fd)
                return True, ""
        try:
            seen = lock.read_text(encoding="utf-8", errors="replace")
            mtime = lock.stat().st_mtime
        except FileNotFoundError:
            continue                                     # 그사이 풀림 → 다시 시도
        except OSError:
            return False, "잠금 읽기 실패"
        if _lock_alive(seen, ps, mtime):
            return False, f"다른 실행({seen.strip() or '빈 잠금'})이 쓰는 중"
        stale = lock.with_name(f"{lock.name}.{os.getpid()}.stale")
        try:
            os.replace(lock, stale)                      # 원자적으로 내 것으로 옮김 (그사이 남이 새로 만든 잠금일 수도 있음)
        except FileNotFoundError:
            continue
        except OSError:
            return False, "죽은 잠금 옮기기 실패"
        try:
            moved = stale.read_text(encoding="utf-8", errors="replace")
        except OSError:
            moved = None
        if moved != seen:                                # 옮긴 것이 내가 죽었다고 본 잠금이 아님 = 남의 새 잠금
            try:
                os.link(stale, lock)                     # 되돌림 (그사이 또 다른 잠금이 생겼으면 그대로 둠)
            except FileExistsError:
                pass                                     # 그사이 또 다른 잠금이 생김 = 잠금은 비어 있지 않음
            except OSError:
                # 146차 결함1: 링크 불가 파일 시스템 → 배타 생성으로 옮긴 내용 그대로 다시 세움 (잠금이 빈 채로 남으면 세 번째 실행이 들어옴)
                try:
                    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    try:
                        os.write(fd, (moved or "").encode("utf-8"))
                    finally:
                        os.close(fd)
                except FileExistsError:
                    pass
                except OSError:
                    # 144차 D7b: 다시 세우지도 못하면 옮긴 남의 잠금 사본을 지우지 않음 (주인이 살아 있는 동안 잔여 정리도 보존)
                    return False, "잠금 넘겨받기 경쟁 — 다른 실행이 먼저 잡음(옮긴 잠금 사본 보존 · 잠금 복구 실패)"
            stale.unlink(missing_ok=True)
            return False, "잠금 넘겨받기 경쟁 — 다른 실행이 먼저 잡음"
        stale.unlink(missing_ok=True)
    return False, "잠금을 잡지 못함"


def _main_locked(dest, fixed, ps, pre):
    total = pre.get("total_gb")
    res = {"key": "R375@ce4fcf092c7f898a", "criterion": "16GB동일작업량비교", "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "before": pre,
           # 134차 S8: 16GB 판인지 기록 (다른 RAM PC 결과를 16GB 비교로 오인하지 않음 · 15~17GB = 16GB 장착 기준)
           "ram_is_16gb": (15.0 <= total <= 17.0) if isinstance(total, (int, float)) else "UNKNOWN",
           # 134차 S5: 판 순서는 고정(직렬 → 고정 일꾼 → 동적) · 판마다 1회 · 첫 판 캐시 냉기 편향을 줄이려 수집만 하는 예열 1회
           "order": [f"fixed{w}" for w in fixed] + ["dynamic"], "repeats": 1, "runs": [], "complete": False}
    dest.parent.mkdir(parents=True, exist_ok=True)       # 135차 C5: 첫 판을 다 돌린 뒤 저장하다 죽지 않게 먼저
    for _old_tmp in dest.parent.glob(dest.name + ".*.tmp"):   # 139차 F4: 강제 종료로 남은 이 결과 파일의 임시본(자기 산출물)만 지움 · 다른 pid 가 지금 쓰는 중이면 지우지 않음
        try:
            _pid = int(_old_tmp.name[len(dest.name) + 1:-4])
            if ps is None or ps.pid_exists(_pid):
                continue                                 # 살아 있는지 모르거나 살아 있으면 지우지 않음 (보수)
            _old_tmp.unlink()
        except (ValueError, OSError):
            pass
    if dest.exists():                                    # 136차 D4: 옛 결과는 .prev 로 보존하고, 새 실행은 complete False 껍데기부터 씀
        try:                                             # 138차 D5: 완전본(complete True)만 .prev 로 · 껍데기가 직전 완전본을 덮지 않게 (그 밖은 그대로 덮어씀)
            _old_ok = json.loads(dest.read_text(encoding="utf-8")).get("complete") is True
        except (OSError, ValueError, AttributeError):
            _old_ok = False
        if _old_ok:
            _replace_retry(dest, dest.with_name(dest.stem + ".prev" + dest.suffix))   # 141차: 읽는 쪽이 잡고 있을 때 재시도   #   (첫 판 중 죽어도 옛 complete True 를 새 결과로 오인하지 않음)
    _write_atomic(dest, res)
    try:
        warm = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only", *DESELECT_TIMING, *TEST_FILES],
                              cwd=str(SCRIPTS), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        res["warmup_rc"] = warm.returncode
    except subprocess.TimeoutExpired:
        res["warmup_rc"] = "TIMEOUT"                     # 135차 C5: 예열 시간 초과도 기록하고 계속
    for w in fixed:
        st = _settle(ps)                                 # 판 시작 전 부하 안정 (평가 순서: 안정 → 판)
        res["runs"].append(dict(_run(w, f"fixed{w}", ps), settle_before=st))
        _write_atomic(dest, res)                         # 134차 S2: 판마다 저장 (뒤 판에서 끊겨도 앞 판 보존 · complete False)
    dyn, dyn_why = _dynamic_workers()                    # 134차 S7: 동적 판 바로 앞(앞 판이 끝난 시점 부하)에서 결정
    res["dynamic_workers"], res["dynamic_reason"] = (dyn if dyn is not None else "UNKNOWN"), dyn_why
    if dyn is not None:
        st = _settle(ps)
        res["runs"].append(dict(_run(dyn, "dynamic", ps), settle_before=st))
    valid, same = _valid(res["runs"])
    valid = valid and dyn is not None                    # 135차 C1: 동적 판이 빠지면 «동적 대 고정» 비교가 아님 = 무효
    valid = valid and res.get("warmup_rc") == 0 and res["ram_is_16gb"] is True   # 136차 D6: 예열 실패·16GB 아닌 PC 는 «16GB 동일 작업량 비교» 가 아님
    res.update(same_nodeid_set=same, comparison_valid=valid, complete=True)
    _write_atomic(dest, res)
    for r in res["runs"]:
        print(r["tag"], r["workers"], r["sec"], r["outcome"], r["cpu_mean"], r["mem_pct_peak"], r["tree_mb_peak"])
    print("같은 nodeid 집합:", same, "· 비교 유효:", valid, "· 동적 일꾼:", res["dynamic_workers"], "· 16GB:", res["ram_is_16gb"])
    return 0 if valid else 4                             # 134차 S8: 실패·시간 초과·집합 다름 = 종료 코드 4


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
