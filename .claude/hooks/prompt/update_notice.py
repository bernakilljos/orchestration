"""Claude Code 새 버전이 설치됐는데 실행 중인 세션은 옛 버전일 때, 재시작해도 안전한 시점(백그라운드 작업 없음)에만 알린다.

2026-11-30 사용자: "update installed · restart to update 를 자동으로 못 하나 · 세션은 안 닫고 · 다른 PC" →
실행 중인 프로세스는 다시 띄워야만 새 버전이 올라온다 (자동 재시작 = 세션·백그라운드 작업 강제 종료라 하지 않음).
대신 Stop 때 판정해 안전한 순간에 한 줄 알림 — 재시작은 사용자가 · 이어 가기는 `claude --continue`.
  · 실행 중 버전 = 대화 기록(transcript_path) 마지막 "version" 값 (기록 없으면 판정 안 함)
  · 설치 버전   = PATH 의 claude 실행 파일 `--version` (파일 크기·수정 시각이 같으면 캐시 재사용 → 평소 프로세스 0개)
  · 안전       = 공식 Stop 입력 background_tasks 기준 진행 중 작업 0 (정본 request-ledger.stop_background_tasks 재사용)
  · 같은 세션·같은 설치 버전은 한 번만 (알린 뒤 기록) · 안전하지 않으면 알리지 않고 다음 Stop 에 다시 판정
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

_VER = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_TAIL_BYTES = 262144          # 대화 기록 끝부분만 읽음 (수백 MB 기록 전체 읽기 X)
_VERSION_TIMEOUT = 10.0


def _ver(s: str):
    m = _VER.search(s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def running_version(transcript_path: str):
    """대화 기록 끝부분의 마지막 "version" — 이 세션 프로세스가 기록한 값 (없으면 None)."""
    try:
        with open(transcript_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - _TAIL_BYTES))
            tail = fh.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return None
    found = re.findall(r'"version"\s*:\s*"(\d+\.\d+\.\d+)', tail)
    return found[-1] if found else None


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


def installed_version(state_dir: Path):
    """설치된 claude 실행 파일 버전 — 파일 경로·크기·수정 시각이 캐시와 같으면 다시 실행하지 않음."""
    exe = _exe()
    if not exe:
        return None
    try:
        st = os.stat(exe)
    except OSError:
        return None
    sig = {"path": os.path.abspath(exe), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    cache = state_dir / "claude-installed-version.json"
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        if isinstance(c, dict) and all(c.get(k) == v for k, v in sig.items()) and c.get("version"):
            return c["version"]
    except (OSError, ValueError):
        pass
    v = _run_version(exe)
    if not v:
        return None
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(cache.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({**sig, "version": v}), encoding="utf-8")
        os.replace(tmp, cache)
    except OSError:
        pass
    return v


def _bg_tasks(payload: dict, root: Path):
    """진행 중 백그라운드 작업 — 정본 request-ledger.stop_background_tasks (실패 = None = 판정 불가 → 알리지 않음)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_rl_update_notice", str(root / ".claude" / "scripts" / "request-ledger.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.stop_background_tasks(payload)
    except Exception:  # noqa: BLE001 — 알림 보조 기능이 Stop 을 깨지 않게
        return None


def notice(payload: dict, root: Path):
    """알릴 문구 또는 None. 부작용 = 알린 경우에만 state/update-notice.json 기록."""
    if not isinstance(payload, dict):
        return None
    run = running_version(str(payload.get("transcript_path") or ""))
    if not run:
        return None
    state = root / ".claude" / "state"
    inst = installed_version(state)
    if not inst or not (_ver(inst) and _ver(run)) or _ver(inst) <= _ver(run):
        return None
    sid = str(payload.get("session_id") or "")
    seen_p = state / "update-notice.json"
    try:
        seen = json.loads(seen_p.read_text(encoding="utf-8"))
        seen = seen if isinstance(seen, dict) else {}
    except (OSError, ValueError):
        seen = {}
    key = f"{sid}|{inst}"
    if key in seen:
        return None
    bg = _bg_tasks(payload, root)
    if bg is None or bg:
        return None                      # 판정 불가·작업 진행 중 = 재시작 안전 아님 → 다음 Stop 에 다시
    seen = dict(list(seen.items())[-50:])
    seen[key] = run
    try:
        tmp = seen_p.with_name(seen_p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, seen_p)
    except OSError:
        pass
    return (f"[업데이트] Claude Code 새 버전 설치됨 (실행 중 {run} → 설치 {inst}) · 진행 중 백그라운드 작업 없음 = 지금 재시작 안전 "
            f"· 재시작 뒤 `claude --continue` 로 이어 가기 (VS Code 는 Claude 창 다시 열기) · 자동 재시작은 하지 않음")
