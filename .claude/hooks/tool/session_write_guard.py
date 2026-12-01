"""세션 간 겹치는 쓰기 보류 (R375 개선 8 · 2026-12-01) — PreToolUse/PostToolUse Edit·Write.

문제: 세션별 변경 파일 기록이 없어, 다른 세션이 고치고 아직 커밋하지 않은 파일에 이 세션이 덮어쓸 수 있었다
     (Writer=1 규칙을 사람이 기억해서 지키는 구조 · 2026-12-01 independent_verifier.py 다른 세션 미커밋 사례).
post: 파일 → (세션, 시각) 기록 (.claude/state/session-writes.json · 24시간 지난 기록은 버림)
pre : 다른 세션이 SESSION_WRITE_GUARD_SEC(기본 1800초) 안에 고친 파일이고 그 파일에 미커밋 변경이 남아 있으면 보류(rc 2) ·
      커밋돼 깨끗하면 통과 · 기록·git 판정 실패는 통과(조용히 막지 않음 = 기존 동작 유지).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from _common import Result, bash_cat, grep_key_value_a

_ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
_STORE = _ROOT / ".claude" / "state" / "session-writes.json"
_KEEP_SEC = 24 * 3600


def _window() -> int:
    try:
        return max(0, int(os.environ.get("SESSION_WRITE_GUARD_SEC", "1800")))
    except ValueError:
        return 1800


def _sid(raw: str) -> str:
    try:
        return str(json.loads(raw).get("session_id") or "")
    except (ValueError, AttributeError):
        return ""


def _key(fp: str) -> str:
    try:
        rel = os.path.relpath(os.path.abspath(fp), str(_ROOT))
    except ValueError:
        rel = os.path.abspath(fp)
    rel = rel.replace("\\", "/")
    return rel.lower() if os.name == "nt" else rel


def _load() -> dict:
    try:
        d = json.loads(_STORE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    now = time.time()
    d = {k: v for k, v in d.items() if isinstance(v, dict) and now - float(v.get("ts") or 0) < _KEEP_SEC}
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STORE.with_name(_STORE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _STORE)
    except OSError:
        pass


def _dirty(fp: str):
    """그 파일에 미커밋 변경(수정·미추적)이 있나 → True/False · 판정 불가 = None."""
    try:
        r = subprocess.run(["git", "-C", str(_ROOT), "status", "--porcelain=v1", "--", fp], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return bool(r.stdout.strip())


def run_action(ctx, action):
    inp = bash_cat(ctx.raw)
    fp = grep_key_value_a(inp, "file_path")
    sid = _sid(ctx.raw)
    if not fp or not sid:
        return None
    key = _key(fp)
    if action == "post":
        d = _load()
        d[key] = {"sid": sid, "ts": time.time()}
        _save(d)
        return None
    rec = _load().get(key)
    if not isinstance(rec, dict) or rec.get("sid") in ("", sid):
        return None
    age = time.time() - float(rec.get("ts") or 0)
    if age > _window():
        return None
    if _dirty(fp) is not True:
        return None
    msg = (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age // 60)}분 전에 고친 미커밋 파일입니다 (Writer=1). "
           "그 세션이 커밋한 뒤 수정하세요 · 커밋되면 자동으로 풀립니다.")
    return Result(2, "", msg)
