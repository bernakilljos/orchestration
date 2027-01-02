"""repair_sandbox.py — 2026-10-26 외부 AI P1 (Verified Repair 격리 실행).

Git worktree 기반 격리 수정 환경. 수정 → 테스트 → 성공 시만 main 반영 · 실패 시 폐기.
외부 AI 완료 기준 #5 (수정 실패 시 원래 코드 안전 복구) 해결.

흐름:
  create <goal_id>  → .repair-sandbox/<goal_id>/ worktree 생성 (repair/<goal_id> branch)
  test   <goal_id>  → 격리 환경에서 pytest/vitest/custom test cmd 실행 → exit code 리턴
  apply  <goal_id>  → fast-forward merge to main (성공한 변경만)
  discard <goal_id> → worktree 폐기 + branch 삭제 (원본 보호)
  list              → 활성 sandbox 목록

Supervisor REPAIR workflow 와 연계:
  Supervisor goal #N (status=RUNNING) → sandbox create → repair agent 수정 → test → VERIFIED or REPAIRING → apply or discard

worktree 를 만들지 못하면 실패를 돌려준다 (현재 branch 에서 대신 작업하지 않음 · 부르는 쪽이 건너뛰고 대기로 둔다).
"""
from __future__ import annotations
import os
import sys
import contextlib
import json
import time
import subprocess
import shutil
import tempfile
import threading
from pathlib import Path
from datetime import datetime
from typing import Optional

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import orch_names as _names  # noqa: E402  정본 이름 맵·레거시 alias (단일 출처)
except ImportError:   # lib 부분 복사본(orch_names 누락) — 훅·Broker 가 통째로 멈추지 않게 최소 대체 읽기 (alias 제거 묶음 F 에서 함께 삭제)
    class _names:  # noqa: N801
        @staticmethod
        def env_get(name, default=None):
            suf = name[5:] if name.startswith("ORCH_") else name
            return os.environ.get("ORCH_" + suf, os.environ.get("ORCA_" + suf, default))

        @staticmethod
        def physical_name(key):
            return {"workers_config": "orca-workers-config.json"}[key]

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
# 2026-10-30 Phase 10-R1: 테스트/운영 Sandbox Root 분리.
#   운영 = ROOT/.repair-sandbox (state: .claude/state/repair-sandboxes.json)
#   테스트 = REPAIR_SANDBOX_ROOT env (기본 TEMP 아래) · state 도 그 root 안 별도 파일
#   → 테스트의 cleanup/discard 는 운영 state·worktree 를 볼 수조차 없다.
OPERATIONAL_SANDBOX_ROOT = ROOT / ".repair-sandbox"
OPERATIONAL_STATE_FILE = ROOT / ".claude" / "state" / "repair-sandboxes.json"
TEST_SANDBOX_ROOT = Path(tempfile.gettempdir()) / "orca-repair-sandbox-test" / ROOT.name


def _resolve_roots():
    env_root = os.environ.get("REPAIR_SANDBOX_ROOT", "").strip()
    root = Path(env_root).resolve() if env_root else OPERATIONAL_SANDBOX_ROOT
    operational = root.resolve() == OPERATIONAL_SANDBOX_ROOT.resolve()
    state = OPERATIONAL_STATE_FILE if operational else root / "_sandbox-state.json"
    return root, state, operational


SANDBOX_ROOT, STATE_FILE, IS_OPERATIONAL_ROOT = _resolve_roots()


def use_test_root() -> Path:
    """테스트 전용 root 로 전환. env 도 설정하므로 supervisor 가 파일로 재로딩한 사본도 같은 root 를 쓴다."""
    global SANDBOX_ROOT, STATE_FILE, IS_OPERATIONAL_ROOT
    os.environ["REPAIR_SANDBOX_ROOT"] = str(TEST_SANDBOX_ROOT)
    SANDBOX_ROOT, STATE_FILE, IS_OPERATIONAL_ROOT = _resolve_roots()
    return SANDBOX_ROOT


def _inside_root(path: Path) -> bool:
    """현재 SANDBOX_ROOT 아래 경로인지 — 다른 root(운영↔테스트) 의 worktree 삭제 차단."""
    try:
        Path(path).resolve().relative_to(SANDBOX_ROOT.resolve())
        return True
    except Exception:
        return False


def _git(*args: str, cwd: Path = None, check: bool = False, timeout: int = 300) -> subprocess.CompletedProcess:
    """git 명령 실행 (ALLOW_VISIBLE_WINDOW env 로 Pre-Execution hook 호환).
    2026-10-26 fix: Python 3.14 Windows subprocess reader thread bug — encoding/errors 명시.
    timeout 300s default (git worktree add 가 Windows + 큰 kit 디렉토리에서 느림).
    12-25 ce4fcf09: check 인자를 무시하던 것(기본 True 인데 실패해도 예외 없음) → 기본 False(종전 동작 · 호출부는 returncode 확인)
      · check=True 면 실패(실행 불가 포함) 때 CalledProcessError."""
    env = os.environ.copy()
    env["ALLOW_VISIBLE_WINDOW"] = "1"
    long_ok = ["-c", "core.longpaths=true"] if cwd or args[:2] == ("worktree", "remove") else []   # sandbox 안 명령과 지우기: 없으면 260자 넘는 파일의 수정이 커밋에서 빠지고, 지워도 남는다 (01-03 설계 188·195회차)
    try:
        r = subprocess.run(
            ["git"] + long_ok + list(args),
            cwd=str(cwd or ROOT),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except Exception as e:
        # subprocess 자체 fail — dummy CompletedProcess 리턴 (호출자 returncode 체크 가능)
        r = subprocess.CompletedProcess(
            args=["git"] + list(args),
            returncode=1,
            stdout="",
            stderr=f"[_git subprocess failure] {type(e).__name__}: {e}",
        )
    if check and r.returncode != 0:
        raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
    return r


def _load_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    for left in range(24, -1, -1):
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except PermissionError:          # Windows: 다른 프로세스가 교체하는 순간 — «기록 없음» 으로 보면 다음 저장이 전체를 지운다
            if left:
                time.sleep(0.02)
        except Exception:
            return {}
    return {}


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    # 01-02 165회차: 바로 덮어쓰면 쓰는 도중 끊겼을 때 파일이 깨지고, 읽기는 {} 로 넘겨 모든 sandbox 기록이 사라진다
    tmp = STATE_FILE.with_name(f"{STATE_FILE.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    for left in range(24, -1, -1):
        try:
            os.replace(tmp, STATE_FILE)
            return
        except PermissionError:          # Windows: 다른 프로세스가 읽는 순간에는 바꿀 수 없다
            if not left:
                raise
            time.sleep(0.02)


@contextlib.contextmanager
def _state_lock():
    """상태 파일을 읽고 고쳐 쓰는 동안만 잡는 프로세스 간 잠금 (proc_lock 정본 · 주인이 죽으면 OS 가 푼다). git·시험은 잠금 밖에서 한다."""
    import proc_lock
    deadline = time.time() + 30
    while True:
        got, fd = proc_lock.lock_state(f"{STATE_FILE}.lock")
        if got == proc_lock.ACQUIRED:
            break
        if time.time() > deadline:
            raise TimeoutError(f"sandbox 상태 잠금 실패({got}): {STATE_FILE}.lock")
        time.sleep(0.02)
    try:
        yield
    finally:
        proc_lock.release(fd)


def _update_entry(goal_id: str, values: dict, base: Optional[dict] = None) -> Optional[dict]:
    """최신 기록을 다시 읽어 이 goal 의 values 만 바꾼다. 기록이 없으면 base 에서 시작 · base 도 없으면 None (쓰지 않음).
    01-02 설계 174회차: 시험(최대 10분)·git 작업 전에 읽은 전체 기록을 그대로 저장해, 그사이 다른 goal 이 적은 기록이 사라졌다."""
    with _state_lock():
        state = _load_state()
        entry = state.get(str(goal_id)) or base
        if entry is None:
            return None
        if base and base.get("created_at") != entry.get("created_at"):
            return entry                          # 그사이 같은 이름으로 다시 만든 sandbox — 지난 것의 결과를 덮어쓰지 않는다 (01-03 설계 191회차)
        entry.update(values)
        state[str(goal_id)] = entry
        _save_state(state)
        return entry


def _policy_fingerprint() -> str:
    """worker-cap 이 읽는 정책 파일 2개(워커 설정 · sandbox-policy)의 sha256 앞 12자리 · 파일 없음·읽기 실패 = 그렇게 적는다 (추정 값 X)."""
    import hashlib
    out = []
    for p in (Path(__file__).resolve().parents[2] / _names.physical_name("workers_config"),
              ROOT / ".claude" / "config" / "sandbox-policy.json"):
        try:
            out.append(f"{p.name}={hashlib.sha256(p.read_bytes()).hexdigest()[:12]}")
        except FileNotFoundError:
            out.append(f"{p.name}=없음")
        except OSError as e:
            out.append(f"{p.name}=읽기 실패({type(e).__name__})")
    return " ".join(out)


LOCAL_POLICY_ENV = "ORCH_SANDBOX_POLICY_LOCAL"
LOCAL_BLOCK_MAX = 90.0          # 이 PC 전용 값의 상한 — 이보다 느슨한 값은 거부 (12-25 임시 검토자 «90 을 넘는 값은 거부»)
_LOCAL_STATE: dict = {}         # 마지막 로컬 판정 (진단용: applied·reason)


def _gate_running_now(now: Optional[float] = None) -> bool:
    """격리 회귀 게이트가 지금 도는가 (state/gate-isolated*.running.json · 주인 pid 살아 있음 · 3시간 이내 · 그 트리 결과 파일이 아직 없음/이전).
    판정 불가 = True (로컬 완화를 적용하지 않는 쪽 = 안전)."""
    import time as _t
    now = _t.time() if now is None else now
    st = ROOT / ".claude" / "state"
    try:
        _here = str(Path(__file__).resolve().parent)
        if _here not in sys.path:      # 설계 검증 반례: _policy 는 자주 불린다 — 부를 때마다 sys.path 가 늘지 않게
            sys.path.insert(0, _here)
        from proc_lock import pid_alive
        for f in st.glob("gate-isolated*.running.json"):
            try:
                info = json.loads(f.read_text(encoding="utf-8"))
                tree, pid, started = str(info.get("tree") or ""), int(info.get("pid") or 0), float(info.get("started") or 0)
            except (OSError, ValueError, TypeError):
                continue
            if not pid or now - started > 3 * 3600 or not pid_alive(pid, unknown=True):
                continue
            res = st / f"regression-gate.{tree[:12]}.json"
            if res.is_file() and res.stat().st_mtime >= started:
                continue
            return True
        return False
    except Exception:  # noqa: BLE001
        return True


def _apply_local_policy(pol: dict) -> dict:
    """12-25 사용자 «90프로로 하자 · 회사에 없으니 계속 90» + 임시 검토자 «이 PC 에만»:
    .claude/config/sandbox-policy.local.json {"mem_block_phys_pct": N} 이 있으면 multiagent RAM 표의 «신규 0» 시작선을 N 으로 (공용 표 경계 ~ 90 만 ·
    90 초과·숫자 아님·공용보다 낮음 = 거부) · git 제외·전파 제외(전파는 커밋 트리만) · 회귀 게이트가 도는 동안은 공용 값 ·
    pytest 중엔 기본 경로를 읽지 않음(이 PC 파일이 시험 기대를 바꾸지 않게 · 시험은 ORCH_SANDBOX_POLICY_LOCAL 로 경로 지정)."""
    _LOCAL_STATE.clear()
    env_p = os.environ.get(LOCAL_POLICY_ENV)
    if env_p:
        p = Path(env_p)
    elif "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        _LOCAL_STATE.update(applied=False, reason="시험 중 기본 경로 무시")
        return pol
    else:
        p = ROOT / ".claude" / "config" / "sandbox-policy.local.json"
    if not p.is_file():
        _LOCAL_STATE.update(applied=False, reason="로컬 파일 없음")
        return pol
    try:
        v = json.loads(p.read_text(encoding="utf-8")).get("mem_block_phys_pct")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            raise ValueError("mem_block_phys_pct 숫자 아님")
        v = float(v)
    except Exception as e:  # noqa: BLE001 — 깨진 파일 = 공용 값
        _LOCAL_STATE.update(applied=False, reason=f"로컬 파일 깨짐({type(e).__name__}) → 공용 값")
        return pol
    table = ((pol.get("agent_counts_by_memory") or {}).get("multiagent") or [])
    nz = [b for b in table if isinstance(b, dict) and int((b.get("range") or [0, 0])[1]) > 0 and b.get("lt") is not None]
    if not nz:
        _LOCAL_STATE.update(applied=False, reason="공용 표 형식 불명 → 공용 값")
        return pol
    edge = float(nz[-1]["lt"])
    if v > LOCAL_BLOCK_MAX or v < edge:
        _LOCAL_STATE.update(applied=False, reason=f"로컬 값 {v:g} 거부 (허용 {edge:g}~{LOCAL_BLOCK_MAX:g}) → 공용 값")
        return pol
    if _gate_running_now():
        _LOCAL_STATE.update(applied=False, reason="회귀 게이트 실행 중 → 공용 값")
        return pol
    import copy
    pol = copy.deepcopy(pol)
    for b in pol["agent_counts_by_memory"]["multiagent"]:
        if isinstance(b, dict) and b.get("lt") is not None and float(b["lt"]) == edge and int((b.get("range") or [0, 0])[1]) > 0:
            b["lt"] = v
    _LOCAL_STATE.update(applied=True, reason=f"이 PC 로컬 값 {v:g}% (공용 {edge:g}%)")
    return pol


def _policy() -> dict:
    p = ROOT / ".claude" / "config" / "sandbox-policy.json"
    try:
        pol = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    try:
        return _apply_local_policy(pol)
    except Exception:  # noqa: BLE001 — 로컬 덮어쓰기 실패가 공용 정책을 깨지 않게
        return pol


def commit_memory() -> dict:
    """가상 메모리(Commit) 사용량·한도·여유 (GB). RAM % 와 별개 지표다.
    2026-11-01 15:50 실측: RAM 68% 인데 commit 한도에 닿아 psutil 이 WinError 1455 (페이징 파일 부족) 로 실패.
    측정 불가 = measured False (0 으로 채우지 않는다)."""
    gb = lambda b: round(b / 1024 ** 3, 2)
    try:
        if os.name == "nt":
            import ctypes

            class _PI(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("CommitTotal", ctypes.c_size_t),
                            ("CommitLimit", ctypes.c_size_t), ("CommitPeak", ctypes.c_size_t),
                            ("PhysicalTotal", ctypes.c_size_t), ("PhysicalAvailable", ctypes.c_size_t),
                            ("SystemCache", ctypes.c_size_t), ("KernelTotal", ctypes.c_size_t),
                            ("KernelPaged", ctypes.c_size_t), ("KernelNonpaged", ctypes.c_size_t),
                            ("PageSize", ctypes.c_size_t), ("HandleCount", ctypes.c_ulong),
                            ("ProcessCount", ctypes.c_ulong), ("ThreadCount", ctypes.c_ulong)]
            pi = _PI()
            pi.cb = ctypes.sizeof(pi)
            if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
                return {"measured": False, "reason": "GetPerformanceInfo failed"}
            used, limit = pi.CommitTotal * pi.PageSize, pi.CommitLimit * pi.PageSize
            phys = pi.PhysicalAvailable * pi.PageSize          # R339: 물리 RAM 여유 (commit 과 별개 지표)
            phys_total = pi.PhysicalTotal * pi.PageSize        # 12-11: 사용자 RAM 표(agent_counts_by_memory)는 물리 RAM % 기준
        else:
            info = {}
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0]) * 1024
            used, limit = info["Committed_AS"], info["CommitLimit"]
            phys = info.get("MemAvailable")
            phys_total = info.get("MemTotal")
    except Exception as e:
        return {"measured": False, "reason": f"{type(e).__name__}: {e}"[:200]}
    if not limit:
        return {"measured": False, "reason": "commit limit 0"}
    out = {"measured": True, "used_gb": gb(used), "limit_gb": gb(limit), "free_gb": gb(limit - used),
           "percent": round(used * 100 / limit, 1)}
    if phys is not None:
        out["phys_free_gb"] = gb(phys)
        if phys_total:
            out["phys_total_gb"] = gb(phys_total)
            out["phys_percent"] = round((phys_total - phys) * 100 / phys_total, 1)
    return out


def gpu_status(run: Optional[callable] = None, windows: Optional[bool] = None) -> dict:
    """GPU 상태 탐지 — vendor · 총/가용 VRAM · utilization · source (nvidia-smi / cim / none).
    각 장치: {"vendor", "name", "total_mb", "used_mb", "free_mb", "util_pct", "shared_memory", "source", "status"}.
    전체: {"devices": [...], "status": "ok"|"none"|"unknown", "reason"}.

    R375 2026-12-14: NVIDIA nvidia-smi 우선 · 실패 시 Windows CIM (vendor·total_mb 만) · 둘 다 실패 → none.
    CIM AdapterRAM 상한 4GB(32비트) 감지 → unknown 마킹. shared_memory = 통합GPU 휴리스틱(Intel/AMD APU)."""
    out = {"devices": [], "status": "unknown", "reason": "측정 시작"}
    windows = (os.name == "nt") if windows is None else windows   # 시험은 인자로 (전역 os.name 변경 금지)
    failed = []                                        # 조회 실패 = UNKNOWN (GPU 없음과 구분 · 12-14 메인 검증)

    # 1. NVIDIA nvidia-smi (utilization·used 포함 풍부 정보)
    if shutil.which("nvidia-smi"):
        try:
            proc_run = run or subprocess.run
            result = proc_run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                creationflags=0x08000000 if os.name == "nt" else 0   # 창 방지 (CREATE_NO_WINDOW)
            )
            if result.returncode == 0:
                for line in result.stdout.strip().split("\n"):
                    if not line.strip():
                        continue
                    try:
                        parts = [p.strip() for p in line.split(",")]
                        if len(parts) < 4:
                            continue
                        name, total_str, used_str, util_str = parts[0], parts[1], parts[2], parts[3]
                        total_mb = int(float(total_str))
                        used_mb = int(float(used_str))
                        util_pct = int(float(util_str))
                        free_mb = max(0, total_mb - used_mb)
                        vendor = "nvidia" if "nvidia" in name.lower() or "tesla" in name.lower() else "other"
                        out["devices"].append({
                            "vendor": vendor, "name": name, "total_mb": total_mb, "used_mb": used_mb,
                            "free_mb": free_mb, "util_pct": util_pct, "shared_memory": False,
                            "source": "nvidia-smi", "status": "ok"
                        })
                    except (ValueError, IndexError):
                        continue
                if out["devices"]:
                    out["status"] = "ok"
                    out["reason"] = f"nvidia-smi: {len(out['devices'])}개 GPU"
                    return out
            else:
                failed.append(f"rc {result.returncode}")
        except (subprocess.TimeoutExpired, FileNotFoundError, Exception) as e:  # noqa: BLE001
            failed.append(type(e).__name__)
            pass  # fallback to CIM

    # 2. Windows CIM (PowerShell 호출) — vendor·total_mb 만 (utilization·used = unknown)
    if windows:
        try:
            proc_run = run or subprocess.run
            ps_script = (
                "Get-WmiObject Win32_VideoController | "
                "ForEach-Object { "
                "$ram = [uint64]$_.AdapterRAM; "
                "'{0}|{1}' -f $_.Name, $ram "
                "}"
            )
            result = proc_run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                creationflags=0x08000000 if os.name == "nt" else 0   # 창 방지 (CREATE_NO_WINDOW)
            )
            if result.returncode == 0:
                for line in result.stdout.strip().split("\n"):
                    if not line.strip():
                        continue
                    try:
                        parts = [p.strip() for p in line.split("|")]
                        if len(parts) < 2:
                            continue
                        name = parts[0]
                        # 4GB 상한 감지 — AdapterRAM 이 32비트로 제한되는 드라이버
                        try:
                            total_bytes = int(parts[1])
                        except (ValueError, IndexError):
                            continue

                        # VRAM 상태 판정
                        # CIM AdapterRAM 은 32비트 — 4GB 이상 장치는 상한(0xFFFFFFFF·4GiB)에서 잘림 → 그 값일 때만 실제 용량 미상 · 0 = 미보고
                        is_suspicious_cap = total_bytes in (4294967295, 4294967296) or total_bytes <= 0
                        total_mb = total_bytes // (1024 ** 2) if total_bytes > 0 else 0

                        # 벤더 판정
                        name_lower = name.lower()
                        if "nvidia" in name_lower or "tesla" in name_lower:
                            vendor = "nvidia"
                        elif "amd" in name_lower or "radeon" in name_lower:
                            vendor = "amd"
                        elif "intel" in name_lower:
                            vendor = "intel"
                        else:
                            vendor = "other"

                        # 통합 GPU 휴리스틱 (Intel/AMD APU)
                        is_shared = (vendor in ("intel", "amd") and ("integrated" in name_lower or "igpu" in name_lower.replace(" ", ""))) or "uhdgraphics" in name_lower.replace(" ", "")

                        status = "unknown" if is_suspicious_cap else "ok"
                        out["devices"].append({
                            "vendor": vendor, "name": name, "total_mb": total_mb, "used_mb": -1,  # -1 = unknown
                            "free_mb": -1, "util_pct": -1, "shared_memory": is_shared,
                            "source": "cim", "status": status
                        })
                    except (ValueError, IndexError):
                        continue

                if out["devices"]:
                    has_cap = any(d["status"] == "unknown" for d in out["devices"])
                    cap_note = " (일부 4GB 상한 감지)" if has_cap else ""
                    out["status"] = "ok"
                    out["reason"] = f"CIM: {len(out['devices'])}개 GPU{cap_note}"
                    return out
            else:
                failed.append(f"rc {result.returncode}")
        except (subprocess.TimeoutExpired, FileNotFoundError, Exception) as e:  # noqa: BLE001
            failed.append(type(e).__name__)
            pass

    # 3. 실패 — GPU 없음 또는 감지 불가
    if failed:
        out["status"] = "unknown"
        out["reason"] = f"GPU 조회 실패({', '.join(failed)}) — 미측정 (GPU 없음으로 보지 않음)"
        return out
    out["status"] = "none"
    out["reason"] = "GPU 미검출 또는 감지 도구 없음"
    return out


def gpu_admission(est_vram_mb: float, pol: Optional[dict] = None, status: Optional[dict] = None) -> dict:
    """GPU 자원 admission — GPU가 필요한 작업만 호출.
    allowed = True: 어떤 GPU 에서 (used+est)/total ≤ gpu_vram_max_pct (기본 80%) 그리고 util ≤ gpu_util_target_pct (기본 80%).
    unknown 또는 none → 선택 작업 보류 (hold) · 필수 작업은 판단 맡김.
    shared_memory 플래그 = RAM 에서도 나옴을 주의."""
    pol = _policy() if pol is None else pol
    cfg = pol.get("gpu_vram_max_pct", 80)  # 정책 기본값 없으면 80%
    util_tgt = pol.get("gpu_util_target_pct", 80)

    if status is None:
        status = gpu_status()
    import math as _m
    try:   # 8701ada5 판정: 음수·NaN·무한 추정 VRAM 거부 (허용으로 새지 않게) · 42bff423 판정: bool 거부
        if isinstance(est_vram_mb, bool):
            raise ValueError
        est_vram_mb = float(est_vram_mb)
        if not _m.isfinite(est_vram_mb) or est_vram_mb < 0:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return {"allowed": False, "level": "unknown", "reason": f"추정 VRAM 형식 오류({est_vram_mb!r}) — 판단 불가"}

    if status["status"] == "none":
        return {"allowed": False, "level": "none", "reason": "GPU 없음 — CPU 경로"}

    if status["status"] == "unknown":
        return {"allowed": False, "level": "unknown", "reason": "GPU 상태 미확인 — 선택 작업 보류"}

    # 각 GPU 중 조건을 만족하는 것이 있는지 확인
    measured = 0
    for device in status.get("devices", []):
        # source=cim 이면 used_mb = -1 (미확인) → 계산 불가 → skip (미측정 · 혼잡 아님)
        raw3 = (device.get("used_mb", -1), device.get("util_pct", -1), device.get("total_mb", 0))
        if any(isinstance(x, bool) for x in raw3):      # 42bff423 판정: bool 은 숫자로 받지 않음
            continue
        try:
            used_v, util_v, tot_v = (float(x) for x in raw3)
        except (TypeError, ValueError, OverflowError):
            continue
        # 8701ada5 판정: 비정상 범위(util 0~100 밖 · used > total · 비유한) = 미측정 (조용히 허용·혼잡 판정 X)
        if not all(_m.isfinite(x) for x in (used_v, util_v, tot_v)) or used_v < 0 or not (0 <= util_v <= 100) \
                or tot_v <= 0 or used_v > tot_v:
            continue
        measured += 1
        # 42bff423 판정: 검증한 float 값으로만 산술 (원본이 숫자 문자열이면 TypeError 나던 것)
        used_mb, util_pct, total_mb = used_v, util_v, tot_v

        would_use_pct = (used_mb + est_vram_mb) * 100 / total_mb
        can_use = would_use_pct <= cfg and util_pct <= util_tgt

        if can_use:
            shared_note = " (공유 RAM GPU)" if device.get("shared_memory") else ""
            return {
                "allowed": True, "level": "ok",
                "device": device.get("name", "?"), "vendor": device.get("vendor", "?"),
                "used_mb": used_mb, "total_mb": total_mb, "est_vram_mb": est_vram_mb,
                "would_use_pct": round(would_use_pct, 1), "util_pct": util_pct,
                "reason": f"{device.get('name', '?')}: ({used_mb:.0f}+{est_vram_mb:.0f})/{total_mb}MB = {would_use_pct:.1f}% · util {util_pct}%{shared_note}"
            }

    # 조건을 만족하는 GPU가 없음 — 측정된 장치가 하나도 없으면 혼잡(constrained)이 아니라 미측정(unknown)
    if status["status"] == "ok" and measured == 0:
        return {"allowed": False, "level": "unknown", "reason": "VRAM 사용량·util 미측정 장치뿐 (CIM 등) — 판단 불가"}
    if status["status"] == "ok":
        return {
            "allowed": False, "level": "constrained",
            "reason": f"모든 GPU가 혼잡 (임계값 VRAM {cfg}%, util {util_tgt}%)"
        }

    return {"allowed": False, "level": "unknown", "reason": "GPU 상태 불명확"}


def active_claude_sessions() -> Optional[int]:
    """지금 실행 중인 Claude Code 세션 수 = claude 실행 파일 프로세스 중 부모가 claude 가 아닌 것 (최상위) · 측정 불가 = None.
    12-11 사용자 지시 «세션 3개면 회귀 80분» — 같은 PC 의 다른 세션이 CPU 를 나눠 써 회귀가 느려지는 정도를 세션 수로 본다."""
    try:
        import psutil
        procs = {p.pid: p for p in psutil.process_iter(["name"])}
        names = {pid: (p.info.get("name") or "").lower() for pid, p in procs.items()}
        is_claude = lambda n: n in ("claude.exe", "claude")

        def parent(p):   # 부모는 claude 프로세스만 묻는다 — Windows psutil 은 물을 때마다 전체 목록을 새로 찍음 (12-17 실측 310개 4초)
            if "ppid" in p.info:
                return p.info["ppid"]
            try:
                return p.ppid()
            except psutil.Error:
                return None
        return sum(1 for pid, n in names.items() if is_claude(n) and not is_claude(names.get(parent(procs[pid]), "")))
    except Exception:  # noqa: BLE001
        return None


def gate_timeout_sec(pol: Optional[dict] = None, sessions: Optional[int] = None) -> dict:
    """12-11 사용자 지시: 회귀 게이트 제한 = 기준(1세션 40분) + 세션 하나 늘 때마다 20분 (2개 60 · 3개 80 · 4개 100분).
    값은 정책 gate_timeout (sandbox-policy.json) 한 곳 · 세션 수 측정 불가 = 기준값 · 상한 max_sec.
    12-15 사용자 결정: 120분 고정(기본=상한 7200 · 가산 0) — 정책 키가 빠져도 같은 값(종전 40분 대체값 X)."""
    pol = _policy() if pol is None else pol
    cfg = pol.get("gate_timeout") or {}
    bad: list = []
    base = _num(cfg.get("base_sec", 7200), 7200, 60, 86400, bad, "gate_timeout.base_sec")
    per = _num(cfg.get("per_extra_session_sec", 0), 0, 0, 86400, bad, "gate_timeout.per_extra_session_sec")
    cap = _num(cfg.get("max_sec", 7200), 7200, 60, 86400, bad, "gate_timeout.max_sec")
    n = active_claude_sessions() if sessions is None else sessions
    sec = base if not n else min(cap, base + per * max(0, int(n) - 1))
    return {"sec": int(sec), "sessions": n, "reason": (f"세션 {n}개 → {int(sec) // 60}분" if n else f"세션 수 측정 불가 → 기준 {int(base) // 60}분"),
            "invalid": bad}


def worker_cap(model: str, cm: Optional[dict] = None, pol: Optional[dict] = None, cfg_path: Optional[Path] = None) -> dict:
    """12-11 사용자 결정 «codex 2 · gemini 1 · 자원 상황에 따라 더 낮춤»: 모델별 동시 워커 수 = 설정(.claude/orca-workers-config.json workers.<모델>)
    과 RAM 표 multiagent 상한 중 작은 값 · 설정 없음 = RAM 표 값 · RAM 측정 불가 = 설정값과 1 중 작은 값(보수적) · 0 = 신규 실행 제한."""
    p = cfg_path or (Path(__file__).resolve().parents[2] / _names.physical_name("workers_config"))
    try:
        conf = int((json.loads(Path(p).read_text(encoding="utf-8")).get("workers") or {}).get(model))
    except Exception:  # noqa: BLE001
        conf = None
    if cm is None:                       # R375 ce4fcf09: 실제 워커 수 결정 = RAM 표 + CPU 여유 (측정 실패 = UNKNOWN 보수적)
        cm = dict(commit_memory(), cpu_percent=cpu_load())
    ram = agent_counts_by_memory("multiagent", cm, pol)
    lim = ram["max"] if ram.get("measured") else 1
    n = lim if conf is None else max(0, min(conf, lim))
    # 12-23 R375 7d59cb7b 판정 «공용 admission»: RAM 표는 물리 RAM 만 봐 commit 바닥(96%·물리 50%)에서도 2 → 공용 admission 이
    #   blocked(새 작업 0)면 0 · constrained·unknown 은 종전 값 유지 (측정 불완전이 필수 실행을 막지 않게 · 판정 실패 = 종전 값)
    adm_note = ""
    try:
        adm = memory_admission(cm, pol)
        if adm.get("level") == "blocked" and n > 0:
            n, adm_note = 0, " · 공용 admission blocked → 0"
    except Exception:  # noqa: BLE001
        pass
    return {"model": model, "workers": n, "config": conf, "ram_max": ram.get("max"), "ram_measured": ram.get("measured"),
            "reason": f"설정 {conf if conf is not None else '없음'} · {ram.get('reason')} → {n}{adm_note}"}


def agent_counts_by_memory(kind: str = "multiagent", cm: Optional[dict] = None, pol: Optional[dict] = None) -> dict:
    """12-11 사용자 지시: 물리 RAM 사용률 → 동시 실행 수 (min, recommended, max).
    kind = subagent (메인이 Agent 도구로 띄우는 수 · 권고) | multiagent (run_dag·Workflow 병렬 · memory_admission 이 강제).
    표·경계·환산 범위는 정책 agent_counts_by_memory (sandbox-policy.json) 한 곳 — 코드에 경계 숫자 없음.
    환산: 표는 16GB 기준 → 배수 = 총 RAM ÷ 기준(정책 min_scale~max_scale 로 자름) · 0 구간(대기·제한)은 모든 크기에서 0 ·
    0 이 아닌 구간은 최소 1 · 상한은 CPU 논리 코어 수. 측정 실패·정책 오류 = measured False · 1개 (보수적)."""
    import math
    pol = _policy() if pol is None else pol
    cfg = pol.get("agent_counts_by_memory") or {}
    cm = commit_memory() if cm is None else (cm or {})
    bands = cfg.get(kind)
    out = {"kind": kind, "measured": False, "min": 1, "recommended": 1, "max": 1}
    try:
        pct, total = float(cm["phys_percent"]), float(cm["phys_total_gb"])
        if not (math.isfinite(pct) and math.isfinite(total) and 0 <= pct <= 100 and total > 0):
            raise ValueError("범위 밖")
    except (KeyError, TypeError, ValueError) as e:
        out["reason"] = f"물리 RAM 측정 불가({type(e).__name__}) → 보수적 1개"
        return out
    if not isinstance(bands, list) or not bands:
        out["reason"] = f"정책 agent_counts_by_memory.{kind} 없음 → 보수적 1개"
        return out
    band = None
    for b in bands:
        try:
            if (b.get("le") is not None and pct <= float(b["le"])) or (b.get("lt") is not None and pct < float(b["lt"])) \
                    or (b.get("le") is None and b.get("lt") is None):
                band = b
                break
        except (TypeError, ValueError, AttributeError):
            continue
    try:
        lo0, hi0 = int(band["range"][0]), int(band["range"][1])
        ref = float(cfg.get("reference_total_gb") or 16)
        scale = min(max(round(total / ref, 1), float(cfg.get("min_scale", 0.5))), float(cfg.get("max_scale", 4.0)))   # OS 가 보는 용량(16GB→15.7)을 표기 용량으로
    except (TypeError, ValueError, KeyError, IndexError):
        out["reason"] = f"정책 agent_counts_by_memory.{kind} 형식 오류 → 보수적 1개"
        return out
    cores = os.cpu_count() or 1
    if hi0 <= 0:
        lo = hi = 0
    else:
        lo = min(max(1, int(lo0 * scale)), cores)
        hi = min(max(lo, int(hi0 * scale)), cores)
    edge = f"≤{band['le']}%" if band.get("le") is not None else (f"<{band['lt']}%" if band.get("lt") is not None else "그 이상")
    cpu_note, cpu = "", None
    if "cpu_percent" in cm and hi > 0:   # R375 ce4fcf09: CPU 축 (cm 에 측정값이 실려 올 때만 · 없으면 종전 RAM 표만)
        cpu = cpu_cap(cm.get("cpu_percent"), cores, pol)
        if cpu["state"] == "unknown":    # 미측정 = UNKNOWN → 보수적 admission (구간 최소값)
            hi = lo
        else:
            hi = max(1, min(hi, cpu["cap"]))   # CPU 가 꽉 차도 1개는 유지 (기아 방지 · RAM 0 구간은 위에서 0 유지)
            lo = min(lo, hi)
        cpu_note = f" · CPU {cpu['reason']} → 최대 {hi}"
    out.update({"measured": True, "min": lo, "recommended": (lo + hi) // 2, "max": hi, "phys_percent": pct,
                "phys_total_gb": total, "scale": round(scale, 2), "band": edge, "base": [lo0, hi0], "cpu": cpu,
                "reason": f"물리 RAM {pct}% (총 {total}GB · 배수 {scale:.2f}) · 구간 {edge} 기준 {lo0}~{hi0} → {lo}~{hi}"
                          + cpu_note + (" · 신규 실행 대기" if hi == 0 else "")})
    return out


def cpu_load(interval: float = 0.3) -> Optional[float]:
    """현재 전체 CPU 부하 % (psutil · interval 초 표본) · 측정 불가·비정상 = None (0 으로 채우지 않음)."""
    import math
    try:
        import psutil as _ps
        v = float(_ps.cpu_percent(interval=interval))
    except Exception:  # noqa: BLE001
        return None
    return v if math.isfinite(v) and 0.0 <= v <= 100.0 else None


def cpu_cap(load, cores: int, pol: Optional[dict] = None) -> dict:
    """R375 ce4fcf09: CPU 여유로 정한 동시 실행 상한 = 논리 코어 × (목표 − 현재 부하)% (목표 = 정책 gate_cpu_target_pct · 회귀 일꾼과 같은 정본).
    부하·목표가 없거나 비정상(NaN·범위 밖·형식 오류) = state unknown (호출부가 보수적으로 처리)."""
    import math
    pol = _policy() if pol is None else pol
    try:
        ld = float(load)
        tg = float((pol or {}).get("gate_cpu_target_pct", 80))
        if not (math.isfinite(ld) and 0 <= ld <= 100 and math.isfinite(tg) and 0 < tg <= 100):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return {"state": "unknown", "cap": None, "load": load, "reason": f"부하 [UNKNOWN 미측정]({load!r}) → 보수적 최소값"}
    cap = int(max(1, cores) * max(0.0, tg - ld) / 100)
    return {"state": "measured", "cap": cap, "load": ld, "target": tg,
            "reason": f"부하 {ld:.0f}% · 목표 {tg:g}% · 코어 {cores} → 여유 상한 {cap}"}


def local_llm_models(pol: Optional[dict] = None, home: Optional[Path] = None, env: Optional[dict] = None) -> dict:
    """설치된 로컬 LLM 모델 발견 (다운로드·실행 없이 메타데이터만 · R375 LOCAL-LLM-CAPABILITY «메타데이터 진단 우선»).
    Ollama: <OLLAMA_MODELS 또는 ~/.ollama/models>/manifests/**/<tag> 의 model 층 크기 + config blob 의 model_type(예 «8.0B»)·file_type.
    gguf: 정책 local_llm.gguf_dirs 아래 *.gguf (파일 크기 · 이름의 «7B» 같은 표기로 매개변수 수 · 없으면 None).
    → {"models": [{"name","params_b","size_gb","quant","source"}], "status": ok|none|unknown, "reason"}"""
    import re
    pol = _policy() if pol is None else pol
    cfg = pol.get("local_llm") or {}
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    out, bad = [], []

    def pb(txt):
        m = re.search(r"(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", str(txt or ""))
        return float(m.group(1)) if m else None
    root = Path(env.get("OLLAMA_MODELS") or (home / ".ollama" / "models"))
    man = root / "manifests"
    try:
        files = [f for f in man.rglob("*") if f.is_file()] if man.is_dir() else []
    except OSError as e:
        files, _ = [], bad.append(f"Ollama 목록 읽기 실패({type(e).__name__})")
    for f in files:
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
            lay = [x for x in m.get("layers") or [] if str(x.get("mediaType", "")).endswith(".model")]
            size = sum(int(x.get("size") or 0) for x in lay)
            conf = {}
            dg = str((m.get("config") or {}).get("digest") or "").replace(":", "-")
            if dg and (root / "blobs" / dg).is_file():
                conf = json.loads((root / "blobs" / dg).read_text(encoding="utf-8"))
            rel = f.relative_to(man).parts
            out.append({"name": f"{rel[-2]}:{rel[-1]}" if len(rel) >= 2 else f.name, "params_b": pb(conf.get("model_type")),
                        "size_gb": round(size / 2 ** 30, 2) if size else None, "quant": conf.get("file_type"), "source": "ollama"})
        except (OSError, ValueError, TypeError, AttributeError) as e:
            bad.append(f"{f.name} 해석 실패({type(e).__name__})")
    for d0 in cfg.get("gguf_dirs") or []:
        d1 = Path(str(d0).replace("~", str(home), 1)) if str(d0).startswith("~") else Path(str(d0))
        try:
            for g in (d1.rglob("*.gguf") if d1.is_dir() else []):
                out.append({"name": g.stem, "params_b": pb(g.stem), "size_gb": round(g.stat().st_size / 2 ** 30, 2),
                            "quant": None, "source": "gguf"})
        except OSError as e:
            bad.append(f"{d1.name} 읽기 실패({type(e).__name__})")
    st = "ok" if out else ("unknown" if bad else "none")
    return {"models": out, "status": st, "reason": " · ".join(bad) or f"모델 {len(out)}개"}


def local_llm_status(pol: Optional[dict] = None, cm: Optional[dict] = None, gpu: Optional[dict] = None,
                     models: Optional[dict] = None, running: Optional[bool] = None) -> dict:
    """MODS «Local LLM» 한 줄 판정 (R375 LOCAL-LLM-MODS-COMPACT · 2026-12-08 사용자 허락).
    등급(정책 display_tiers_b)마다 필요 메모리 = 설치된 같은 등급 모델의 실제 크기(±tier_match_ratio) 또는 [추정] 매개변수×est_gb_per_b_param
    + est_overhead_gb. 비교 대상 = 물리 RAM + GPU 가용 VRAM:
      ✓ 지금 병행 가능 (현재 여유 − min_phys_free_gb 안) · △ 조건부 (PC 총량엔 들어가나 지금 부하로는 X · 단독 실행 시) ·
      ✕ 불가 (총량 초과) · ? UNKNOWN (메모리 측정 실패 · 정책 형식 오류).
    GPU 미측정은 0 으로 보고 «GPU 미측정» 을 사유에 남김 (보수적 · 확정 가능으로 올리지 않음)."""
    import math
    pol = _policy() if pol is None else pol
    cfg = pol.get("local_llm") or {}
    cm = commit_memory() if cm is None else (cm or {})
    gpu = gpu_status() if gpu is None else (gpu or {})
    models = local_llm_models(pol) if models is None else (models or {})
    if running is None:
        try:
            import psutil
            running = any((p.info.get("name") or "").lower().startswith("ollama") for p in psutil.process_iter(["name"]))
        except Exception:  # noqa: BLE001
            running = None
    mode = str(cfg.get("mode") or "off").lower()
    out = {"tiers": [], "mode": mode, "running": running, "models": models.get("models") or [], "models_status": models.get("status"),
           "notes": []}
    try:
        tiers = [float(x) for x in cfg["display_tiers_b"]]
        per_b, ovh = float(cfg["est_gb_per_b_param"]), float(cfg["est_overhead_gb"])
        ratio = float(cfg.get("tier_match_ratio", 0.25))
        if not (tiers and all(math.isfinite(x) and x > 0 for x in tiers) and math.isfinite(per_b) and per_b > 0
                and math.isfinite(ovh) and ovh >= 0 and 0 <= ratio < 1):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        out["notes"].append("정책 local_llm 형식 오류 → 전부 UNKNOWN")
        out["tiers"] = [{"b": None, "mark": "?", "why": "정책 오류"}]
        return out
    try:
        total = float(cm["phys_total_gb"])
        free = float(cm["phys_free_gb"])
        if not (math.isfinite(total) and math.isfinite(free) and total > 0 and 0 <= free <= total):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        total = free = None
        out["notes"].append("물리 RAM 측정 실패")
    vt = vf = 0.0
    if gpu.get("status") == "ok":
        for dv in gpu.get("devices") or []:
            if dv.get("shared_memory"):
                continue                          # 통합 GPU = RAM 공유 → 중복 계산 X
            try:
                vt += float(dv.get("total_mb") or 0) / 1024
                vf += float(dv.get("free_mb") if dv.get("free_mb") is not None else 0) / 1024
            except (TypeError, ValueError):
                pass
    elif gpu.get("status") == "unknown":
        out["notes"].append("GPU 미측정(0 으로 계산)")
    keep = float(pol.get("min_phys_free_gb", 0) or 0)
    for b in tiers:
        inst = [m for m in out["models"] if m.get("params_b") and m.get("size_gb") and abs(m["params_b"] - b) <= b * ratio]
        if inst:
            need, basis = min(m["size_gb"] for m in inst) + ovh, "설치 모델 실측 크기"
        else:
            need, basis = b * per_b + ovh, "[추정]"
        if total is None:
            mark = "?"
        elif need <= max(0.0, free - keep) + vf:
            mark = "✓"
        elif need <= max(0.0, total - keep) + vt:
            mark = "△"
        else:
            mark = "✕"
        out["tiers"].append({"b": b, "mark": mark, "need_gb": round(need, 1), "basis": basis, "installed": bool(inst)})
    out["avail_gb"] = None if free is None else round(max(0.0, free - keep) + vf, 1)
    out["cap_gb"] = None if total is None else round(max(0.0, total - keep) + vt, 1)
    return out


def local_llm_line(st: dict) -> str:
    """MODS 한 줄 본문 «7B ✓ · 14B △ · 32B ✕ │ 끔 · 미설치» (한글 · 상세 근거는 agent-counts 의 llm)."""
    def b(x):
        return "?" if x is None else ("%g" % x)
    tiers = " · ".join(f"{b(t['b'])}B {t['mark']}" if t.get("b") is not None else t["mark"] for t in st.get("tiers") or [])
    mode = {"off": "끔", "auto": "자동"}.get(st.get("mode"), str(st.get("mode")))
    n = len(st.get("models") or [])
    inst = (f"설치 {n}" if n else ("설치 확인 불가" if st.get("models_status") == "unknown" else "미설치"))
    run = "실행 중" if st.get("running") else ("대기" if n else "")
    return f"{tiers} │ {mode} · {inst}" + (f" · {run}" if run else "")

def _volume_key(p: Path) -> str:
    """경로가 속한 볼륨 식별 — Windows = mount point (GetVolumePathNameW) · POSIX = st_dev · unknown."""
    try:
        rp = p.resolve()
    except OSError:
        rp = p

    # Windows: GetVolumePathNameW 로 실제 mount point 찾기 (같은 드라이브 내 다른 볼륨 구분)
    if os.name == "nt":
        try:
            import ctypes
            # 존재하는 경로까지 올라가기 (비존재 경로 허용)
            q = rp
            while not q.exists() and q != q.parent:
                q = q.parent
            path_str = str(q)
            buf_size = 512
            buf = ctypes.create_unicode_buffer(buf_size)
            ret = ctypes.windll.kernel32.GetVolumePathNameW(
                ctypes.c_wchar_p(path_str),
                ctypes.byref(buf),
                buf_size
            )
            if ret:
                mount_point = buf.value.rstrip("\\").upper()
                if mount_point:
                    return mount_point
        except Exception:  # noqa: BLE001
            pass
        # R375 7d3f 보완 (54dc28f8 판정): API 실패 뒤 splitdrive 로 추측하면 실제 마운트 미확인을 ok 로 만든다 → unknown
        return "unknown"

    # POSIX: st_dev (file system device number)
    try:
        q = rp
        while not q.exists() and q != q.parent:
            q = q.parent
        return f"dev:{os.stat(q).st_dev}"
    except OSError:
        pass

    return "unknown"


def volume_guard(paths=None, write_paths: Optional[dict] = None, est_write_bytes: int = 0, pol: Optional[dict] = None, usage=None) -> dict:
    """R375 7d3f2f6a (12-13): 병렬도·쓰기 작업 조절용 볼륨 여유 — 실제 작업 폴더·임시 폴더·증거·로그·DB·시험 출력 경로가 속한 볼륨을
    동적으로 찾아 볼륨마다 가용 바이트·사용률 · 기준 = 정책 min_free_gb(기존) + 예상 쓰기량 · 조회 실패 = unknown (ok 로 세지 않음).
    write_paths: 경로→예상쓰기바이트 dict (path→int) · None 이면 est_write_bytes 를 모든 path 에 적용 (backward compat).
    반환: {"volumes": [{volume, paths, free_gb, used_percent, expected_write_gb, status: ok|low|unknown, why}], "write_ok": bool|None, "reason"}
    write_ok = 모두 ok → True · 하나라도 low → False (그 볼륨 쓰기·대형 시험 보류 · 읽기 전용은 계속) · low 없이 unknown 있음 → None."""
    pol = _policy() if pol is None else pol
    usage = usage or shutil.disk_usage
    if paths is None and write_paths:
        paths = list(write_paths)                      # 쓰기 경로만 받으면 그 경로들의 볼륨을 본다
    if paths is None:
        paths = [ROOT, Path(tempfile.gettempdir()), ROOT / ".claude" / "state", ROOT / ".claude" / "logs",
                 ROOT / ".ai-collab" / "evidence", SANDBOX_ROOT]

    # 정책 검증: min_free_gb 는 양수 유한값이어야 함 (NaN·negative·non-numeric → unknown)
    min_free = None
    try:
        import math
        val = float(pol.get("min_free_gb", 10))
        if math.isfinite(val) and val >= 0:
            min_free = val * 1024 ** 3
    except (TypeError, ValueError):
        pass

    # 볼륨별 경로 그룹화 + 예상 쓰기량 집계
    write_paths = write_paths or {}
    groups: dict = {}
    volume_writes: dict = {}
    bad_est: dict = {}   # 볼륨 → 형식 오류 경로 (NaN·무한·음수·숫자 아님 = 예외·0 으로 숨기지 않고 unknown)
    import math as _m
    for p in paths:
        p_str = "" if p is None else str(p)
        vk = _volume_key(Path(p_str)) if p_str.strip() else "unknown"   # 빈 경로 = 현재 폴더로 추측하지 않음
        groups.setdefault(vk, []).append(p_str)
        # 각 path 의 예상 쓰기량 (write_paths 있으면 그것, 없으면 est_write_bytes)
        est = write_paths.get(p_str, write_paths.get(p, est_write_bytes)) if write_paths else est_write_bytes
        try:
            fe = float(est)
            ok_est = _m.isfinite(fe) and fe >= 0 and not isinstance(est, bool)
        except (TypeError, ValueError, OverflowError):
            ok_est = False
        if not ok_est:
            bad_est.setdefault(vk, []).append(p_str)
            continue
        volume_writes[vk] = volume_writes.get(vk, 0) + int(fe)

    vols = []
    for vk, ps in groups.items():
        ent = {"volume": vk, "paths": ps}
        if vk == "unknown" or not all(str(x).strip() for x in ps):
            ent.update(status="unknown", why="빈 경로 또는 볼륨 식별 실패")
            vols.append(ent)
            continue
        if vk in bad_est:
            ent.update(status="unknown", why="예상 쓰기량 형식 오류: " + ", ".join(bad_est[vk]))
            vols.append(ent)
            continue
        est_vol = volume_writes.get(vk, 0)
        try:
            q = Path(ps[0])
            while not q.exists() and q != q.parent:
                q = q.parent
            u = usage(str(q))
            free, total = int(u.free), int(u.total)
            if total <= 0:
                raise ValueError("용량 0")
            ent.update(free_gb=round(free / 1024 ** 3, 2), used_percent=round(100 * (total - free) / total, 1),
                       expected_write_gb=round(est_vol / 1024 ** 3, 2))
            if min_free is None:
                ent.update(status="unknown", why="정책 min_free_gb 형식 오류")
            elif free - est_vol < min_free:
                ent.update(status="low", why=f"가용 {ent['free_gb']}GB - 예상 쓰기 {ent['expected_write_gb']}GB < 최소 {min_free / 1024 ** 3:g}GB")
            else:
                ent.update(status="ok", why="")
        except (OSError, ValueError, AttributeError) as e:
            ent.update(status="unknown", why=f"조회 실패({type(e).__name__})")
        vols.append(ent)
    sts = {v["status"] for v in vols}
    write_ok = False if "low" in sts else (None if "unknown" in sts else True)
    reason = " · ".join(f"{v['volume']} {v['status']}" + (f"({v['why']})" if v["why"] else "") for v in vols)
    return {"volumes": vols, "write_ok": write_ok, "reason": reason}


ADMISSION_LEVELS = ("normal", "constrained", "blocked", "unknown")
# 12-23 실행 증명(b522fc18) 발견: reserve_memory 가 _MemBook(이 잠금) 안에서 admission_now(같은 잠금)를 불러 재진입 불가 Lock 에서
#   자기 자신을 기다렸다(pytest 밖 rc 124 · run_dag 경로) → 같은 스레드 재진입 허용(RLock) · 두 곳의 OS 파일 잠금은 서로 다른 파일
# 잠금 순서 (바깥 → 안 · 반대 순서 금지): ① 이 스레드 잠금 → ② 예약 장부 파일 잠금(_MemBook · <장부>.lock)
#   → ③ 히스테리시스 기록 파일 잠금(admission_now · <기록>.lock). admission_now 단독 호출은 ①→③ 만 잡는다.
#   ③ 을 쥔 채 ② 를 잡는 경로는 없다(있으면 프로세스 간 교차 대기) · ②·③ 은 비차단 시도 + 횟수 상한이라 무한 대기 없음.
#   같은 스레드에서 _MemBook 을 겹쳐 열지 말 것 — ② 는 fd 단위라 재진입이 안 되어 안쪽이 잠금 실패(ok=False)로 끝난다.
_ADM_THREAD_LOCK = threading.RLock()


def _num(raw, default: float, lo: float, hi: float, bad: list, key: str) -> float:
    """정책·환경 값 검증 — 숫자 아님·NaN·무한·범위 밖이면 기본값 + 진단 기록 (잘못된 설정이 판정을 느슨하게 만들지 않게)."""
    import math
    try:
        v = float(raw)
        if math.isfinite(v) and lo <= v <= hi:
            return v
    except (TypeError, ValueError):
        pass
    bad.append(key)
    return default


def admission_thresholds(pol: Optional[dict] = None) -> dict:
    """R375 메모리 압박: 공통 admission 임계값 정본 (sandbox-policy.json · 환경 변수 우선 · 값 검증).
    예전에는 memory_gate(90%)·broker(80/90)·회귀 게이트(80/75/90) 가 숫자를 각자 들고 있었다."""
    pol = _policy() if pol is None else pol
    bad: list = []

    def g(env, key, d, lo, hi):
        return _num(_names.env_get(env, pol.get(key, d)), d, lo, hi, bad, key)

    t = {"constrained_pct": g("ORCH_MEM_CONSTRAINED_PERCENT", "mem_constrained_percent", 80, 1, 100),
         "block_pct": g("ORCH_MAX_COMMIT_PERCENT", "max_commit_percent", 90, 1, 100),
         "resume_pct": g("ORCH_MEM_RESUME_PERCENT", "mem_resume_percent", 75, 0, 100),
         "min_free_gb": g("ORCH_MIN_COMMIT_FREE_GB", "min_commit_free_gb", 2, 0, 1024),
         "min_phys_free_gb": g("ORCH_MIN_PHYS_FREE_GB", "min_phys_free_gb", 1, 0, 1024),
         "task_est_gb": g("ORCH_TASK_EST_GB", "agent_est_gb", 1.0, 0, 64),
         "margin": g("ORCH_ESTIMATE_MARGIN", "estimate_margin", 1.2, 1, 10),
         "max_parallel": int(g("ORCH_AGENT_MAX_PARALLEL", "agent_max_parallel", 3, 1, 64)),
         "constrained_parallel": int(g("ORCH_MEM_CONSTRAINED_PARALLEL", "mem_constrained_parallel", 1, 1, 64)),
         "state_ttl_sec": g("ORCH_MEM_STATE_TTL_SEC", "mem_state_ttl_sec", 3600, 1, 86400),
         # R375 사용자 합의 8: 완화(더 느슨한 단계로) 전환은 최소 유지 시간이 지나야 — 경계에서 단일↔다중이 진동하지 않게 (강화는 즉시)
         "min_hold_sec": g("ORCH_MEM_MIN_HOLD_SEC", "mem_min_hold_sec", 60, 0, 3600)}
    t["block_pct"] = max(t["block_pct"], t["constrained_pct"])        # 상한 < 진입선 = 설정 실수 → 진입선으로
    t["resume_pct"] = min(t["resume_pct"], t["constrained_pct"])      # 재개선 > 진입선 = 진동 → 진입선으로
    t["gap"] = t["constrained_pct"] - t["resume_pct"]
    t["invalid"] = bad[:10]                                            # 진단은 상한 있게
    return t


def _measure_problems(cm: dict) -> list:
    """R375 2차 검토: measured·percent 만 보면 free/phys 누락·NaN·inf 가 정상으로 통과했다.
    판정에 쓰는 필드 전부 유한·범위 검사 · 측정 시각(ts)이 있으면 신선도(60초)도 · 문제 목록 (빈 목록 = 정상)."""
    import math
    if not isinstance(cm, dict) or not cm.get("measured"):
        return ["measured"]
    out = []
    for k, lo, hi in (("percent", 0, 100), ("free_gb", -1e6, 1e6), ("phys_free_gb", 0, 1e6)):
        try:
            v = float(cm.get(k))
            if not (math.isfinite(v) and lo <= v <= hi):
                out.append(k)
        except (TypeError, ValueError):
            out.append(k)
    if "phys_percent" in cm:   # R375 eef8804a: 키가 있는데 NaN·None·범위 밖이면 물리 RAM 표가 «측정 불가 → 보수 1» 로 빠지며 단계는 normal(선택 작업 안 미룸)로
        try:                   #   남던 빈틈 → 측정 불완전(unknown 경로). 키가 아예 없는 옛 측정값은 종전 판정 그대로 (기존 계약)
            v = float(cm.get("phys_percent"))
            if not (math.isfinite(v) and 0 <= v <= 100):
                out.append("phys_percent")
        except (TypeError, ValueError):
            out.append("phys_percent")
    if cm.get("ts") is not None:
        try:
            ts = float(cm["ts"])
            if not math.isfinite(ts):
                out.append("ts")                          # NaN 은 abs 비교를 통과했다 (R375 3차 검토)
            elif abs(time.time() - ts) > 60:
                out.append("stale")
        except (TypeError, ValueError):
            out.append("ts")
    return out


def memory_admission(cm: Optional[dict] = None, pol: Optional[dict] = None, prior: Optional[str] = None,
                     est_gb: Optional[float] = None) -> dict:
    """공통 자원 admission — 실제 commit·물리 여유와 작업당 예상 비용(est_gb · 없으면 정책 agent_est_gb)으로
    단계와 «지금 새로 시작해도 되는 작업 수»(max_parallel)를 정한다 (순수 함수).
    normal = 정책 동시 실행 · constrained = 선택 작업 미룸·동시 실행 축소 · blocked = 새 작업 시작 X (0)
    · unknown = 측정 불가: 필수 작업은 막지 않되(memory_gate 통과) 선택 작업은 constrained 처럼 제한 (최대 병렬 복귀 X).
    max_parallel 은 여유 예산으로도 깎인다: (여유 − 최소) ÷ (작업당 비용 × 여유율) — 여러 작업이 같은 여유를 중복 소비하지 않게.
    히스테리시스(prior = 직전 단계): constrained 는 resume_pct 아래 · blocked 는 block_pct-gap 아래로 내려가야 풀린다."""
    pol = _policy() if pol is None else pol
    t = admission_thresholds(pol)
    cm = commit_memory() if cm is None else (cm or {})
    per = t["task_est_gb"] if est_gb is None else _num(est_gb, t["task_est_gb"], 0, 64, t["invalid"], "est_gb")
    bad = _measure_problems(cm)
    if bad and "stale" not in bad:   # 부분 측정이어도 유효한 필드만으로 blocked 가 확정되면 blocked (unknown 이 더 느슨해지지 않게)
        import math

        def ok(k):
            try:
                return k not in bad and math.isfinite(float(cm.get(k)))
            except (TypeError, ValueError):
                return False
        need0 = per * t["margin"]
        hits = [f"commit {cm['percent']}%" for _ in [0] if ok("percent") and float(cm["percent"]) > t["block_pct"]]
        hits += ["commit 여유 부족" for _ in [0] if ok("free_gb") and float(cm["free_gb"]) - need0 < t["min_free_gb"]]
        hits += ["물리 RAM 여유 부족" for _ in [0]
                 if ok("phys_free_gb") and float(cm["phys_free_gb"]) - need0 < t["min_phys_free_gb"]]
        if hits:
            return {"level": "blocked", "max_parallel": 0, "defer_optional": True, "commit": cm, "measure_invalid": bad,
                    "reason": f"가상 메모리(commit) {cm.get('used_gb')}/{cm.get('limit_gb')}GB · 여유 {cm.get('free_gb')}GB"
                              f" · 측정 불완전({', '.join(bad)})이지만 {' · '.join(hits)} → blocked · 새로 시작 가능 0",
                    "thresholds": t}
    if bad:
        return {"level": "unknown", "max_parallel": min(t["max_parallel"], t["constrained_parallel"]),
                "defer_optional": True, "commit": cm, "measure_invalid": bad,
                "reason": f"측정 불완전({', '.join(bad)}) — 필수 작업은 계속 · 선택 작업 제한", "thresholds": t}
    pct, free, phys = float(cm["percent"]), float(cm["free_gb"]), float(cm["phys_free_gb"])
    need = per * t["margin"]
    low_commit = free - need < t["min_free_gb"]
    low_phys = phys - need < t["min_phys_free_gb"]
    if low_commit or low_phys or pct > t["block_pct"]:
        level = "blocked"
    else:
        level = "constrained" if pct >= t["constrained_pct"] else "normal"
    held = ""
    if prior == "blocked" and level != "blocked" and pct > t["block_pct"] - t["gap"]:
        level, held = "blocked", f"회복 대기 ({t['block_pct'] - t['gap']:.0f}% 아래에서 해제)"
    elif prior in ("constrained", "blocked") and level == "normal" and pct >= t["resume_pct"]:
        level, held = "constrained", f"회복 대기 ({t['resume_pct']:.0f}% 아래에서 해제)"
    par = {"normal": t["max_parallel"], "constrained": min(t["max_parallel"], t["constrained_parallel"]),
           "blocked": 0}[level]
    ram = agent_counts_by_memory("multiagent", cm, pol) if "phys_percent" in cm else None
    if ram and ram.get("measured") and level != "blocked":   # 12-11 사용자 RAM 표: 물리 RAM 구간이 동시 실행 수를 정함 (0 = 신규 실행 제한)
        if ram["max"] <= 0:
            level, par = "blocked", 0
        else:
            par = ram["max"] if level == "normal" else min(par, ram["max"])
    if par and need > 0:
        par = max(0, min(par, int(min((free - t["min_free_gb"]) / need, (phys - t["min_phys_free_gb"]) / need))))
    why = ("commit 여유 부족" if low_commit else "") or ("물리 RAM 여유 부족" if low_phys else "")
    reason = (f"가상 메모리(commit) {cm.get('used_gb')}/{cm.get('limit_gb')}GB ({pct}%) · 여유 {free}GB · 물리 여유 {phys}GB"
              f" · 작업당 {need:.2f}GB → {level} · 새로 시작 가능 {par}" + (f" · {why}" if why else "")
              + (f" · {held}" if held else "") + (f" · RAM 표: {ram['reason']}" if ram and ram.get("measured") else ""))
    return {"level": level, "max_parallel": par, "defer_optional": level != "normal", "commit": cm,
            "reason": reason, "thresholds": t, "ram_table": ram}


def _admission_state_path() -> Optional[Path]:
    """히스테리시스 기록 위치 — 운영/시험 경계 분리: 시험 root 면 그 안 · pytest 실행 중이면 기록 안 함
    (시험끼리·운영 state 와 직전 단계를 공유하지 않게 · 기록 시험은 ORCH_MEM_ADMISSION_STATE 로 명시)."""
    env = _names.env_get("ORCH_MEM_ADMISSION_STATE", "").strip()
    if env:
        return Path(env)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    if not IS_OPERATIONAL_ROOT:
        return STATE_FILE.with_name("_memory-admission.json")
    return OPERATIONAL_STATE_FILE.with_name("memory-admission.json")


def _read_prior(path: Path, ttl: float, with_since: bool = False):
    """직전 단계 — 없음·손상·미래 시각(시계 오류)·TTL 지남·모르는 값 = None.
    with_since=True 면 (단계, 그 단계에 들어선 시각 since · 없으면 ts) — 합의 8 최소 유지 시간 판정용."""
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
        ts, lvl = float(st.get("ts", 0)), st.get("level")
        since = float(st.get("since", ts))
    except Exception:  # noqa: BLE001
        return (None, None) if with_since else None
    now = time.time()
    if not (now - ttl <= ts <= now + 60) or lvl not in ("normal", "constrained", "blocked"):
        return (None, None) if with_since else None
    if not (since <= now + 60):
        since = ts
    return (lvl, since) if with_since else lvl


_LEVEL_RANK = {"normal": 0, "unknown": 1, "constrained": 2, "blocked": 3}


def execution_grade(adm: dict) -> dict:
    """R375 사용자 합의 8: 단계 → 실행 등급 (정책 이름표 · 임계값은 admission_thresholds 정본 · 등급별 숫자 하드코딩 X).
    S = 다중(정책 max_parallel) · A = 제한 다중(측정 불완전 등 · 선택 작업 제한) · B = 단일(constrained) · C = 최소 복구(새 작업 0 · 진행 중 작업은 끄지 않음)."""
    lvl, par = adm.get("level"), int(adm.get("max_parallel") or 0)
    # 6468f2a4: 등급은 단계(level)로 정하고 설명의 허용량은 실제 max_parallel 그대로 (정책이 constrained_parallel≥2 여도 «단일» 이라 쓰지 않음)
    if lvl == "blocked" or par == 0:
        g, d = "C", "최소 복구 — 새 작업 시작 X (활성 작업 무단 종료 X)"
    elif lvl == "unknown":
        g, d = "A", f"제한 실행 — 측정 불완전 · 선택 작업 제한 · 새로 시작 최대 {par}"
    elif lvl == "constrained":
        g, d = "B", ("단일 실행" if par == 1 else f"제한 실행 (최대 {par})") + " — 선택 작업 미룸"
    else:
        g, d = "S", f"다중 실행 (최대 {par})"
    return {"grade": g, "desc": d, "max_parallel": par}


def admission_now(cm: Optional[dict] = None, pol: Optional[dict] = None, est_gb: Optional[float] = None) -> dict:
    """memory_admission + 직전 단계 읽기·기록 (프로세스 간 히스테리시스).
    읽기-판정-쓰기는 스레드 잠금 + OS 잠금(proc_lock.try_lock · 주인이 죽으면 커널이 해제) 안에서 한다.
    잠금을 0.5초 안에 못 잡거나 기록이 실패하면 기록 없이 판정 (판정 자체는 항상 돌려준다 · state_written 으로 구분)."""
    pol = _policy() if pol is None else pol
    path = _admission_state_path()
    t = admission_thresholds(pol)
    if not path:
        adm = memory_admission(cm, pol, None, est_gb)
        adm["prior"], adm["state_written"] = None, False
        adm.update(execution_grade(adm))
        return adm
    pl, fd = None, None
    with _ADM_THREAD_LOCK:
        try:
            _here_dir = str(Path(__file__).resolve().parent)
            if _here_dir not in sys.path:   # 설계 검증 같은 개념: 부를 때마다 sys.path 가 늘던 것
                sys.path.insert(0, _here_dir)
            import proc_lock as pl
            for _ in range(10):
                fd = pl.try_lock(str(path) + ".lock")
                if fd is not None:
                    break
                time.sleep(0.05)
        except Exception:  # noqa: BLE001 — 잠금 모듈 없음 = 기록 안 함
            pl, fd = None, None
        try:
            prior, since = _read_prior(path, t["state_ttl_sec"], with_since=True)
            adm = memory_admission(cm, pol, prior, est_gb)
            adm["prior"], adm["state_written"] = prior, False
            now = time.time()
            # 합의 8 최소 유지 시간: 직전보다 «느슨한» 단계로 가려 해도 직전 단계에 들어선 지 min_hold_sec 가 안 지났으면 직전 단계 유지
            if (prior and since and adm["level"] != "unknown" and _LEVEL_RANK[adm["level"]] < _LEVEL_RANK[prior]
                    and now - since < t["min_hold_sec"]):
                keep = memory_admission(cm, pol, None, est_gb) if prior != "blocked" else None
                par = 0 if prior == "blocked" else min(t["max_parallel"], t["constrained_parallel"], int((keep or {}).get("max_parallel") or 0))
                adm.update({"level": prior, "max_parallel": par, "defer_optional": True,
                            "reason": adm["reason"] + f" · 최소 유지 {t['min_hold_sec']:.0f}초 미충족 → {prior} 유지 ({now - since:.0f}초 경과)"})
            new_since = since if (prior == adm["level"] and since) else now
            adm.update(execution_grade(adm))
            adm["since"] = new_since
            if fd is not None and adm["level"] != "unknown":
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                    tmp.write_text(json.dumps({"level": adm["level"], "percent": adm["commit"].get("percent"),
                                               "ts": now, "since": new_since}), encoding="utf-8")
                    os.replace(tmp, path)
                    adm["state_written"] = True
                except Exception:  # noqa: BLE001 — 기록 실패는 판정에 영향 없음
                    pass
            return adm
        finally:
            if fd is not None and pl is not None:
                pl.release(fd)


def _mem_reservation_path() -> Optional[Path]:
    """R375 2차 검토 P0: 호스트 공통 메모리 예약 장부 — 운영/시험 경계는 히스테리시스 기록과 같다."""
    env = _names.env_get("ORCH_MEM_RESERVATIONS", "").strip()
    if env:
        return Path(env)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    if not IS_OPERATIONAL_ROOT:
        return STATE_FILE.with_name("_memory-reservations.json")
    return OPERATIONAL_STATE_FILE.with_name("memory-reservations.json")


def _proc_start(pid: int) -> Optional[float]:
    """프로세스 시작 시각 (PID 재사용 구분) · 확인 불가 = None · 없는 프로세스 = -1."""
    try:
        import psutil
        return round(psutil.Process(int(pid)).create_time(), 3)
    except Exception as e:  # noqa: BLE001
        return -1.0 if type(e).__name__ == "NoSuchProcess" else None


def _fin(v, lo: float = 0.0, hi: float = 1e9, none_ok: bool = False) -> bool:
    import math
    if v is None:
        return none_ok
    if isinstance(v, bool):
        return False
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f) and lo <= f <= hi


def _entry_problem(e) -> Optional[str]:
    """예약 항목 스키마·유한값·소유권 검증 (R375 4차 검토) — 문제 문자열 · 정상 = None."""
    if not isinstance(e, dict):
        return "항목 형식"
    if not (isinstance(e.get("pid"), int) and not isinstance(e.get("pid"), bool) and e["pid"] > 0):
        return "pid"
    if not _fin(e.get("ts"), 0, 1e11) or not _fin(e.get("gb"), 0, 1e6) or not _fin(e.get("ttl"), 0, 1e7):
        return "ts·gb·ttl"
    if not _fin(e.get("start"), 0, 1e11, none_ok=True):
        return "start"
    pids = e.get("pids", [])
    if not isinstance(pids, list) or len(pids) > _MAX_CHILD_PIDS:
        return "pids"
    for p in pids:
        if not (isinstance(p, dict) and isinstance(p.get("pid"), int) and p["pid"] > 0 and _fin(p.get("start"), 0, 1e11, True)):
            return "pids 항목"
    for k in ("used_commit_gb", "used_phys_gb", "used_ts"):
        if k in e and not _fin(e[k], 0, 1e11, none_ok=True):
            return k
    return None


_MAX_CHILD_PIDS = 256
_USED_FRESH_SEC = 10.0          # 실사용 차감은 이 시간 안에 잰 값만 (stale used_gb 로 과소 계산 X)
_PENDING_RELEASE: set = set()   # 해제 실패분 — 다음 장부 접근 때 재시도 (살아 있는 부모의 예약 영구 잔류 방지)
_ESS_SLOTS: dict = {}           # 필수 복구 예약 id → (proc_lock 모듈, fd) — 프로세스 간 공통 상한 (OS 잠금 슬롯)


def _holder_state(e: dict) -> str:
    """예약 소유 프로세스(주인 + 붙인 자식) 상태 — alive · dead(전부 확인된 종료/재사용) · unknown(조회 불가·값 이상 = 보수적으로 유지)."""
    try:
        pairs = [(e["pid"], e.get("start"))] + [(p["pid"], p.get("start")) for p in e.get("pids") or []]
        seen_unknown = bool(e.get("pids_truncated"))      # 자식이 상한을 넘어 다 못 붙였으면 «전부 종료» 단정 X
        for pid, start in pairs:
            st = _proc_start(int(pid))
            if st is None:
                seen_unknown = True
            elif st != -1.0 and (start is None or abs(st - float(start)) <= 1):
                return "alive"
        return "unknown" if seen_unknown else "dead"
    except Exception:  # noqa: BLE001
        return "unknown"


def _live_mem(book: dict, now: float, diag: Optional[dict] = None) -> dict:
    """살아 있는 예약만 (R375 3·4차 검토) — 확인된 종료·PID 재사용만 제거 · 조회 불가(unknown)는 TTL 과 무관하게 유지(진단 기록) ·
    스키마 이상 항목은 여기서 버리지 않는다 → diag['suspect'] 로 보존 (호출부가 장부에 그대로 남기고 선택 작업 보류)."""
    diag = {} if diag is None else diag
    diag.setdefault("suspect", {})
    diag.setdefault("unverified", [])
    live = {}
    for rid, e in (book.get("reservations") or {}).items():
        prob = _entry_problem(e)
        if prob:
            diag["suspect"][rid] = e
            continue
        st = _holder_state(e)
        if st == "dead":
            continue
        if st == "unknown":
            diag["unverified"].append(rid)
        live[rid] = e
    return live


class _MemBook:
    """예약 장부 잠금 (스레드 잠금 + proc_lock OS 잠금 · 주인이 죽으면 커널이 해제).
    ok = 잠금 확보 · read() 는 파일 없음(빈 장부 · 정상)과 손상·접근 실패(corrupt=True · 장부 사용 불가)를 구분한다."""
    def __init__(self, path: Path):
        self.path, self.fd, self.pl, self.ok, self.corrupt = path, None, None, False, False

    def __enter__(self):
        _ADM_THREAD_LOCK.acquire()
        try:
            _here_dir = str(Path(__file__).resolve().parent)
            if _here_dir not in sys.path:   # 설계 검증 같은 개념: 부를 때마다 sys.path 가 늘던 것
                sys.path.insert(0, _here_dir)
            import proc_lock as pl
            self.pl = pl
            for _ in range(40):
                self.fd = pl.try_lock(str(self.path) + ".lock")
                if self.fd is not None:
                    break
                time.sleep(0.05)
        except Exception:  # noqa: BLE001
            self.fd = None
        self.ok = self.fd is not None
        return self

    def read(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except Exception:  # noqa: BLE001 — 접근 실패 ≠ 빈 장부
            self.corrupt = True
            return {}
        try:
            d = json.loads(raw)
            if isinstance(d, dict) and isinstance(d.get("reservations", {}), dict):
                return d
        except Exception:  # noqa: BLE001
            pass
        self.corrupt = True                       # 손상 = 다른 프로세스 예약을 알 수 없음 → 선택 작업 보류 (덮어쓰지 않음)
        return {}

    def write(self, d: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def __exit__(self, *a):
        try:
            if self.fd is not None and self.pl is not None:
                self.pl.release(self.fd)
        finally:
            _ADM_THREAD_LOCK.release()


def _observed_list(book: dict, kind: str) -> list:
    obs = book.get("observed") if isinstance(book.get("observed"), dict) else {}
    lst = obs.get(kind) if isinstance(obs.get(kind), list) else []
    if kind == "default" and isinstance(book.get("observed_gb"), list):       # 이전 형식 호환
        lst = list(book["observed_gb"]) + lst
    return [float(x) for x in lst if _fin(x, 0, 63.999)]


def _observed_est(book: dict, base: float, kind: str = "default") -> float:
    """관측 비용 기반 조정 (작업 유형별) — 해제 때 기록된 실제 peak 가 5건 이상이면 p90 과 정책값 중 큰 값 (낮추지 않음 · 안전 쪽)."""
    obs = sorted(_observed_list(book, kind))
    if len(obs) < 5:
        return base
    return max(base, obs[min(len(obs) - 1, int(len(obs) * 0.9))])


def _book_out(live: dict, book: dict, suspect: Optional[dict] = None) -> dict:
    """장부 쓰기 본문 — 스키마 이상 항목(suspect)은 원문 그대로 보존 (조용히 덮어써 사라지지 않게)."""
    res = dict(suspect or {})
    res.update(live)
    out = {"reservations": res}
    obs = book.get("observed") if isinstance(book.get("observed"), dict) else {}
    if isinstance(book.get("observed_gb"), list) and book["observed_gb"]:
        obs = dict(obs, default=(list(book["observed_gb"]) + list(obs.get("default") or []))[-50:])
    out["observed"] = {k: list(v)[-50:] for k, v in obs.items() if isinstance(v, list)}
    for f in ("waiting", "gave_up"):
        if isinstance(book.get(f), dict) and book[f]:
            out[f] = book[f]
    return out


# ── 12-28 R375 a9a4cd89: 오래 기다린 작업 우선 ─────────────────────────────
# 대기자는 간격을 늘려 가며 다시 물어볼 뿐 장부에 흔적이 없어, 그 사이 새로 온 짧은 작업이 빈자리를 계속 먼저 가져갔다.
# | 만드는 시점 | 정상 | 예외·포기 | 강제 종료·정전 | 다음 실행이 보는 것 |
# | 자리를 못 받은 wait_id 요청 | 자리를 받으면 줄 삭제 | cancel_wait · 못 불렀으면 _WAIT_STALE_SEC 뒤 무시 | 줄이 남음 | 주인 프로세스가 끝났으면 무시·삭제 |
_WAIT_STALE_SEC = 90          # 대기자의 최대 확인 간격(run_dag 30초)보다 길게


def _live_waiting(book: dict, now: float) -> dict:
    out = {}
    for wid, e in (book.get("waiting") if isinstance(book.get("waiting"), dict) else {}).items():
        if not (isinstance(e, dict) and _fin(e.get("since"), 0, 1e11) and _fin(e.get("seen"), 0, 1e11)):
            continue
        if 0 <= now - e["seen"] <= _WAIT_STALE_SEC and _holder_state(e) != "dead":
            out[wid] = e
    return out


def _holds_slot(live: dict) -> bool:
    """이 프로세스나 부모가 이미 자리를 가졌는가 — 막으면 자리를 가진 작업이 하위 작업을 못 띄워 서로 기다린다."""
    me = {os.getpid(), os.getppid()}
    return any(e.get("pid") in me or any(p.get("pid") in me for p in e.get("pids") or []) for e in live.values())


def _yield_to(waiting: dict, wait_id: Optional[str], now: float, pol: dict, held_gb: float = 0.0,
              free_gb: Optional[float] = None) -> Optional[str]:
    """먼저 보내야 할 대기자 id (없으면 None) — 기다린 시간이 한도를 넘고, 우선권 상한은 안 넘은 가장 오래된 것.
    지금 예약이 전부 풀려도(여유 + 예약분) 못 들어가는 큰 작업에는 양보하지 않는다 — 막아 봐야 그 작업도 시작하지 못한다."""
    bad: list = []
    lo = _num(pol.get("mem_wait_priority_sec", 20), 20, 0, 3600, bad, "mem_wait_priority_sec")
    hi = _num(pol.get("mem_wait_priority_max_sec", 600), 600, 0, 86400, bad, "mem_wait_priority_max_sec")
    mine = waiting.get(wait_id) if wait_id else None
    cand = sorted((e["since"], wid) for wid, e in waiting.items()
                  if wid != wait_id and lo <= now - e["since"] <= hi and (mine is None or e["since"] < mine["since"])
                  and not (free_gb is not None and _fin(e.get("need_gb"), 0, 1e6) and e["need_gb"] > free_gb + held_gb))
    return cand[0][1] if cand else None


_WAIT_RESUME_SEC = 3600       # 포기한 대기자가 이 안에 다시 오면 그때까지 기다린 시간을 잇는다


def cancel_wait(wait_id: str, keep_since: bool = False) -> bool:
    """대기 포기(시간 초과·예외) — 줄을 지워 뒤에 온 작업을 막지 않게. keep_since = 기다린 시간만 남김(막는 힘 없음)."""
    def fn(live, book):
        w = book.get("waiting") if isinstance(book.get("waiting"), dict) else {}
        e = w.pop(wait_id, None)
        gave = {k: v for k, v in (book.get("gave_up") if isinstance(book.get("gave_up"), dict) else {}).items()
                if isinstance(v, dict) and _fin(v.get("at"), 0, 1e11) and time.time() - v["at"] <= _WAIT_RESUME_SEC}
        if keep_since and isinstance(e, dict) and _fin(e.get("since"), 0, 1e11):
            gave[wait_id] = {"at": time.time(), "waited": max(0.0, time.time() - e["since"])}
        book["gave_up"] = gave
    return _edit_book(fn)


def _unconsumed(e: dict, side: str, now: Optional[float] = None) -> float:
    """예약 중 아직 실제 RAM 으로 잡히지 않은 몫 (side = commit | phys).
    실사용 차감은 작업별 귀속이 확실(attrib exact)하고 최근 측정(_USED_FRESH_SEC)일 때만 — 불확실하면 예약 전체 유지 (보수적)."""
    now = time.time() if now is None else now
    gb = float(e.get("gb") or 0.0)
    used = e.get("used_commit_gb" if side == "commit" else "used_phys_gb")
    if e.get("attrib") != "exact" or not _fin(used) or not _fin(e.get("used_ts"), 0, 1e11) \
            or not (0 <= now - float(e["used_ts"]) <= _USED_FRESH_SEC):
        return gb
    return max(0.0, gb - float(used))


def _take_essential_slot(path: Path, cap: int):
    """필수 복구 공통 상한 — OS 잠금 슬롯 cap 개 중 빈 것 1개 (프로세스 간 공통 · 주인이 죽으면 커널이 해제 · 장부 손상과 무관)."""
    try:
        _here_dir = str(Path(__file__).resolve().parent)
        if _here_dir not in sys.path:   # 설계 검증 같은 개념: 부를 때마다 sys.path 가 늘던 것
            sys.path.insert(0, _here_dir)
        import proc_lock as pl
    except Exception:  # noqa: BLE001
        return None
    for i in range(max(0, cap)):
        fd = pl.try_lock(f"{path}.essential{i}.lock")
        if fd is not None:
            return (pl, fd)
    return None


def _drop_essential_slot(rid: str) -> None:
    s = _ESS_SLOTS.pop(rid, None)
    if s:
        try:
            s[0].release(s[1])
        except Exception:  # noqa: BLE001
            pass


def _flush_pending(live: dict) -> int:
    n = 0
    for rid in list(_PENDING_RELEASE):
        n += live.pop(rid, None) is not None
        _PENDING_RELEASE.discard(rid)
    return n


def reserve_memory(n_wanted: int, owner: str, est_gb: Optional[float] = None, essential: bool = False,
                   pol: Optional[dict] = None, cm: Optional[dict] = None, kind: str = "default",
                   wait_id: Optional[str] = None) -> dict:
    """판정과 예약을 한 잠금 안에서 — 다른 예약의 미소비분을 측정 여유(commit·물리 각각)에서 빼고 판정한 뒤 허용 수만큼 장부에 적는다.
    반환 max_parallel = 실제로 확보한 예약 수 (len(granted)) — 호출부는 이 수만큼만 시작한다.
    선택 작업: 장부 잠금 실패·손상/접근 실패·쓰기 실패·스키마 이상 항목 존재 = 0 (예약 없는 시작 X).
    필수 복구(essential): 정상 장부에서도 공통 OS 잠금 슬롯(mem_essential_parallel)으로 프로세스 간 상한 · 장부를 못 쓰면 unbooked 표시.
    unknown(측정 불완전)은 전역 상한(constrained_parallel)에서 살아 있는 다른 예약 수를 뺀다.
    시험 전용 무장부 경로(pytest 중 ORCH_MEM_RESERVATIONS 미지정)는 book='disabled_test' 로 구분.
    wait_id: 자리를 못 받으면 이 이름으로 대기 줄에 남는다 — 오래 기다린 대기자가 있으면 뒤에 온 선택 작업은 0 (a9a4cd89)."""
    pol = _policy() if pol is None else pol
    t = admission_thresholds(pol)
    path = _mem_reservation_path()
    n_wanted = max(0, int(n_wanted))
    kind = str(kind or "default")[:40]
    if not path:
        adm = admission_now(cm, pol, est_gb)
        adm.update(granted=[], reserved=False, reserved_gb_others=0.0, book="disabled_test")
        adm["max_parallel"] = min(adm["max_parallel"], n_wanted)
        return adm
    ttl = _num(_names.env_get("ORCH_MEM_RESERVATION_TTL_SEC", pol.get("mem_reservation_ttl_sec", 1800)),
               1800, 30, 86400, t["invalid"], "mem_reservation_ttl_sec")
    ess_cap = int(_num(pol.get("mem_essential_parallel", 1), 1, 0, 8, t["invalid"], "mem_essential_parallel"))
    with _MemBook(path) as mb:
        book = mb.read() if mb.ok else {}
        now = time.time()
        diag: dict = {}
        live = _live_mem(book, now, diag)
        pend = list(_PENDING_RELEASE)
        flushed = _flush_pending(live)
        suspect = diag["suspect"]
        usable = mb.ok and not mb.corrupt
        base = t["task_est_gb"] if est_gb is None else _num(est_gb, t["task_est_gb"], 0, 64, t["invalid"], "est_gb")
        per = _observed_est(book, base, kind)
        mine = [e for e in live.values() if (e.get("essential") or not essential)]
        oc = sum(_unconsumed(e, "commit", now) for e in mine)
        op = sum(_unconsumed(e, "phys", now) for e in mine)
        if suspect and not essential:          # 이상 항목의 크기를 믿을 수 없음 → 선택 작업은 보류 (아래 why)
            pass
        cm0 = commit_memory() if cm is None else dict(cm or {})
        adj = dict(cm0)
        bad = set(_measure_problems(cm0))
        if "free_gb" not in bad and oc:
            adj["free_gb"] = round(float(cm0["free_gb"]) - oc, 3)
        if "phys_free_gb" not in bad and op:
            adj["phys_free_gb"] = round(max(0.0, float(cm0["phys_free_gb"]) - op), 3)
        adm = admission_now(adj, pol, per)
        k = min(n_wanted, int(adm.get("max_parallel") or 0))
        why = ""
        waiting = _live_waiting(book, now)
        _free = min((float(adj[f]) - m for f, m in (("free_gb", t["min_free_gb"]), ("phys_free_gb", t["min_phys_free_gb"]))
                     if f not in bad and _fin(adj.get(f), 0, 1e6)), default=None)
        first = None if essential or _holds_slot(live) else _yield_to(waiting, wait_id, now, pol, held_gb=max(oc, op), free_gb=_free)
        if k and first:
            k = 0
            adm["yield_to"] = first
            adm["reason"] = f"{adm.get('reason', '')} · 먼저 기다린 작업({waiting[first].get('owner')} · {now - waiting[first]['since']:.0f}초)에 양보"
        if adm.get("level") == "unknown":
            k = min(k, max(0, min(t["max_parallel"], t["constrained_parallel"]) - len(mine)))
        if not usable:
            why = "예약 장부 " + ("잠금 실패" if not mb.ok else "손상·접근 실패")
        elif suspect:
            why = f"예약 장부 이상 항목 {len(suspect)}건 (보존 · 진단 필요)"
        if why and not essential:
            k = 0
        slots = []
        if essential:                           # 정상·비정상 장부 모두 공통 슬롯으로 프로세스 간 상한
            for _ in range(k):
                s = _take_essential_slot(path, ess_cap)
                if not s:
                    break
                slots.append(s)
            k = len(slots)
        granted = []
        queue_changed = waiting != (book.get("waiting") or {})
        if wait_id and n_wanted:
            if k:
                queue_changed = waiting.pop(wait_id, None) is not None or queue_changed
            else:
                st = _proc_start(os.getpid())
                gave = book.get("gave_up") if isinstance(book.get("gave_up"), dict) else {}
                g = gave.pop(wait_id, None)
                g0 = now - g["waited"] if isinstance(g, dict) and _fin(g.get("waited"), 0, 1e6) and _fin(g.get("at"), 0, 1e11) \
                    and 0 <= now - g["at"] <= _WAIT_RESUME_SEC else now
                waiting[wait_id] = {"owner": str(owner)[:80], "pid": os.getpid(), "start": st if st and st > 0 else None,
                                    "since": (waiting.get(wait_id) or {}).get("since", g0), "seen": now,
                                    "need_gb": round(per * t["margin"], 3)}
                queue_changed = True
        book["waiting"] = waiting
        if not k and (flushed or queue_changed) and usable:            # 해제 대기분만 정리된 경우도 저장 (실패하면 대기 목록 복원)
            try:
                mb.write(_book_out(live, book, suspect))
            except Exception:  # noqa: BLE001
                _PENDING_RELEASE.update(pend)
        if k:
            start = _proc_start(os.getpid())
            import uuid
            for i in range(k):
                rid = f"{os.getpid()}-{uuid.uuid4().hex}"
                granted.append(rid)
                if essential:
                    _ESS_SLOTS[rid] = slots[i]
                live[rid] = {"owner": str(owner)[:80], "kind": kind, "pid": os.getpid(),
                             "start": start if start and start > 0 else None, "pids": [],
                             "gb": round(per * t["margin"], 3), "ts": now, "ttl": ttl, "essential": bool(essential)}
            if usable and not suspect:
                try:
                    mb.write(_book_out(live, book))
                except Exception:  # noqa: BLE001 — 기록 실패 = 확보 실패
                    why = "예약 장부 쓰기 실패"
            elif usable:
                try:                             # 이상 항목은 보존한 채 필수 예약만 추가
                    mb.write(_book_out(live, book, suspect))
                    why = why + " · 필수 예약은 기록됨"
                except Exception:  # noqa: BLE001
                    why = why + " · 쓰기 실패"
            if why and not essential:
                granted = []
            elif why and "기록됨" not in why:
                for g in list(granted):          # 장부 밖 필수 = unbooked 표시 (슬롯은 같은 id 로 유지)
                    _ESS_SLOTS[f"unbooked-{g}"] = _ESS_SLOTS.pop(g)
                granted = [f"unbooked-{g}" for g in granted]
        adm.update(granted=granted, reserved=bool(granted) and not why, reserved_gb_others=round(max(oc, op), 3),
                   reserved_commit_gb_others=round(oc, 3), reserved_phys_gb_others=round(op, 3),
                   est_gb_used=per, book="active" if usable and not why else "failed", book_problem=why or None,
                   unverified=diag["unverified"][:20], suspect=list(suspect)[:20])
        adm["max_parallel"] = len(granted)
        if why and not granted:
            adm["reason"] = f"{adm.get('reason', '')} · {why} → 선택 작업 보류 (예약 없이 시작 X)"
        return adm


def _edit_book(fn) -> bool:
    path = _mem_reservation_path()
    if not path:
        return False
    with _MemBook(path) as mb:
        if not mb.ok:
            return False
        book = mb.read()
        if mb.corrupt:
            return False                                  # 손상 장부는 덮어쓰지 않음 (진단 보존)
        diag: dict = {}
        live = _live_mem(book, time.time(), diag)
        _flush_pending(live)
        fn(live, book)
        try:
            mb.write(_book_out(live, book, diag["suspect"]))
            return True
        except Exception:  # noqa: BLE001
            return False


def update_reservations(ids, pids=None, used_commit_gb: Optional[float] = None, used_phys_gb: Optional[float] = None,
                        exact: bool = False, pids_truncated: bool = False) -> bool:
    """작업 중 갱신 — 자식 프로세스(PID·시작 시각)를 붙여 부모가 죽어도 자식이 살아 있는 동안 예약 유지 ·
    실사용(commit=private bytes · 물리=RSS)은 작업별 귀속이 확실할 때(exact)만 기록 — 아니면 지워서 예약 전체를 유지."""
    ids = [i for i in ([ids] if isinstance(ids, str) else list(ids or [])) if not str(i).startswith("unbooked-")]
    if not ids:
        return False
    add = []
    for p in pids or []:
        st = _proc_start(p)
        if st and st > 0:
            add.append({"pid": int(p), "start": st})

    def fn(live, book):
        now = time.time()
        for rid in ids:
            e = live.get(rid)
            if not e:
                continue
            known = {(x.get("pid"), x.get("start")) for x in e.get("pids") or []}
            merged = list(e.get("pids") or []) + [x for x in add if (x["pid"], x["start"]) not in known]
            if len(merged) > _MAX_CHILD_PIDS or pids_truncated:
                e["pids_truncated"] = True          # 다 못 붙임 → 소유 상태는 unknown 으로 남겨 보수적으로 유지
            e["pids"] = merged[-_MAX_CHILD_PIDS:]
            if exact and _fin(used_commit_gb) and _fin(used_phys_gb):
                e.update(attrib="exact", used_commit_gb=round(float(used_commit_gb), 3),
                         used_phys_gb=round(float(used_phys_gb), 3), used_ts=now)
            else:
                for k in ("attrib", "used_commit_gb", "used_phys_gb", "used_ts"):
                    e.pop(k, None)
    return _edit_book(fn)


def release_memory(ids, observed_gb: Optional[float] = None, kind: Optional[str] = None) -> bool:
    """예약 해제 (시작 실패·정상 종료·예외 모두 호출) · observed_gb = 실제 peak (작업 유형별 최근 50건 · 비정상 값 무시).
    필수 슬롯은 즉시 반환 · 장부 해제가 실패하면 3회 재시도 후 대기 목록 → 다음 장부 접근(예약·갱신·해제) 때 제거."""
    ids = [ids] if isinstance(ids, str) else list(ids or [])
    for rid in ids:
        _drop_essential_slot(rid)
    booked = [i for i in ids if not str(i).startswith("unbooked-")]
    if not booked:
        return bool(ids)

    def fn(live, book):
        k = kind
        for rid in booked:
            e = live.pop(rid, None)
            if e and not k:
                k = e.get("kind")
        if _fin(observed_gb, 0, 63.999):
            obs = book["observed"] if isinstance(book.get("observed"), dict) else book.setdefault("observed", {})
            if not isinstance(book.get("observed"), dict):
                book["observed"] = obs = {}
            obs.setdefault(k or "default", []).append(round(float(observed_gb), 3))
    for delay in (0.0, 0.1, 0.3):
        if delay:
            time.sleep(delay)
        if _edit_book(fn):
            for rid in booked:
                _PENDING_RELEASE.discard(rid)
            return True
    _PENDING_RELEASE.update(booked)
    return False


def memory_gate(pol: Optional[dict] = None, cm: Optional[dict] = None, est_gb: Optional[float] = None) -> Optional[dict]:
    """신규 Agent·worktree 시작 전 메모리 확인. blocked = retryable 거부 dict · 그 밖 = None.
    측정 불가(unknown)는 필수 작업을 막지 않는다 (막으면 측정 불가 환경에서 영구 정지) — 호출부가 결과를 기록한다.
    판정 정본 = admission_now (히스테리시스 · commit·물리 여유 · 작업 비용 · 임계값 = sandbox-policy.json)."""
    adm = admission_now(cm, pol, est_gb)
    if adm["level"] == "blocked":
        cm = adm["commit"]
        t = adm["thresholds"]
        # R375 883e0afc (12-22 실측): 실제 차단 = 여유 < 최소 + 작업당 예약(task_est×margin) — «최소 2.0GB·상한 90%» 만 적으면
        #   25.69GB 한도에서 87.5% 부터 막히는 것이 기준 위반(과잉 차단)처럼 보였다(10분 루프 보류 247건 중 110건이 85~90%·여유 2GB↑) → 실효 기준을 함께 표시
        try:
            need = (t["task_est_gb"] if est_gb is None else float(est_gb)) * t["margin"]
            eff = f"여유 {t['min_free_gb'] + need:.1f}GB 미만(최소 {t['min_free_gb']}+작업당 {need:.1f})"
            lim = float(cm.get("limit_gb") or 0)
            if lim > 0:
                eff += f" · 실효 상한 {min(t['block_pct'], 100 * (1 - (t['min_free_gb'] + need) / lim)):.1f}%"
        except (TypeError, ValueError, KeyError):
            eff = f"최소 {t['min_free_gb']}GB"
        return {"ok": False, "retryable": True, "deferred": True, "commit": cm, "admission": adm["level"],
                "reason": f"가상 메모리(commit) 부족: {cm.get('used_gb')}/{cm.get('limit_gb')}GB ({cm.get('percent')}%) · "
                          f"여유 {cm.get('free_gb')}GB · {eff}·상한 {t['block_pct']}% 기준 · 시작 보류 · "
                          + adm["reason"].split(" → ", 1)[-1]}
    return None


def _estimate_bytes(base_ref: str, sparse_exclude: list) -> int:
    """base_ref 의 tracked 파일 크기 합 (sparse 제외 경로 빼고) = checkout 예상 크기."""
    out = _git("ls-tree", "-r", "-l", base_ref, timeout=60).stdout
    total = 0
    excl = tuple(x.strip("/") + "/" for x in sparse_exclude)
    for line in out.splitlines():
        try:
            meta, path = line.split("	", 1)
            size = meta.split()[3]
        except (ValueError, IndexError):
            continue
        if size.isdigit() and not path.startswith(excl):
            total += int(size)
    return total


# 예약은 디스크 단위 → 운영·테스트 root 공통 파일 1개
RESERVATION_FILE = OPERATIONAL_STATE_FILE.with_name("repair-sandbox-reservations.json")


class _reservation_lock:
    """프로세스 간 예약 파일 잠금 (O_EXCL lock file · 120초 지난 잠금은 죽은 것으로 간주)."""
    def __enter__(self):
        self.path = Path(str(RESERVATION_FILE) + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + 60
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode()); os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 120:
                        self.path.unlink()
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError("sandbox reservation lock timeout")
                time.sleep(0.2)

    def __exit__(self, *a):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def _live_reservations() -> dict:
    """예약 중 죽은 프로세스·1시간 지난 예약은 제외."""
    try:
        res = json.loads(RESERVATION_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    live = {}
    for k, v in res.items():
        alive = True
        try:
            import psutil
            alive = psutil.pid_exists(int(v.get("pid", 0)))
        except Exception:
            pass
        if alive and time.time() - int(v.get("ts", 0)) < 3600:
            live[k] = v
    return live


def _save_reservations(res: dict) -> None:
    RESERVATION_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESERVATION_FILE.write_text(json.dumps(res), encoding="utf-8")


def create(goal_id: str, base_ref: str = "HEAD") -> dict:
    """격리 sandbox 생성: git worktree add .repair-sandbox/<goal_id> (base_ref 기준 · 기본 HEAD)."""
    SANDBOX_ROOT.mkdir(parents=True, exist_ok=True)
    sandbox_path = SANDBOX_ROOT / str(goal_id)
    branch = f"repair/{goal_id}"

    if sandbox_path.exists():
        return {"ok": False, "reason": f"sandbox 이미 존재: {sandbox_path}", "path": str(sandbox_path)}

    # 2026-10-30 자원 정책 (sandbox-policy.json): sparse checkout 으로 대용량 자산 제외 ·
    # 예상 크기 + 다른 프로세스 예약분 + 활성 sandbox 총량을 보고 부족하면 생성 거부 (retryable · 대기).
    pol = _policy()
    mg = memory_gate(pol)
    if mg:
        return mg
    sparse = list(pol.get("sparse_exclude") or [])
    est = int(_estimate_bytes(base_ref, sparse) * float(pol.get("estimate_margin", 1.2)))
    with _reservation_lock():
        res = _live_reservations()
        if str(goal_id) in res:     # 덮어쓰면 나중에 끝난 쪽이 남의 예약까지 풀어, 만드는 중인 폴더를 정리가 지운다 (01-03 설계 192회차)
            return {"ok": False, "retryable": True, "reason": f"같은 이름의 sandbox 를 다른 쪽이 만드는 중: {goal_id}"}
        reserved = sum(r["bytes"] for r in res.values())
        # R375 7d3f 2차 (ebd05f41): 쓰기 admission = volume_guard (실제 볼륨 · 예상 쓰기량 = 예약 + 이번 예상 · 조회 실패 UNKNOWN = 생성 대기)
        min_free_gb = os.environ.get("REPAIR_SANDBOX_MIN_FREE_GB", pol.get("min_free_gb", 10))
        vg = volume_guard(write_paths={str(SANDBOX_ROOT): reserved + est}, pol=dict(pol, min_free_gb=min_free_gb))
        v0 = (vg["volumes"] or [{}])[0]
        if vg["write_ok"] is None:
            return {"ok": False, "retryable": True, "volume": vg, "estimate_gb": round(est / 1024 ** 3, 2),
                    "reason": f"볼륨 상태 미측정(UNKNOWN): {vg['reason']} · 쓰기(sandbox 생성) 대기 · 읽기 전용 작업은 계속"}
        free = int(float(v0.get("free_gb", 0)) * 1024 ** 3)
        min_free = float(min_free_gb) * 1024 ** 3
        active = sum(int(e.get("est_bytes") or 0) for e in _load_state().values()
                     if e.get("status") == "active" and Path(e.get("path", "")).exists())
        cap = float(os.environ.get("REPAIR_SANDBOX_MAX_TOTAL_GB", pol.get("max_total_active_gb", 20))) * 1024 ** 3
        gb = lambda b: round(b / 1024 ** 3, 2)
        if vg["write_ok"] is False:
            return {"ok": False, "retryable": True, "free_gb": gb(free), "reserved_gb": gb(reserved),
                    "estimate_gb": gb(est), "reason": f"디스크 부족: 여유 {gb(free)}GB - 예약 {gb(reserved)}GB "
                                                      f"- 예상 {gb(est)}GB < 최소 {gb(min_free)}GB · 생성 대기"}
        if active + reserved + est > cap:
            return {"ok": False, "retryable": True, "active_gb": gb(active), "reserved_gb": gb(reserved),
                    "estimate_gb": gb(est), "reason": f"활성 sandbox 총량 상한 {gb(cap)}GB 초과 · 생성 대기"}
        res[str(goal_id)] = {"bytes": est, "pid": os.getpid(), "ts": int(time.time())}
        _save_reservations(res)
    try:
        return _create_reserved(goal_id, base_ref, sandbox_path, branch, sparse, est)
    finally:                                       # 상태 기록까지 끝난 뒤에 푼다 (그 전에 풀면 정리가 지난 기록만 보고 새 폴더를 지운다 · 01-03 설계 191회차)
        with contextlib.suppress(OSError), _reservation_lock():    # 못 풀어도 만든 결과는 그대로 · 예약은 프로세스가 끝나거나 1시간 지나면 무효
            res = _live_reservations()
            res.pop(str(goal_id), None)
            _save_reservations(res)


def _create_reserved(goal_id: str, base_ref: str, sandbox_path: Path, branch: str, sparse: list, est: int) -> dict:
    """create 의 뒷부분 — 예약을 잡은 동안 worktree 를 만들고 상태를 기록한다."""
    probe = _git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", timeout=30)
    had_branch = probe.returncode != 1 or bool(probe.stderr.strip())    # «없음» = rc 1·출력 없음 · 확인 실패는 «있음» 으로 봐 지우지 않는다 (186회차)
    try:
        sandbox_path.mkdir(parents=True)                   # 빈 폴더를 먼저 만든다: 만든 쪽이 하나로 정해져, 아래 실패는 모두 내 것만 되돌린다 (187회차)
    except FileExistsError:
        return {"ok": False, "reason": f"sandbox 이미 존재: {sandbox_path}", "path": str(sandbox_path)}
    except OSError as e:
        return {"ok": False, "reason": f"sandbox 폴더를 만들지 못함: {type(e).__name__}: {e}"}
    # core.longpaths: 테스트 root(TEMP) 는 경로가 길어 kit 의 259자 파일이 MAX_PATH 초과 → 이 명령에만 적용
    if sparse:
        r = _git("-c", "core.longpaths=true", "worktree", "add", "--no-checkout", "-b", branch,
                 str(sandbox_path), base_ref, timeout=600)
        if r.returncode == 0:
            _git("sparse-checkout", "set", "--no-cone", "/*", *[f"!/{x.strip('/')}/" for x in sparse],
                 cwd=sandbox_path, timeout=60)
            r = _git("-c", "core.longpaths=true", "checkout", cwd=sandbox_path, timeout=600)
    else:
        r = _git("-c", "core.longpaths=true", "worktree", "add", "-b", branch, str(sandbox_path),
                 base_ref, timeout=600)

    def undo():
        """이번에 만든(아직 쓰지 않은) 것만 되돌린다. 남기면 다음 실행부터 계속 «이미 존재» 로 건너뛴다 (01-03 설계 184·185회차)."""
        _git("worktree", "remove", "--force", "--force", str(sandbox_path), timeout=120)   # 두 번 = 만들다 끊겨 잠긴 것도
        with contextlib.suppress(OSError):
            sandbox_path.rmdir()                   # git 이 만들기를 거부해 비어 있는 폴더 (내용이 있으면 지우지 않는다)
        if not had_branch:
            _git("branch", "-D", branch)           # 다른 worktree 가 쓰는 branch 는 git 이 거부한다

    # 2026-10-26 fallback v2: 외부 AI 지적 수용 — .git 존재만 X · git 등록 상태까지 검증
    worktree_exists = False
    if sandbox_path.exists() and (sandbox_path / ".git").exists():
        # git worktree list --porcelain 로 공식 등록 확인
        wl = _git("worktree", "list", "--porcelain", timeout=30)
        if wl.returncode == 0 and str(sandbox_path).replace("\\", "/") in wl.stdout.replace("\\", "/"):
            # rev-parse 로 실제 작업 가능한 worktree 인지 확인
            rp = _git("rev-parse", "--is-inside-work-tree", cwd=sandbox_path, timeout=30)
            if rp.returncode == 0 and "true" in rp.stdout.strip():
                worktree_exists = True
    if r.returncode != 0 and worktree_exists:      # 파일을 다 꺼내지 못한 폴더에서 커밋하면 없는 파일이 삭제로 들어간다 (185회차)
        st = _git("status", "--porcelain", "--no-renames", "-uno", cwd=sandbox_path, timeout=60)
        worktree_exists = st.returncode == 0 and not any("D" in ln[:2] for ln in st.stdout.splitlines())
    if r.returncode != 0 and not worktree_exists:
        undo()
        return {"ok": False, "reason": f"worktree add 실패: {r.stderr.strip()[:200]}", "stderr": r.stderr}

    try:
        with _state_lock():
            state = _load_state()
            state[str(goal_id)] = {
                "path": str(sandbox_path),
                "branch": branch,
                "created_at": int(time.time()),
                "status": "active",
                "subprocess_rc": r.returncode,  # 디버깅 참조
                "est_bytes": est,
                "sparse_exclude": sparse,
            }
            _save_state(state)
    except BaseException:
        undo()
        raise
    note = "" if r.returncode == 0 else " (subprocess timeout · worktree 실제 생성 확인됨)"
    return {"ok": True, "path": str(sandbox_path), "branch": branch, "goal_id": goal_id, "note": note}


def test(goal_id: str, test_cmd: str = "") -> dict:
    """격리 환경에서 테스트 실행. test_cmd 없으면 project default 자동 감지."""
    entry = _load_state().get(str(goal_id))
    if not entry:
        return {"ok": False, "reason": f"sandbox 없음: goal {goal_id}"}
    sandbox_path = Path(entry["path"])
    if not sandbox_path.exists():
        return {"ok": False, "reason": f"sandbox path 없음: {sandbox_path}"}

    # test_cmd 자동 감지
    if not test_cmd:
        if (sandbox_path / "package.json").exists():
            test_cmd = "npm test --silent"
        elif (sandbox_path / "pyproject.toml").exists() or (sandbox_path / "pytest.ini").exists():
            test_cmd = "pytest -q"
        elif (sandbox_path / "Cargo.toml").exists():
            test_cmd = "cargo test --quiet"
        else:
            test_cmd = "echo 'no test runner detected · 안전상 PASS 처리 X'; exit 1"

    env = os.environ.copy()
    env["ALLOW_VISIBLE_WINDOW"] = "1"
    try:
        r = subprocess.run(
            test_cmd, shell=True, cwd=str(sandbox_path), env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600  # 10분 상한
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "test timeout (>600s)", "test_cmd": test_cmd}

    _update_entry(goal_id, {"last_test": {
        "cmd": test_cmd,
        "exit_code": r.returncode,
        "ts": int(time.time()),
        "stdout_tail": r.stdout[-500:] if r.stdout else "",
        "stderr_tail": r.stderr[-500:] if r.stderr else "",
    }}, base=entry)

    return {
        "ok": r.returncode == 0,
        "exit_code": r.returncode,
        "test_cmd": test_cmd,
        "stdout_tail": r.stdout[-500:] if r.stdout else "",
        "stderr_tail": r.stderr[-500:] if r.stderr else "",
    }


def commit_changes(goal_id: str, message: str) -> dict:
    """sandbox 작업 트리 변경을 repair branch 에 commit (apply 전 단계).
    worktree 수정은 commit 전엔 branch 에 없으므로 merge 해도 반영되지 않는다."""
    entry = _load_state().get(str(goal_id))
    if not entry:
        return {"ok": False, "reason": f"sandbox 없음: goal {goal_id}"}
    cwd = Path(entry["path"])
    on = _git("branch", "--show-current", cwd=cwd, timeout=30)
    if on.returncode != 0 or on.stdout.strip() != entry["branch"]:     # .git 이 없어진 sandbox 에서는 git 이 상위 저장소를 잡아 사용자의 미커밋 파일을 main 에 커밋했다 (01-03 설계 195회차)
        return {"ok": False, "reason": f"sandbox 가 {entry['branch']} 가 아님 — 커밋하지 않음: {(on.stdout.strip() or on.stderr.strip())[:200]}"}
    st = _git("status", "--porcelain", cwd=cwd, timeout=60)
    if st.returncode != 0:      # 확인 실패를 «변경 없음» 으로 보면 고친 내용이 폴더와 함께 버려지고 완료로 적힌다 (01-03 설계 192회차)
        return {"ok": False, "reason": f"status 실패: {st.stderr.strip()[:200]}"}
    if not st.stdout.strip():
        return {"ok": True, "committed": False, "reason": "변경 없음"}
    ad = _git("add", "-A", cwd=cwd, timeout=60)
    if ad.returncode != 0:      # 12-25 ce4fcf09 같은 종류: add 실패를 무시하고 일부만 커밋하던 것
        return {"ok": False, "reason": f"add 실패: {ad.stderr.strip()[:200]}"}
    r = _git("commit", "-m", message, cwd=cwd, timeout=60)
    if r.returncode != 0:
        return {"ok": False, "reason": f"commit 실패: {r.stderr.strip()[:200]}"}
    sha = _git("rev-parse", "HEAD", cwd=cwd, timeout=30).stdout.strip()
    return {"ok": True, "committed": True, "commit": sha}


def _branch_checked_out(branch: str) -> bool:
    wl = _git("worktree", "list", "--porcelain", timeout=30)
    return f"branch refs/heads/{branch}" in wl.stdout


def apply_merge(goal_id: str, target_branch: str = "main") -> dict:
    """테스트 PASS 한 변경만 target_branch 에 fast-forward merge.

    target_branch="main" (기본) 은 기존 동작 그대로.
    그 외 target 은 checkout 없이 ff 여부 확인 후 update-ref 로만 이동 (작업 트리 무변경).
    """
    entry = _load_state().get(str(goal_id))
    if not entry:
        return {"ok": False, "reason": f"sandbox 없음: goal {goal_id}"}

    last_test = entry.get("last_test") or {}
    if last_test.get("exit_code") != 0:
        return {"ok": False, "reason": "테스트 미통과 — apply 불가 (먼저 test PASS 필요)"}

    branch = entry["branch"]
    if target_branch != "main":
        if _branch_checked_out(target_branch):
            return {"ok": False, "reason": f"{target_branch} 가 worktree 에 checkout 됨 · update-ref 불가"}
        new_sha = _git("rev-parse", branch).stdout.strip()
        old = _git("rev-parse", "--verify", "-q", f"refs/heads/{target_branch}")
        old_sha = old.stdout.strip() if old.returncode == 0 else ""
        if old_sha:
            anc = _git("merge-base", "--is-ancestor", old_sha, new_sha)
            if anc.returncode != 0:
                return {"ok": False, "reason": f"fast-forward 불가 ({target_branch} 가 {branch} 의 조상 아님) · 원본 보호"}
        r = _git("update-ref", f"refs/heads/{target_branch}", new_sha, old_sha)
        if r.returncode != 0:
            return {"ok": False, "reason": f"update-ref 실패: {r.stderr.strip()[:200]}"}
        _update_entry(goal_id, {"status": "applied", "applied_at": int(time.time()), "applied_to": target_branch}, base=entry)
        return {"ok": True, "branch": branch, "merged_to": target_branch,
                "from_sha": old_sha, "to_sha": new_sha}
    # 현재 branch 저장
    cur = _git("branch", "--show-current")
    original_branch = cur.stdout.strip()
    # 12-23 ce4fcf09: 가지 없는 HEAD(detached)에서 불러도 끝난 뒤 원래 커밋으로 돌아오게 기억 (종전: main 에 남음)
    original_sha = "" if original_branch else _git("rev-parse", "--verify", "-q", "HEAD").stdout.strip()
    try:
        # main checkout + merge --ff-only
        co = _git("checkout", "main")
        if co.returncode != 0:
            # 12-23 ce4fcf09: 전환 실패(미커밋 변경 겹침·다른 worktree 가 main 사용)를 확인하지 않아 지금 가지에 병합하고
            #   merged_to main 성공으로 보고하던 것 → 병합하지 않고 실패 반환 (작업 트리 그대로)
            return {"ok": False, "reason": f"main 전환 실패 — 병합하지 않음 (원본 보호): {co.stderr.strip()[:200]}"}
        r = _git("merge", "--ff-only", branch)
        if r.returncode != 0:
            # 12-25 ce4fcf09: 일반 병합(--no-ff) 대체 경로 제거 — 시험한 커밋과 다른 병합 커밋을 main 에 만들었다
            #   (병합 결과는 아무도 시험하지 않음). ff 불가면 병합하지 않고 실패 · 진행 중 병합 상태가 남았으면 되돌린다.
            if (Path(ROOT) / ".git" / "MERGE_HEAD").exists():
                _git("merge", "--abort", check=False)
            return {"ok": False, "reason": f"fast-forward 불가 — 병합하지 않음 (시험한 커밋만 반영 · 원본 보호): {r.stderr.strip()[:200]}"}
        _update_entry(goal_id, {"status": "applied", "applied_at": int(time.time())}, base=entry)
        return {"ok": True, "branch": branch, "merged_to": "main"}
    finally:
        if original_branch and original_branch != "main":
            _git("checkout", original_branch, check=False)
        elif not original_branch and original_sha:
            _git("checkout", "--detach", original_sha, check=False)


def preserve(goal_id: str, keep: bool = True) -> dict:
    """보존 표시 — cleanup_orphans·discard 가 건드리지 않는다 (force 제외)."""
    if _update_entry(goal_id, {"preserve": bool(keep)}) is None:
        return {"ok": False, "reason": f"sandbox 없음: goal {goal_id}"}
    return {"ok": True, "goal_id": goal_id, "preserve": bool(keep)}


def discard(goal_id: str, force: bool = False) -> dict:
    """sandbox 폐기 — worktree remove + branch 삭제. 원본 보호."""
    entry = _load_state().get(str(goal_id))
    if not entry:
        return {"ok": False, "reason": f"sandbox 없음: goal {goal_id}"}
    if entry.get("preserve") and not force:
        return {"ok": False, "reason": f"preserve 표시된 sandbox · discard 거부: {goal_id}"}
    sandbox_path = Path(entry["path"])
    if not _inside_root(sandbox_path):
        return {"ok": False, "reason": f"현재 root({SANDBOX_ROOT}) 밖 경로 · discard 거부: {sandbox_path}"}
    branch = entry["branch"]

    # worktree 제거 — 폴더가 이미 없어도 부른다: 등록이 남으면 아래 branch 삭제가 거부돼 다음 생성이 계속 실패한다 (01-03 설계 193·194회차)
    r = _git("worktree", "remove", "--force", str(sandbox_path))
    if r.returncode != 0 and sandbox_path.exists():
        shutil.rmtree(sandbox_path, ignore_errors=True)     # fallback: 수동 디렉토리 삭제
        _git("worktree", "remove", "--force", str(sandbox_path))    # 이 등록만 지운다 (prune 은 잠시 안 보이는 사용자 worktree 까지 지움)
    # branch 삭제
    _git("branch", "-D", branch, check=False)

    _update_entry(goal_id, {"status": "discarded", "discarded_at": int(time.time())}, base=entry)
    return {"ok": True, "goal_id": goal_id, "status": "discarded"}


def list_sandboxes() -> list:
    state = _load_state()
    result = []
    for gid, entry in state.items():
        result.append({
            "goal_id": gid,
            "status": entry.get("status"),
            "path": entry.get("path"),
            "branch": entry.get("branch"),
            "last_test_exit": (entry.get("last_test") or {}).get("exit_code"),
            "lifecycle": lifecycle(entry),
            "created_at": datetime.fromtimestamp(entry.get("created_at", 0)).isoformat(timespec='seconds'),
        })
    return result


TERMINAL_OK = ("applied",)
TERMINAL_FAIL = ("discarded", "failed")


def _settled_at(entry: dict, now: int) -> int:
    return int(entry.get("applied_at") or entry.get("failed_at") or entry.get("discarded_at")
               or entry.get("created_at") or now)


def lifecycle(entry: dict, retention_sec: int = 86400, now: Optional[int] = None) -> str:
    """ACTIVE / VERIFIED / FAILED / RETAINED / CLEANUP_ELIGIBLE / REMOVED."""
    now = now or int(time.time())
    st = entry.get("status") or ""
    if st.endswith("_checkout_removed"):
        return "REMOVED"
    if entry.get("preserve"):
        return "RETAINED"
    if st in TERMINAL_OK or st in TERMINAL_FAIL:
        if now - _settled_at(entry, now) > retention_sec:
            return "CLEANUP_ELIGIBLE"
        return "VERIFIED" if st in TERMINAL_OK else "FAILED"
    return "ACTIVE"


def mark(goal_id: str, status: str) -> dict:
    """외부 흐름(self-healing 실패 등)이 sandbox 결과 상태를 기록 → 보존 기간 후 정리 대상."""
    if _update_entry(goal_id, {"status": status, f"{status}_at": int(time.time())}) is None:
        return {"ok": False, "reason": "sandbox 없음"}
    return {"ok": True}


def cleanup_orphans(max_age_sec: int = 86400) -> dict:
    """고아 sandbox 정리 (2026-10-29 Phase 2-B 완결).
    - state 에 등록됐지만 worktree 디렉토리 없음 → 상태만 삭제
    - state 에 없지만 .repair-sandbox/ 안 디렉토리 있음 → 운영 root 는 보고만 (orphan_dirs_reported) · 시험 root 는 worktree remove
    - 끝난 뒤 보존 기간이 지난 것 → checkout 만 제거 (branch 유지)
    - active 상태로 N 시간+ 방치 → 보고만 (stale_active_retained)
    """
    removed_entries = []
    removed_dirs = []
    stale_discarded = []
    now = int(time.time())

    # 1. state 안 등록돼 있지만 디렉토리 없음 → state 삭제
    stale_active = []
    for gid in _load_state():
        entry = _load_state().get(gid)    # 앞 항목을 지우는 사이 보존 표시했거나 다시 만든 기록을 옛 값으로 판단하지 않게 매번 읽는다
        if entry is None or gid in _live_reservations():    # 예약 중 = 같은 이름으로 만드는 중 (남은 기록은 지난번 것 · 01-03 설계 190회차)
            continue
        path = Path(entry.get("path", ""))
        if str(entry.get("status", "")).endswith("_checkout_removed"):
            continue                      # checkout 만 제거된 기록은 branch 추적용으로 유지
        if path and not path.exists():
            with _state_lock():
                cur = _load_state()
                if cur.get(gid) != entry:         # 그사이 다시 만들어졌거나 바뀐 기록은 다음 정리 때 본다
                    continue
                del cur[gid]
                _save_state(cur)
            removed_entries.append({"goal_id": gid, "reason": "path_missing"})
            continue
        if not _inside_root(path):
            continue
        # 2. 생애주기 기준 정리 (2026-10-30 사용자 지시 "나이 기준만으로 운영 Sandbox 삭제 X")
        #    ACTIVE·RETAINED 는 절대 제거 X (오래된 ACTIVE 는 보고만) · CLEANUP_ELIGIBLE 만 checkout 제거 · branch 유지
        stage = lifecycle(entry, max_age_sec, now)
        if stage == "ACTIVE" and now - int(entry.get("created_at", now)) > max_age_sec:
            stale_active.append({"goal_id": gid, "age_sec": now - int(entry.get("created_at", now))})
        elif stage == "CLEANUP_ELIGIBLE":
            r = _git("worktree", "remove", "--force", str(path), timeout=120)
            if r.returncode == 0:
                _update_entry(gid, {"status": f"{entry.get('status')}_checkout_removed", "checkout_removed_at": now}, base=entry)
                stale_discarded.append({"goal_id": gid, "checkout_removed": True,
                                        "age_sec": now - _settled_at(entry, now)})

    state = _load_state()                 # 정리하는 사이 등록된 sandbox 를 미등록 폴더로 보지 않게 다시 읽는다

    # 3. root 안 디렉토리인데 state 에 없음 → 운영 root 는 보고만 (출처 불명 자산 보호) · 테스트 root 는 제거
    orphan_report = []
    if SANDBOX_ROOT.exists():
        state_paths = {str(Path(e.get("path", "")).resolve()) for e in state.values()
                       if e.get("path")}
        for child in SANDBOX_ROOT.iterdir():
            if not child.is_dir() or str(child.resolve()) in state_paths or child.name in _live_reservations():
                continue
            if IS_OPERATIONAL_ROOT:
                orphan_report.append(str(child))
                continue
            r = _git("worktree", "remove", "--force", str(child), timeout=30)
            if r.returncode != 0:
                shutil.rmtree(child, ignore_errors=True)
            removed_dirs.append({"path": str(child), "worktree_remove_rc": r.returncode})

    # 4. git worktree prune (끊어진 참조 정리)
    _git("worktree", "prune", timeout=30, check=False)

    return {
        "ok": True,
        "removed_state_entries": removed_entries,
        "removed_orphan_dirs": removed_dirs,
        "cleanup_eligible_removed": stale_discarded,
        "stale_active_retained": stale_active,
        "orphan_dirs_reported": orphan_report,
    }


def main(argv):
    if len(argv) < 2:
        print("usage: repair_sandbox.py {create|test|apply|discard|list} [goal_id] [test_cmd]")
        return 2
    cmd = argv[1]
    if cmd == "worker-cap" and len(argv) >= 3:   # 12-11: bat 워커 실행기가 숫자 하나만 읽는다 (codex-auto·gemini-auto)
        r = worker_cap(argv[2])
        print(r["workers"])
        # 12-23 R375 7d59cb7b «정책 SHA 확인»: 실행기(auto-dev·codex-auto)는 이 줄을 실행 기록에 붙인다 → 이 값을 정한 정책 판을 기록에 남김
        print(r["reason"] + " · 정책 " + _policy_fingerprint(), file=sys.stderr)
        return 0
    if cmd == "agent-counts":   # 12-11: 지금 띄워도 되는 서브에이전트·멀티에이전트 수 (사용자 RAM 표)
        cm = dict(commit_memory(), cpu_percent=cpu_load())   # R375 ce4fcf09: CPU 축 포함 (측정 실패 = None → UNKNOWN 보수적)
        out = {k: agent_counts_by_memory(k, cm) for k in ("subagent", "multiagent")}
        out["volumes"] = volume_guard()   # 7d3f2f6a: 쓰기 볼륨 여유 — write_ok False = 그 볼륨 쓰기 작업·대형 시험 보류 (읽기 전용은 계속) · None = 확인 불가
        out["gpu"] = gpu_status()   # R375 2026-12-14: GPU 상태 탐지
        out["llm"] = local_llm_status(cm=cm, gpu=out["gpu"])   # R375 LOCAL-LLM: MODS 한 줄의 상세 근거 (등급별 필요량·근거·설치 모델)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if cmd == "list":
        print(json.dumps(list_sandboxes(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "cleanup-orphans":
        max_age = 86400
        for i, a in enumerate(argv):
            if a == "--max-age-sec" and i + 1 < len(argv):
                try:
                    max_age = int(argv[i + 1])
                except Exception:
                    pass
        r = cleanup_orphans(max_age_sec=max_age)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    if len(argv) < 3:
        print(f"usage: repair_sandbox.py {cmd} <goal_id> [...]")
        return 2
    goal_id = argv[2]
    if cmd == "create":
        print(json.dumps(create(goal_id), ensure_ascii=False, indent=2))
    elif cmd == "test":
        test_cmd = argv[3] if len(argv) > 3 else ""
        r = test(goal_id, test_cmd)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    elif cmd == "apply":
        r = apply_merge(goal_id)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    elif cmd == "discard":
        r = discard(goal_id, force="--force" in argv)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif cmd == "preserve":
        r = preserve(goal_id, keep="--off" not in argv)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"unknown cmd: {cmd}")
        return 2
    return 0


if __name__ == "__main__":
    # -X utf8 없이 실행하면 cp949 콘솔에서 ✓ 같은 문자로 죽던 결함 (12-18) · trace.py 와 같은 방식
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    try:
        sys.exit(main(sys.argv))
    except Exception as e:
        print(f"[repair_sandbox] fatal: {e}", file=sys.stderr)
        sys.exit(1)
