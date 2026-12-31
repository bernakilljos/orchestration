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
종료 코드 = regression-gate 와 같음 (0 통과 · 2 회귀 · 1 차단·미검증) + 3 잠금 · 4 정본 복사 안 함(인덱스 바뀜) · 5 시험 중 운영 상태 변화로 무효
"""
from __future__ import annotations

import hashlib
import json
import re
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


def _with_git_bash_path(env: dict) -> dict:
    """12-25 B10 게이트 6차: PowerShell 에서 띄운 게이트의 PATH 에는 Git\\cmd 만 있고 bash 폴더가 없어
    상태줄 성능 측정(["bash", …])이 4ms 만에 실패(perf_unmeasured)하고 시험 3건이 FileNotFoundError 로 «분리 실행에서만» 실패했다
    (세션 Bash 도구 = Git Bash PATH 라 같은 시험 4 passed). → PATH 의 bash 가 없거나 Windows 폴더(WSL 실행기)·WindowsApps 별칭이면
    git.exe 위치에서 Git\\bin · Git\\usr\\bin 을 찾아 앞에 넣는다 (있는 폴더만 · 못 찾으면 그대로 = 종전 동작). Windows 만."""
    if os.name != "nt":
        return env
    env = dict(env)
    path = env.get("PATH") or env.get("Path") or ""
    win = env.get("SystemRoot") or env.get("WINDIR") or os.environ.get("SystemRoot") or ""
    _lib = str(Path(__file__).resolve().parent / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import paths as _pp   # 경로 비교 정본 (직접 normcase 금지 래칫)

    def _ok(b):
        if not b:
            return False
        return not ((win and _pp.is_under(b, win)) or (os.sep + "windowsapps" + os.sep) in _pp.canon(b))
    if _ok(shutil.which("bash", path=path)):
        return env
    g = shutil.which("git", path=path)
    if not g:
        return env
    add = []
    for root in list(Path(g).resolve().parents)[1:3]:      # Git\cmd\git.exe → Git · Git\mingw64\bin\git.exe → Git
        add = [str(d) for d in (root / "bin", root / "usr" / "bin") if (d / "bash.exe").is_file()]
        if add:
            break
    if add:
        for k in [k for k in env if k.upper() == "PATH"]:
            env.pop(k)
        env["PATH"] = os.pathsep.join(add + ([path] if path else []))
    return env


def _git(cwd: Path, *args: str, timeout: int = 600, isolated: bool = False, env_extra: dict | None = None) -> str | None:
    env = _clean_env() if isolated else None
    if env_extra:
        env = {**(env if env is not None else os.environ), **env_extra}
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def worktree_path(repo: Path, tree: str | None = None) -> Path:
    """저장소마다 고정된 격리 폴더 (사용자명·경로 하드코딩 없음 · 임시 폴더 기준).
    tree 를 주면 스냅샷 전용 폴더 (<기본 폴더>-<트리 12자> · 12-14 병렬 게이트) — 기본 폴더(단일 게이트)는 건드리지 않음."""
    tag = hashlib.sha256(str(repo.resolve()).lower().encode("utf-8")).hexdigest()[:10]
    # 12-15: 임시 폴더는 긴 이름(realpath)으로 — TEMP 가 8.3 짧은 이름이어도 백신 제외 정본(scan_paths)과 같은 문자열
    base = str(os.environ.get("ORCH_GATE_WORKTREE") or Path(os.path.realpath(tempfile.gettempdir())) / f"orch-gate-{tag}")
    return Path(f"{base}-{tree[:12]}") if tree else Path(base)


def scan_paths(repo: Path) -> list[str]:
    """R824 (12-14): 회귀 시험이 파일을 만드는 곳 = 백신 실시간 검사 제외 후보의 정본 (defender-test-exclusion.ps1 이 이 값을 그대로 씀).
    ① 저장소 ② 게이트 격리 폴더 «기본 경로*» — worktree_path 와 같은 규칙이라 ORCH_GATE_WORKTREE 로 옮겨도 따라감 ·
       «*» 하나로 스냅샷 폴더(-<트리>)·임시 폴더(.tmp · _isolation_env 의 TEMP)까지 덮음
    ③ 게이트 밖 pytest 임시 폴더 (현재 사용자 TEMP\\pytest-of-*). 드라이브·사용자 폴더 같은 넓은 경로는 만들지 않는다.
    R375 리뷰 bd1da889: 승인 범위 = 회귀 시험 전용 임시 폴더만 · 저장소 전체·TEMP 전체 제외 금지 → ① 저장소 제거 (②③ 만)."""
    # 12-15 CI 실측: TEMP 가 8.3 짧은 이름(C:\Users\RUNNER~1\...)이면 ps1 의 정규형 검사(.NET GetFullPath 가 긴 이름으로 폄)가
    #   정본 경로 자체를 «정규형 아님» 으로 거부 → 정본을 긴 이름(realpath · 같은 실제 폴더)으로 낸다 · 검사 기준은 그대로
    return [f"{os.path.realpath(worktree_path(repo))}*",
            str(Path(os.path.realpath(tempfile.gettempdir())) / "pytest-of-*")]


def _pytest_env_lib():
    """pytest 환경 변수 선택 정본(lib/gate_env_inputs) — 일반 검증기 지문과 같은 목록 (R824 12-18). 못 불러오면 None → env_key None = 재사용 금지."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    try:
        import gate_env_inputs
        return gate_env_inputs
    except Exception:  # noqa: BLE001
        return None
    finally:
        sys.path.pop(0)


_GEI = _pytest_env_lib()
pytest_env_items = _GEI.pytest_env_items if _GEI else None
gate_env_items = getattr(_GEI, "gate_env_items", None) if _GEI else None
reuse_disabled = getattr(_GEI, "reuse_disabled", None) if _GEI else None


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
    if pkgs is None or pytest_env_items is None or gate_env_items is None:
        return None
    # R375 0489578f: 의미별 환경 변수 집합 = 일반 검증기 지문과 같은 정본(gate_env_items · 레거시 GATE_* 포함 · PYTEST_* 전부)
    envs = dict(gate_env_items())
    # R375 리뷰(b9c3a8a9 검토): 구분자로 이어 붙이면 값 안의 «|이름=값» 이 별도 변수와 같은 문자열이 됨 → 구조화된 정규 직렬화(JSON)
    raw = json.dumps({"exe": sys.executable, "py": platform.python_version(), "os": platform.platform(terse=True),
                      "pkgs": pkgs, "env": envs}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


_ENV_CACHE: dict = {}


def env_key_fresh() -> str | None:
    """R375 4f65157a: 패키지 목록 캐시는 프로세스 수명 동안 유지되므로 긴 시험·공유 대기 뒤 판정 직전엔 다시 읽는다
    (시험 도중 패키지 설치·삭제가 지문에 안 보이던 빈틈)."""
    _ENV_CACHE.pop("pkgs", None)
    return env_key()


def _packages() -> list | None:
    try:
        from importlib import metadata
        return sorted("%s==%s" % ((d.metadata.get("Name") or "").lower(), d.version) for d in metadata.distributions())
    except Exception:  # noqa: BLE001
        return None


# 시험 수집·실행·게이트 판정에 영향을 주는 환경 변수 (이름 목록 · 값은 해시로만)
ENV_AFFECTING = ("PYTHONPATH", "PYTHONHASHSEED", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "PYTEST_ADDOPTS",
                 "PYTEST_PLUGINS", "STATUSLINE_CACHE_SEC", "STATUSLINE_HEAVY_TTL")
ENV_AFFECTING_PREFIX = tuple(getattr(_GEI, "AFFECTING_PREFIXES", ("REGRESSION_GATE_", "ORCH_")))   # R375 0489578f: 정본 gate_env_inputs.AFFECTING_PREFIXES (12-22: 사본 대신 정본 참조)
ENV_IGNORED = ("ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR")   # 격리 폴더 위치는 시험 결과와 무관


def reusable(result: dict | None, tree: str, head: str = "", watched: bool = False) -> bool:
    """같은 트리 · 같은 HEAD(기준선) · 같은 실행 환경 · 통과 · 이 도구가 만든 기록일 때만 재사용."""
    iso = (result or {}).get("isolated") or {}
    # R375 0489578f 잔여: NO_REUSE·사용자 명시 전체(--full·REGRESSION_GATE_FULL)는 일반 검증기와 같이 재사용 판정 «앞» 에서 끈다
    #   (종전: 격리 게이트는 NO_REUSE 를 지문 값으로만 봐 같은 스위치로 두 번 돌리면 두 번째가 재사용) · 판정 함수 못 읽으면 재사용 X
    if reuse_disabled is None or reuse_disabled():
        return False
    if watched and not (result or {}).get("leak_watch"):      # 막기로 한 저장소의 커밋 훅은 감시를 거친 결과만 받는다
        return False
    if _watched_bad(result):               # 감시 결과가 깨끗하지 않은 통과는 다시 시험한다 (기록만 하던 때의 결과 포함)
        return False
    return (bool(result) and result.get("tree") == tree and result.get("status") == "pass"
            and iso.get("head") == head and iso.get("env") is not None and iso.get("env") == env_key())


def _watch_mode(repo: Path, tree: str, lk) -> str:
    """작업 폴더와 시험하는 트리의 정책 중 엄한 쪽 (커밋 안 한 수정으로 꺼지지 않게)."""
    m, pol = lk.mode(repo), _git(repo, "show", f"{tree}:.claude/config/sandbox-policy.json")
    return lk.stricter(m, lk.mode_of(pol, lk.is_kit(repo))) if pol else m


def _must_watch(repo: Path, tree: str) -> bool:
    lk = _leak_lib()
    return bool(lk) and _watch_mode(repo, tree, lk) == "block"


def _watched_bad(result: dict | None) -> bool:
    """누출 감시가 남긴 판정이 깨끗하지 않은 결과인지 (감시 기록이 없는 결과는 해당 없음)."""
    v = ((result or {}).get("leak_watch") or {}).get("verdict")
    return v is not None and v != "clean"


def publish(repo: Path, tree: str, result_file: Path) -> bool:
    """R375 e84cb641: 확인·복사를 publish_snapshot 과 같은 OS 잠금(state/gate-publish.lock) 안에서 한다 —
    잠금 없이 «인덱스 확인 → 복사» 사이에 다른 게시가 끝나면 늦은 os.replace 가 더 새 결과를 덮었다(반례 시험).
    잠금 모듈 적재 실패·대기 초과 = 복사 안 함 (fail-closed · 트리별 결과 파일은 그대로)."""
    import time
    pl = _proc_lib()
    if pl is None:
        return False
    lock = repo / ".claude" / "state" / "gate-publish.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + _publish_wait_sec()
    while True:
        st, fd = pl.lock_state(lock)
        if st == pl.ACQUIRED:
            break
        if st != pl.BUSY or time.monotonic() >= end:
            return False
        time.sleep(0.2)
    try:
        return _publish_locked(repo, tree, result_file)
    finally:
        pl.release(fd)


def _canon_passes(repo: Path, tree: str, code_tree: "str | None") -> bool:
    """커밋 훅이 보는 정본에 같은 트리나 같은 코드의 통과가 남아 있는지 (읽지 못하면 남은 것으로 본다)."""
    try:
        now = json.loads((repo / GATE_REL).read_text(encoding="utf-8"))
        return now.get("status") in PUBLISH_OK and (now.get("tree") == tree or bool(code_tree) and now.get("code_tree") == code_tree)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, AttributeError):
        return True


def _canon_voided_after(repo: Path, prev: "dict | None") -> bool:
    """문서만 다른 형제 트리의 통과를 다시 쓰려는데, 그 뒤 같은 코드가 누출로 무효가 됐는지 — 다시 쓰면 정본의 무효 표시가 통과로 덮인다."""
    try:
        now = json.loads((repo / GATE_REL).read_text(encoding="utf-8"))
        return bool(now.get("status_before_leak") is not None and prev and now.get("code_tree") and now["code_tree"] == prev.get("code_tree")
                    and (now.get("at") or 0) >= (prev.get("at") or 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return False                       # 정본이 없거나 못 읽음 — 덮을 무효 표시를 확인하지 못했으므로 종전대로


def _void_file(repo: Path, code: str) -> Path:
    return repo / ".claude" / "state" / f"gate-void.{code[:12]}.json"


def _note_void(repo: Path, code: "str | None", at: float) -> None:
    """이 코드가 누출로 무효가 된 시각 — 문서만 다른 형제 트리의 통과와 정본이 다른 코드로 넘어간 뒤에도 남는다."""
    if not code:
        return
    f = _void_file(repo, code)
    try:
        at = max(at, float(json.loads(f.read_text(encoding="utf-8")).get("at") or 0))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError, TypeError):      # 못 읽는 기록을 더 이른 시각으로 덮으면 불신하던 통과가 되살아난다
        try:
            at = max(at, f.stat().st_mtime)
        except OSError:
            pass
    tmp = f.with_name(f.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"code_tree": code, "at": at}), encoding="utf-8")
    os.replace(tmp, f)


def _distrust(repo: Path, res: "dict | None") -> str:
    """이 통과를 근거로 쓰지 못하는 사유 ("" = 써도 됨) — 재사용·공유·게시·push 가 함께 쓴다 (커밋 훅은 같은 규칙을 자기 안에서 본다)."""
    if not res:
        return ""
    code, at, short = res.get("code_tree"), float(res.get("at") or 0), str(res.get("tree") or "")[:12]
    if _canon_voided_after(repo, res):
        return "같은 코드가 그 뒤 누출로 무효가 됨"
    try:
        v = json.loads(_void_file(repo, code).read_text(encoding="utf-8")) if code else {}
        if v.get("code_tree") == code and code and float(v.get("at") or 0) > at:
            return "같은 코드가 그 뒤 누출로 무효가 됨"
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError, TypeError):      # 기록은 있는데 못 읽음 — 파일을 쓴 시각으로 판단한다 (그 뒤에 새로 통과한 것은 인정)
        try:
            if _void_file(repo, code).stat().st_mtime > at:
                return "같은 코드의 누출 무효 기록을 읽지 못함"
        except OSError:
            return "같은 코드의 누출 무효 기록을 읽지 못함"
    for f in (repo / ".claude" / "state").glob("gate-leak-start.*.json"):
        try:
            late = f.stat().st_mtime > at
        except OSError:
            continue
        if late and (f.name.split(".")[1] == short or code and _mark_code(f) == code):
            return f"그 뒤 같은 코드를 돌리다 끝난 실행의 누출 비교를 아직 못 함 ({f.name})"
    return ""


def _mark_code(f: Path) -> "str | None":
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("code")
    except (OSError, ValueError, AttributeError):
        return None


def _voids_canon(repo: Path, result_file: Path) -> bool:
    """누출로 무효가 된 결과이고 정본에 그 코드의 통과가 남아 있으면 인덱스가 바뀌었어도 싣는다 (코드를 되돌리면 그 통과가 다시 쓰인다)."""
    try:
        res = json.loads(Path(result_file).read_text(encoding="utf-8"))
        return res.get("status_before_leak") is not None and (repo / GATE_REL).is_file() and _canon_passes(repo, str(res.get("tree")), res.get("code_tree"))
    except (OSError, ValueError, AttributeError):
        return False


def _publish_locked(repo: Path, tree: str, result_file: Path) -> bool:
    """메인 인덱스가 시험한 트리와 같을 때만 정본으로 복사 —
    R375 641ed5fa: 트리가 달라도 코드 지문(code_fingerprint · .ai-collab/ 제외)이 시험 결과의 code_tree 와 같으면 복사
    (시험 중 보고서·문서만 게시된 경우 · 커밋 훅이 같은 기준으로 허용 · 코드가 바뀌었으면 종전대로 복사 안 함)."""
    now = (_git(repo, "write-tree") or "").strip()
    if now != tree and not _voids_canon(repo, result_file):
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
        #   12-29: 누출로 무효가 된 결과도 복사한다 — 안 하면 같은 코드의 이전 «통과» 정본이 남아 커밋 훅을 지난다
        if not (fp and (res.get("status") in ("pass", "preexisting", "skip") or res.get("status_before_leak") is not None) and res.get("code_tree") == fp):
            return False
    dst = repo / GATE_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
    shutil.copyfile(result_file, tmp)
    os.replace(tmp, dst)
    _published_event(repo, tree, dst)
    return True


def _published_event(repo: Path, tree: str, dst: Path) -> None:
    """R375 bde0fe4e E3: 게시를 이벤트로 남긴다 (gate-reuse.log · gate-published) — event_id = 트리 12자 + 게시 결과 sha256 12자
    (같은 결과 재게시 = 같은 ID → 소비자가 1회만 처리) · 기록 실패는 게시를 막지 않는다 (_reuse_log 와 같은 원칙)."""
    try:
        import hashlib
        data = Path(dst).read_bytes()
        try:
            st = json.loads(data.decode("utf-8")).get("status")
        except Exception:  # noqa: BLE001
            st = None
        _reuse_log(repo, "gate-published", tree, event_id=tree[:12] + ":" + hashlib.sha256(data).hexdigest()[:12], status=st)
    except OSError:
        pass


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


def _wait_and_share(repo: Path, pl, lock: Path, running: Path, keep: Path, tree: str, head: str, snap: dict | None = None):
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
    left = _check_left_marks(repo, tree)       # 끝난 주인의 누출 비교가 결과를 무효로 바꿀 수 있다 → 결과를 읽기 전에
    try:
        prev = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = None
    env_key_fresh()   # R375 4f65157a: 공유 대기 중 패키지가 바뀌었으면 재사용 판정에 반영
    if tree[:12] not in left and not _distrust(repo, prev) and reusable(prev, tree, head, _must_watch(repo, tree)):
        ok = publish(repo, tree, keep)
        print(f"[gate-isolated] 진행 중이던 같은 트리 시험의 통과 결과 공유 · 정본 {'복사' if ok else '복사 안 함(인덱스 바뀜)'}")
        _reuse_log(repo, "share-pass", tree)
        return 0 if ok or snap else 4
    iso = (prev or {}).get("isolated") or {}
    if prev and prev.get("status") == "pass" and prev.get("tree") == tree and iso.get("head") == head:
        # R375 4f65157a: 주인은 통과했지만 대기 중(또는 시험 중) 실행 환경이 바뀜 → 통과 공유 X · 실패로 잘못 공유 X · 새 환경에서 한 번 직접 실행
        print("[gate-isolated] 같은 트리 통과 결과가 있으나 실행 환경 지문이 바뀜 — 지금 환경에서 다시 시험")
        _reuse_log(repo, "share-env-changed", tree)
        return "rerun"
    if (prev and prev.get("tree") == tree and iso.get("head") == head and iso.get("env") == info.get("env")
            and int(iso.get("started") or 0) >= int(info.get("started") or 0)):
        print(f"[gate-isolated] 진행 중이던 같은 트리 시험 결과 = {prev.get('status')} — 공유 ({prev['reason'] if prev.get('status_before_leak') is not None and prev.get('reason') else '같은 입력 재실행 X · 고친 뒤 새 트리로'})")
        _reuse_log(repo, "share-fail", tree, status=prev.get("status"))
        return 1
    _reuse_log(repo, "share-owner-gone", tree)
    return "rerun"


def run(repo: Path, runner=None, _shared: bool = False, snap: dict | None = None) -> int:
    """snap (12-14 «누적 스냅샷 병렬 회귀»): 스냅샷 기록(snapshot() 반환값) — 메인 인덱스 대신 그 커밋의 트리를 시험 ·
    기준선 HEAD = 스냅샷을 만들 때의 브랜치 끝(base) · 잠금·진행 표시·worktree 가 트리별이라 다른 스냅샷 게이트와 동시에 돈다
    (동시 개수는 고정하지 않음 — 게이트 안의 정본 예약·admission(_gate_admit_and_reserve·memory_admission)이 자원 따라 대기) ·
    끝나면 worktree·임시 폴더 삭제 (결과 파일은 남김) · 정본 복사 여부와 무관하게 게이트 종료 코드를 돌려줌."""
    # 12-17 병합 검토: 스냅샷 게이트는 지금 인덱스가 아니라 그 스냅샷 트리를 시험한다 → 여기(메인 인덱스) 검사 X (격리 사본 안 게이트가 검사)
    if not snap and os.environ.get("REGRESSION_GATE_NO_PREFLIGHT") != "1":
        try:
            with _GitBashPath():
                missing = _iv_mod().staging_preflight(repo)
        except Exception as e:  # noqa: BLE001 — 사전 검사기를 못 불러오면 시험을 시작하지 않는다
            print(f"[gate-isolated] 동반 파일 사전 검사 실행 불가 ({type(e).__name__}) — worktree/시험 실행 안 함")
            return 1
        if missing is None:
            print("[gate-isolated] 사전 검사를 하지 못함 (커밋 훅이나 bash 를 찾지 못함) — 동반 파일과 비밀값은 커밋 때 검사한다")
        if missing:
            paths = sorted({re.match(r"^([^\s(]+)", str(item)).group(1)
                            for item in missing if not str(item).startswith("비밀값") and "돌지 못함" not in str(item) and re.match(r"^([^\s(]+)", str(item))})
            broken = [x for x in missing if "돌지 못함" in str(x)]
            secret = [x for x in missing if str(x).startswith("비밀값") and x not in broken]
            if broken:                     # 고칠 파일이 있는 것이 아니라 검사를 못 한 것
                print("[gate-isolated] 사전 검사기가 돌지 못함 — 그대로 다시 실행 (격리 worktree/시험 실행 안 함)")
            if secret:                     # 파일을 더 올려서 풀리는 일이 아니다
                print("[gate-isolated] 비밀값 검사가 막음 — 아래 자리를 고친 뒤 다시 스테이징 (격리 worktree/시험 실행 안 함)")
            if len(secret) + len(broken) < len(missing):
                print("[gate-isolated] 스테이징 동반 파일 누락 — 격리 worktree/시험 실행 안 함")
                print("수정 후 실행: git add -- " + " ".join(paths if paths else ["<누락 파일 경로>"]))
            for item in missing:
                print("  - " + str(item))
            return 1
    state = repo / ".claude" / "state"
    if snap:
        tree, head = str(snap.get("tree") or ""), str(snap.get("base") or "")
    else:
        tree = (_git(repo, "write-tree") or "").strip()
        head = (_git(repo, "rev-parse", "HEAD") or "").strip()
    if not tree or not head:
        print("[gate-isolated] git 저장소가 아니거나 인덱스를 읽을 수 없음 — 실행 안 함")
        return 1
    state.mkdir(parents=True, exist_ok=True)   # 검토 f48ff9d4: 저장소 확인 뒤에만 만든다 (직접 호출도 부작용 없음)
    keep = state / f"regression-gate.{tree[:12]}.json"
    _left = _check_left_marks(repo, tree)      # 이전 통과를 다시 쓰기 전에 — 강제 종료된 실행의 누출이 재사용으로 묻히지 않게
    try:
        prev = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = None
    if tree[:12] not in _left and not _distrust(repo, prev) and reusable(prev, tree, head, _must_watch(repo, tree)):
        ok = publish(repo, tree, keep)
        print(f"[gate-isolated] 같은 트리 {tree[:8]} 통과 결과 재사용 · 정본 {'복사' if ok else '복사 안 함(인덱스 바뀜)'}")
        _reuse_log(repo, "reuse", tree)
        return 0 if ok or snap else 4
    # R375 리뷰(cb70a05a 검토): 파일 존재 잠금 + 죽은 주인 회수(읽기→판정→unlink)는 두 회수자 경합 때 새 주인 잠금을 지울 수 있다(TOCTOU)
    #   → 정본 proc_lock.lock_state 커널 잠금 재사용: 주인이 죽으면 OS 가 풀고 · 잠금 파일은 지우지 않으며 · 남의 잠금을 건드릴 경로 없음
    sfx = f".{tree[:12]}" if snap else ""          # 스냅샷 = 트리별 잠금 (기본 단일 게이트 잠금·진행 표시는 그대로)
    lock = state / f"gate-isolated{sfx}.lock"
    pl = _proc_lib()
    if pl is None:
        print("[gate-isolated] 잠금 모듈(proc_lock) 적재 실패 — 실행 안 함 (미검증)")
        return 1
    st, fd = pl.lock_state(lock)
    running = state / f"gate-isolated{sfx}.running.json"
    if st == pl.BUSY:
        if not _shared:
            r = _wait_and_share(repo, pl, lock, running, keep, tree, head, snap)
            if r == "rerun":
                return run(repo, runner, _shared=True, snap=snap)    # 주인이 결과 없이 끝남 → 한 번만 직접 실행 (다시 막히면 종료 3)
            if r is not None:
                return r
        print(f"[gate-isolated] 다른 격리 게이트 실행 중 ({lock.name}) — 종료")
        _reuse_log(repo, "busy", tree)
        return 3
    if st != pl.ACQUIRED:
        print(f"[gate-isolated] 잠금 상태 확인 불가 ({lock.name}) — 실행 안 함 (미검증)")
        return 1
    _finished = False
    _raised = False        # 12-24 영역 4 실측: 검증 거부 조기 종료(return 1)도 «끝까지 돈 실행» — 예외로 끝날 때만 True (표식 유지 = 중단 판정)
    _run_t0 = __import__("time").time()     # 12-24 A1 하루 게이트 횟수·합계 계측 (덮어쓰지 않는 실행별 기록)
    try:
        import time as _t
        _note_interrupted(repo, running)   # 12-24: 남은 표식 = 지난 실행이 강제 종료·정전으로 끝남 (잠금을 잡았으니 주인은 없음) → 기록 뒤 덮어씀
        _swept = _sweep_stale_markers(state, running, pl, repo)   # 12-25: 다른 트리의 주인 없는 표식 (잠금으로 판정)
        if _swept:
            print(f"[gate-isolated] 주인 없는 실행 표식 {len(_swept)}개 정리 (중단 기록 남김)")
        _old_locks = _sweep_old_locks(state, pl)   # 12-25 ⑤: 3일 지난 주인 없는 트리 잠금 파일
        if _old_locks:
            print(f"[gate-isolated] 3일 지난 트리 잠금 파일 {len(_old_locks)}개 정리")
        _orphans = _sweep_orphan_snapshots(repo, state, pl, tree[:12] if snap else "")   # 12-26 결함 점검 영역 4 #1
        if _orphans:
            print(f"[gate-isolated] 강제 종료로 남은 스냅샷 폴더 {len(_orphans)}개 정리")
        try:   # 같은 입력 대기자가 결과를 공유하도록 진행 중 표시 (주인 판정은 잠금 · 이 파일은 정보용)
            _rt = running.with_name(running.name + f".{os.getpid()}.tmp")      # 3e89fe64 결함 7: 반쯤 쓴 표식이 남지 않게
            _rt.write_text(json.dumps({"tree": tree, "head": head, "env": env_key_fresh(), "pid": os.getpid(),
                                       "started": int(_t.time())}), encoding="utf-8")
            os.replace(_rt, running)
        except OSError:
            pass
        _leak = _leak_lib()                # 3e89fe64: 시험이 운영 원장·DB 를 건드렸는지 앞뒤 비교 (정책 gate_leak_watch)
        _leak_mode = _watch_mode(repo, tree, _leak) if _leak else "off"
        _leak_why = _leak.policy_problem(repo) if _leak else ""      # 방식과 사유는 같은 시점에 읽는다 (도는 중에 고친 정책으로 사유가 지워지지 않게)
        _leak_t0, _leak_before = _t.time(), (_leak.fingerprint(repo) if _leak_mode != "off" else None)
        _leak_log = None
        if _leak_mode != "off":            # 시험이 운영 DB 를 연 기록 — 실행별 파일이라 앞 실행의 남은 기록과 섞이지 않는다
            import tempfile as _tf
            _leak_log = Path(_tf.gettempdir()) / f"gateleak-{tree[:12]}-{os.getpid()}-{int(_leak_t0)}.tsv"
            _leak.start_log(_leak_log)
            _check_killed_run(repo, _leak, tree, _leak_mode)
            _leak_mark = _write_leak_mark(repo, tree, _leak_t0, _leak_before, _leak_log)
            if _leak_mark is None and _leak_mode == "block":       # 지문 없이 돌다 강제 종료되면 누출이 있었는지 아무도 모른 채 이전 통과가 쓰인다
                print("[gate-isolated] 시작 지문을 남길 수 없어 시험을 시작하지 않음 (미검증)")
                _leak_before = None        # 시험을 돌리지 않았으므로 비교할 것도, 무효로 돌릴 통과도 없다
                return 1
            _RUN_INFO["leak_env"] = _leak.child_env(repo, _leak_log)
        _reuse_log(repo, "run", tree)
        wt = worktree_path(repo, tree) if snap else worktree_path(repo)   # 기본 호출 형태는 종전 그대로
        _prep0 = _t.perf_counter()        # 12-20 R375 4f65157a: worktree 준비 비용(생성·트리 펼치기)을 결과에 남김 (종전 미기록)
        if snap and wt.exists() and not (wt / ".git").exists():
            # 12-26 설계 검증 D1: 등록이 풀리고 폴더만 남은 스냅샷 폴더(.git 없음 · 이 도구가 만든 <기본>-<트리> 자리)는
            # worktree add 가 «already exists» 로 거부해 같은 트리 게이트가 매번 실패했다 → 지우고 등록 정리 뒤 새로 만든다
            # (트리 잠금을 잡은 뒤라 같은 트리의 다른 실행은 없음 · 기본 단일 게이트 폴더는 대상 아님)
            print(f"[gate-isolated] 등록 없이 남은 스냅샷 폴더 정리 뒤 다시 만듦: {wt}")
            _rmtree_force(wt)
            _git(repo, "worktree", "prune", isolated=True)
        _wt_new = not (wt / ".git").exists()
        if not (wt / ".git").exists():
            if _git(repo, "worktree", "add", "--detach", str(wt), head, isolated=True) is None:
                print(f"[gate-isolated] worktree 생성 실패: {wt}")
                return 1
        if _git(wt, "reset", "-q", "--soft", head, isolated=True) is None or _git(wt, "read-tree", "-u", "--reset", tree, isolated=True) is None:
            print(f"[gate-isolated] worktree 에 트리 {tree[:8]} 펼치기 실패")
            return 1
        _prep_sec = round(_t.perf_counter() - _prep0, 3)
        print(f"[gate-isolated] 트리 {tree[:8]} (HEAD {head[:8]}) 시험 시작 · 폴더 {wt} · 메인 작업 트리는 계속 개발 가능"
              f" · 준비 {_prep_sec}초({'새로 생성' if _wt_new else '기존 폴더 재사용'})")
        src = wt / GATE_REL
        try:
            src.unlink()   # R375 리뷰 22:07: 재사용 폴더에 남은 지난 결과를 새 결과로 착각해 복사하지 않게 시작 전에 치움
        except FileNotFoundError:
            pass
        import time
        started = int(time.time())
        rc = (runner or (lambda w: _default_runner(w, isolate=bool(snap))))(wt)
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
        _env0 = env_key()                  # 시작 때 읽은 지문 (캐시)
        _env1 = env_key_fresh()            # R375 4f65157a: 끝난 뒤 다시 읽음 — 시험 도중 환경이 바뀌면 재사용 금지(env=None)
        _env_rec = _env0 if _env0 == _env1 else None
        if _env_rec is None:
            print(f"[gate-isolated] 시험 도중 실행 환경 지문 변경 ({_env0} → {_env1}) — 이 결과는 재사용·커밋 근거 불가 (미검증)")
        res["isolated"] = {"head": head, "tree": tree, "env": _env_rec, "env_start": _env0, "env_end": _env1, "started": started, "ended": int(time.time()),
                           "runner_pid": _RUN_INFO.get("pid"), "python": platform.python_version(),
                           "platform": platform.platform(terse=True), "exe": os.path.basename(sys.executable),
                           "timeout_sec": _tmo, "tree_in_head": _head_tree == tree,
                           "prep_sec": _prep_sec, "worktree_created": _wt_new,
                           "repro": f"git worktree add --detach <폴더> {head} && cd <폴더> && git read-tree -u --reset {tree}"
                                    f" && REGRESSION_GATE_TIMEOUT_SEC={_tmo} python -X utf8 .claude/scripts/lib/independent_verifier.py regression-gate"
                                    f" (env 지문 {env_key()} 일치 확인 · 트리가 커밋 전이면 이 저장소에서만 · 커밋 뒤 커밋 SHA 로)"}
        if snap:   # 12-14: 결과를 스냅샷에 묶음 — 게시(--publish)가 트리·기준선·시험 수·정책/환경 지문을 대조
            res["snapshot"] = {k: snap.get(k) for k in ("sha", "tree", "parent", "base", "created_at")}
            res["bound"] = {"tests": len(res.get("tests") or []),
                            "nodeids": ((res.get("chunked") or {}).get("collect") or {}).get("nodeids"),
                            "policy_env_fp": res.get("env_fp"), "env": env_key()}
        if _leak_mode != "off":            # 결과를 게시하기 전에 판정한다 (게시 뒤 무효로 돌리지 않음)
            _lk = _leak.compare(repo, _leak_before, _leak.fingerprint(repo), _leak_t0, _leak_log)
            _lk["mode"] = _leak_mode
            if _leak_why:
                _lk["policy_problem"] = _leak_why
                print(f"[gate-isolated] 운영 상태 감시 정책 — {_leak_why} · 막기(block)로 처리")
            res["leak_watch"] = _lk
            _leak_seen = _lk if _lk["verdict"] != "clean" else None      # 기록에 실패하면 finally 가 이 판정을 그대로 쓴다 (다시 비교하면 원복된 누출을 놓친다)
            for _x in [*_lk["leak"], *_lk["unknown"], *_lk["unattributed"]]:
                print(f"[gate-isolated] 운영 상태 변화 [{_lk['verdict']}] {_x}")
            if _leak_mode == "block" and _lk["verdict"] != "clean":
                _leak_void(res, _lk)
                _note_void(repo, res.get("code_tree") or _commit_code_fp(repo, tree), float(res.get("at") or _leak_t0))
                rc = rc or 5
                print("[gate-isolated] " + res["reason"])
        elif _leak is None:                # 꺼 둔 것이 아니라 못 켠 것 = 미측정으로 남긴다
            res["leak_watch"] = {"mode": "off", "verdict": "unmeasured", "policy_problem": "감시 모듈을 읽지 못함"}
            print("[gate-isolated] 운영 상태 감시 꺼짐 — 감시 모듈을 읽지 못함 (미측정)")
            try:
                _must = json.loads((Path(repo) / ".claude/config/sandbox-policy.json").read_text(encoding="utf-8"))["gate_leak_watch"]["mode"] not in ("record", "off")
            except (FileNotFoundError, KeyError):
                _must = False              # 정책을 두지 않은 설치
            except (OSError, ValueError, TypeError):
                _must = True               # 읽지 못한 정책은 엄한 쪽으로
            if _must:                      # 막기로 한 정책인데 재지 못했다 → 통과로 두지 않는다
                _leak_void(res, {**res["leak_watch"], "unknown": ["감시 모듈을 읽지 못함"]})
                rc = rc or 5
        _tmp = keep.with_name(keep.name + f".{os.getpid()}.tmp")       # 12-24 실패 경로 표: 임시 이름에 다 쓰고 → 이름 바꾸기 → 그다음 표식 삭제
        _tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(_tmp, keep)
        _finished = True          # 결과를 다 쓴 정상 종료 — 이때만 진행 표시를 지움 (중단·예외는 표시를 남겨 web-control 이 «중단» 으로 보게)
        ok = publish(repo, tree, keep)
        _canon_left = not ok and res.get("status_before_leak") is not None and _canon_passes(repo, tree, res.get("code_tree"))
        if _canon_left:
            print("[gate-isolated] 무효 표시를 정본에 싣지 못함 — 시작 지문을 남겨 다음 실행이 다시 싣는다")
        _leak_before = None                # 판정이 결과와 정본에 실린 뒤에야 끝 (그 전에 실패하면 finally 가 다시 비교한다)
        print(f"[gate-isolated] 종료 코드 {rc} · 결과 {keep.name} · 정본 {('무효 표시' if res.get('status_before_leak') is not None else '복사') if ok else '복사 안 함 — 시험 중 다시 스테이징됨'}")
        return rc if ok or rc != 0 or snap else 4
    except BaseException:
        _raised = True
        raise
    finally:
        _RUN_INFO.pop("leak_env", None)
        _settled = not locals().get("_canon_left", False)
        try:                               # 결과 없이 끝난 실행(시간 초과·결과 깨짐·예외)도 앞뒤를 비교해 알린다 — 기록을 지우기 전에
            if _leak_before is not None:
                _lk = locals().get("_leak_seen") or _leak.compare(repo, _leak_before, _leak.fingerprint(repo), _leak_t0, _leak_log)
                for _x in [*_lk["leak"], *_lk["unknown"], *_lk["unattributed"]]:
                    print(f"[gate-isolated] 결과 없이 끝난 실행의 운영 상태 변화 [{_lk['verdict']}] {_x}")
                if _lk["verdict"] != "clean" and _leak_mode == "block":
                    _settled = _void_old_pass(repo, tree, keep, {**_lk, "mode": _leak_mode}, _leak_t0)
        except Exception as _e:  # noqa: BLE001 — 감시를 켜기 전에 끝났거나 비교 실패 (원래 오류를 가리지 않음)
            if not isinstance(_e, NameError):
                _settled = False
                print(f"[gate-isolated] 결과 없이 끝난 실행의 운영 상태 비교 실패: {type(_e).__name__} — 시작 지문을 남겨 다음 실행이 비교한다")
        if _settled:                       # 비교와 기록이 끝난 뒤에만 지운다 — 남아 있으면 다음 실행이 대신 비교한다
            for _name in ("_leak_log", "_leak_mark"):
                try:
                    locals()[_name].unlink()
                except (KeyError, AttributeError, OSError):
                    pass
        if snap:
            _drop_worktree(repo, worktree_path(repo, tree))
        # 12-24 상태 찌꺼기: 진행 표시(running.json · 정보용)를 끝나도 남겨 트리별 파일이 쌓이던 것 → 내 pid 가 쓴 것만 지움
        #   (잠금은 놓기 전 · 다른 주인이 다시 쓴 표시는 pid 가 달라 그대로 · 결과를 다 쓴 정상 종료일 때만 — 예외·중단은 남겨 web-control «중단» 판정 유지)
        try:
            if not _raised and json.loads(running.read_text(encoding="utf-8")).get("pid") == os.getpid():
                running.unlink()
        except (OSError, ValueError, AttributeError):
            pass
        _gate_run_log(repo, tree, _run_t0, _finished, locals().get("res") if _finished else None)
        if _raised:           # 예외 종료: 표식은 남기되(중단 판정용) 이미 기록했음을 적어 다음 실행이 중단을 두 번 세지 않게
            #   (12-24: 종전 조건 «not _finished» 는 검증 거부 조기 종료(return 1)까지 중단으로 셌다 — 게이트 4차 bf79640b 표식 잔존)
            try:
                _d = json.loads(running.read_text(encoding="utf-8"))
                if _d.get("pid") == os.getpid():
                    _d["logged"] = True
                    running.write_text(json.dumps(_d), encoding="utf-8")
            except (OSError, ValueError, AttributeError):
                pass
        pl.release(fd)   # 자기 fd 만 풀고 닫음 (파일은 남김 · 다른 주인 잠금에 영향 없음)


GATE_RUNS_LOG = Path(".claude") / "logs" / "gate-runs.jsonl"


def _leak_void(res: dict, lk: dict) -> None:
    """누출·확인 불가로 결과를 무효로 돌리고, 보는 쪽(커밋 훅·push·웹 화면)이 원인과 다음 행동을 알 수 있게 적는다."""
    what = " · ".join([*(lk.get("leak") or []), *(lk.get("unknown") or []), *(lk.get("unattributed") or [])])[:400]
    res["status_before_leak"], res["status"] = res.get("status") or "none", "blocked"      # none = 결과를 못 낸 실행
    res["no_tests"] = False                # 시험 없는 전파 대상의 «커밋 계속» 예외로 새지 않게
    res["reason"] = f"시험 중 운영 상태 변화 [{lk.get('verdict')}] — 결과 무효: {what} · 원인을 고친 뒤 gate-isolated.py 를 다시 실행"


def _void_old_pass(repo: Path, tree: str, keep: Path, lk: dict, since: float) -> bool:
    """결과를 못 낸 실행이 운영 자료를 건드렸으면 같은 코드의 이전 통과를 근거로 쓰지 못하게 무효 기록을 남긴다. 거짓 = 커밋 훅이 보는 정본에 그 통과가 아직 남음. since = 그 실행이 시작한 시각 (그 뒤에 시작한 통과는 건드리지 않는다)."""
    import time
    try:
        old = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    res = {**old, "tree": tree, "at": int(time.time()), "code_tree": old.get("code_tree") or _commit_code_fp(repo, tree), "leak_watch": lk}
    if old.get("status_before_leak") is None:
        _leak_void(res, lk)
    _note_void(repo, res["code_tree"], since)      # 먼저 — 결과를 바꾼 뒤 강제 종료되면 이 기록만 없는 채로 남는다
    tmp = keep.with_name(keep.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, keep)
    return publish(repo, tree, keep) or not _canon_passes(repo, tree, res["code_tree"])


def _write_leak_mark(repo: Path, tree: str, t0: float, before: dict, log: Path) -> "Path | None":
    """시작 지문을 파일로 남긴다 (실행별 이름) — 강제 종료되면 앞뒤 비교가 없어지므로 다음 게이트가 이것으로 비교한다. 못 쓰면 None."""
    f = repo / ".claude" / "state" / f"gate-leak-start.{tree[:12]}.{os.getpid()}.json"
    try:
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps({"tree": tree, "pid": os.getpid(), "t0": t0, "before": before, "log": str(log), "code": _commit_code_fp(repo, tree)}), encoding="utf-8")
        os.replace(tmp, f)
        return f
    except OSError as e:
        print(f"[gate-isolated] 시작 지문 저장 실패 ({type(e).__name__}) — 강제 종료되면 이번 실행의 누출을 비교하지 못함")
        return None


def _check_left_marks(repo: Path, tree: str) -> set:
    """남은 시작 지문이 있을 때만 감시 모듈을 읽어 비교한다. 돌려주는 것 = 비교를 못 한 트리(앞 12자) — 그 트리의 이전 통과는 근거가 아니다."""
    left = {f.name.split(".")[1] for f in (repo / ".claude" / "state").glob("gate-leak-start.*.json")}
    if not left:
        return left
    lk = _leak_lib()
    if lk is None:
        return {s for s in left if not _passed_after_marks(repo, s)}
    mode = _watch_mode(repo, tree, lk)
    late = _check_killed_run(repo, lk, tree, mode) if mode != "off" else set()
    return {s for s in late if not _passed_after_marks(repo, s)} if mode == "block" else set()


def _mark_time(repo: Path, short: str) -> float:
    """그 트리의 남은 시작 지문 중 가장 늦은 시각 (없으면 0)."""
    return max((f.stat().st_mtime for f in (repo / ".claude" / "state").glob(f"gate-leak-start.{short}.*.json")), default=0.0)


def _passed_after_marks(repo: Path, short: str) -> bool:
    """남은 시작 지문보다 뒤에 끝난 통과가 있는지 — 있으면 그 통과는 자기 감시를 거친 새 근거다 (없으면 주인을 끝내 확인 못 하는 지문 하나가 게시를 영영 막는다)."""
    st = repo / ".claude" / "state"
    try:
        res = json.loads((st / f"regression-gate.{short}.json").read_text(encoding="utf-8"))
        return res.get("status") in PUBLISH_OK and not _watched_bad(res) and res["at"] > _mark_time(repo, short)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _check_killed_run(repo: Path, leak, tree: str, mode: str) -> set:
    """강제 종료된 앞 실행이 남긴 시작 지문 → 지금 내용과 비교. 누출이면 그 트리의 이전 통과를 무효로 한다 (도는 중인 다른 게이트의 것은 건드리지 않음). 돌려주는 것 = 비교를 미룬 트리."""
    late = set()
    for f in sorted((repo / ".claude" / "state").glob("gate-leak-start.*.json")):
        try:
            raw = f.read_bytes()
        except FileNotFoundError:          # 막 끝난 다른 게이트가 지웠다
            continue
        except OSError as e:               # 잠깐 잠긴 것은 깨진 것이 아니다 (도는 중인 게이트의 것일 수 있다)
            print(f"[gate-isolated] 앞 실행의 시작 지문을 지금 읽을 수 없음 ({f.name}: {type(e).__name__}) — 비교를 다음 실행으로 미룸")
            late.add(f.name.split(".")[1])
            continue
        try:
            d = json.loads(raw.decode("utf-8"))
            alive = _alive_since(int(d["pid"]), float(d["t0"]))
            if alive is None:
                print(f"[gate-isolated] 앞 실행이 끝났는지 확인 못 함 ({f.name}) — 비교를 다음 실행으로 미룸")
                late.add(f.name.split(".")[1])
            if alive is not False:
                continue
            lk = leak.compare(repo, d["before"], leak.fingerprint(repo), float(d["t0"]), Path(d["log"]))
        except FileNotFoundError:          # 막 끝난 다른 게이트가 지웠다
            continue
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"[gate-isolated] 앞 실행의 시작 지문을 읽지 못함 ({f.name}: {type(e).__name__}) — 비교하지 못함")
            if not _void_unread(repo, f, mode, type(e).__name__):
                late.add(f.name.split(".")[1])
            continue
        for x in [*lk["leak"], *lk["unknown"], *lk["unattributed"]]:
            print(f"[gate-isolated] 강제 종료된 앞 실행의 운영 상태 변화 [{lk['verdict']}] {x}")
        if lk["verdict"] != "clean" and mode == "block" and _passed_after_marks(repo, str(d.get("tree") or tree)[:12]):
            _note_void(repo, d.get("code"), float(d["t0"]))      # 그 뒤에 새로 통과한 결과는 그대로 두고, 그 전 통과만 못 쓰게 한다
        elif lk["verdict"] != "clean" and mode == "block":
            old = str(d.get("tree") or tree)
            if not _void_old_pass(repo, old, repo / ".claude" / "state" / f"regression-gate.{old[:12]}.json", {**lk, "mode": mode}, float(d["t0"])):
                print(f"[gate-isolated] 무효 표시를 정본에 싣지 못함 — 시작 지문을 남겨 다음 실행이 다시 싣는다 ({f.name})")
                late.add(old[:12])
                continue
        elif mode == "block" and not _repost_void(repo, str(d.get("tree") or tree)):      # 바뀐 자료가 그 사이 원래대로 돌아가도 이미 난 무효 판정은 그대로다
            print(f"[gate-isolated] 앞서 난 무효 표시를 정본에 싣지 못함 — 시작 지문을 남겨 다음 실행이 다시 싣는다 ({f.name})")
            late.add(str(d.get("tree") or tree)[:12])
            continue
        for g in (f, Path(d["log"])):
            try:
                g.unlink()
            except OSError:
                pass
    return late


def _repost_void(repo: Path, tree: str) -> bool:
    """끝까지 돌아 무효가 됐는데 정본에 못 실린 결과가 있으면 다시 싣는다. 거짓 = 이번에도 못 실음."""
    keep = repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json"
    try:
        res = json.loads(keep.read_text(encoding="utf-8"))
        if res.get("status_before_leak") is None or not _canon_passes(repo, tree, res.get("code_tree")):
            return True
        if (json.loads((repo / GATE_REL).read_text(encoding="utf-8")).get("at") or 0) > (res.get("at") or 0):
            return True                    # 무효 뒤에 새로 통과한 결과다
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError, TypeError):
        return False
    return publish(repo, tree, keep)


def _void_unread(repo: Path, f: Path, mode: str, why: str) -> bool:
    """거짓 = 무효로 돌리지 못해 다음 실행이 다시 봐야 함.
    깨진 시작 지문 = 그 실행의 누출을 알 수 없다 → 막기면 그 트리의 이전 통과를 무효로 하고, 매번 다시 걸리지 않게 이름을 바꿔 둔다."""
    short = f.name.split(".")[1]
    keep = f.with_name(f"regression-gate.{short}.json")
    if mode == "block":
        old = None
        for p in (keep, repo / GATE_REL):      # 트리별 결과가 없어도 커밋 훅이 보는 정본에 그 트리의 통과가 남아 있을 수 있다
            try:
                t = json.loads(p.read_text(encoding="utf-8")).get("tree")
            except (FileNotFoundError, ValueError, AttributeError):
                continue
            except OSError:                # 잠깐 잠김 — 통과가 남았는지 모르므로 이름을 그대로 두어 다음 실행이 다시 본다
                return False
            if isinstance(t, str) and t.startswith(short):
                old = t
                break
        if old and not _void_old_pass(repo, old, keep, {"verdict": "unknown", "leak": [], "concurrent": [], "unattributed": [],
                                                        "unknown": [f"강제 종료된 실행의 시작 지문이 깨짐 ({why})"], "mode": mode}, f.stat().st_mtime):
            return False                   # 정본에 못 실었다 — 이름을 그대로 두어 다음 실행이 다시 싣는다
    try:
        os.replace(f, f.with_name(f.name + ".broken"))
    except OSError:
        pass
    return True


def _alive_since(pid: int, t0: float) -> "bool | None":
    """그 번호의 프로세스가 그 실행인지 (번호를 다시 쓴 다른 프로세스는 t0 뒤에 태어났다). 확인 못 하면 None."""
    try:
        import psutil
    except ImportError:                    # 끝난 것은 이것 없이도 알 수 있다 · 살아 있으면 번호 재사용인지 몰라 None
        pl = _proc_lib()
        return False if pl is not None and pl.pid_state(pid) == pl.DEAD else None
    try:
        return psutil.Process(pid).create_time() <= t0 + 1
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return None


def _leak_lib():
    """lib/gate_leak (운영 상태 쓰기 기록 · 게이트 앞뒤 비교) — 못 읽으면 None."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("orch_gate_leak", Path(__file__).resolve().parent / "lib" / "gate_leak.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except Exception:  # noqa: BLE001 — 보조 모듈 없음 = 기록 안 함
        return None


def _note_interrupted(repo: Path, running: Path) -> None:
    """잠금을 잡은 뒤에도 진행 표식이 남아 있으면 그 실행은 정상 종료하지 못했다 (정상 종료는 표식을 지움 · 예외도 finally 에서 기록) —
    표식의 pid 가 아직 살아 있으면(같은 pid 재사용 등) 판정하지 않는다. 기록 = gate-runs.jsonl 에 interrupted 한 줄."""
    import time as _t
    try:
        d = json.loads(running.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if d.get("logged"):           # 예외 종료는 그 실행의 finally 가 이미 기록함
        return
    pid = d.get("pid")
    pl = _proc_lib()
    try:
        if pl is not None and pid and pl.pid_state(int(pid)) == pl.ALIVE and int(pid) != os.getpid():
            return
    except Exception:  # noqa: BLE001 — 판정 불가면 기록만 남기지 않음 (게이트 진행엔 영향 없음)
        return
    try:
        f = repo / GATE_RUNS_LOG
        f.parent.mkdir(parents=True, exist_ok=True)
        st = int(d.get("started") or 0)
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tree": str(d.get("tree", ""))[:12], "start": st, "end": None, "sec": None,
                                 "finished": False, "interrupted": True, "pid": pid,
                                 "day": _t.strftime("%Y-%m-%d", _t.localtime(st or _t.time()))}) + "\n")
    except OSError:
        pass


_STALE_MIN_AGE_SEC = 600   # 막 시작한 다른 게이트의 표식과 겹치지 않게 — 10분 지난 표식만 본다


def _sweep_stale_markers(state: Path, own: Path, pl, repo: Path = None) -> list:
    """12-25 영역 4 실측: 같은 트리로 다시 돌 때만 남은 표식을 치워, 다른 트리 표식이 주인 없이 17개 쌓였다 (12-23~12-24).
    판정 = 그 트리의 커널 잠금(proc_lock) — 잡히면 주인 없음 → 중단 기록(_note_interrupted) 뒤 표식 삭제 · 잡히지 않으면(BUSY·UNKNOWN) 그대로.
    pid 추측이 아니라 OS 잠금이 정본 (주인이 죽으면 OS 가 푼다) · 잠금은 판정 직후 놓는다 · 잠금 파일은 지우지 않는다 (설계상 남김).
    돌려줌 = 지운 표식 이름 목록 (실패는 조용히 건너뜀 · 게이트 진행엔 영향 없음)."""
    import time as _t
    gone = []
    try:
        cands = sorted(state.glob("gate-isolated*.running.json"))
    except OSError:
        return gone
    for m in cands:
        try:
            if m.resolve() == own.resolve() or _t.time() - m.stat().st_mtime < _STALE_MIN_AGE_SEC:
                continue
            lk = m.with_name(m.name[: -len(".running.json")] + ".lock")
            st, fd = pl.lock_state(lk)
            if st != pl.ACQUIRED:
                continue
            try:
                if repo is not None:
                    _note_interrupted(repo, m)
                m.unlink()
                gone.append(m.name)
            finally:
                pl.release(fd)
        except Exception:  # noqa: BLE001 — 정리 실패 = 표식 그대로 (정보용 파일 · 게이트 판정과 무관)
            continue
    return gone


def _sweep_orphan_snapshots(repo: Path, state: Path, pl, own12: str = "", min_age: float = _STALE_MIN_AGE_SEC) -> list:
    """12-26 결함 점검 영역 4 #1: 스냅샷 worktree(<기본>-<트리 12자>)는 finally 의 _drop_worktree 만 지워, 강제 종료된 게이트의
    폴더 9개(1개 312MB)가 등록된 채 남았다 (같은 트리로 다시 돌 때만 정리). 지우는 조건 = 이 도구의 스냅샷 이름(정확히 12자 16진 ·
    게시 검사 -pub 제외) · 내 트리 아님 · 10분 지남 · 그 트리 잠금이 잡힘(주인 없음) — 잠금을 쥔 채 지운다 (그 사이 같은 트리 게이트 시작 불가).
    돌려줌 = 지운 폴더 이름 목록 (실패는 조용히 건너뜀 · 게이트 판정과 무관)."""
    import time as _t
    gone = []
    base = str(worktree_path(repo))
    out = _git(repo, "worktree", "list", "--porcelain", isolated=True) or ""
    paths = [ln[len("worktree "):].strip() for ln in str(out).splitlines() if ln.startswith("worktree ")]
    try:
        parent = Path(base).parent
        paths += [str(x) for x in parent.glob(Path(base).name + "-*")]
    except OSError:
        pass
    seen = set()
    for raw in paths:
        try:
            wt = Path(raw)   # 래칫: realpath 직접 호출 금지 · base 는 worktree_path 가 이미 긴 이름 · 목록·glob 도 긴 이름
            key = str(wt).lower()
            if key in seen:
                continue
            seen.add(key)
            name, bname = wt.name, Path(base).name
            if not name.lower().startswith(bname.lower() + "-"):
                continue
            t12 = name[len(bname) + 1:]
            if not re.fullmatch(r"[0-9a-f]{12}", t12) or t12 == own12:
                continue
            if wt.exists() and _t.time() - wt.stat().st_mtime < min_age:
                continue
            st, fd = pl.lock_state(state / f"gate-isolated.{t12}.lock")
            if st != pl.ACQUIRED:
                continue
            try:
                _drop_worktree(repo, wt)
            finally:
                pl.release(fd)
            if not wt.exists():
                gone.append(name)
        except Exception:  # noqa: BLE001 — 정리 실패 = 그대로 (다음 실행이 다시 봄)
            continue
    # 12-26 결함 점검 영역 4 (14:41) #1: 임시 폴더(<기본>~<경로 해시 6자>)는 _drop_worktree 가 지우는 트리 것만 지워,
    #   worktree 가 먼저 사라진 게이트의 임시 폴더 13개가 남았다 → 지금 있는 폴더(등록 worktree·<기본>-* 폴더·기본 폴더)
    #   어느 것의 임시 폴더도 아니고 10분 지난 것만 지운다 (살아 있는 게이트의 임시 폴더는 짝 폴더가 있어 남음)
    try:
        bpath = Path(base)
        # 43차 #7: 부모 폴더 표기(짧은/긴 이름)가 달라도 같게 — 임시 폴더는 모두 같은 부모라 이름만 비교
        live = {_gate_tmp(Path(p)).name.lower() for p in paths}
        live |= {_gate_tmp(x).name.lower() for x in bpath.parent.glob(bpath.name + "-*")}
        live.add(_gate_tmp(bpath).name.lower())
        for tp in bpath.parent.glob(bpath.name + "~*"):
            try:
                if not re.fullmatch(re.escape(bpath.name) + r"~[0-9a-f]{6}", tp.name, flags=re.I) or not tp.is_dir():
                    continue
                if tp.name.lower() in live or _t.time() - tp.stat().st_mtime < min_age:
                    continue
                _rmtree_force(tp)
                if not tp.exists():
                    gone.append(tp.name)
            except OSError:
                continue
    except Exception:  # noqa: BLE001 — 정리 실패 = 그대로
        pass
    return gone


_OLD_LOCK_DAYS = 3
_TREE_LOCK_RX = re.compile(r"^gate-isolated\.[0-9a-f]{6,64}\.lock$")


def _sweep_old_locks(state: Path, pl, days: float = _OLD_LOCK_DAYS) -> list:
    """12-25 결함 후보 ⑤ 실측: 트리마다 생기는 gate-isolated.<트리>.lock 빈 파일이 지워지지 않아 28개 누적
    (cleanup-pollution 이 이름째 제외 · retention 규칙 없음). 지우는 조건 = 트리 접미 잠금 · days 일 지남 ·
    그 트리 실행 표식 없음 · 커널 잠금이 잡힘(주인 없음) — 하나라도 아니면 그대로. 기본·게시 잠금은 대상 아님.
    잡은 잠금을 놓은 뒤 지운다(Windows 는 연 파일 삭제 불가) — 3일 지난 트리만이라 그 사이 같은 트리 게이트 시작과 겹칠 일은 사실상 없음."""
    import time as _t
    gone = []
    try:
        cands = sorted(p for p in state.glob("gate-isolated.*.lock") if _TREE_LOCK_RX.match(p.name))
    except OSError:
        return gone
    for lk in cands:
        try:
            if _t.time() - lk.stat().st_mtime < days * 86400:
                continue
            if lk.with_name(lk.name[: -len(".lock")] + ".running.json").exists():
                continue
            st, fd = pl.lock_state(lk)
            if st != pl.ACQUIRED:
                continue
            pl.release(fd)
            lk.unlink()
            gone.append(lk.name)
        except Exception:  # noqa: BLE001 — 정리 실패 = 잠금 파일 그대로 (빈 파일 · 게이트 판정과 무관)
            continue
    return gone


def _gate_run_log(repo: Path, tree: str, t0: float, finished: bool, res: dict | None = None) -> None:
    """12-24 A1: 게이트 1회 = 1줄 append (트리·시작·끝·초·정상 종료 여부) — 같은 트리를 다시 돌려도 덮어쓰지 않음 · 실패해도 게이트 결과에 영향 없음.
    결과가 있으면 실행한 시험 수·pytest 실행별 일꾼 수·평균 CPU 도 적는다 — 시간만으로는 느려진 까닭(시험 증가·일꾼 감소·부하)을 가를 수 없다. 재지 못한 값은 null."""
    import time as _t
    more = {}
    if isinstance(res, dict):
        part = lambda k: v if isinstance(v := res.get(k), dict) else {}      # noqa: E731
        runs = res.get("slowest_by_run") if isinstance(res.get("slowest_by_run"), list) else []
        more = {"status": res.get("status"), "tests": part("node_sets").get("executed"),
                "workers": [x.get("workers") for x in runs if isinstance(x, dict)] or None, "cpu_avg": part("memory_during").get("cpu_avg")}
    try:
        f = repo / GATE_RUNS_LOG
        f.parent.mkdir(parents=True, exist_ok=True)
        end = _t.time()
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tree": tree[:12], "start": int(t0), "end": int(end), "sec": round(end - t0, 1),
                                 "finished": bool(finished), "day": _t.strftime("%Y-%m-%d", _t.localtime(t0)), **more}) + "\n")
    except OSError:
        pass


def gate_runs_today(repo: Path, day: str | None = None) -> dict:
    """하루 전체 게이트 횟수·합계 분 (기본 오늘 · 로컬 날짜) — 점검 보고·상태줄 값의 정본."""
    import time as _t
    day = day or _t.strftime("%Y-%m-%d")
    n, sec = 0, 0.0
    try:
        for ln in (repo / GATE_RUNS_LOG).read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if d.get("day") == day:
                n += 1
                sec += float(d.get("sec") or 0)
    except OSError:
        pass
    return {"day": day, "runs": n, "minutes": round(sec / 60)}


# ───────── 12-14 누적 스냅샷 병렬 회귀 + 순차 게시 ─────────
# 종전 병목: 격리 게이트 1개(전역 잠금)가 끝나야 다음 게이트·검증된 작업 push 가 가능했다.
# 흐름: --snapshot = 지금 인덱스를 불변 커밋 객체로 고정(HEAD·인덱스 안 건드림 · refs/orch-gate/ 로 GC 보호) → 그 트리를 트리별
#   worktree·잠금으로 시험 (여러 스냅샷 동시 · 개수는 정본 예약 admission) → --publish <sha> = 한 OS 잠금 안에서 통과·조상·원격·커밋 훅을
#   다시 확인한 뒤 브랜치만 빨리 감기 (push 는 호출자가 평소 `git push origin <브랜치>`).
PUBLISH_OK = ("pass", "preexisting", "skip")     # 커밋 훅(pre-commit-full-check.sh)이 받는 상태와 같은 집합
SNAP_REF = "refs/orch-gate/"


def _snap_dir(repo: Path) -> Path:
    return repo / ".claude" / "state" / "gate-snapshots"


def _is_ancestor(repo: Path, a: str, b: str) -> bool:
    """a 가 b 의 조상이거나 같음."""
    return bool(a and b) and _git(repo, "merge-base", "--is-ancestor", a, b, isolated=True) is not None


def _pending_tip(repo: Path, head: str) -> str:
    """HEAD 위에 쌓인(아직 게시 안 된) 가장 최근 «통과한» 스냅샷 — 새 스냅샷의 부모 (누적 사슬은 검증된 것끼리만).
    12-15 병목 3 (부록 C · 임시 저장소 재현): 종전엔 통과 여부를 보지 않고 최근 스냅샷을 부모로 삼아, 실패·시험 중 스냅샷이
    뒤 스냅샷의 조상이 되고 뒤 것만 통과해도 게시(빨리 감기) 때 main 이력에 들어갔다. 이제 실패·미검증 스냅샷 위에는 쌓지 않는다
    (새 스냅샷 트리는 그때 인덱스 전체라 내용 누적은 그대로 · 이력만 검증된 부모 또는 HEAD 위)."""
    best, best_at = "", -1.0
    for sha in (_git(repo, "for-each-ref", "--format=%(objectname)", SNAP_REF, isolated=True) or "").split():
        if sha == head or not _is_ancestor(repo, head, sha):
            continue
        rec, _why = load_snapshot(repo, sha)
        if rec is None or _passing_result(repo, rec)[0] is None:
            continue
        try:
            at = float(json.loads((_snap_dir(repo) / f"{sha[:12]}.json").read_text(encoding="utf-8")).get("created_at") or 0)
        except (OSError, ValueError):
            at = 0.0
        if at > best_at:
            best, best_at = sha, at
    return best


def snapshot(repo: Path, message: str | None = None, parent: str | None = None) -> dict | None:
    """지금 인덱스(GIT_INDEX_FILE 이 있으면 그 인덱스)를 불변 커밋으로 — 인덱스 사본으로 write-tree (원본 인덱스 무수정) →
    commit-tree (부모 = HEAD 위 최근 미게시 스냅샷 또는 HEAD) → refs/orch-gate/<12자> 생성(이미 있으면 실패).
    반환 {sha, tree, parent, base, created_at, message} · 실패·변경 없음 = None."""
    import time
    head = (_git(repo, "rev-parse", "--verify", "HEAD", isolated=True) or "").strip()
    if not head:
        print("[gate-isolated] HEAD 없음 — 스냅샷 안 만듦")
        return None
    src = os.environ.get("GIT_INDEX_FILE") or (_git(repo, "rev-parse", "--git-path", "index", isolated=True) or "").strip()
    src_p = Path(src) if Path(src).is_absolute() else repo / src
    lock_p = Path(str(src_p) + ".lock")
    end = time.monotonic() + 10
    while lock_p.exists() and time.monotonic() < end:      # 다른 git 이 인덱스를 쓰는 중이면 잠깐 기다림 (반쪽 사본 방지)
        time.sleep(0.2)
    fd, cp = tempfile.mkstemp(prefix="orch-snap-", suffix=".index")
    os.close(fd)
    try:
        shutil.copyfile(src_p, cp)
        tree = (_git(repo, "write-tree", isolated=True, env_extra={"GIT_INDEX_FILE": cp}) or "").strip()
    except OSError:
        tree = ""
    finally:
        try:
            os.unlink(cp)
        except OSError:
            pass
    if not tree:
        print("[gate-isolated] 인덱스 트리를 못 만듦 (병합 충돌 중?) — 스냅샷 안 만듦")
        return None
    parent = parent or _pending_tip(repo, head) or head
    if tree == (_git(repo, "rev-parse", f"{parent}^{{tree}}", isolated=True) or "").strip():
        print(f"[gate-isolated] 부모 {parent[:8]} 와 같은 트리 — 스냅샷 안 만듦 (변경 없음)")
        return None
    sha = (_git(repo, "commit-tree", tree, "-p", parent, "-m", message or f"orch-gate snapshot {tree[:12]}", isolated=True) or "").strip()
    if not sha or _git(repo, "update-ref", SNAP_REF + sha[:12], sha, "", isolated=True) is None:
        print("[gate-isolated] 스냅샷 커밋·참조 생성 실패")
        return None
    rec = {"sha": sha, "tree": tree, "parent": parent, "base": head, "created_at": time.time(), "message": message or ""}
    d = _snap_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sha[:12]}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[gate-isolated] 스냅샷 {sha[:12]} (트리 {tree[:8]} · 부모 {parent[:8]} · 기준 HEAD {head[:8]}) · HEAD·인덱스 그대로")
    return rec


def load_snapshot(repo: Path, sha: str) -> tuple:
    """(기록, 사유) — 기록 파일·참조·실제 커밋(트리·부모)이 모두 맞을 때만 기록 · 아니면 (None, 사유)."""
    full = (_git(repo, "rev-parse", "--verify", "-q", f"{sha}^{{commit}}", isolated=True) or "").strip()
    if not full:
        return None, f"커밋 {sha} 없음"
    ref = (_git(repo, "rev-parse", "--verify", "-q", SNAP_REF + full[:12], isolated=True) or "").strip()
    # 게시 뒤엔 참조를 지우므로(_cleanup_snap_refs) 참조 없음 + 이미 HEAD 에 포함 + 기록 파일 = 이 도구의 (게시된) 스냅샷
    if ref != full and not (not ref and _is_ancestor(repo, full, (_git(repo, "rev-parse", "HEAD", isolated=True) or "").strip())):
        return None, f"{full[:12]} 은 이 도구가 만든 스냅샷이 아님 (refs/orch-gate/ 없음)"
    try:
        rec = json.loads((_snap_dir(repo) / f"{full[:12]}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "스냅샷 기록 파일 없음·깨짐"
    tree = (_git(repo, "rev-parse", f"{full}^{{tree}}", isolated=True) or "").strip()
    parents = (_git(repo, "rev-list", "--parents", "-n", "1", full, isolated=True) or "").split()[1:]
    if rec.get("sha") != full or rec.get("tree") != tree or parents != [rec.get("parent")] or not rec.get("base"):
        return None, "스냅샷 기록과 실제 커밋(트리·부모) 불일치"
    return rec, ""


def _passing_result(repo: Path, rec: dict) -> tuple:
    """(결과, 사유) — 이 스냅샷 트리·기준선·현재 실행 환경으로 통과한 결과만 (같은 트리·같은 기준선이면 다른 스냅샷의 결과도 같은 내용 · 재사용 규칙 = reusable)."""
    keep = repo / ".claude" / "state" / f"regression-gate.{rec['tree'][:12]}.json"
    try:
        res = json.loads(keep.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "이 스냅샷 트리의 게이트 결과 없음"
    iso = res.get("isolated") or {}
    snap = res.get("snapshot") or {}
    if res.get("tree") != rec["tree"] or (snap and snap.get("tree") != rec["tree"]):
        return None, f"결과 트리 {str(res.get('tree'))[:8]} ≠ 스냅샷 트리 {rec['tree'][:8]}"
    if iso.get("head") != rec["base"]:
        return None, f"결과 기준선 {str(iso.get('head'))[:8]} ≠ 스냅샷 기준선 {rec['base'][:8]}"
    if res.get("status") not in PUBLISH_OK:
        return None, f"게이트 결과 = {res.get('status')} (통과 아님){' — ' + str(res['reason'])[:300] if res.get('reason') else ''}"
    if _watched_bad(res) and (res.get("leak_watch") or {}).get("mode") == "block":
        return None, "게이트 중 운영 상태 변화가 확인되지 않음 — 다시 시험"
    if iso.get("env") is None or iso.get("env") != env_key():
        return None, "실행 환경 지문이 시험 때와 다름·미확정 — 다시 시험"
    why = _distrust(repo, res)
    return (None, why + " — 다시 시험") if why else (res, "")


_ZERO_SHA = re.compile(r"^0+$")


def _iv_kit():
    """이 kit 의 independent_verifier (코드 지문 기준 정본) — 판정 대상 저장소가 아니라 이 파일 옆 lib 에서 읽는다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_iv_pushfp", Path(__file__).resolve().parent / "lib" / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _commit_code_fp(repo: Path, commit: str) -> str:
    """커밋 트리의 코드 지문 — independent_verifier.code_fingerprint(인덱스 ls-files -s)와 같은 줄 형식·같은 대상 판정.
    조회·계산 실패 = "" (호출부가 근거 없음으로 거부)."""
    import hashlib
    try:
        iv = _iv_kit()
    except Exception:  # noqa: BLE001
        return ""
    out = _git(repo, "-c", "core.quotepath=off", "ls-tree", "-r", commit)
    if out is None:
        return ""
    rows = []
    for ln in out.splitlines():
        meta, _, path = ln.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob" and iv._gate_input(path):
            rows.append(f"{parts[0]} {parts[2]} 0\t{path}")
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest() if rows else ""


def _result_by_code_fp(repo: Path, fp: str):
    """코드 지문이 같은 통과 결과 (게이트 중 문서만 들어와 트리만 달라진 경우 · 커밋 훅·게시와 같은 기준 641ed5fa)."""
    if not fp:
        return None
    hit, leak_at = None, -1
    for f in sorted((repo / ".claude" / "state").glob("regression-gate.*.json")):
        try:
            res = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if res.get("code_tree") != fp:
            continue
        if res.get("status") == "blocked" and res.get("status_before_leak") is not None:
            leak_at = max(leak_at, int(res.get("at") or 0))      # 3e89fe64 결함 9: 누출로 무효가 된 실행 (다른 이유의 blocked 는 아님)
        if res.get("status") in ("pass", "preexisting") and (hit is None or int(res.get("at") or 0) > int(hit.get("at") or 0)):
            hit = res
    # 누출로 무효가 된 뒤의 통과만 근거로 쓴다 (그 전 통과는 같은 코드라도 다시 확인해야 함)
    return hit if hit is not None and int(hit.get("at") or 0) > leak_at else None


def push_check(repo: Path, lines: list) -> tuple:
    """12-24 P3 (두 차선 검토 #3): 원격 main 갱신 = 올라갈 커밋 중 코드를 바꾼 커밋마다 그 트리의 전체 게이트 통과 기록 필요
    (merge --ff-only·branch -f·update-ref 뒤도 같음 · 게이트 통과 코드 커밋 뒤 문서 커밋을 얹어도 문서 커밋은 게이트 불필요).
    문서만 바꾼 커밋(doc-publish 허용 경로) = 통과 · 판정 불가(트리·변경 목록·커밋 목록 조회 실패) = 거부 · skip(시험 0건)은 코드 커밋 근거 아님.
    lines = pre-push 표준 입력 «<로컬 ref> <로컬 sha> <원격 ref> <원격 sha>» · (허용, 사유)."""
    dp = _doc_publish_mod()
    for ln in lines:
        parts = ln.split()
        if len(parts) != 4 or parts[2] != "refs/heads/main":
            continue
        local, remote = parts[1], parts[3]
        if _ZERO_SHA.match(local):
            continue                                   # 원격 main 삭제는 다른 차단(승인 게이트 · 강제 push 금지)이 맡음
        if _ZERO_SHA.match(remote):
            commits = [local]                          # 원격에 main 이 없음 = 끝 커밋만 판정
        else:
            rl = _git(repo, "rev-list", "--reverse", f"{remote}..{local}")
            if rl is None:
                return False, "원격 main 대비 올라갈 커밋 목록 확인 불가 (원격 커밋을 먼저 받아 오기)"
            commits = [c for c in rl.split() if c]
        for c in commits:
            changed = _git(repo, "diff-tree", "--no-commit-id", "-r", "--name-only", "--root", c)
            if changed is None:
                return False, f"커밋 {c[:12]} 의 바뀐 경로 확인 불가"
            paths = [x for x in changed.splitlines() if x.strip()]
            if dp is not None and paths and all(dp.doc_path_reason(x) == "" for x in paths):
                continue                               # 문서만 = 게이트 불필요 (doc-publish 와 같은 허용 범위)
            tree = (_git(repo, "rev-parse", c + "^{tree}") or "").strip()
            if not tree:
                return False, f"커밋 {c[:12]} 의 트리 확인 불가"
            keep = repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json"
            try:
                res = json.loads(keep.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                res = None
            if res is None or res.get("tree") != tree:
                alt = _result_by_code_fp(repo, _commit_code_fp(repo, c))
                if alt is None:
                    if res is None:
                        return False, f"코드 커밋 {c[:12]} (트리 {tree[:12]}) 의 전체 게이트 결과 없음 — 게이트 통과 뒤 올리기"
                    return False, f"게이트 결과 트리 {str(res.get('tree'))[:12]} ≠ 커밋 트리 {tree[:12]}"
                res = alt
            if res.get("status") not in ("pass", "preexisting"):
                return False, f"커밋 {c[:12]} 게이트 결과 = {res.get('status')} (통과 아님 · 코드 변경에 skip 불가){' — ' + str(res['reason'])[:300] if res.get('reason') else ''}"
            why = _distrust(repo, res)
            if why:
                return False, f"커밋 {c[:12]}: {why} — 게이트를 다시 실행한 뒤 올리기"
    return True, ""


def _doc_publish_mod():
    try:
        import importlib.util
        sp = importlib.util.spec_from_file_location("doc_publish_pc", Path(__file__).resolve().with_name("doc-publish.py"))
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        return m
    except Exception:  # noqa: BLE001 — 못 읽으면 문서 예외 없이 게이트 기록을 요구 (더 엄격 · fail-closed)
        return None


class _NoGitLocation:
    """커밋 훅을 검사용 worktree 기준으로 돌리는 동안 저장소 위치 변수(GIT_INDEX_FILE 등)를 잠시 뺌."""

    def __enter__(self):
        self.saved = {k: os.environ.pop(k) for k in _GIT_LOCATION_ENV if k in os.environ}
        return self

    def __exit__(self, *exc):
        os.environ.update(self.saved)
        return False


class _GitBashPath:
    """커밋 훅을 부르는 동안만 PATH 앞에 Git Bash 를 둔다 (PowerShell 에서 띄우면 bash 가 없거나 WSL 실행기가 잡힌다)."""

    def __enter__(self):
        self.saved = os.environ.get("PATH")
        new = _with_git_bash_path(dict(os.environ)).get("PATH")
        if new:
            os.environ["PATH"] = new
        return self

    def __exit__(self, *exc):
        if self.saved is not None:
            os.environ["PATH"] = self.saved
        return False


def _iv_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_iv_pub", Path(__file__).resolve().parent / "lib" / "independent_verifier.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def precommit_check(repo: Path, rec: dict, cur: str, result_file: Path):
    """게시 전 커밋 훅을 스냅샷 트리에 그대로 — 검사용 worktree(HEAD = 지금 브랜치 끝 · 인덱스 = 스냅샷 트리 · 그 트리의 훅) +
    그 트리의 게이트 결과를 정본 자리에 두고 independent_verifier.staging_preflight(preflight=False) (= 실제 커밋 모드 · 비밀값 훅 포함).
    반환: [] 통과 · [사유…] 차단 · None 실행 불가 (호출부가 게시 안 함)."""
    wt = Path(str(worktree_path(repo, rec["tree"])) + "-pub")
    _drop_worktree(repo, wt)
    try:
        if (_git(repo, "worktree", "add", "--detach", str(wt), rec["sha"], isolated=True) is None
                or _git(wt, "reset", "-q", "--soft", cur, isolated=True) is None):
            return None
        dst = wt / GATE_REL
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(result_file, dst)
        with _NoGitLocation(), _GitBashPath():
            return _iv_mod().staging_preflight(wt, preflight=False)
    except Exception:  # noqa: BLE001 — 검사 불가 = 게시 안 함 (fail-closed)
        return None
    finally:
        _drop_worktree(repo, wt)


def _publish_wait_sec() -> float:
    try:
        v = float(os.environ.get("ORCH_GATE_PUBLISH_WAIT_SEC") or 600)
        return v if 0 <= v <= 86400 else 600.0
    except ValueError:
        return 600.0


def publish_snapshot(repo: Path, sha: str, check=None) -> int:
    """검증된 스냅샷을 브랜치에 순차 게시 (빨리 감기만) — 종료 0 게시·이미 포함 · 5 거부(사유 출력) · 1 확인 불가.
    한 OS 잠금(state/gate-publish.lock · proc_lock) 안에서 매번 처음부터 다시 확인: ① 스냅샷 기록·참조·커밋 일치 ② 이 트리·기준선의 통과 결과
    ③ 브랜치 끝이 스냅샷의 조상(사이에 다른 커밋 X) ④ 원격 추적 브랜치가 스냅샷의 조상(원격이 앞서면 push 가 거부될 것) ⑤ 커밋 훅(우회 X)
    → update-ref <브랜치> <스냅샷> <확인한 끝>(옛 값 대조). 뒤 스냅샷이 앞 스냅샷을 조상으로 포함하고 자기 통과가 있으면 뒤 것을 바로 게시
    (가운데 건너뜀 · 앞 것이 실패였어도 뒤 것의 자기 통과가 조건) · 앞 스냅샷 단독 게시는 자기 통과 없으면 거부."""
    import time
    pl = _proc_lib()
    if pl is None:
        print("[gate-isolated] 잠금 모듈 적재 실패 — 게시 안 함")
        return 1
    rec, why = load_snapshot(repo, sha)
    late = _check_left_marks(repo, rec["tree"]) if rec is not None else set()      # 무효 처리도 아래 잠금을 쓴다 → 잡기 전에 비교
    if rec is not None and rec["tree"][:12] in late:
        print(f"[gate-isolated] 게시 거부: 이 트리를 돌리다 끝난 실행의 누출 비교를 아직 못 함 (gate-leak-start.{rec['tree'][:12]}.*.json) — 다시 게시하고, 그래도 같으면 다시 시험")
        return 1
    lock = repo / ".claude" / "state" / "gate-publish.lock"
    end = time.monotonic() + _publish_wait_sec()
    while True:
        st, fd = pl.lock_state(lock)
        if st == pl.ACQUIRED:
            break
        if st != pl.BUSY or time.monotonic() >= end:
            print(f"[gate-isolated] 게시 잠금 {'대기 시간 초과' if st == pl.BUSY else '상태 확인 불가'} — 게시 안 함")
            return 1
        time.sleep(0.2)
    try:
        rec, why = load_snapshot(repo, sha)
        if rec is None:
            print(f"[gate-isolated] 게시 거부: {why}")
            return 5
        res, why = _passing_result(repo, rec)
        if res is None:
            print(f"[gate-isolated] 게시 거부 {rec['sha'][:12]}: {why}")
            return 5
        branch = (_git(repo, "symbolic-ref", "-q", "HEAD", isolated=True) or "").strip()
        cur = (_git(repo, "rev-parse", "--verify", "HEAD", isolated=True) or "").strip()
        if not branch.startswith("refs/heads/") or not cur:
            print("[gate-isolated] 게시 거부: 브랜치에 있지 않음 (detached HEAD)")
            return 5
        if _is_ancestor(repo, rec["sha"], cur):
            print(f"[gate-isolated] {rec['sha'][:12]} 는 이미 {branch[11:]} 에 포함 — 변경 없음")
            _cleanup_snap_refs(repo, cur)
            return 0
        if not _is_ancestor(repo, cur, rec["sha"]):
            print(f"[gate-isolated] 게시 거부: {branch[11:]} 끝 {cur[:8]} 이 스냅샷의 조상이 아님 (시험 뒤 다른 커밋·pull) — 새 스냅샷으로 다시 시험")
            return 5
        # 12-15 병목 3: 브랜치 끝과 스냅샷 사이 중간 커밋도 전부 «자기 통과가 있는 스냅샷» 이어야 함 — 실패·미검증 커밋이
        #   뒤 스냅샷의 통과만으로 main 이력에 들어가지 않게 (실패 작업·그 의존 작업만 막고 독립 작업은 검증된 부모 위 새 스냅샷으로)
        mids = [c for c in (_git(repo, "rev-list", f"{cur}..{rec['sha']}", isolated=True) or "").split() if c != rec["sha"]]
        bad = []
        for c in mids:
            mrec, mwhy = load_snapshot(repo, c)
            why = mwhy if mrec is None else "누출 비교를 아직 못 함" if mrec["tree"][:12] in late else _passing_result(repo, mrec)[1]
            if why:
                bad.append(f"{c[:8]}({why})")
        if bad:
            print(f"[gate-isolated] 게시 거부: 중간 커밋이 검증되지 않음 — {' · '.join(bad[:5])} · "
                  f"검증된 부모 위에 새 스냅샷을 만들어 다시 시험 (gate-isolated.py --snapshot)")
            return 5
        up = (_git(repo, "rev-parse", "--verify", "-q", "@{u}", isolated=True) or "").strip()
        if up and not _is_ancestor(repo, up, rec["sha"]):
            print(f"[gate-isolated] 게시 거부: 원격 추적 {up[:8]} 이 스냅샷에 없음 (원격이 앞섬) — fetch·병합 뒤 새 스냅샷")
            return 5
        keep = repo / ".claude" / "state" / f"regression-gate.{rec['tree'][:12]}.json"
        miss = (check or precommit_check)(repo, rec, cur, keep)
        if miss is None:
            print("[gate-isolated] 게시 거부: 커밋 훅을 실행할 수 없음 (훅·bash 없음·검사 worktree 실패) — 확인 불가")
            return 1
        if miss:
            print("[gate-isolated] 게시 거부: 커밋 훅 차단 — " + " · ".join(miss))
            return 5
        if _git(repo, "update-ref", "-m", f"orch-gate publish {rec['sha'][:12]}", branch, rec["sha"], cur, isolated=True) is None:
            print("[gate-isolated] 게시 거부: 확인 사이에 브랜치가 바뀜 (옛 값 대조 실패)")
            return 5
        _cleanup_snap_refs(repo, rec["sha"])
        _reuse_log(repo, "publish", rec["tree"], sha=rec["sha"][:12], from_=cur[:12])
        print(f"[gate-isolated] 게시: {branch[11:]} {cur[:8]} → {rec['sha'][:8]} (빨리 감기) · 다음: git push origin {branch[11:]}")
        return 0
    finally:
        pl.release(fd)


def _cleanup_snap_refs(repo: Path, tip: str) -> None:
    """브랜치에 포함된 스냅샷 참조는 이제 브랜치가 GC 를 막으므로 지움 (옛 값 대조 · 기록 파일은 남김)."""
    for row in (_git(repo, "for-each-ref", "--format=%(objectname) %(refname)", SNAP_REF, isolated=True) or "").splitlines():
        s, _, ref = row.partition(" ")
        if ref and _is_ancestor(repo, s, tip):
            _git(repo, "update-ref", "-d", ref, s, isolated=True)


def _ledger_mod(repo: Path):
    """request-ledger.py (배정 기록 정본) 적재 — 파싱 규칙을 여기 다시 쓰지 않음."""
    import importlib.util as _u
    sp = _u.spec_from_file_location("rl_bundle", repo / ".claude" / "scripts" / "request-ledger.py")
    m = _u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def bundle_plan(repo: Path, events: list | None = None) -> dict:
    """12-15 사용자 «누적 회귀 자동 묶음»: 개발 완료(dispatch-end done --files)된 작업의 바뀐 파일만 모아 다음 게이트 1회 입력으로.
    묶음 = 이미 스테이징된 파일(사용자·Claude 가 고른 것) ∪ (완료 작업 파일 ∩ HEAD 대비 바뀐 파일) − 개발 중(열린 배정) 파일.
    크기 고정 없음 (완료된 만큼 · 0 이면 게이트 안 함) · 완료와 개발 중이 같은 파일을 쓰면 개발 중 쪽이 이겨 그 파일은 제외(충돌로 보고)."""
    rl = _ledger_mod(repo)
    evs = rl._dispatch_events() if events is None else events
    running = rl.dispatch_running(evs)
    last: dict = {}
    for e in evs:
        if e.get("event") in ("start", "beat", "end"):
            last.setdefault(e["cid"], []).append(e)
    done, open_files = {}, set()
    for cid, es in last.items():
        fl = [f for e in es for f in (e.get("files") or [])]
        if cid in running:
            open_files.update(fl)
        elif es[-1].get("event") == "end" and es[-1].get("result") == "done" and fl:
            done[cid] = sorted(set(fl))
    # 12-22 결함 찾기 #1: quotepath 없이 · .split() 이면 한글 이름은 따옴표·8진수, 공백 이름은 쪼개져 완료 파일과 안 맞았다
    _ls = lambda *a: {x for x in (_git(repo, "-c", "core.quotepath=off", *a) or "").splitlines() if x}
    changed = _ls("diff", "HEAD", "--name-only") | _ls("ls-files", "-o", "--exclude-standard")
    staged = _ls("diff", "--cached", "--name-only")
    items = {cid: [f for f in fl if f in changed and f not in open_files] for cid, fl in done.items()}
    items = {k: v for k, v in items.items() if v}
    conflict = sorted({f for fl in done.values() for f in fl} & open_files)
    files = sorted((staged | {f for v in items.values() for f in v}) - open_files)
    held_staged = sorted(staged & open_files)        # 이미 스테이징됐지만 개발 중 = 묶음에서 빼야 함 (보고 · 강제 unstage X)
    return {"items": items, "files": files, "excluded_open": sorted(open_files & changed), "conflict": conflict,
            "staged_but_open": held_staged, "unattributed": sorted(changed - set(files) - open_files)}


def _stem_hit(name: str, test_stem: str) -> bool:
    """파일 이름이 시험 파일 이름 안에 «_ 로 끊긴 낱말» 로 있을 때만 (4자 미만 이름은 우연 일치가 많아 제외 · 예: x.bat ↔ test_..._x)."""
    return len(name) >= 4 and re.search(r"(^|_)" + re.escape(name) + r"(_|$)", test_stem) is not None


def bundle_suspects(manifest: dict, result: dict) -> dict:
    """묶음 게이트 실패 → 신규 실패 시험과 이름·경로가 닿는 작업 [추정] (원인 확정 아님 · 독립 작업까지 막지 않게 후보만)."""
    out: dict = {}
    for t in result.get("new_failures") or []:
        tf = str(t).split("::", 1)[0]
        stem = Path(tf).stem.lower()
        for cid, fl in (manifest.get("items") or {}).items():
            if any(f == tf or _stem_hit(Path(f).stem.lower().replace("-", "_"), stem) for f in fl):
                out.setdefault(cid, []).append(t)
    return out


def run_bundle(repo: Path, dry: bool = False, runner=None) -> int:
    """계획 → (게이트가 돌고 있으면 스테이징 안 하고 3 · 예약 중복 X) → 묶음 파일만 git add → 묶음 내역 기록 → 기존 run() 1회.
    같은 트리 통과 결과가 있으면 run() 이 재사용 (중복 게이트 X) · 개발 중 파일이 이미 스테이징돼 있으면 묶지 않고 1 (미검증 섞임 방지)."""
    plan = bundle_plan(repo)
    print(json.dumps({"bundle_plan": plan}, ensure_ascii=False, indent=1))
    if plan["staged_but_open"]:
        print(f"[gate-isolated] 개발 중 배정의 파일이 스테이징돼 있음 {plan['staged_but_open']} — 묶음 안 함 (git restore --staged 후 다시)")
        return 1
    if not plan["files"]:
        print("[gate-isolated] 묶을 완료 작업 없음 — 게이트 안 함")
        return 0
    if dry:
        return 0
    pl = _proc_lib()
    lock = repo / ".claude" / "state" / "gate-isolated.lock"
    if pl is not None:
        st, fd = pl.lock_state(lock)
        if st == pl.ACQUIRED:
            pl.release(fd)
        elif st == pl.BUSY:
            print("[gate-isolated] 다른 게이트 실행 중 — 묶음은 그 게이트가 끝난 뒤 (인덱스를 지금 바꾸지 않음 · 예약 중복 X)")
            return 3
    if _git(repo, "add", "--", *plan["files"]) is None:
        print("[gate-isolated] git add 실패 — 게이트 안 함")
        return 1
    tree = (_git(repo, "write-tree") or "").strip()
    mf = repo / ".claude" / "state" / f"gate-bundle.{tree[:12]}.json"
    try:
        mf.write_text(json.dumps({"tree": tree, **plan}, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    rc = run(repo, runner=runner)
    try:
        res = json.loads((repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json").read_text(encoding="utf-8"))
        sus = bundle_suspects({"items": plan["items"]}, res) if res.get("new_failures") else {}
        if sus:
            print("[gate-isolated] [추정] 실패 시험과 닿는 작업: " + json.dumps(sus, ensure_ascii=False))
    except (OSError, ValueError):
        pass
    return rc


def _cli(argv: list) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="gate-isolated.py", description="누적 스냅샷 병렬 회귀 · 순차 게시 (12-14)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--snapshot", action="store_true", help="지금 인덱스로 스냅샷을 만들고 바로 그 트리를 격리 시험")
    g.add_argument("--gate", metavar="SHA", help="이미 만든 스냅샷을 격리 시험")
    g.add_argument("--publish", metavar="SHA", help="통과한 스냅샷을 브랜치에 빨리 감기 (push 는 호출자)")
    ap.add_argument("-m", "--message", help="스냅샷 커밋 메시지 (게시되면 그대로 커밋 메시지)")
    ap.add_argument("--no-gate", action="store_true", help="--snapshot 만 하고 시험은 나중에 (--gate)")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    if not (repo / ".git").exists():
        print(f"[gate-isolated] 저장소 아님: {repo}")
        return 1
    if a.publish:
        return publish_snapshot(repo, a.publish)
    if a.snapshot:
        rec = snapshot(repo, a.message)
        if rec is None:
            return 1
        print(f"SNAPSHOT {rec['sha']}")
        if a.no_gate:
            return 0
    else:
        rec, why = load_snapshot(repo, a.gate)
        if rec is None:
            print(f"[gate-isolated] {why}")
            return 1
    return run(repo, snap=rec)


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


def _on_battery() -> bool:
    """배터리로 쓰는 중인가 (GetSystemPowerStatus ACLineStatus = 0) · Windows 아님·확인 실패 = False."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        buf = (ctypes.c_ubyte * 12)()   # SYSTEM_POWER_STATUS · 첫 바이트 = ACLineStatus (0 배터리 · 1 전원 · 255 모름)
        return bool(ctypes.windll.kernel32.GetSystemPowerStatus(buf)) and buf[0] == 0
    except Exception:  # noqa: BLE001
        return False


def _isolation_env(wt: Path) -> dict:
    """12-14 병렬 스냅샷 게이트: 게이트끼리 겹치지 않게 할 것만 추가 — 상태 DB 위치(ORCHESTRATION_ROOT = 이 worktree · state_db 정본 규칙) ·
    임시 폴더(TEMP·TMP·TMPDIR = <worktree>.tmp · pytest 임시 폴더·기준선 사본이 다른 게이트 것과 섞이지 않게).
    이미 격리된 것은 그대로: CLAUDE_PROJECT_DIR 제거(시험이 자기 worktree 를 ROOT 로) · 저장소 위치 변수 제거(_clean_env) ·
    state·logs 는 worktree 안 · 일꾼 예약·peak 이력(ORCH_GATE_HISTORY_DIR)은 일부러 공유 (동시 게이트 자원 admission 근거)."""
    t = _gate_tmp(wt)
    t.mkdir(parents=True, exist_ok=True)
    # ORCH_GATE_SHORT_BASETEMP: conftest 가 pytest 임시 폴더를 «pytest-of-<사용자>/pytest-N» 대신 짧은 고유 폴더로 (아래 _gate_tmp 근거)
    return {"ORCHESTRATION_ROOT": str(wt), "TEMP": str(t), "TMP": str(t), "TMPDIR": str(t), "ORCH_GATE_SHORT_BASETEMP": "1"}


def _path_key(p) -> str:
    _lib = str(Path(__file__).resolve().parent / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import paths as _pp   # 경로 비교 정본 (직접 realpath·normcase 금지 래칫)
    return _pp.real(p)


def _gate_tmp(wt: Path) -> Path:
    """게이트 임시 폴더 = <기본 폴더 이름>~<경로 해시 6자> (같은 부모 · scan_paths «기본 경로*» 접두 유지 · 게이트마다 다름).
    12-24 게이트 e634af36: 종전 <worktree>.tmp(이름 37자)에 pytest-of-<사용자>/pytest-N 이 붙고, 시험이 그 경로를 다시
    프로젝트 폴더 이름으로 인코딩해 경로가 두 번 들어가 284자 — 긴 경로 지원이 꺼진 Windows(LongPathsEnabled=0) 한도 260 초과로
    기준선·작업본 모두 7건 실패(FileNotFoundError·git clone 128) · 재현: 같은 TEMP 로 3 failed."""
    # 43차 #7: 같은 폴더를 8.3 짧은 이름·긴 이름으로 적으면 해시가 달라 살아 있는 게이트의 임시 폴더를 남의 것으로 보고 지웠다
    #   → 해시는 링크·짧은 이름을 푼 정본(lib/paths.real · 없는 폴더는 있는 부분까지)으로
    h = hashlib.sha256(_path_key(wt).encode("utf-8")).hexdigest()[:6]
    # 기본 이름 = 스냅샷 꼬리(-<트리 12자>)를 뗀 이름 · ORCH_GATE_WORKTREE 로 기본 이름이 길거나 짧아도 scan_paths «기본 경로*» 와 같은 접두
    base = re.sub(r"-[0-9a-f]{12}$", "", wt.name)
    return wt.parent / f"{base}~{h}"


def _rmtree_force(p: Path) -> None:
    """폴더 통째 삭제 · 읽기 전용 파일은 쓰기 가능으로 바꾼 뒤 다시 지움 (남으면 조용히 둠 = 종전과 같은 실패 처리).
    12-25 결함 점검: rmtree(ignore_errors=True) 가 시험이 만든 읽기 전용 파일(.git/objects · svn db/format)을 Windows 가 거부해도
    넘어가 정상 종료한 게이트의 임시 폴더 16개(약 2.7GB)가 남았다 (own-cleanup.py 의 chmod 후 재시도와 같은 방식)."""
    import stat

    def _retry(func, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            pass
    try:
        shutil.rmtree(p, onexc=_retry)                       # 3.12+
    except TypeError:
        shutil.rmtree(p, onerror=_retry)                     # 옛 판 파이썬
    except OSError:
        pass


def _drop_worktree(repo: Path, wt: Path) -> None:
    """스냅샷 게이트·게시 검사용 worktree 와 그 임시 폴더 정리 (이 도구가 만든 <기본>-<트리> 폴더만 · 기본 단일 게이트 폴더는 대상 아님)."""
    if _git(repo, "worktree", "remove", "--force", str(wt), isolated=True) is None and wt.exists():
        _rmtree_force(wt)
        _git(repo, "worktree", "prune", isolated=True)
    _rmtree_force(_gate_tmp(wt))
    _rmtree_force(Path(str(wt) + ".tmp"))   # 12-24 전 판이 남긴 옛 임시 폴더도 정리


def _default_runner(wt: Path, isolate: bool = False) -> int:
    env = {**_with_git_bash_path(_clean_env()), "REGRESSION_GATE_TIMEOUT_SEC": _timeout_sec(),
           # 4de34d67-4: 일꾼 peak 이력은 격리 worktree(임시)가 아니라 메인 저장소 state 에 누적 (임시 폴더면 매번 0건)
           "ORCH_GATE_HISTORY_DIR": str(Path(__file__).resolve().parents[1] / "state")}
    env.pop("CLAUDE_PROJECT_DIR", None)
    if isolate:
        env.update(_isolation_env(wt))
    env.update(_RUN_INFO.get("leak_env") or {})
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(wt / ".claude" / "scripts" / "lib" / "independent_verifier.py"),
                          "regression-gate"], cwd=str(wt), env=env, stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _RUN_INFO["pid"] = p.pid
    _RUN_INFO["job"] = _kill_on_close_job(p.pid)
    _keep_awake(True)
    if _on_battery():   # Microsoft 의 PowerSetRequest 문서는 배터리의 Modern Standby 에서 전원 요청이 풀린다고 적음 · 여기서 쓰는 SetThreadExecutionState 도 그런지는 실측 안 함 → 알리기만 하고 진행
        print("[게이트] 배터리로 실행 중입니다. 자리를 비우면 절전으로 시험이 멈출 수 있으니 전원을 연결해 주세요.", file=sys.stderr, flush=True)
    try:
        return p.wait()
    finally:
        _keep_awake(False)


_RUN_INFO: dict = {}


def _kill_on_close_job(pid: int):
    """12-26 실측: 게이트(이 프로세스)를 멈추면 검증기와 그 시험 자식 11개가 고아로 남아 계속 돌았다 (Windows 는 부모 종료가
    자식에 전파되지 않음). 검증기를 «핸들이 닫히면 안의 프로세스 전부 종료» 작업 객체에 넣는다 — 이 프로세스가 정상·예외·강제 종료
    어느 쪽으로 끝나도 OS 가 핸들을 닫아 자식 트리가 함께 끝난다 (자식이 띄운 손자도 같은 작업에 들어감).
    Windows 가 아니거나 실패하면 None (종전 동작 · 게이트는 계속)."""
    if os.name != "nt":
        return None
    try:
        lib = str(Path(__file__).resolve().parent / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import proc_lock as _pl
        job, err = _pl.kill_tree_on_exit(pid)
        if err:
            # 영역3 #9: 실패를 조용히 삼키면 게이트를 멈췄을 때 자식이 남는 이유를 알 수 없다 → 단계·오류 코드를 로그에 남김
            _RUN_INFO["job_error"] = err
            print("[regression-gate] 자식 정리 작업 객체 실패 (%s · 오류 %s) — 게이트를 멈추면 시험 자식이 남을 수 있음" % tuple(err.split(":", 1)),
                  file=sys.stderr, flush=True)
        return job          # 닫지 않는다 — 이 프로세스가 끝날 때 OS 가 닫으며 자식 트리 종료
    except Exception as e:  # noqa: BLE001 — 실패 = 종전 동작 (게이트는 계속) · 기록은 남김
        _RUN_INFO["job_error"] = "exception:%s" % type(e).__name__
        print("[regression-gate] 자식 정리 작업 객체 실패 (%s) — 게이트를 멈추면 시험 자식이 남을 수 있음" % type(e).__name__,
              file=sys.stderr, flush=True)
        return None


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
        return "7200"   # 12-15 사용자 결정 120분 — 정본을 못 불러와도 같은 값 (종전 3600 = 정본과 어긋남)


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
    if len(sys.argv) > 1 and sys.argv[1] in ("--snapshot", "--gate", "--publish"):
        sys.exit(_cli(sys.argv[1:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--bundle":     # 12-15 누적 회귀 자동 묶음 (--dry = 계획만)
        sys.exit(run_bundle(Path(__file__).resolve().parents[2], dry="--dry" in sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "--scan-paths":
        _root = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
        print(json.dumps(scan_paths(_root), ensure_ascii=False))
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "--push-check":    # 12-24 P3: pre-push 표준 입력을 받아 원격 main 갱신 판정 (1 = 거부)
        _ok, _why = push_check(Path(__file__).resolve().parents[2], sys.stdin.read().splitlines())
        if not _ok:
            print(f"[pre-push] main 갱신 거부 — {_why}", file=sys.stderr)
        sys.exit(0 if _ok else 1)
    if len(sys.argv) > 1 and sys.argv[1] == "--today":         # 12-24 A1 하루 게이트 횟수·합계
        _r = gate_runs_today(Path(__file__).resolve().parents[2], sys.argv[2] if len(sys.argv) > 2 else None)
        print(f"[gate-isolated] {_r['day']} 전체 게이트 {_r['runs']}회 · 합계 {_r['minutes']}분 (목표 4회 이하)")
        sys.exit(0)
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
