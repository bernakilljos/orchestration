#!/usr/bin/env python3
"""격리 회귀 게이트 — 지금 스테이징한 트리를 별도 worktree 에서 시험하는 동안 메인 작업 트리 개발을 계속한다.

R375 P0 «회귀 시험 대기 중 독립 개발 계속» (2026-12-04 리뷰 4bdf040d) · 종전엔 같은 절차를 매번 손으로 했다
(worktree read-tree → regression-gate → 결과 복사 · 복사를 커밋과 한 명령에 넣으면 훅이 먼저 돌아 stale 로 막힘).

흐름:
  1. 메인 인덱스 트리 지문(write-tree)을 고정 — 시험 입력 = 이 트리 (시험 중 메인 작업 트리를 바꿔도 결과 오염 X)
  2. 저장소별 worktree 1개 재사용 (<임시 폴더>/orch-gate-<저장소 경로 해시>) · HEAD 로 soft reset 후 트리 펼침
  3. 그 worktree 안의 independent_verifier.py regression-gate 실행 (판정 정본 그대로 · 게이트 완화 X)
  4. 결과는 트리 지문별 파일(state/regression-gate.<트리 12자>.json)에 보관 ·
     메인 인덱스가 아직 같은 트리일 때만 정본 state/regression-gate.json 으로 복사 (바뀌었으면 «다시 스테이징됨» 으로 알리고 복사 안 함)
  5. 같은 트리·같은 코드 지문으로 이미 통과한 결과가 있으면 다시 돌리지 않음 (중복 시험 방지)
잠금: state/gate-isolated.lock — 정본 proc_lock 커널 잠금 (주인이 죽으면 OS 가 해제 · 파일은 지우지 않음 · 다른 격리 게이트가 돌면 기다리지 않고 종료 코드 3 · 상태 확인 불가 = 1)
종료 코드 = regression-gate 와 같음 (0 통과 · 2 회귀 · 1 차단·미검증) + 3 잠금 · 4 정본 복사 안 함(인덱스 바뀜)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

GATE_REL = Path(".claude") / "state" / "regression-gate.json"


_GIT_LOCATION_ENV = ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def _clean_env(base: dict | None = None) -> dict:
    """12-11 실측: 메인 저장소의 별도 인덱스(GIT_INDEX_FILE)로 게이트를 돌리면 이 값이 격리 worktree 의 git 과 시험 속 임시 저장소 git 에까지
    물려져 145건이 실패했다 (같은 시험이 변수 없으면 통과 · 넣으면 실패 재현) → 격리 쪽 프로세스에는 저장소 위치 변수를 빼고 넘긴다."""
    env = dict(os.environ if base is None else base)
    for k in _GIT_LOCATION_ENV:
        env.pop(k, None)
    return env


def _git(cwd: Path, *args: str, timeout: int = 600, isolated: bool = False) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=_clean_env() if isolated else None,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def worktree_path(repo: Path) -> Path:
    """저장소마다 고정된 격리 폴더 (사용자명·경로 하드코딩 없음 · 임시 폴더 기준)."""
    tag = hashlib.sha256(str(repo.resolve()).lower().encode("utf-8")).hexdigest()[:10]
    return Path(os.environ.get("ORCH_GATE_WORKTREE") or Path(tempfile.gettempdir()) / f"orch-gate-{tag}")


def env_key() -> str | None:
    """재사용 조건에 넣는 실행 환경 지문 (R375 리뷰 22:07 · 34d592e7 표적 · 270dad02 검토):
    실행 파일·파이썬 판·OS + 설치된 패키지(이름=버전) + 시험 결과에 영향을 주는 환경 변수(ENV_AFFECTING · 값은 해시에만).
    시험 정책(pytest.ini·perf-budget·시험 코드)은 worktree 트리에 포함돼 트리 지문으로 반영. 원문 저장 X.
    패키지 목록을 못 읽으면 None = 재사용 금지 (영향 환경 미확정). 패키지 목록만 프로세스당 1회(≈6초) · 환경 변수는 매번 읽음."""
    import hashlib
    import platform
    if "pkgs" not in _ENV_CACHE:
        _ENV_CACHE["pkgs"] = _packages()
    pkgs = _ENV_CACHE["pkgs"]
    if pkgs is None:
        return None
    envs = {k: v for k, v in os.environ.items()
            if (k in ENV_AFFECTING or k.startswith(ENV_AFFECTING_PREFIX)) and k not in ENV_IGNORED}
    # R375 리뷰(b9c3a8a9 검토): 구분자로 이어 붙이면 값 안의 «|이름=값» 이 별도 변수와 같은 문자열이 됨 → 구조화된 정규 직렬화(JSON)
    raw = json.dumps({"exe": sys.executable, "py": platform.python_version(), "os": platform.platform(terse=True),
                      "pkgs": pkgs, "env": envs}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


_ENV_CACHE: dict = {}


def _packages() -> list | None:
    try:
        from importlib import metadata
        return sorted("%s==%s" % ((d.metadata.get("Name") or "").lower(), d.version) for d in metadata.distributions())
    except Exception:  # noqa: BLE001
        return None


# 시험 수집·실행·게이트 판정에 영향을 주는 환경 변수 (이름 목록 · 값은 해시로만)
ENV_AFFECTING = ("PYTHONPATH", "PYTHONHASHSEED", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "PYTEST_ADDOPTS",
                 "PYTEST_PLUGINS", "STATUSLINE_CACHE_SEC", "STATUSLINE_HEAVY_TTL")
ENV_AFFECTING_PREFIX = ("REGRESSION_GATE_", "ORCH_")
ENV_IGNORED = ("ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR")   # 격리 폴더 위치는 시험 결과와 무관


def reusable(result: dict | None, tree: str, head: str = "") -> bool:
    """같은 트리 · 같은 HEAD(기준선) · 같은 실행 환경 · 통과 · 이 도구가 만든 기록일 때만 재사용."""
    iso = (result or {}).get("isolated") or {}
    return (bool(result) and result.get("tree") == tree and result.get("status") == "pass"
            and iso.get("head") == head and iso.get("env") is not None and iso.get("env") == env_key())


def publish(repo: Path, tree: str, result_file: Path) -> bool:
    """메인 인덱스가 시험한 트리와 같을 때만 정본으로 복사 —
    R375 641ed5fa: 트리가 달라도 코드 지문(code_fingerprint · .ai-collab/ 제외)이 시험 결과의 code_tree 와 같으면 복사
    (시험 중 보고서·문서만 게시된 경우 · 커밋 훅이 같은 기준으로 허용 · 코드가 바뀌었으면 종전대로 복사 안 함)."""
    now = (_git(repo, "write-tree") or "").strip()
    if now != tree:
        try:
            res = json.loads(Path(result_file).read_text(encoding="utf-8"))
            import importlib.util
            spec = importlib.util.spec_from_file_location("_iv_fp", repo / ".claude" / "scripts" / "lib" / "independent_verifier.py")
            iv = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(iv)
            fp = iv.code_fingerprint(repo)
        except Exception:  # noqa: BLE001 — 지문 확인 불가 = 복사 안 함 (fail-closed)
            return False
        # 12-14 (4b0506f1): 합격 상태 = 커밋 훅(pre-commit-full-check.sh)과 같은 집합 — 종전 «pass» 만이라 기준선 실패만 있는
        #   preexisting 결과가 시험 중 증거 문서 게시만으로 버려졌다 (실측: 7병렬 게이트 10edb1b6 · 코드 지문 같음 · 정본 미복사 rc 4)
        if not (fp and res.get("status") in ("pass", "preexisting", "skip") and res.get("code_tree") == fp):
            return False
    dst = repo / GATE_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
    shutil.copyfile(result_file, tmp)
    os.replace(tmp, dst)
    return True


def _reuse_log(repo: Path, event: str, tree: str, **kw) -> None:
    """중복 실행 감소 측정용 기록 (.claude/logs/gate-reuse.log · JSON 줄 · 재사용·공유·실행·대기 이벤트)."""
    try:
        import time
        p = repo / ".claude" / "logs" / "gate-reuse.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": int(time.time()), "event": event, "tree": tree[:12], **kw}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _share_wait_sec() -> float:
    import math
    try:
        v = float(os.environ.get("ORCH_GATE_SHARE_WAIT_SEC") or (float(_timeout_sec()) + 300))
        return v if math.isfinite(v) and 0 <= v <= 86400 else 3900.0
    except ValueError:
        return 3900.0


def _wait_and_share(repo: Path, pl, lock: Path, running: Path, keep: Path, tree: str, head: str):
    """R375 12-05 P0-3: 다른 격리 게이트가 «같은 트리·HEAD·실행 환경» 을 시험 중이면 끝날 때까지 기다려 결과 공유 (중복 실행 X).
    반환: 종료 코드 · None = 공유 대상 아님(다른 트리 등 → 호출부가 종래대로 종료 3) · 'rerun' = 주인이 결과 없이 끝남(취소·강제 종료)."""
    import time
    try:
        info = json.loads(running.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if info.get("tree") != tree or info.get("head") != head or info.get("env") is None or info.get("env") != env_key():
        return None
    print(f"[gate-isolated] 같은 트리 {tree[:8]} 시험 진행 중 (pid {info.get('pid')}) — 결과 공유 대기")
    end = time.monotonic() + _share_wait_sec()
    while True:
        st, fd = pl.lock_state(lock)
        if st == pl.ACQUIRED:
            pl.release(fd)
            break
        if st != pl.BUSY:
            print("[gate-isolated] 대기 중 잠금 상태 확인 불가 — 미검증")
            return 1
        if time.monotonic() >= end:
            print("[gate-isolated] 공유 대기 시간 초과 — 종료 (미검증)")
            _reuse_log(repo, "share-timeout", tree)
            return 3
        time.sleep(0.5)
    try:
        prev = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = None
    if reusable(prev, tree, head):
        ok = publish(repo, tree, keep)
        print(f"[gate-isolated] 진행 중이던 같은 트리 시험의 통과 결과 공유 · 정본 {'복사' if ok else '복사 안 함(인덱스 바뀜)'}")
        _reuse_log(repo, "share-pass", tree)
        return 0 if ok else 4
    iso = (prev or {}).get("isolated") or {}
    if (prev and prev.get("tree") == tree and iso.get("head") == head and iso.get("env") == info.get("env")
            and int(iso.get("started") or 0) >= int(info.get("started") or 0)):
        print(f"[gate-isolated] 진행 중이던 같은 트리 시험 결과 = {prev.get('status')} — 공유 (같은 입력 재실행 X · 고친 뒤 새 트리로)")
        _reuse_log(repo, "share-fail", tree, status=prev.get("status"))
        return 1
    _reuse_log(repo, "share-owner-gone", tree)
    return "rerun"


def run(repo: Path, runner=None, _shared: bool = False) -> int:
    state = repo / ".claude" / "state"
    tree = (_git(repo, "write-tree") or "").strip()
    head = (_git(repo, "rev-parse", "HEAD") or "").strip()
    if not tree or not head:
        print("[gate-isolated] git 저장소가 아니거나 인덱스를 읽을 수 없음 — 실행 안 함")
        return 1
    state.mkdir(parents=True, exist_ok=True)   # 검토 f48ff9d4: 저장소 확인 뒤에만 만든다 (직접 호출도 부작용 없음)
    keep = state / f"regression-gate.{tree[:12]}.json"
    try:
        prev = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = None
    if reusable(prev, tree, head):
        ok = publish(repo, tree, keep)
        print(f"[gate-isolated] 같은 트리 {tree[:8]} 통과 결과 재사용 · 정본 {'복사' if ok else '복사 안 함(인덱스 바뀜)'}")
        _reuse_log(repo, "reuse", tree)
        return 0 if ok else 4
    # R375 리뷰(cb70a05a 검토): 파일 존재 잠금 + 죽은 주인 회수(읽기→판정→unlink)는 두 회수자 경합 때 새 주인 잠금을 지울 수 있다(TOCTOU)
    #   → 정본 proc_lock.lock_state 커널 잠금 재사용: 주인이 죽으면 OS 가 풀고 · 잠금 파일은 지우지 않으며 · 남의 잠금을 건드릴 경로 없음
    lock = state / "gate-isolated.lock"
    pl = _proc_lib()
    if pl is None:
        print("[gate-isolated] 잠금 모듈(proc_lock) 적재 실패 — 실행 안 함 (미검증)")
        return 1
    st, fd = pl.lock_state(lock)
    running = state / "gate-isolated.running.json"
    if st == pl.BUSY:
        if not _shared:
            r = _wait_and_share(repo, pl, lock, running, keep, tree, head)
            if r == "rerun":
                return run(repo, runner, _shared=True)    # 주인이 결과 없이 끝남 → 한 번만 직접 실행 (다시 막히면 종료 3)
            if r is not None:
                return r
        print(f"[gate-isolated] 다른 격리 게이트 실행 중 ({lock.name}) — 종료")
        _reuse_log(repo, "busy", tree)
        return 3
    if st != pl.ACQUIRED:
        print(f"[gate-isolated] 잠금 상태 확인 불가 ({lock.name}) — 실행 안 함 (미검증)")
        return 1
    try:
        import time as _t
        try:   # 같은 입력 대기자가 결과를 공유하도록 진행 중 표시 (주인 판정은 잠금 · 이 파일은 정보용)
            running.write_text(json.dumps({"tree": tree, "head": head, "env": env_key(), "pid": os.getpid(),
                                           "started": int(_t.time())}), encoding="utf-8")
        except OSError:
            pass
        _reuse_log(repo, "run", tree)
        wt = worktree_path(repo)
        if not (wt / ".git").exists():
            if _git(repo, "worktree", "add", "--detach", str(wt), head, isolated=True) is None:
                print(f"[gate-isolated] worktree 생성 실패: {wt}")
                return 1
        if _git(wt, "reset", "-q", "--soft", head, isolated=True) is None or _git(wt, "read-tree", "-u", "--reset", tree, isolated=True) is None:
            print(f"[gate-isolated] worktree 에 트리 {tree[:8]} 펼치기 실패")
            return 1
        print(f"[gate-isolated] 트리 {tree[:8]} (HEAD {head[:8]}) 시험 시작 · 폴더 {wt} · 메인 작업 트리는 계속 개발 가능")
        src = wt / GATE_REL
        try:
            src.unlink()   # R375 리뷰 22:07: 재사용 폴더에 남은 지난 결과를 새 결과로 착각해 복사하지 않게 시작 전에 치움
        except FileNotFoundError:
            pass
        import time
        started = int(time.time())
        rc = (runner or _default_runner)(wt)
        try:
            res = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("[gate-isolated] 이번 실행의 게이트 결과 없음·깨짐 — 미검증 (정본 미변경)")
            return 1
        if res.get("tree") != tree or int(res.get("at") or 0) < started - 1:
            print(f"[gate-isolated] 결과가 이번 실행 것이 아님 (tree {str(res.get('tree'))[:8]} · at {res.get('at')}) — 미검증 (정본 미변경)")
            return 1
        if (rc == 0) != (res.get("status") in ("pass", "preexisting", "skip", "not_triggered", "none")):
            print(f"[gate-isolated] 종료 코드 {rc} 와 결과 상태 {res.get('status')} 불일치 — 미검증 (정본 미변경)")
            return 1
        import platform
        # R354 리뷰(3c6ac8be): 게이트 결과를 독립 재현할 수 있게 — 재현 명령·실행 파일·판·OS·시작/종료 시각·실행기 PID·대상 트리/HEAD
        #   (환경 변수·패키지 원문은 남기지 않고 env 지문만 · 경로는 저장소 기준 상대)
        # R375 f59fda98 검토: 축약 SHA 는 다른 clone 에서 모호·없을 수 있음 → 전체 SHA · repro 는 실제 실행기와 같은 timeout 환경 ·
        #   인덱스 트리는 커밋 전엔 이 저장소에만 있음(커밋 뒤 같은 트리 = 커밋 트리) → tree_in_head 로 표시
        _tmo = _timeout_sec(repo)
        _head_tree = (_git(repo, "rev-parse", f"{head}^{{tree}}") or "").strip()
        res["isolated"] = {"head": head, "tree": tree, "env": env_key(), "started": started, "ended": int(time.time()),
                           "runner_pid": _RUN_INFO.get("pid"), "python": platform.python_version(),
                           "platform": platform.platform(terse=True), "exe": os.path.basename(sys.executable),
                           "timeout_sec": _tmo, "tree_in_head": _head_tree == tree,
                           "repro": f"git worktree add --detach <폴더> {head} && cd <폴더> && git read-tree -u --reset {tree}"
                                    f" && REGRESSION_GATE_TIMEOUT_SEC={_tmo} python -X utf8 .claude/scripts/lib/independent_verifier.py regression-gate"
                                    f" (env 지문 {env_key()} 일치 확인 · 트리가 커밋 전이면 이 저장소에서만 · 커밋 뒤 커밋 SHA 로)"}
        keep.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        ok = publish(repo, tree, keep)
        print(f"[gate-isolated] 종료 코드 {rc} · 결과 {keep.name} · 정본 {'복사' if ok else '복사 안 함 — 시험 중 다시 스테이징됨'}")
        return rc if ok or rc != 0 else 4
    finally:
        pl.release(fd)   # 자기 fd 만 풀고 닫음 (파일은 남김 · 다른 주인 잠금에 영향 없음)


def _proc_lib():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    try:
        import proc_lock
        return proc_lock
    except Exception:  # noqa: BLE001
        return None
    finally:
        sys.path.pop(0)


def _keep_awake(on: bool) -> bool:
    """시험이 도는 동안만 자동 절전을 막는다 (12-10 실측: 회귀 중 절전 3회 · 최장 3분 → 시간 제한 있는 시험이 전체 실행에서만 실패).
    이 프로세스가 살아 있는 동안만 유효한 요청이며 전원 설정은 바꾸지 않는다 · Windows 아님·실패 = 종전대로 진행."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        flags = 0x80000000 | (0x00000001 if on else 0)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags)))
    except Exception:  # noqa: BLE001
        return False


def _default_runner(wt: Path) -> int:
    env = {**_clean_env(), "REGRESSION_GATE_TIMEOUT_SEC": _timeout_sec(),
           # 4de34d67-4: 일꾼 peak 이력은 격리 worktree(임시)가 아니라 메인 저장소 state 에 누적 (임시 폴더면 매번 0건)
           "ORCH_GATE_HISTORY_DIR": str(Path(__file__).resolve().parents[1] / "state")}
    env.pop("CLAUDE_PROJECT_DIR", None)
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(wt / ".claude" / "scripts" / "lib" / "independent_verifier.py"),
                          "regression-gate"], cwd=str(wt), env=env, stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _RUN_INFO["pid"] = p.pid
    _keep_awake(True)
    try:
        return p.wait()
    finally:
        _keep_awake(False)


_RUN_INFO: dict = {}


def _timeout_sec(repo: Path | None = None) -> str:
    """회귀 제한(초) — REGRESSION_GATE_TIMEOUT_SEC 를 명시했으면 그 값 · 아니면 정본 repair_sandbox.gate_timeout_sec (12-11 사용자 지시
    «세션 1개 40분 · 2개 60 · 3개 80 · 4개 100분») · 정본을 못 불러오면 종전 3600. 종전엔 실행기가 3600 을 강제로 넣어 세션 기준이 무시됐다."""
    v = os.environ.get("REGRESSION_GATE_TIMEOUT_SEC")
    if v:
        return v
    try:
        lib = str((repo or Path(__file__).resolve().parents[2]) / ".claude" / "scripts" / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import repair_sandbox as _sb
        return str(int(_sb.gate_timeout_sec()["sec"]))
    except Exception:  # noqa: BLE001
        return "3600"


def reuse_stats(repo: Path) -> dict:
    """85a51e4d: gate-reuse.log 진단 — 실제 스키마(at = epoch 정수 · event · tree)를 읽되 줄 단위로 오류 격리
    (깨진 줄·다른 형식 시각은 bad 로 세고 계속 · 진단 실패가 다른 작업을 멈추지 않음). 반환 {events, runs, distinct_trees,
    same_tree_reruns, reuse, share, bad, first, last}."""
    from collections import Counter
    out = {"events": Counter(), "runs": 0, "distinct_trees": 0, "same_tree_reruns": 0, "reuse": 0, "share": 0, "bad": 0,
           "first": None, "last": None}
    trees: Counter = Counter()
    try:
        lines = (repo / ".claude" / "logs" / "gate-reuse.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for ln in lines:
        if not ln.strip():
            continue
        try:
            e = json.loads(ln)
            at = e.get("at")
            at = float(at) if isinstance(at, (int, float)) else datetime_from_iso(str(at))
            ev = str(e.get("event") or "")
        except Exception:  # noqa: BLE001 — 한 줄 오류 = 그 줄만 bad
            out["bad"] += 1
            continue
        out["events"][ev] += 1
        out["first"] = at if out["first"] is None else min(out["first"], at)
        out["last"] = at if out["last"] is None else max(out["last"], at)
        if ev == "run":
            trees[str(e.get("tree") or "")] += 1
    out["runs"] = sum(trees.values())
    out["distinct_trees"] = len(trees)
    out["same_tree_reruns"] = out["runs"] - out["distinct_trees"]
    out["reuse"] = sum(v for k, v in out["events"].items() if "reuse" in k)
    out["share"] = sum(v for k, v in out["events"].items() if "share" in k)
    out["events"] = dict(out["events"])
    return out


def datetime_from_iso(v: str) -> float:
    from datetime import datetime, timezone
    d = datetime.fromisoformat(v)
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--reuse-stats":
        _root = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
        print(json.dumps(reuse_stats(_root), ensure_ascii=False))
        sys.exit(0)
    # R375 12-10: '--help' 같은 옵션·없는 경로를 저장소로 받아 그 이름의 폴더와 잠금·로그를 만들던 잔재 원인 차단
    if len(sys.argv) > 1 and (sys.argv[1].startswith("-") or not (Path(sys.argv[1]) / ".git").exists()):
        print(__doc__ if sys.argv[1] in ("-h", "--help") else f"[gate-isolated] 저장소 아님: {sys.argv[1]}")
        sys.exit(0 if sys.argv[1] in ("-h", "--help") else 1)
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
    sys.exit(run(root))
