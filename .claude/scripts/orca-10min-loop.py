#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
10-Minute Memory Recovery Loop.

System metrics monitoring + cleanup automation.
Runs: python orca-10min-loop.py [--dry-run]
Logs: .claude/logs/orca-10min-loop.log
State: .claude/state/last-10min-loop.json
"""

import os
import sys
import json
import subprocess
import sqlite3
import shutil
from pathlib import Path
from datetime import datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
    import orch_names as _orch_names
except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
    class _orch_names:
        @staticmethod
        def state_db_filename():
            return "orca.db"
        @staticmethod
        def state_db_path(root):
            from pathlib import Path as _P
            return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

try:
    import psutil
except ImportError:
    psutil = None

# ============================================================================
# Config
# ============================================================================

PROJECT_ROOT = Path(__file__).parent.parent.parent  # -> project root
LOG_DIR = PROJECT_ROOT / ".claude" / "logs"
STATE_DIR = PROJECT_ROOT / ".claude" / "state"
DB_PATH = STATE_DIR / _orch_names.state_db_filename()
LOG_FILE = LOG_DIR / "orca-10min-loop.log"
STATE_FILE = STATE_DIR / "last-10min-loop.json"

THRESHOLD_RAM_PERCENT = 80  # RAM usage threshold
THRESHOLD_PROC_COUNT = 3    # Claude process threshold
IDLE_THRESHOLD_SEC = 600    # 10 minutes idle

DRY_RUN = "--dry-run" in sys.argv

# ============================================================================
# Logging (UTF-8 safe)
# ============================================================================

def log_msg(msg: str, level: str = "INFO"):
    """Append log line (UTF-8 safe, no interpolation issues)."""
    ts = datetime.now().isoformat()
    log_line = f"[{ts}] [{level}] {msg}"

    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(log_line + "\n")
    except Exception as e:
        print(f"[ERROR] Log write failed: {e}", file=sys.stderr)

    if level in ["WARN", "ERROR"]:
        print(log_line)

# ============================================================================
# System Metrics
# ============================================================================

def get_system_metrics():
    """Query system metrics using psutil (if available)."""
    try:
        if psutil is None:
            log_msg("psutil not installed, skipping metrics", "WARN")
            return {
                "ram_percent": 0,
                "cpu_percent": 0,
                "claude_procs": 0,
                "vscode_procs": 0,
                "timestamp": datetime.now().isoformat()
            }

        ram_percent = psutil.virtual_memory().percent
        cpu_percent = psutil.cpu_percent(interval=0.1)

        claude_count = 0
        vscode_count = 0

        for proc in psutil.process_iter(['name']):
            try:
                name = proc.name().lower()
                if 'claude' in name:
                    claude_count += 1
                if 'code' in name:
                    vscode_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass  # noqa: BLE001

        # 2026-11-02: RAM % 만으로는 commit(가상 메모리) 고갈을 못 본다 (11-01 15:50 WinError 1455 · RAM 68%)
        try:
            sys.path.insert(0, str(PROJECT_ROOT / ".claude" / "scripts" / "lib"))
            import repair_sandbox as _sb
            commit = _sb.commit_memory()
        except Exception as e:
            commit = {"measured": False, "reason": f"{type(e).__name__}: {e}"[:200]}

        return {
            "ram_percent": round(ram_percent, 1),
            "cpu_percent": round(cpu_percent, 1),
            "claude_procs": claude_count,
            "vscode_procs": vscode_count,
            "commit": commit,
            "vscode_top_mb": top_vscode_mb(),
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        log_msg(f"Metric query failed: {e}", "ERROR")
        return None

def _sb_gate(commit: dict):
    """repair_sandbox.memory_gate 재사용 (임계값 정본 = sandbox-policy.json)."""
    sys.path.insert(0, str(PROJECT_ROOT / ".claude" / "scripts" / "lib"))
    import repair_sandbox as _sb
    return _sb.memory_gate(cm=commit)


def top_vscode_mb():
    """가장 큰 Code.exe 의 private 메모리(MB) — 관측만 (사용자 프로세스는 종료하지 않는다).
    11-01 저메모리 경고 21건 전부 1위가 Code.exe (2.0→3.7GB). 측정 실패 = None."""
    try:
        best = 0
        for p in psutil.process_iter(["name"]):
            try:
                if (p.info["name"] or "").lower() == "code.exe":
                    best = max(best, p.memory_info().private)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return round(best / 1024 ** 2) if best else None
    except Exception:
        return None


# ============================================================================
# Database Optimization
# ============================================================================

VACUUM_MIN_FREE_RATIO = 0.10   # 빈 페이지가 이 비율 이상일 때만 VACUUM (파일 전체를 다시 쓰고 그동안 쓰기를 막는 작업)


def optimize_orca_db():
    """되찾을 공간이 있을 때만 VACUUM. 12-17 d117a882 실측: 빈 페이지 0 인데도 10분마다 실행 (기록에 8,246회)."""
    try:
        if not DB_PATH.exists():
            log_msg(f"DB not found: {DB_PATH}", "WARN")
            return False

        conn = sqlite3.connect(str(DB_PATH))
        try:
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            free = conn.execute("PRAGMA freelist_count").fetchone()[0]
            if free < pages * VACUUM_MIN_FREE_RATIO or not free:
                log_msg(f"DB VACUUM: 건너뜀 (빈 페이지 {free}/{pages})")
                return True
            conn.execute("VACUUM")
        finally:
            conn.close()
        log_msg("DB VACUUM: OK")
        return True
    except Exception as e:
        log_msg(f"DB VACUUM failed: {e}", "ERROR")
        return False

# ============================================================================
# Cleanup Execution
# ============================================================================

def find_bash():
    """Git Bash 경로 — 정본 hooks/prompt/_common.bash_exe 에 위임 (R346 후속 8 · 중복 제거).
    종전: 작업 스케줄러는 사용자 PATH 를 못 받아 "bash.exe" 실행이 [WinError 2] (2026-10-13~16 · 453건) → git.exe 역산·Program Files 탐색.
    정본은 여기에 더해 System32 WSL 실행기·WindowsApps 별칭을 제외한다. 못 찾으면 None (종전 계약)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks" / "prompt"))
    from _common import bash_exe
    b = bash_exe()
    return None if b == "bash" else b


def run_cleanup_pollution():
    """Execute cleanup-pollution.sh (exit code 0 expected)."""
    try:
        cleanup_script = PROJECT_ROOT / ".claude" / "scripts" / "cleanup-pollution.sh"

        if not cleanup_script.exists():
            log_msg(f"cleanup-pollution.sh not found: {cleanup_script}", "WARN")
            return False

        bash_exe = find_bash()
        if not bash_exe:
            log_msg("cleanup-pollution.sh skip: bash 없음 (Git for Windows 미설치)", "WARN")
            return False

        # Cross-platform subprocess call
        result = subprocess.run(
            [bash_exe, str(cleanup_script)],
            capture_output=True,
            text=True,
            encoding="utf-8", errors="replace",   # 2026-11-01: 기본 cp949 디코딩 실패 → stderr 유실 (종료 코드와는 무관 · 실측)
            timeout=30,
            shell=False  # More secure on Windows
        )

        if result.returncode == 0:
            log_msg("cleanup-pollution.sh: OK")
            return True
        else:
            err_text = result.stderr[:200] if result.stderr else "unknown error"
            log_msg(f"cleanup-pollution.sh FAIL: {err_text}", "WARN")
            return False

    except subprocess.TimeoutExpired:
        log_msg("cleanup-pollution.sh timeout (30s)", "WARN")
        return False
    except Exception as e:
        log_msg(f"cleanup-pollution.sh exception: {e}", "ERROR")
        return False

# ============================================================================
# Idle Session Detection
# ============================================================================

def detect_idle_sessions():
    """List recent idle sessions (info only, no killing)."""
    try:
        if not DB_PATH.exists():
            return []

        conn = sqlite3.connect(str(DB_PATH))
        cursor = conn.cursor()

        # Query last 10 ended sessions
        cursor.execute("""
            SELECT session_id, ended_at FROM session_summary
            WHERE ended_at IS NOT NULL
            ORDER BY ended_at DESC LIMIT 10
        """)

        results = cursor.fetchall()
        conn.close()

        idle_sessions = []
        for session_id, ended_at in results:
            if ended_at:
                idle_sessions.append(session_id)

        return idle_sessions[:5]

    except Exception as e:
        log_msg(f"Idle session detection failed: {e}", "WARN")
        return []

def reap_stuck_orphans(min_age_hours: float = 1.0) -> int:
    """부모가 죽은 채 멈춘 kit hook·스크립트 python 을 정리한다.

    2026-10-14 실측: 부모 없는 python 65개가 최대 289시간 CPU 0초로 멈춰 있었다
    (approval-gate.py 51 · 옛 check-mojibake 의 python -c 9 · `python --version` 까지 멈춤).
    `--version` 도 멈춘 것 = 원인은 스크립트가 아니라 이 PC 의 python 기동 단계(환경).
    → hook 이 python 을 덜 띄우게 고치고(예방), 그래도 남은 것은 여기서 치운다(정리).
    안전 조건 (넷 다): 부모 프로세스 없음 · min_age_hours 이상 · 명령줄에 이 프로젝트의 .claude 경로 ·
    시작 후 CPU 를 거의 안 쓴 멈춘 상태 (누적 CPU < 1초). `python -c`·`--version`·셸 스냅샷처럼
    어느 프로젝트에서나 나오는 흔적만 있는 것은 소유 미확인으로 로그만 남긴다 (작업별 PID 등록은 아직 없음).
    2026-11-04 감사: 흔적이 없는 프로세스를 CPU 사용량만으로 죽이던 분기 · 다른 폴더의 /.claude/ 까지 잡던 조건 제거.
    소유 흔적은 있지만 CPU 를 쓰는 (일하는) 프로세스는 죽이지 않고 경고만 남긴다.
    """
    import time as _t
    reaped = 0
    alive = set(psutil.pids())
    _r = str(PROJECT_ROOT.resolve()).replace("\\", "/").rstrip("/").lower()          # c:/pjt/x
    own_roots = (_r + "/.claude/", "/" + _r[0] + _r[2:] + "/.claude/")              # + Git Bash /c/pjt/x
    for proc in psutil.process_iter(["pid", "ppid", "name", "cmdline", "create_time"]):
        try:
            info = proc.info
            pname = (info["name"] or "").lower()
            # 2026-10-14 확장: python 만이 아니라 Claude 셸이 남긴 bash·grep·find 등도 (09-23 부터 남은 bash 9개 · CPU 43% grep 실측)
            if not (pname.startswith("python") or pname in ("bash.exe", "grep.exe", "find.exe", "sed.exe", "awk.exe", "cat.exe", "sh.exe")):
                continue
            if info["ppid"] in alive:
                continue
            if (_t.time() - (info["create_time"] or _t.time())) < min_age_hours * 3600:
                continue
            cmd = " ".join(info["cmdline"] or []).replace("\\", "/")
            # 2026-11-04 재감사: `-c`·`--version`·셸 스냅샷·`export TEMP=` 는 어느 프로젝트에서나 나오는 흔적 → 종료 근거 X (로그만)
            kit_trace = any(r in cmd.lower() for r in own_roots)
            if not kit_trace:
                if (" -c " in f" {cmd} " or cmd.endswith("--version") or "shell-snapshots" in cmd
                        or "export TEMP=" in cmd):
                    log_msg(f"orphan (소유 미확인 · 종료 안 함): pid={info['pid']} cmd={cmd[:120]}")
                continue                                   # 이 프로젝트 경로 없는 프로세스는 대상 아님
            try:
                ct = proc.cpu_times()
                busy = (ct.user + ct.system) >= 1.0
            except Exception:
                continue
            if busy:
                log_msg(f"orphan (소유 흔적 있음 · CPU 사용 중) 종료 안 함: pid={info['pid']} cmd={cmd[:120]}", "WARN")
                continue
            # 자식부터 정리 (bash 밑에서 도는 grep 등)
            for ch in proc.children(recursive=True):
                try:
                    ch.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            proc.kill()
            reaped += 1
            log_msg(f"stuck orphan python 정리: pid={info['pid']} cmd={cmd[:120]}")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if reaped:
        log_msg(f"stuck orphan python {reaped}개 정리", "WARN")
    return reaped


# ============================================================================
# Main
# ============================================================================

def main():
    """Main entry point."""
    log_msg("=== 10-Min Loop START ===")

    # 1. Get system metrics
    metrics = get_system_metrics()
    if not metrics:
        log_msg("Failed to get metrics", "ERROR")
        return 1

    cm = metrics.get("commit") or {}
    commit_txt = (f"{cm['used_gb']}/{cm['limit_gb']}GB ({cm['percent']}%) free {cm['free_gb']}GB"
                  if cm.get("measured") else f"UNKNOWN ({cm.get('reason', '')})")
    log_msg(
        f"Metrics: RAM {metrics['ram_percent']}% / "
        f"CPU {metrics['cpu_percent']}% / "
        f"claude {metrics['claude_procs']} / "
        f"vscode {metrics['vscode_procs']} / "
        f"commit {commit_txt} / "
        f"Code.exe max {metrics.get('vscode_top_mb') if metrics.get('vscode_top_mb') is not None else 'UNKNOWN'}MB"
    )

    # 2. Check thresholds (warn only, no action)
    alerts = []
    step_failures = []
    if metrics['ram_percent'] >= THRESHOLD_RAM_PERCENT:
        alerts.append(f"RAM HIGH: {metrics['ram_percent']}%")
    try:
        mg = _sb_gate(cm)
    except Exception:
        mg = None
    if mg:
        alerts.append(f"COMMIT LOW: {mg['reason']} (신규 Agent·worktree 시작 보류)")
    # 2026-10-16: 세션 여러 개는 평소 사용이다 — 3개 기준(근거 없음)으로 10분마다 WARN 420건이 쌓였다.
    #   조치할 일이 생기는 것은 메모리가 찰 때뿐이므로 RAM HIGH 와 겹칠 때만 경고한다.
    if metrics['claude_procs'] >= THRESHOLD_PROC_COUNT and metrics['ram_percent'] >= THRESHOLD_RAM_PERCENT:
        alerts.append(f"Claude procs HIGH: {metrics['claude_procs']} (RAM {metrics['ram_percent']}%)")

    if alerts:
        log_msg(" | ".join(alerts), "WARN")

    # 3. Execute cleanup if not dry-run
    if not DRY_RUN:
        # 3a. DB VACUUM
        if not optimize_orca_db():
            step_failures.append("DB VACUUM")

        # 3b. cleanup-pollution.sh
        if not run_cleanup_pollution():
            step_failures.append("cleanup-pollution.sh")

        # 3c. 멈춘 고아 python 정리 (2026-10-14 · 좀비 62개 사례)
        # 2026-11-02: commit 고갈 시 psutil.process_iter 가 루프 바깥에서 OSError(WinError 1455) 를 던져
        #   루프 전체가 exit 1 로 죽었다 (11-01 15:50). 이 단계만 실패로 기록하고 나머지 단계는 계속한다.
        try:
            reap_stuck_orphans()
        except OSError as e:
            step_failures.append(f"reap_stuck_orphans: {e}"[:200])
            log_msg(f"reap_stuck_orphans FAIL (다음 단계 계속): {e}", "ERROR")

        # 3c-ledger. Ledger → Goal 자동 변환 (2026-10-28 사용자 지시 "자동 연결 필요")
        try:
            ledger_py = PROJECT_ROOT / ".claude" / "scripts" / "request-ledger.py"
            if ledger_py.exists():
                # 2026-11-02: 자식은 PYTHONIOENCODING=utf-8 로 쓰는데 부모가 기본 cp949 로 읽어
                #   144회 전부 _readerthread UnicodeDecodeError → 출력 유실. 3곳 모두 utf-8 로 읽는다.
                lresult = subprocess.run(
                    [sys.executable, str(ledger_py), "to-goals"],
                    capture_output=True, text=True, encoding="utf-8", errors="backslashreplace", timeout=60,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    cwd=str(PROJECT_ROOT)
                )
                if lresult.returncode == 0:
                    if lresult.stdout:
                        out = lresult.stdout.strip()
                        # Request 완료 vs Goal 미완 불일치는 WARN 으로 남긴다 (Goal 상태는 바꾸지 않음)
                        log_msg(f"ledger to-goals: {out[:600]}", "WARN" if " WARN " in out else "INFO")
                else:
                    step_failures.append(f"ledger to-goals rc={lresult.returncode}")
                    log_msg(f"ledger to-goals FAIL rc={lresult.returncode}: {(lresult.stderr or lresult.stdout).strip()[-400:]}", "WARN")
        except Exception as e:
            step_failures.append(f"ledger to-goals {type(e).__name__}")   # 시간 초과 등 — 경고만 남기면 종료 코드 0 이었다 (01-02)
            log_msg(f"ledger to-goals exception: {e}", "WARN")

        # 3d. Supervisor 자동 진행 (2026-10-27 · P0-2 fix) — goals DB PENDING/PLANNING/RUNNING 상태 자동 전환
        try:
            sup_py = PROJECT_ROOT / ".claude" / "scripts" / "lib" / "supervisor.py"
            if sup_py.exists():
                # 2026-10-27 사용자 지시 "실행 주체 식별" — --trigger scheduler
                result = subprocess.run(
                    [sys.executable, str(sup_py), "advance-all", "--trigger", "scheduler"],
                    capture_output=True, text=True, encoding="utf-8", errors="backslashreplace", timeout=120,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    cwd=str(PROJECT_ROOT)
                )
                if result.returncode == 0:
                    log_msg(f"supervisor advance-all: OK · {result.stdout[:200]}")
                    if (result.stderr or "").strip():      # 건너뛴 작업의 사유 (종료 코드는 0 · 목표 3개 x 사유 160자까지라 800자면 안 잘린다)
                        log_msg(f"supervisor advance-all: {result.stderr.strip()[-800:]}", "WARN")
                else:
                    step_failures.append(f"supervisor advance-all rc={result.returncode}")
                    log_msg(f"supervisor advance-all FAIL rc={result.returncode}: {(result.stderr or result.stdout).strip()[-1600:]}", "WARN")   # 원인은 끝줄에 있다 · 건너뜀 줄(800자까지)과 목표 실패 줄이 함께 온다
        except Exception as e:
            step_failures.append(f"supervisor advance-all {type(e).__name__}")
            log_msg(f"supervisor advance-all exception: {e}", "WARN")

        # 3e. Self-Healing 이벤트 처리 (2026-10-30 Phase 12) — advance-all 이 영속화한 실패 이벤트를
        #     Agent 수정 → runner pytest → Judge → 브랜치 반영. 시간이 길어 advance-all 과 분리.
        try:
            sh_py = PROJECT_ROOT / ".claude" / "scripts" / "lib" / "self_healing.py"
            if sh_py.exists():
                hres = subprocess.run(
                    [sys.executable, str(sh_py), "heal-tick", "--trigger", "scheduler"],
                    capture_output=True, text=True, encoding="utf-8", errors="backslashreplace", timeout=1500,
                    env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                    cwd=str(PROJECT_ROOT)
                )
                if hres.returncode != 0:
                    step_failures.append(f"self-heal tick rc={hres.returncode}")
                log_msg(f"self-heal tick rc={hres.returncode}: {(hres.stdout or hres.stderr)[:300]}",
                        "INFO" if hres.returncode == 0 else "WARN")
        except Exception as e:
            step_failures.append(f"self-heal tick {type(e).__name__}")
            log_msg(f"self-heal tick exception: {e}", "WARN")

        # 3f. 개선 계측 자동 수집 (12-21 R375 9bd3cc21 판정 2번 · 기존 ingest-hooks 재사용 · L4 B안 수동 → 이 주기 실행)
        #     훅 동기 I/O·LLM 호출 없음 · 운영 원본(hook-resource.jsonl)은 읽기만, improvement.db 에만 기록 · 기존 event_id·체크포인트로 중복 0 ·
        #     자원 압박(RAM HIGH·commit 부족)이면 이번 주기 건너뜀(다음 주기 재개) · 끄기 ORCH_IMPROVEMENT_AUTO_INGEST=0
        if os.environ.get("ORCH_IMPROVEMENT_AUTO_INGEST", "1") != "0":
            if alerts:
                log_msg(f"improvement ingest-hooks: 건너뜀 (자원 경고 {len(alerts)}건 · 다음 주기)")
            else:
                try:
                    imp_py = PROJECT_ROOT / ".claude" / "scripts" / "lib" / "improvement_db.py"
                    ires = subprocess.run(
                        [sys.executable, str(imp_py), "ingest-hooks"],
                        capture_output=True, text=True, encoding="utf-8", errors="backslashreplace", timeout=120,
                        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                        cwd=str(PROJECT_ROOT)
                    )
                    if ires.returncode != 0:
                        step_failures.append(f"improvement ingest-hooks rc={ires.returncode}")
                    log_msg(f"improvement ingest-hooks rc={ires.returncode}: {(ires.stdout or ires.stderr).strip()[:300]}",
                            "INFO" if ires.returncode == 0 else "WARN")
                except subprocess.TimeoutExpired:
                    step_failures.append("improvement ingest-hooks timeout")
                    log_msg("improvement ingest-hooks timeout 120s (다음 주기에 체크포인트부터 재개)", "WARN")
                except Exception as e:
                    step_failures.append(f"improvement ingest-hooks {type(e).__name__}")
                    log_msg(f"improvement ingest-hooks exception: {e}", "WARN")

        # 3d. Idle session info (list only)
        idle = detect_idle_sessions()
        if idle:
            log_msg(f"Idle sessions (info only): {idle[:3]}")
    else:
        log_msg("DRY-RUN mode: no actions taken")

    # 4. Save state
    state = {
        "timestamp": datetime.now().isoformat(),
        "metrics": metrics,
        "alerts": alerts,
        "step_failures": step_failures,
        "dry_run": DRY_RUN
    }

    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log_msg(f"State save failed: {e}", "ERROR")

    # 2026-11-02: 하위 단계 실패를 성공(0)으로 숨기지 않는다 — 단계 실패 = 2 (wrapper 가 스케줄러에 그대로 전달)
    if step_failures:
        log_msg(f"=== 10-Min Loop END (단계 실패 {len(step_failures)}: {step_failures}) ===", "WARN")
        return 2
    log_msg("=== 10-Min Loop END ===")
    return 0

if __name__ == "__main__":
    sys.exit(main())
