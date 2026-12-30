#!/usr/bin/env python3
"""External OS-level watchdog — runs OUTSIDE Claude Code via Task Scheduler.

Claude Code 의 내부 watchdog.py 는 Claude 가 살아 있을 때만 동작한다.
VSCode 자체가 hang 되면 내부 watchdog 도 같이 죽어서 복구 불가 -> 이 외부 데몬이 보완.

스케줄: Windows Task Scheduler 가 1분 간격으로 호출.
체크:
  1. heartbeat 파일 (.claude/orca-heartbeat) mtime
  2. Code.exe / claude.exe 프로세스 존재
  3. 5분 이상 heartbeat 정지 + VSCode 프로세스 살아있음 -> hang 의심

행동:
  - 기본: 로그만 남김 (./claude/state/external-watchdog.log)
  - WATCHDOG_AUTO_RESTART=1 환경변수 있으면 VSCode 강제 재시작 (데이터 손실 위험)
  - WATCHDOG_NOTIFY=1 이면 Windows 토스트 알림

사용:
  python .claude/scripts/external-watchdog.py
  python .claude/scripts/external-watchdog.py --once  (한 번 실행, Task Scheduler 용)
  python .claude/scripts/external-watchdog.py --loop  (디버그용 무한 루프)
"""
import argparse
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

HEARTBEAT_FILE = ".claude/orca-heartbeat"
LOG_FILE = ".claude/state/external-watchdog.log"
STALE_THRESHOLD_SEC = 300  # 5분 무갱신 = hang 의심
LOG_MAX_BYTES = 5 * 1024 * 1024  # 5MB 초과 시 회전


def project_root() -> Path:
    """script 위치 기반 프로젝트 루트 추정 (.claude/scripts/external-watchdog.py)."""
    if "ORCHESTRATION_ROOT" in os.environ:
        return Path(os.environ["ORCHESTRATION_ROOT"])
    return Path(__file__).resolve().parent.parent.parent


def log(root: Path, msg: str, level: str = "info") -> None:
    """프로젝트 루트 기준 log 파일에 한 줄 append."""
    log_path = root / LOG_FILE
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log_path.exists() and log_path.stat().st_size > LOG_MAX_BYTES:
            backup = log_path.with_suffix(log_path.suffix + ".1")
            if backup.exists():
                backup.unlink()
            log_path.rename(backup)
    except OSError:
        pass  # noqa: BLE001
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} [{level}] {msg}\n"
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass  # noqa: BLE001


def find_process(name: str, errors: list | None = None) -> bool | None:
    """tasklist 로 프로세스 존재 확인 (Windows). Unix 면 pgrep.
    None = 조회 실패(모름) — «없음» 과 다르다 (12-29 실측: 살아 있는 Claude 를 DEAD 로 5회 기록). 사유는 errors 에 남긴다."""
    try:
        if platform.system() == "Windows":
            out = subprocess.check_output(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                stderr=subprocess.DEVNULL, timeout=5,
            ).decode("utf-8", "ignore")
            return "No tasks" not in out and name.lower() in out.lower()
        else:
            r = subprocess.run(["pgrep", "-f", name], capture_output=True, timeout=5)
            if r.returncode not in (0, 1):   # pgrep: 0 있음 · 1 없음 · 2 이상 = 조회 오류
                raise OSError(f"pgrep rc {r.returncode}")
            return r.returncode == 0
    except (subprocess.SubprocessError, OSError) as e:
        if errors is not None:
            errors.append(f"{name}: {type(e).__name__}")
        return None


def heartbeat_age_sec(root: Path):
    """heartbeat 파일 마지막 갱신 후 경과 초 (없으면 None)."""
    hb = root / HEARTBEAT_FILE
    if not hb.exists():
        return None
    return int(time.time() - hb.stat().st_mtime)


def toast_title(kind: str, root: Path | None = None) -> str:
    """알림 제목 — 표시명은 명칭 정본(orch_names.DISPLAY) 한 곳에서 (12-26 R375 0e8bed1d · 옛 «Orca» 고정 문구 제거).
    정본을 못 읽으면 같은 값 «ORCH» 로 대체하되 기록에 남긴다 (조용한 대체 금지) — 예약 작업 실행은 표준 오류를 받지 않으므로
    root 가 있으면 감시 로그 파일에도 남긴다."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        from orch_names import DISPLAY
    except Exception as e:  # noqa: BLE001 — 알림은 계속 · 대체 사실은 표준 오류로
        note = f"명칭 정본 불러오기 실패 → ORCH 로 대체: {type(e).__name__}: {e}"
        print(f"[external-watchdog] {note}", file=sys.stderr)
        if root is not None:
            log(root, note, "warn")
        DISPLAY = "ORCH"
    return f"Claude {DISPLAY} {kind}"


def windows_toast(title: str, msg: str) -> None:
    """선택적 Windows 토스트 — 의존성 없이 powershell BurntToast 사용 시도."""
    if platform.system() != "Windows":
        return
    try:
        ps = (
            f"New-BurntToastNotification -Text '{title}','{msg}'"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=5,
        )
    except (subprocess.SubprocessError, OSError):
        pass  # BurntToast 미설치면 조용히 skip


def restart_vscode(root: Path) -> None:
    """VSCode 강제 종료 + 재시작 (위험 — WATCHDOG_AUTO_RESTART=1 필요)."""
    log(root, "VSCode 강제 재시작 시작 (auto-restart 활성)", "warn")
    if platform.system() == "Windows":
        subprocess.run(
            ["taskkill", "/F", "/IM", "Code.exe", "/T"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(3)
        code_path = os.environ.get(
            "VSCODE_PATH",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
        )
        proj = str(root)
        if os.path.exists(code_path):
            subprocess.Popen([code_path, proj])
            log(root, f"VSCode 재시작 명령 발행: {code_path} {proj}", "warn")
        else:
            log(root, f"VSCODE_PATH 부재: {code_path}", "error")


_LIFE = {True: "alive", False: "DEAD", None: "UNKNOWN"}


def run_once(root: Path) -> int:
    """1회 점검. 정상=0, hang 의심=2, 프로세스 죽음=1, 프로세스 조회 실패(모름)=3."""
    errors: list = []
    code_alive = find_process("Code.exe", errors)
    claude_alive = find_process("claude.exe", errors)
    hb_age = heartbeat_age_sec(root)

    state = (
        f"vscode={_LIFE[code_alive]} "
        f"claude={_LIFE[claude_alive]} "
        f"hb_age={hb_age}s" + (f" 조회 실패({', '.join(errors)})" if errors else "")
    )

    auto_restart = os.environ.get("WATCHDOG_AUTO_RESTART") == "1"
    notify = os.environ.get("WATCHDOG_NOTIFY") == "1"

    # hang 의심: VSCode 살아있는데 heartbeat 오래됨
    if code_alive and hb_age is not None and hb_age > STALE_THRESHOLD_SEC:
        log(root, f"HANG_SUSPECTED — {state}", "warn")
        if notify:
            windows_toast(toast_title("경고", root), f"VS Code 멈춤 의심 (작동 신호 {hb_age}초 없음)")
        if auto_restart:
            restart_vscode(root)
        return 2

    if code_alive is None:   # 모름: 멈춤 검사도 «미실행» 판정도 하지 않는다 (강제 재시작도 하지 않음)
        stale = hb_age is not None and hb_age > STALE_THRESHOLD_SEC
        log(root, f"PROCESS_CHECK_FAILED — {state}" + (" · 작동 신호 오래됨" if stale else ""), "warn")
        return 3

    if not code_alive:
        log(root, f"VSCODE_NOT_RUNNING — {state}", "info")
        return 1

    if claude_alive is None:   # VS Code 만 보인 것은 «정상» 이 아니라 일부 모름
        log(root, f"PROCESS_CHECK_FAILED — {state}", "warn")
        return 3

    log(root, f"OK — {state}", "info")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="1회 실행 후 종료 (Task Scheduler 권장)")
    parser.add_argument("--loop", action="store_true", help="60초 간격 무한 루프 (디버그)")
    parser.add_argument("--sessions", action="store_true",
                        help="R375 P0-CLI-RECOVERY: 이 프로젝트 CLI 세션 감시 (PID 소유권·종료 판정·터미널 복구·재개 준비 · 단일 인스턴스)")
    parser.add_argument("--ensure", action="store_true", help="세션 감시가 없으면 창 없이 분리 실행 (SessionStart 용)")
    args = parser.parse_args()

    root = project_root()
    if args.sessions or args.ensure:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import cli_sentinel
        if args.ensure:
            print(cli_sentinel.ensure_running(root))
            return 0
        return cli_sentinel.run_daemon(root)

    if args.loop:
        while True:
            try:
                run_once(root)
            except Exception as e:
                log(root, f"FATAL: {e}", "error")
            time.sleep(60)
    else:
        return run_once(root)


if __name__ == "__main__":
    sys.exit(main() or 0)
