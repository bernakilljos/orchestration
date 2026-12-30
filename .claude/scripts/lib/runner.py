"""runner.py — 2026-10-26 외부 AI P1 (공통 실행 계층 · Unified Runner).

모든 워커·sandbox·테스트가 사용하는 통합 subprocess 실행 계층.

외부 AI 핵심 원칙 6:
  1. 기존 CAS·워커 상태머신 재사용 (중복 X)
  2. shell=False + 인수 배열 default · shell=True 명시 필요시만
  3. 모든 실행에 task_id·worker_id·timeout·정책 결과 연결
  4. 오류 발생 시 stdout·stderr·종료 코드 보존 (실패를 성공으로 X)
  5. 비용 한도·승인 정책 공통 적용 (approval-gate 재사용 가능)
  6. 종료 코드 0 ≠ VERIFIED — verified 는 별도 플래그 · 호출자 판정

사용:
  from runner import run
  r = run(["pytest", "-q"], task_id="task-x", worker_id="haiku-1", timeout=600, cwd="/path")
  if r["exit_code"] == 0:
      # 호출자가 verify
      pass

executions 테이블 (orca.db) 자동 적재.
"""
from __future__ import annotations
import os
import sys
import time
import json
import sqlite3
import subprocess
import threading
from pathlib import Path
from typing import Union, List, Dict, Any, Optional, Tuple
try:
    from . import orch_names as _orch_names
except ImportError:
    import os as _os_on, sys as _sys_on
    _sys_on.path.insert(0, _os_on.path.dirname(_os_on.path.abspath(__file__)))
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

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
DB = _orch_names.state_db_path(ROOT)
LOG = ROOT / ".claude" / "logs" / "runner.log"


def _ensure_schema() -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sqlite3.connect(str(DB), timeout=10) as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS executions (
              exec_id INTEGER PRIMARY KEY AUTOINCREMENT,
              task_id TEXT,
              worker_id TEXT,
              cmd TEXT NOT NULL,
              shell INTEGER DEFAULT 0,
              cwd TEXT,
              timeout_s INTEGER,
              exit_code INTEGER,
              timed_out INTEGER DEFAULT 0,
              stdout_tail TEXT,
              stderr_tail TEXT,
              verified INTEGER DEFAULT 0,
              policy_result TEXT,
              duration_ms INTEGER,
              started_at INTEGER NOT NULL,
              ended_at INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_exec_task ON executions(task_id, started_at DESC);
            CREATE INDEX IF NOT EXISTS idx_exec_worker ON executions(worker_id, started_at DESC);
            """)
    except Exception:
        pass


def _log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass


def _masked(text) -> str:
    """DB·로그에 남길 글(또는 명령 낱말 목록)의 비밀값 가림 (정본 redact.py) — 자르기 전에 가린다 · 가리지 못하면 원문 대신 버린다."""
    if not text:
        return ""
    try:
        import importlib.util
        mod = sys.modules.get("redact_runner")
        if mod is None:
            spec = importlib.util.spec_from_file_location("redact_runner", Path(__file__).resolve().parent / "redact.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            sys.modules["redact_runner"] = mod
        return mod.mask(text) if isinstance(text, str) else mod.mask_argv(text)
    except Exception:  # noqa: BLE001
        return "[가림 실패 — 내용 생략]"


def _record_start(task_id: str, worker_id: str, cmd_str: str, shell: bool, cwd: str, timeout: int, policy: str) -> int:
    _ensure_schema()
    now = int(time.time())
    try:
        with sqlite3.connect(str(DB), timeout=10) as c:
            cur = c.execute(
                "INSERT INTO executions (task_id, worker_id, cmd, shell, cwd, timeout_s, "
                "policy_result, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (task_id, worker_id, _masked(cmd_str)[:2000], 1 if shell else 0, cwd[:500] if cwd else "",
                 timeout, policy, now)
            )
            return cur.lastrowid or 0
    except Exception:
        return 0


def _record_end(exec_id: int, exit_code: int, timed_out: bool,
                stdout_tail: str, stderr_tail: str, duration_ms: int) -> None:
    if not exec_id:
        return
    now = int(time.time())
    try:
        with sqlite3.connect(str(DB), timeout=10) as c:
            c.execute(
                "UPDATE executions SET exit_code=?, timed_out=?, stdout_tail=?, stderr_tail=?, "
                "duration_ms=?, ended_at=? WHERE exec_id=?",
                (exit_code, 1 if timed_out else 0, _masked((stdout_tail or "")[-200_000:])[-2000:],
                 _masked((stderr_tail or "")[-200_000:])[-2000:], duration_ms, now, exec_id)
            )
    except Exception:
        pass


def _policy_check(cmd_str: str) -> str:
    """정책 검사 — 외부 AI 원칙 3 (실행 전 정책 결과 기록).
    현재 scaffold: 위험 패턴만 WARN (block 은 상위 approval-gate 가 담당).
    확장 포인트: block_visible_windows 재사용·cost 예산·승인 상태 체크."""
    danger_patterns = [
        ("rm -rf /", "critical: 시스템 파괴"),
        ("DROP TABLE", "critical: DB 파괴"),
        ("git push --force", "high: force push"),
        ("curl.*|.*bash", "high: 원격 실행"),
    ]
    for pat, note in danger_patterns:
        if pat in cmd_str:
            return f"WARN:{note}"
    return "OK"


def mark_verified(exec_id: int, verified: bool = True) -> bool:
    """외부 AI 원칙 6: 종료 코드 0 ≠ VERIFIED. 호출자가 명시적으로 verified 설정.
    실행 성공 후 테스트·회귀·수동 검토 완료 시만 호출."""
    if not exec_id:
        return False
    try:
        with sqlite3.connect(str(DB), timeout=10) as c:
            c.execute("UPDATE executions SET verified=? WHERE exec_id=?",
                      (1 if verified else 0, exec_id))
        return True
    except Exception:
        return False


def _kill_own_tree(pid: int) -> List[int]:
    """runner 가 띄운 pid 와 그 하위 프로세스만 종료 · 종료 후에도 살아 있는 pid 목록 반환 (없으면 [])."""
    try:
        import psutil
        root = psutil.Process(pid)
        procs = root.children(recursive=True) + [root]
        for pr in procs:
            try:
                pr.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        _, alive = psutil.wait_procs(procs, timeout=5)
        return [pr.pid for pr in alive]
    except ImportError:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        return []
    except Exception:  # noqa: BLE001  (이미 종료 등)
        return []


def run_tree(argv: List[str], timeout: float, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None,
             no_window: bool = True, stdin_text: Optional[str] = None) -> subprocess.CompletedProcess:
    """R375 02e1 네트워크 타임아웃 · 공유 헬퍼 (ai-collab-report._run_net · improvement_db._remote_fresh ·
    worker_git._git · broker._Git.__call__ 에서 사용).

    네트워크 git 호출(fetch/ls-remote/pull/push)에서 응답 없는 원격은 직계 자식만 끄고 손자(git-remote-http)가
    출력 통로를 계속 쥐어 무한 대기. 타임아웃 시 _kill_own_tree 로 트리째 종료.

    Returns subprocess.CompletedProcess (stdout/stderr text mode utf-8 errors=replace).
    Raises subprocess.TimeoutExpired if deadline 내 완료 안 됨 (호출부 = 실패 기록).
    창 플래그는 이 함수 안에서만 정한다 (phase17 r376: 호출자가 넘긴 **kwargs creationflags = 출처 불명 · 분리 실행 비트 유입 차단) ·
    no_window=False = 부모 콘솔 상속 (콘솔 있는 부모 · ai-collab-report._cf 판정).
    stdin_text = 표준 입력으로 줄 글 (훅 호출용 · 없으면 종전처럼 닫힌 입력).
    """
    flags = 0x08000000 if (os.name == "nt" and no_window) else 0
    started = time.time()
    # T11(12-17 · Linux CI 실측 «직계 자식이 먼저 끝난 뒤 통로를 쥔 손자가 남음»): POSIX 는 고아가 init 으로 옮겨 가 ppid 로
    #   못 찾는다 → 직계 자식을 새 세션(= 새 프로세스 그룹 · 그룹 ID = 직계 자식 pid)으로 띄워, 부모가 먼저 끝나도
    #   «이 실행이 띄운» 프로세스를 그룹 소속으로 찾는다 (_adopt_orphans own_pgid). Windows 는 종전 그대로(인자 무시).
    posix = os.name != "nt"
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", cwd=cwd, env=env, creationflags=flags,
                         start_new_session=posix)
    pg = p.pid if posix else None
    # R375 02e1 판정(INDEPENDENT-20261214-db3a2099-B #2): 시간 초과 때만 트리 종료하던 것 → run() 과 같은 계약 재사용 —
    #   실행 중 하위 프로세스를 관측(_watch_descendants · 생성 시각 보관 = pid 재사용 구분)해 두고, 시간 초과·취소(KeyboardInterrupt 등)·
    #   예외·정상 종료 어느 경로든 남은 «이 실행이 띄운» 프로세스만 정리(_reap_owned). 부모(직계 자식)가 먼저 끝나면 트리로는
    #   손자를 못 찾으므로 관측 기록이 소유 근거. psutil 없으면 관측 없음 = 종전 동작(트리 종료) · 미측정.
    owned: Dict[int, Any] = {}
    stop = threading.Event()
    watcher = None
    try:
        import psutil  # noqa: F401
        watcher = threading.Thread(target=_watch_descendants, args=(p.pid, owned, stop), daemon=True)
        watcher.start()
    except ImportError:
        pass
    try:
        out, err = p.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            _kill_own_tree(p.pid)
        except Exception:  # noqa: BLE001
            pass
        if p.poll() is None:      # psutil 이 없으면 위 함수는 아무것도 끄지 않고 돌아온다 (이미 끝났으면 하는 일 없음)
            p.kill()
        if watcher:   # 직계 자식이 먼저 끝나고 손자가 파이프를 쥔 경우 — 트리 조회로 못 찾는 관측 프로세스까지
            _adopt_orphans(owned, started, p.pid, pg)
            _reap_owned(owned)
        try:
            p.communicate(timeout=10)
        except subprocess.SubprocessError:
            pass
        raise
    except BaseException:   # 취소(KeyboardInterrupt)·호출부 예외 — 띄운 트리를 남기지 않음
        if watcher:
            _adopt_orphans(owned, started, p.pid, pg)
        try:
            _kill_own_tree(p.pid)
        except Exception:  # noqa: BLE001
            p.kill()
        raise
    finally:
        if watcher:
            stop.set()
            watcher.join(2)
            _adopt_orphans(owned, started, p.pid, pg)   # 217dfdfd: 정상 종료에서도 부모가 먼저 끝난 손자 보충 (종전 미호출)
            _reap_owned(owned)
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _watch_descendants(pid: int, owned: Dict[int, Any], stop: threading.Event) -> None:
    """실행 중 하위 프로세스를 관측해 owned 에 기록 — 부모가 끝나면 트리로 못 찾으므로 소유 근거를 미리 남긴다.
    psutil.Process 는 생성 시각을 함께 보관해 is_running() 이 pid 재사용을 구분한다."""
    import psutil
    try:
        owned[pid] = psutil.Process(pid)
    except psutil.Error:
        return
    try:
        since = owned[pid].create_time()
    except psutil.Error:
        since = time.time()
    while not stop.is_set():
        if os.name == "nt":          # 한 주기 = 부모표 1번 (12-17 1cb77a55 · 종전 = 관측된 프로세스 수만큼 전체 목록을 다시 찍음)
            _adopt_orphans(owned, since, pid)
        else:
            for pr in list(owned.values()):
                try:
                    for ch in pr.children(recursive=True):
                        owned.setdefault(ch.pid, ch)
                except psutil.Error:
                    pass
        stop.wait(0.2)


def ppid_snapshot() -> Dict[int, int]:
    """pid → 부모 pid 를 시스템 조회 «한 번» 으로 (12-17 d117a882 실측: Windows psutil 은 프로세스마다 전체 목록을 새로 찍어
    310개에서 4.24초 · 한 번이면 0.01초). psutil 판에 그 함수가 없으면 종전 방식(느리지만 같은 값)."""
    import psutil
    fn = getattr(psutil, "_ppid_map", None)
    if callable(fn):
        return dict(fn())
    return {pr.info["pid"]: pr.info["ppid"] for pr in psutil.process_iter(["pid", "ppid"])}


def _adopt_orphans(owned: Dict[int, Any], since: float, root_pid: Optional[int] = None,
                   own_pgid: Optional[int] = None) -> Dict[str, int]:
    """관측 전에 부모가 끝난 손자 보충 (R375 02e1 판정 반례 실측: 직계 자식이 0.2초 관측 주기보다 빨리 손자를 띄우고 끝나
    손자를 못 찾음). Windows 는 고아의 ppid 가 죽은 부모 pid 로 남는다 → 관측된 부모의 자식 중 «그 부모보다 늦게 생긴»
    프로세스만 소유로 추가. POSIX 는 고아가 init 으로 옮겨 가 ppid 로는 못 찾는다 → own_pgid(run_tree 가 직계 자식을
    새 세션으로 띄운 그 프로세스 그룹 ID)가 주어졌을 때만 «그 그룹 소속 + 이 실행 시작 뒤 생성» 프로세스를 소유로 추가
    (T11 12-17 · 그룹은 구성원이 하나라도 살아 있는 동안 유지 · own_pgid 없음 = 종전대로 찾지 않음).

    R375 02e1 재판정(217dfdfd) 보완:
    ① owned 가 비어도(직계 자식이 관측 전에 끝남) root_pid(직계 자식)와 실행 시작 시각으로 시작 — 종전엔 즉시 반환
    ② 부모 PID 재사용 경계 — 관측한 부모 기록의 생성 시각보다 먼저 생긴 자식 X · 그 PID 가 지금 «다른 프로세스»(생성 시각 다름)
       이면 그 새 프로세스 생성 뒤 생긴 자식은 새 주인의 자식일 수 있어 입양하지 않음(UNKNOWN 으로 셈) · 종전 ppid 숫자+since-1 만으로 추정
    → {"adopted": n, "unknown": n} (관측 불가는 UNKNOWN · 지어내지 않음)."""
    out = {"adopted": 0, "unknown": 0}
    if os.name != "nt":
        if not own_pgid:
            return out
        import psutil
        try:
            cands = list(psutil.process_iter(["pid", "create_time"]))
        except psutil.Error:
            out["unknown"] = -1
            return out
        for pr in cands:
            pid, ct = pr.info["pid"], pr.info["create_time"]
            if pid in owned or ct is None:
                continue
            try:
                if os.getpgid(pid) != own_pgid:
                    continue
            except OSError:                                 # 그 사이 종료·조회 불가 = 대상 아님
                continue
            if ct < since - 1.0:
                out["unknown"] += 1                         # 그룹 ID 가 같아도 이 실행보다 먼저 생김 = 남의 프로세스일 수 있음 → 입양 X
                continue
            owned[pid] = pr
            out["adopted"] += 1
        return out
    if not owned and not root_pid:
        return out
    import psutil
    try:
        pp = ppid_snapshot()
    except (psutil.Error, OSError):
        out["unknown"] = -1
        return out
    cts: Dict[int, Optional[float]] = {}

    def now_ct(pid: int) -> Optional[float]:
        """지금 그 PID 의 생성 시각 (없음·조회 불가 = None). 관련 있는 PID 에만 묻는다 — 접근이 막힌 시스템 프로세스는
        1개에 13ms 라 전부 물으면 2초 (12-17 실측 152개)."""
        if pid not in cts:
            try:
                cts[pid] = psutil.Process(pid).create_time() if pid in pp else None
            except psutil.Error:
                cts[pid] = None
        return cts[pid]
    # 부모 후보: pid → 그 부모의 생성 시각 하한 (관측 기록 = 정확 · root_pid 만 알면 실행 시작 시각 - 1초)
    parents: Dict[int, float] = {}
    for pid, pr in list(owned.items()):                     # 관측 스레드가 동시에 추가할 수 있음 (dict 크기 변경 오류 방지)
        try:
            parents[pid] = float(pr.create_time())
        except (psutil.Error, AttributeError, TypeError, ValueError):
            parents[pid] = since - 1.0
    if root_pid and root_pid not in parents:
        parents[root_pid] = since - 1.0
    grew = True
    while grew:
        grew = False
        for pid, ppid in pp.items():
            if pid in owned or ppid not in parents:
                continue
            ct = now_ct(pid)
            if ct is None:
                continue
            pct = parents[ppid]
            if ct < pct or ct < since - 1.0:
                continue                                    # 부모보다(또는 이 실행보다) 먼저 생김 = 남의 프로세스
            reused = now_ct(ppid)
            if reused is not None and abs(reused - pct) > 1.0 and ct >= reused:
                out["unknown"] += 1                         # 부모 PID 가 재사용됨 · 새 주인의 자식일 수 있음 → 입양 X
                continue
            try:
                pr = psutil.Process(pid)
                if pr.ppid() != ppid or pr.create_time() != ct:
                    continue                                # 부모표를 찍은 뒤 끝나고 PID 가 재사용됨 = 다른 프로세스 → 입양 X
                owned[pid] = pr
                parents[pid] = float(ct)
                out["adopted"] += 1
                grew = True
            except psutil.Error:
                pass
    return out


def _reap_owned(owned: Dict[int, Any]) -> Tuple[List[int], List[int]]:
    """관측된 이 실행의 프로세스 중 남은 것만 종료 → (종료한 pid, 그래도 남은 pid). 관측 안 된 프로세스는 대상 아님."""
    import psutil
    alive = []
    for pr in list(owned.values()):
        try:
            # Windows 엔 zombie 상태가 없고 7.2.2 status() 지연 보고가 있어 POSIX 에서만 조회 (상세는 감사 문서 32절 참조)
            if pr.is_running() and (os.name == "nt" or pr.status() != psutil.STATUS_ZOMBIE):
                pr.kill()
                alive.append(pr)
        except psutil.Error:
            pass
    _, still = psutil.wait_procs(alive, timeout=5)
    return [pr.pid for pr in alive], [pr.pid for pr in still]


def run(cmd: Union[str, List[str]],
        task_id: str = "",
        worker_id: str = "",
        timeout: int = 120,
        shell: bool = False,
        cwd: Optional[Union[str, Path]] = None,
        env_override: Optional[Dict[str, str]] = None,
        capture: bool = True) -> Dict[str, Any]:
    """Unified Runner — 모든 워커의 공통 실행 경로.

    외부 AI 원칙 2: shell=False default · 인수 배열 선호.
    cmd 가 str 이면 shell 자동 True 로 승격 (외부 AI 원칙 2 — 명시 필요).

    Returns dict:
        exec_id, exit_code, timed_out, stdout, stderr, duration_ms, policy_result, verified(False default)
    """
    # cmd 정규화 + shell 결정
    if isinstance(cmd, str):
        cmd_str = cmd
        shell = True  # str cmd 는 shell 필요 (명시적)
    else:
        cmd_str = " ".join(str(x) for x in cmd)

    # 정책 검사 (외부 AI 원칙 3)
    policy = _policy_check(cmd_str)

    # env 설정 (외부 AI 원칙 2 — 명시적)
    env = os.environ.copy()
    if env_override:
        env.update(env_override)
    # fail-closed default: ALLOW_VISIBLE_WINDOW 호출자가 명시적으로 설정해야 효과
    env.setdefault("ALLOW_VISIBLE_WINDOW", "0")

    cwd_str = str(cwd) if cwd else ""
    start = time.time()
    cmd_note = _masked(cmd if isinstance(cmd, str) else list(cmd))
    exec_id = _record_start(task_id, worker_id, cmd_note, shell, cwd_str, timeout, policy)
    _log(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] START exec#{exec_id} task={task_id} worker={worker_id} policy={policy} cmd={cmd_note[:120]}")

    timed_out = False
    exit_code = -1
    stdout = ""
    stderr = ""

    # 2026-10-27 사용자 외부 AI 지시 "Windows CMD 창 보이지 않게 강제" fix
    # Windows: ALLOW_VISIBLE_WINDOW=1 아니면 CREATE_NO_WINDOW + STARTUPINFO SW_HIDE 강제
    _popen_kwargs = {}
    if os.name == "nt" and env.get("ALLOW_VISIBLE_WINDOW", "0") != "1":
        try:
            CREATE_NO_WINDOW = 0x08000000  # subprocess.CREATE_NO_WINDOW (Python 3.7+)
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            _popen_kwargs["creationflags"] = CREATE_NO_WINDOW
            _popen_kwargs["startupinfo"] = si
        except Exception:
            pass  # 지원 안 하면 skip (non-Windows fallback)

    leftover, reaped, owned = [], [], {}
    watch_stop = threading.Event()
    watcher = None
    try:
        p = subprocess.Popen(
            cmd,
            shell=shell,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd_str or None,
            env=env,
            **_popen_kwargs,
        )
        # 2026-11-05 V1.1 D: 타임아웃 외 정상·실패·중단 경로도 남은 하위 프로세스 확인 (psutil 없으면 미측정)
        try:
            import psutil  # noqa: F401
            watcher = threading.Thread(target=_watch_descendants, args=(p.pid, owned, watch_stop), daemon=True)
            watcher.start()
        except ImportError:
            pass
        try:
            stdout, stderr = p.communicate(timeout=timeout)
            exit_code = p.returncode
        except subprocess.TimeoutExpired:
            # 2026-11-04 V1.1 D: subprocess.run 은 직접 자식만 죽여 shell 밑 손자(pytest 등)가 남았다 →
            # 이 실행이 띄운 프로세스 트리만 정리하고 남은 것을 기록 (다른 프로세스는 대상 아님)
            timed_out = True
            exit_code = -2
            leftover = _kill_own_tree(p.pid)
            if watcher:   # 부모가 먼저 끝난 손자가 파이프를 쥐고 있으면 아래 communicate 가 멈춘다
                reaped, _still = _reap_owned(owned)
                leftover = sorted(set(leftover) | set(_still))
            try:
                stdout, stderr = p.communicate(timeout=10)
            except Exception:  # noqa: BLE001
                stdout, stderr = "", ""
            stderr = (stderr or "") + f"\nTimeoutExpired after {timeout}s: {cmd_note[:160]}" + \
                (f" · leftover={leftover}" if leftover else "")
        except BaseException:   # 중단 (KeyboardInterrupt 등) — 아래 finally 가 남은 하위 프로세스를 정리
            _kill_own_tree(p.pid)
            raise
        stdout = stdout or ""
        stderr = stderr or ""
    except Exception as e:  # noqa: BLE001
        exit_code = -3
        stderr = f"[runner] exception {type(e).__name__}: {_masked(str(e))[:200]}"
    finally:
        if watcher:
            watch_stop.set()
            watcher.join(2)
            _reaped, _still = _reap_owned(owned)
            reaped = sorted(set(reaped) | set(_reaped))
            leftover = sorted(set(leftover) | set(_still))
            if reaped:
                _log(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] REAP  exec#{exec_id} owned={reaped} leftover={leftover}")

    duration_ms = int((time.time() - start) * 1000)
    _record_end(exec_id, exit_code, timed_out, stdout, stderr, duration_ms)
    _log(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] END   exec#{exec_id} rc={exit_code} timed_out={timed_out} dur={duration_ms}ms")

    return {
        "exec_id": exec_id,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": duration_ms,
        "policy_result": policy,
        "leftover_pids": leftover,   # 정리 후에도 남은 이 실행의 프로세스 (정상 = [])
        "reaped_pids": reaped,       # 실행 종료 시 남아 있어 정리한 이 실행의 프로세스
        "leftover_checked": watcher is not None,   # False = psutil 없음 → 미측정 ([] 를 정상으로 읽지 말 것)
        "verified": False,  # 외부 AI 원칙 6: 호출자가 mark_verified() 로 설정
    }


def list_recent(limit: int = 20, task_id: str = "", worker_id: str = "") -> List[Dict[str, Any]]:
    _ensure_schema()
    try:
        with sqlite3.connect(str(DB), timeout=10) as c:
            q = "SELECT exec_id, task_id, worker_id, cmd, exit_code, timed_out, verified, " \
                "duration_ms, policy_result, started_at FROM executions"
            where = []
            params = []
            if task_id:
                where.append("task_id=?")
                params.append(task_id)
            if worker_id:
                where.append("worker_id=?")
                params.append(worker_id)
            if where:
                q += " WHERE " + " AND ".join(where)
            q += " ORDER BY started_at DESC LIMIT ?"
            params.append(limit)
            rows = c.execute(q, params).fetchall()
            return [
                {
                    "exec_id": r[0], "task_id": r[1], "worker_id": r[2],
                    "cmd": r[3][:120], "exit_code": r[4], "timed_out": bool(r[5]),
                    "verified": bool(r[6]), "duration_ms": r[7], "policy": r[8],
                    "started_at": r[9],
                }
                for r in rows
            ]
    except Exception:
        return []


def main(argv):
    if len(argv) < 2:
        print("usage: runner.py {run|list|verify|ensure} [args]")
        return 2
    cmd = argv[1]
    if cmd == "ensure":
        _ensure_schema()
        print("[runner] schema ensured")
        return 0
    if cmd == "list":
        limit = 20
        for i, a in enumerate(argv):
            if a == "--limit" and i + 1 < len(argv):
                limit = int(argv[i + 1])
        print(json.dumps(list_recent(limit=limit), ensure_ascii=False, indent=2))
        return 0
    if cmd == "verify":
        if len(argv) < 3:
            print("usage: runner.py verify <exec_id> [true|false]")
            return 2
        exec_id = int(argv[2])
        v = True if len(argv) < 4 else (argv[3].lower() in ("true", "1", "yes"))
        print(json.dumps({"exec_id": exec_id, "verified": v, "ok": mark_verified(exec_id, v)}, ensure_ascii=False))
        return 0
    if cmd == "run":
        if len(argv) < 3:
            print("usage: runner.py run <command_str> [--task-id X] [--worker-id Y] [--timeout N]")
            return 2
        cmd_arg = argv[2]
        task_id = ""
        worker_id = ""
        timeout = 120
        for i, a in enumerate(argv):
            if a == "--task-id" and i + 1 < len(argv):
                task_id = argv[i + 1]
            elif a == "--worker-id" and i + 1 < len(argv):
                worker_id = argv[i + 1]
            elif a == "--timeout" and i + 1 < len(argv):
                timeout = int(argv[i + 1])
        r = run(cmd_arg, task_id=task_id, worker_id=worker_id, timeout=timeout)
        print(json.dumps({k: v for k, v in r.items() if k not in ("stdout", "stderr")}, ensure_ascii=False, indent=2))
        return r.get("exit_code", 1)
    print(f"unknown cmd: {cmd}")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:
        print(f"[runner] fatal: {e}", file=sys.stderr)
        sys.exit(1)
