"""Claude Code 새 버전이 설치됐는데 실행 중인 세션은 옛 버전일 때, 재시작해도 되는 시점(백그라운드 작업 없음)에 한 줄로 알린다.

2026-11-30 사용자: "update installed · restart to update 를 자동으로 못 하나 · 세션은 안 닫고 · 다른 PC" →
실행 중인 프로세스는 다시 띄워야만 새 버전이 올라온다 (자동 재시작 = 세션·백그라운드 작업 강제 종료라 하지 않음).
대신 Stop 때 판정해 한 줄 알림 — 재시작 여부는 사용자가 결정 · 이어 가기는 `claude --continue`.
  · 실행 중 버전 = 대화 기록 JSONL 최상위 레코드의 version (이 세션 sessionId 레코드만 · 잘린·손상 줄 무시 · 없으면 UNKNOWN)
  · 설치 버전   = PATH 의 claude `--version` · 큰 실행 파일(네이티브)은 경로·크기·수정 시각이 같으면 캐시 재사용 ·
                  작은 실행기(shim: .cmd·.ps1·1MB 미만)는 실제 패키지가 바뀌어도 shim 은 그대로라 6시간마다 다시 확인
  · 알림 조건   = 설치본이 더 새롭고 진행 중 백그라운드 작업 0 (정본 request-ledger.stop_background_tasks) — 판정 불가면 알리지 않음
  · 문구        = «재시작 안전» 단정 X · 미완료 원장 N건 · 미커밋 변경 M개를 함께 보여 주고 재시작 여부는 사용자 결정
  · 같은 세션·같은 설치 버전 1회 (OS 잠금 안에서 기록 · 동시 Stop 경합 X) · 세션 ID 없음 = UNKNOWN (알리지 않음)
R375 42차 검토 P0/P1 반영 (텍스트 정규식 마지막 일치 → 구조화 · shim 캐시 · 안전 단정 · seen 동시성 · 빈 sid · 최대 지연 3초).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

_VER = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_TAIL_BYTES = 262144          # 대화 기록 끝부분만 읽음 (수백 MB 기록 전체 읽기 X)
_VERSION_TIMEOUT = 3.0        # Stop 추가 지연 상한 (설치본이 바뀐 직후 1회만 실행)
_SHIM_MAX_BYTES = 1_000_000
_SHIM_RECHECK_SEC = 6 * 3600


def _ver(s: str):
    m = _VER.fullmatch((s or "").strip()) or _VER.search(s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def running_version(transcript_path: str, session_id: str = ""):
    """대화 기록 끝부분에서 이 세션의 최상위 레코드 version 중 마지막 값 (없거나 판정 불가 = None).
    도구 결과·본문 속 «version» 글자는 보지 않는다 (JSON 구조의 최상위 키만)."""
    try:
        with open(transcript_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            start = max(0, size - _TAIL_BYTES)
            fh.seek(start)
            raw = fh.read(_TAIL_BYTES)     # 44차: 동시 append 로 커져도 상한까지만
    except (OSError, TypeError, ValueError):
        return None
    lines = raw.split(b"\n")
    if start > 0 and lines:
        lines = lines[1:]                      # 첫 줄은 중간부터 잘렸을 수 있음
    found = None
    for ln in lines:
        if not ln.strip():
            continue
        try:
            rec = json.loads(ln.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue                           # 손상·쓰는 중인 줄
        if not isinstance(rec, dict):
            continue
        v = rec.get("version")
        if not isinstance(v, str) or not _VER.fullmatch(v):
            continue
        sid = rec.get("sessionId") or rec.get("session_id")
        if session_id and sid != session_id:
            continue                           # 다른 세션 레코드
        found = v
    return found


def _exe() -> str:
    return os.environ.get("CLAUDE_EXE") or shutil.which("claude") or ""


def _run_version(exe: str) -> str:
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=_VERSION_TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    m = _VER.search(r.stdout or "")
    return ".".join(m.groups()) if (r.returncode == 0 and m) else ""


def _is_shim(exe: str, size: int) -> bool:
    return size < _SHIM_MAX_BYTES or os.path.splitext(exe)[1].lower() in (".cmd", ".bat", ".ps1", ".sh")


def installed_version(state_dir: Path):
    """설치된 claude 버전 — 네이티브 실행 파일은 서명(경로·크기·수정 시각) 캐시 · shim 은 6시간 재확인 (판정 불가 = None)."""
    exe = _exe()
    if not exe:
        return None
    try:
        st = os.stat(exe)
    except OSError:
        return None
    sig = {"path": os.path.abspath(exe), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    shim = _is_shim(exe, st.st_size)
    cache = state_dir / "claude-installed-version.json"
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        fresh = (not shim) or (time.time() - float(c.get("checked_at", 0)) < _SHIM_RECHECK_SEC)
        if isinstance(c, dict) and all(c.get(k) == v for k, v in sig.items()) and c.get("version") and fresh:
            return c["version"]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    v = _run_version(exe)
    if not v:
        return None
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(cache.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({**sig, "version": v, "shim": shim, "checked_at": time.time()}), encoding="utf-8")
        os.replace(tmp, cache)
    except OSError:
        pass
    return v


def _ledger_mod(root: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("_rl_update_notice", str(root / ".claude" / "scripts" / "request-ledger.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _work_state(payload: dict, root: Path, sid: str):
    """(진행 중 백그라운드 작업 목록|None, 이 세션 (미완료 원장 수, 그중 부분·막힘 수)|None, 미커밋 변경 수|None) — None = 판정 불가."""
    bg = open_n = dirty = None
    try:
        mod = _ledger_mod(root)
        bg = mod.stop_background_tasks(payload)
        try:
            reqs = (mod._load() or {}).get("requests") or []
            mine = [r for r in reqs if not r.get("session_id") or r.get("session_id") == sid]
            # 12-25 임시 검토자 보완 e: Stop 을 막는 것(is_blocking)만 세어 증거 있는 PARTIAL·BLOCKED(_honest_open · 예: R1140)가
            #   «미완료 원장 0건» 으로 보였다 → 끝나지 않은 것(막는 것 + 정직한 미완료)을 세고 부분·막힘 수를 따로 보인다
            part_n = sum(1 for r in mine if mod._honest_open(r))
            open_n = (sum(1 for r in mine if mod.is_blocking(r)) + part_n, part_n)
        except Exception:  # noqa: BLE001
            open_n = None
    except Exception:  # noqa: BLE001 — 알림 보조 기능이 Stop 을 깨지 않게
        bg = None
    try:
        # 44차: 미추적 사용자 작업도 포함 (--untracked-files=normal · 무시 목록 제외) — 문구에 «추적·미추적» 명시
        r = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=3,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        dirty = len([x for x in r.stdout.splitlines() if x.strip()]) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        dirty = None
    return bg, open_n, dirty


def _seen_once(state: Path, key: str, val: str) -> bool:
    """같은 세션·버전을 처음 알리는 경우만 True — OS 잠금 안에서 읽기→기록 (동시 Stop 이 둘 다 알리지 않게)."""
    import importlib.util
    try:
        spec = importlib.util.spec_from_file_location("_kit_proc_lock", str(Path(__file__).resolve().parents[2] / "scripts" / "lib" / "proc_lock.py"))
        pl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pl)
    except Exception:  # noqa: BLE001
        return False                           # 잠금 판정 불가 = 알리지 않음 (중복 알림보다 안전)
    stt, fd = pl.lock_state(state / "update-notice.lock")
    if stt != pl.ACQUIRED:
        return False
    try:
        p = state / "update-notice.json"
        try:
            seen = json.loads(p.read_text(encoding="utf-8"))
            seen = seen if isinstance(seen, dict) else {}
        except (OSError, ValueError):
            seen = {}
        if key in seen:
            return False
        seen = dict(list(seen.items())[-50:])
        seen[key] = val
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        return False
    finally:
        pl.release(fd)


def notice(payload: dict, root: Path):
    """알릴 문구 또는 None. 부작용 = 알린 경우에만 state/update-notice.json 기록."""
    if not isinstance(payload, dict):
        return None
    sid = str(payload.get("session_id") or "")
    if not sid:
        return None                            # 세션 식별자 없음 = UNKNOWN (빈 sid 끼리 같은 세션으로 보지 않음)
    run = running_version(str(payload.get("transcript_path") or ""), sid)
    if not run:
        return None
    state = root / ".claude" / "state"
    inst = installed_version(state)
    if not inst or not (_ver(inst) and _ver(run)) or _ver(inst) <= _ver(run):
        return None
    # 44차: 이미 알린 세션·버전이면 원장 import·git 조회 전에 끝냄 (잠금 없는 읽기 = 최적화 · 최종 판정·기록은 _seen_once 의 잠금 안)
    try:
        if f"{sid}|{inst}" in json.loads((state / "update-notice.json").read_text(encoding="utf-8")):
            return None
    except (OSError, ValueError, TypeError):
        pass
    bg, open_n, dirty = _work_state(payload, root, sid)
    if bg is None or bg:
        return None                            # 판정 불가·작업 진행 중 = 지금은 알리지 않음 → 다음 Stop 에 다시
    if not _seen_once(state, f"{sid}|{inst}", run):
        return None
    left = []
    if isinstance(open_n, int):                # 옛 꼴(수 하나 · 시험 가짜 등) = 부분·막힘 0 으로
        open_n = (open_n, 0)
    left.append((f"미완료 원장 {open_n[0]}건" + (f"(부분·막힘 {open_n[1]})" if open_n[1] else "")) if open_n is not None
                else "미완료 원장 확인 불가")
    left.append(f"미커밋 변경 {dirty}개(추적·미추적)" if dirty is not None else "미커밋 변경 확인 불가")
    return (f"[업데이트] Claude Code 새 버전 설치됨 (실행 중 {run} → 설치 {inst}) · 진행 중 백그라운드 작업 없음 · "
            f"{' · '.join(left)} — 재시작 여부는 사용자 결정 (재시작 뒤 `claude --continue` · VS Code 는 Claude 창 다시 열기) · "
            f"자동 재시작은 하지 않음")
