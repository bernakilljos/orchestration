"""Claude CLI 세션 감시 (R375 P0-CLI-RECOVERY · 2026-12-13 17:47 장애 대응).

Claude 와 독립된 경량 프로세스가 이 프로젝트의 CLI 세션을 PID+시작 시각으로 추적하고,
사라진 세션의 종료 방식을 기록으로 판정한 뒤 비정상 종료만 보존·터미널 복구·재개 준비를 한다.

판정 근거 (추측 금지 · 못 읽으면 unknown):
  - 생존: proc_lock.pid_state + proc_start (같은 pid 재사용 구분)
  - 진행: CLI 세션 파일 <설정폴더>/sessions/<pid>.json 의 status(busy·idle)·updatedAt
  - 종료 방식: 세션 기록(jsonl) 끝 — 정상 종료(/quit·/exit)는 마지막 대화 뒤 cost-state 를 남김 (12-13 실측 80개 중 73개)
하지 않는 것: 다른 프로세스 강제 종료 · 정상 대기·장시간 작업 중 종료 · CLI 자동 재실행(유료 CLI·신규 실행 권한은 사용자 승인 게이트)
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _pl():
    m = sys.modules.get("_kit_proc_lock")
    # 캐시 검증: 필수 함수 확인 · 손상되거나 복사된 모듈은 다시 로드 (R375 test 오염 방지 · 2026-12-14)
    if m is None or not (hasattr(m, "pid_state") and hasattr(m, "pid_alive") and hasattr(m, "proc_start")):
        spec = importlib.util.spec_from_file_location("_kit_proc_lock", _HERE / "proc_lock.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules["_kit_proc_lock"] = m
        spec.loader.exec_module(m)
    return m


STATE_REL = Path(".claude") / "state" / "cli-sentinel.json"
CRASH_REL = Path(".claude") / "state" / "cli-crashes.jsonl"
LOCK_REL = Path(".claude") / "state" / "cli-sentinel.lock"
NEXT_REL = Path(".claude") / "state" / "next-actions.md"

RETRY_CAP = 3                 # 1시간 안 재개 준비 상한 → 넘으면 회로 차단
RETRY_WINDOW = 3600
BASE_BACKOFF = 60             # 60·120·240초
_RATE_RX = re.compile(r"rate_limit|usage limit|overloaded_error|quota", re.I)
# 마우스 추적 1000·1002·1003·1006·1015 끄기 + 커서 보이기 + 대체 화면 해제 (Claude Code TUI 가 켜는 모드)
TERM_RESET = "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[?25h\x1b[?1049l"
_SHELLS = {"cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe", "sh.exe", "zsh", "bash", "sh", "pwsh", "fish"}


def _norm(p) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent)) if str(Path(__file__).resolve().parent) not in sys.path else None
    from paths import canon   # 12-24 뿌리 2: 경로 정본 (lib/paths.py)
    return canon(str(p)).rstrip("\\/")


def config_dirs(home: Path | None = None) -> list[Path]:
    """CLI 설정 폴더 후보 — CLAUDE_CONFIG_DIR · ~/.claude · ~/.claude* 중 sessions/ 가 있는 것 (경로 하드코딩 X)."""
    home = home or Path.home()
    out, seen = [], set()
    cands = [os.environ.get("CLAUDE_CONFIG_DIR") or "", str(home / ".claude")]
    try:
        cands += [str(p) for p in home.glob(".claude*") if p.is_dir()]
    except OSError:
        pass
    for c in cands:
        if c and (Path(c) / "sessions").is_dir() and _norm(c) not in seen:
            seen.add(_norm(c))
            out.append(Path(c))
    return out


def live_sessions(root: Path, dirs: list[Path]) -> list[dict]:
    """이 프로젝트(cwd 가 root 또는 그 아래) CLI 세션 파일 목록."""
    r = _norm(root)
    out = []
    for d in dirs:
        for f in (d / "sessions").glob("*.json"):
            try:
                j = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            cwd = _norm(j.get("cwd") or "")
            if not j.get("pid") or not j.get("sessionId") or not (cwd == r or cwd.startswith(r + os.sep)):
                continue
            slug = re.sub(r"[^A-Za-z0-9]", "-", j.get("cwd") or "")
            j["_jsonl"] = str(d / "projects" / slug / f"{j['sessionId']}.jsonl")
            out.append(j)
    return out


def classify_end(jsonl_path: str) -> str:
    """사라진 세션의 종료 방식 — normal_exit · rate_limit · abnormal_in_tool · abnormal_idle · abnormal_unknown · unknown(기록 못 읽음)."""
    try:
        with open(jsonl_path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 131072))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return "unknown"
    recs = []
    for ln in lines:
        try:
            recs.append(json.loads(ln))
        except ValueError:
            continue
    if not recs:
        return "unknown"
    cost_after = False
    for o in reversed(recs):
        t = o.get("type")
        if t == "cost-state":
            cost_after = True
        elif t in ("assistant", "user"):
            if cost_after:
                return "normal_exit"
            msg = o.get("message") or {}
            c = msg.get("content") if isinstance(msg, dict) else None
            if t == "assistant" and isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "tool_use" for x in c):
                return "abnormal_in_tool"
            if (o.get("isApiErrorMessage") or o.get("error")) and _RATE_RX.search(json.dumps(o, ensure_ascii=False)):
                return "rate_limit"
            if t == "assistant":
                return "abnormal_idle"
            return "abnormal_unknown"
    return "unknown"


def resume_decision(kind: str, history: list, now: float, approval_pending: bool) -> dict:
    """재개 판단 (자동 실행 없음 · 재개 «준비» 만) — 사용자 종료·승인 대기는 재개 금지 · 1시간 3회 넘으면 회로 차단 · 지수 백오프."""
    if kind in ("normal_exit", "unknown"):
        return {"action": "none", "why": "정상 종료" if kind == "normal_exit" else "종료 방식 판독 불가 (재개 근거 없음)"}
    if approval_pending:
        return {"action": "blocked_approval", "why": "승인 대기 요청이 있어 자동 재개 금지"}
    recent = [h for h in history if now - float(h) < RETRY_WINDOW]
    if len(recent) >= RETRY_CAP:
        return {"action": "circuit_open", "why": f"1시간 안 비정상 종료 {len(recent)}회 ≥ {RETRY_CAP} — 재개 중지"}
    wait = BASE_BACKOFF * (2 ** len(recent))
    return {"action": "checkpoint", "next_eligible": now + wait, "why": f"재개 준비 · 다음 재개 가능 {wait}초 뒤"}


def _child_creationflags() -> int:
    """자식 생성 플래그 = 공통 헬퍼 hooks/prompt/_common.child_creationflags (콘솔 있으면 0 · 없으면 NO_WINDOW · R363) · 못 불러오면 NO_WINDOW."""
    if os.name != "nt":
        return 0
    try:
        m = sys.modules.get("_kit_prompt_common")
        if m is None:
            spec = importlib.util.spec_from_file_location("_kit_prompt_common", _HERE.parents[1] / "hooks" / "prompt" / "_common.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            sys.modules["_kit_prompt_common"] = m
        return m.child_creationflags(1)
    except Exception:  # noqa: BLE001
        return 0x08000000


def _parent_info(pid: int) -> dict:
    try:
        import psutil
        p = psutil.Process(int(pid))
        pp = p.parent()
        if pp is None:
            return {}
        return {"ppid": pp.pid, "pname": pp.name(), "pstart": _pl().proc_start(pp.pid)}
    except Exception:  # noqa: BLE001 — 못 읽으면 터미널 복구 대상 없음
        return {}


def _has_live_claude_child(ppid: int) -> bool:
    try:
        import psutil
        return any("claude" in (c.name() or "").lower() for c in psutil.Process(int(ppid)).children(recursive=False))
    except Exception:  # noqa: BLE001
        return True                     # 확인 불가 = 쓰지 않음 (살아 있는 TUI 를 흐트러뜨리지 않음)


def restore_terminal(entry: dict, writer=None) -> str:
    """죽은 세션이 쓰던 터미널(기록해 둔 부모 셸)에만 마우스·입력 모드 해제 시퀀스를 쓴다.
    부모가 사라졌거나 다른 프로세스로 재사용됐거나 이미 새 claude 가 그 셸에서 돌면 쓰지 않음 → 사유 문자열 반환."""
    ppid, pname = entry.get("ppid"), (entry.get("pname") or "").lower()
    if not ppid or pname not in _SHELLS:
        return "skip:부모 셸 기록 없음"
    pl = _pl()
    if pl.pid_state(ppid) != pl.ALIVE or (entry.get("pstart") and pl.proc_start(ppid) != entry.get("pstart")):
        return "skip:부모 셸 종료·재사용"
    if _has_live_claude_child(ppid):
        return "skip:같은 셸에서 새 CLI 실행 중"
    try:
        (writer or _win_console_write)(int(ppid), TERM_RESET)
    except Exception as e:  # noqa: BLE001
        return f"fail:{type(e).__name__}"
    return "restored"


def _win_console_write(ppid: int, text: str) -> None:
    """Windows: 콘솔 없는 감시 프로세스가 그 셸의 콘솔에 잠깐 붙어 VT 시퀀스를 쓰고 떨어진다."""
    if os.name != "nt":
        raise OSError("Windows 전용")
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.FreeConsole()
    if not k.AttachConsole(int(ppid)):
        raise OSError(ctypes.get_last_error())
    try:
        h = k.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
        if h in (-1, 0, None):
            raise OSError(ctypes.get_last_error())
        try:
            n = ctypes.c_ulong(0)
            if not k.WriteConsoleW(h, text, len(text), ctypes.byref(n), None):
                raise OSError(ctypes.get_last_error())
        finally:
            k.CloseHandle(h)
    finally:
        k.FreeConsole()


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _approval_pending(root: Path) -> bool:
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(root / ".claude" / "scripts" / "approval-gate.py"), "list"],
                           capture_output=True, timeout=15, cwd=str(root),
                           creationflags=_child_creationflags())
        return "waiting_approval" in r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return True                     # 확인 불가 = 승인 대기로 보고 재개 금지 (fail-closed)


def _preserve(root: Path) -> dict:
    """비정상 종료 시점 작업 상태 (읽기만 · 초기화·삭제 없음)."""
    out = {}
    try:
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, timeout=15,
                           creationflags=_child_creationflags())
        lines = r.stdout.decode("utf-8", "replace").splitlines() if r.returncode == 0 else None
        out["uncommitted"] = len(lines) if lines is not None else "unknown"
        out["staged"] = sum(1 for x in lines if x[:1] not in (" ", "?")) if lines is not None else "unknown"
    except (OSError, subprocess.SubprocessError):
        out["uncommitted"] = "unknown"
    g = _load(root / ".claude" / "state" / "regression-gate.json")
    out["gate"] = {"status": g.get("status"), "summary": g.get("summary"), "tree": (g.get("tree") or "")[:12]} if g else "none"
    return out


_HANDLES: dict = {}   # R375 02e1 «CLI종료원인_종료코드»: 추적 키 → 열어 둔 프로세스 핸들 (종료 뒤 종료 코드 조회용 · 감시 프로세스 수명 동안)
_STILL_ACTIVE = 259
_KNOWN_EXIT = {0: "정상 종료(0)", 1: "오류 종료(1)", 0xC000013A: "콘솔 닫힘·Ctrl+C(STATUS_CONTROL_C_EXIT)",
               0xC0000005: "접근 위반(STATUS_ACCESS_VIOLATION)", 0xC0000409: "스택 버퍼 오버런(STATUS_STACK_BUFFER_OVERRUN)",
               0xC00000FD: "스택 오버플로(STATUS_STACK_OVERFLOW)", 0xC0000017: "메모리 부족(STATUS_NO_MEMORY)",
               0x40010004: "디버거·작업 관리자 종료(DBG_TERMINATE_PROCESS)", 0xFFFFFFFF: "강제 종료(-1)"}


def _open_handle(pid: int):
    """살아 있는 동안 핸들을 열어 둔다 — 종료 뒤에도 같은 프로세스 객체의 종료 코드를 읽을 수 있음 (pid 재사용과 무관). Windows 외·실패 = None."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000 | 0x00100000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        return h or None
    except (OSError, AttributeError, ValueError):
        return None


def _exit_code(key: str) -> dict:
    """종료 코드와 출처 — 핸들 없음(감시 시작 전 종료·비Windows·권한) = unknown + 사유 (추측 X) · 아직 실행 중 코드(259) = unknown."""
    h = _HANDLES.pop(key, None)
    if h is None:
        return {"exit_code": None, "exit_source": "unknown: 추적 중 열어 둔 핸들 없음(감시 시작 전 종료·비Windows·권한)"}
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        code = wintypes.DWORD()
        ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
    except (OSError, AttributeError, ValueError) as e:
        return {"exit_code": None, "exit_source": "unknown: 조회 실패 %s" % e.__class__.__name__}
    if not ok:
        return {"exit_code": None, "exit_source": "unknown: GetExitCodeProcess 실패"}
    v = int(code.value)
    if v == _STILL_ACTIVE:
        return {"exit_code": None, "exit_source": "unknown: 아직 종료 코드 없음(STILL_ACTIVE)"}
    return {"exit_code": v, "exit_hex": "0x%08X" % v, "exit_meaning": _KNOWN_EXIT.get(v, "미분류 코드"), "exit_source": "GetExitCodeProcess"}


def tick(root: Path, now: float | None = None, dirs=None, writer=None) -> dict:
    """1회 점검 → 이번에 판정한 종료 목록. 상태는 state/cli-sentinel.json (세션별 pid·시작 시각·부모 셸·마지막 진행)."""
    now = now or time.time()
    pl = _pl()
    sp = root / STATE_REL
    st = _load(sp)
    tracked = st.setdefault("sessions", {})
    for s in live_sessions(root, dirs if dirs is not None else config_dirs()):
        key = f"{s['pid']}:{s.get('procStart') or ''}"
        if pl.pid_state(s["pid"]) != pl.ALIVE:
            continue
        e = tracked.setdefault(key, {"pid": s["pid"], "procStart": s.get("procStart"), "sid": s["sessionId"],
                                     "jsonl": s["_jsonl"], "first_seen": now, **_parent_info(s["pid"])})
        e.update(last_seen=now, status=s.get("status"), updated=s.get("updatedAt"), kind=s.get("kind"))
        if key not in _HANDLES:
            h = _open_handle(s["pid"])
            if h is not None:
                _HANDLES[key] = h
    ended = []
    for key, e in list(tracked.items()):
        if e.get("last_seen") == now:
            continue
        ps = pl.pid_state(e["pid"])
        if ps == pl.ALIVE and (not e.get("procStart") or pl.proc_start(e["pid"]) == str(e["procStart"])):
            continue                     # 살아 있음 (busy·idle·장시간 도구 모두 건드리지 않음)
        if ps == pl.UNKNOWN:
            continue                     # 확인 불가 = 판정 보류 (종료로 보지 않음)
        kind = classify_end(e["jsonl"])
        rec = {"at": now, "detected_after_sec": round(now - float(e.get("last_seen") or now), 1), "pid": e["pid"],
               "sid": e["sid"], "end": kind, "last_status": e.get("status"), **_exit_code(key)}
        if kind.startswith("abnormal") or kind == "rate_limit":
            hist = st.setdefault("abnormal_history", [])
            rec["preserved"] = _preserve(root)
            rec["terminal"] = restore_terminal(e, writer) if e.get("kind") == "interactive" else "skip:비대화형"
            rec["resume"] = resume_decision(kind, hist, now, _approval_pending(root))
            hist.append(now)
            st["abnormal_history"] = [h for h in hist if now - h < RETRY_WINDOW]
            if rec["resume"]["action"] == "checkpoint":
                _note_next(root, rec)
            with open(root / CRASH_REL, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        ended.append(rec)
        tracked.pop(key, None)
    st["heartbeat"] = {"pid": os.getpid(), "at": now}
    _save(sp, st)
    return {"tracked": len(tracked), "ended": ended}


def _note_next(root: Path, rec: dict) -> None:
    """재개 체크포인트 — next-actions 에 한 줄 (새 세션 resume 주입이 맨 위로 올림) · 같은 세션은 한 번만."""
    p = root / NEXT_REL
    tag = f"[CLI 비정상 종료 {rec['sid'][:8]}]"
    try:
        old = p.read_text(encoding="utf-8") if p.exists() else ""
    except OSError:
        old = ""
    if tag in old:
        return
    pr = rec.get("preserved") or {}
    line = (f"- {tag} {time.strftime('%m-%d %H:%M', time.localtime(rec['at']))} 종료={rec['end']} · 미커밋 {pr.get('uncommitted')} "
            f"(스테이징 {pr.get('staged')}) · 게이트 {(pr.get('gate') or {}).get('status') if isinstance(pr.get('gate'), dict) else pr.get('gate')} "
            f"· 터미널 {rec.get('terminal')} → 세션 기록 마지막 도구부터 상태 확인 후 이어서 (state/cli-crashes.jsonl)\n")
    with open(p, "a", encoding="utf-8") as f:
        f.write(line)


def interval(base: float = 10.0) -> float:
    """CPU·RAM 부하에 따라 감시 주기 조정 (기본 10초 · 고부하 30초) — 감지 목표 30초 이내."""
    try:
        import psutil
        if psutil.cpu_percent(None) >= 85 or psutil.virtual_memory().percent >= 90:
            return base * 3
    except Exception:  # noqa: BLE001
        pass
    return base


def run_daemon(root: Path, idle_exit_sec: float = 600) -> int:
    """단일 인스턴스(커널 잠금) 감시 루프 · 추적할 세션이 idle_exit_sec 동안 없으면 스스로 끝남."""
    pl = _pl()
    fd = pl.try_lock(str(root / LOCK_REL))
    if fd is None:
        return 3                         # 이미 실행 중
    empty_since = None
    try:
        while True:
            try:
                r = tick(root)
            except Exception as e:  # noqa: BLE001 — 한 번 실패로 감시를 멈추지 않음 (기록만)
                with open(root / CRASH_REL, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"at": time.time(), "sentinel_error": repr(e)[:300]}, ensure_ascii=False) + "\n")
                r = {"tracked": 1}
            if r["tracked"] == 0:
                empty_since = empty_since or time.time()
                if time.time() - empty_since > idle_exit_sec:
                    return 0
            else:
                empty_since = None
            time.sleep(interval())
    finally:
        pl.release(fd)


def ensure_running(root: Path) -> str:
    """SessionStart 용 — 감시 프로세스가 없으면 창 없이 분리 실행 (이미 있으면 그대로)."""
    pl = _pl()
    fd = pl.try_lock(str(root / LOCK_REL))
    if fd is None:
        return "running"
    pl.release(fd)
    flags = 0
    if os.name == "nt":
        # NEW_PROCESS_GROUP · NO_WINDOW (숨은 콘솔 하나) — DETACHED 와 함께 쓰면 NO_WINDOW 가 무시돼 자식(git)마다 창이 뜬다 (R376 · test_r376)
        flags = 0x00000200 | 0x08000000
    script = root / ".claude" / "scripts" / "external-watchdog.py"
    subprocess.Popen([sys.executable, "-X", "utf8", str(script), "--sessions"], cwd=str(root),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True, start_new_session=(os.name != "nt"))
    return "started"
