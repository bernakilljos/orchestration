"""세션 간 겹치는 쓰기 보류 (R375 개선 8 · 54차 검토 보강 · 2026-12-01) — PreToolUse/PostToolUse Edit·Write.

문제: 세션별 변경 파일 기록이 없어, 다른 세션이 고치고 아직 커밋하지 않은 파일에 이 세션이 덮어쓸 수 있었다
     (Writer=1 규칙을 사람이 기억해서 지키는 구조 · 2026-12-01 independent_verifier.py 다른 세션 미커밋 사례).
기록: .claude/state/session-writes.json — 파일 → {sid, ts, kind(reserve|write), transcript}
  · 모든 읽기-쓰기는 공통 잠금(.claude/state/session-writes.lock · proc_lock 커널 잠금 = 주인이 죽으면 OS 가 풂) 안에서 (동시 기록 손실 X)
pre : 잠금 안에서 판정 + 통과하면 이 세션 «예약» 기록 (두 세션이 동시에 pre 를 통과하지 못함)
      - 다른 세션의 예약이 SESSION_WRITE_RESERVE_SEC(기본 120초) 안이면 보류 (쓰기 실패로 post 가 안 와도 이 시간 뒤 자동 회수)
      - 다른 세션이 고친 파일이 아직 미커밋이면 보류 — 소유 세션이 살아 있는 동안은 시간이 지나도 풀지 않음
        (살아 있음 = 그 세션 대화 기록 파일이 SESSION_ALIVE_SEC(기본 7200초) 안에 갱신 · 기록 경로를 모르면 SESSION_WRITE_GUARD_SEC(기본 1800초) 기준)
      - 커밋돼 깨끗해지면 통과 · 명시적 인계 = `python session_write_guard.py release <경로>` (기록 삭제)
post: 잠금 안에서 «쓰기» 기록 (24시간 지난 기록은 버림)
한계(정직): Bash·PowerShell·외부 편집기 쓰기는 이 Hook 이 보지 못함 · git 판정 불가 = 통과(조용히 막지 않음) ·
      잠금을 2초 안에 못 잡으면 판정만 하고 예약 없이 진행(최선 노력 · 기록) · 손상된 ts 는 0 으로 보아 만료 처리.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    from _common import Result, bash_cat, grep_key_value_a
except ImportError:  # CLI(release) 로 직접 실행할 때
    Result = bash_cat = grep_key_value_a = None

_ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
_STORE = _ROOT / ".claude" / "state" / "session-writes.json"
_LOCK = _ROOT / ".claude" / "state" / "session-writes.lock"
_KEEP_SEC = 24 * 3600
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def _window() -> int:
    return _int_env("SESSION_WRITE_GUARD_SEC", 1800)


def _parse(raw: str) -> dict:
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def _sid(raw: str) -> str:
    return str(_parse(raw).get("session_id") or "")


def _key(fp: str) -> str:
    """경로 별칭·링크를 실제 경로로 풀어 같은 파일 = 같은 키 (54차 검토)."""
    try:
        real = os.path.realpath(os.path.abspath(fp))
        root = os.path.realpath(str(_ROOT))
        rel = os.path.relpath(real, root)
    except ValueError:
        rel = os.path.realpath(os.path.abspath(fp))
    rel = rel.replace("\\", "/")
    return rel.lower() if os.name == "nt" else rel


def _ts(rec) -> float:
    try:
        return float(rec.get("ts") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0                                     # 손상 ts = 아주 오래된 기록


def _load() -> dict:
    try:
        d = json.loads(_STORE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    now = time.time()
    d = {k: v for k, v in d.items() if isinstance(v, dict) and now - _ts(v) < _KEEP_SEC}
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STORE.with_name(_STORE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _STORE)
    except OSError:
        pass


class _Locked:
    """공통 잠금 (2초까지 재시도) — 못 잡으면 held=False 로 진행 (막지 않음)."""

    def __enter__(self):
        self.fd, self.held = None, False
        try:
            import proc_lock
        except Exception:  # noqa: BLE001
            return self
        deadline = time.time() + 2.0
        while True:
            state, fd = proc_lock.lock_state(_LOCK)
            if state == proc_lock.ACQUIRED:
                self.fd, self.held, self._pl = fd, True, proc_lock
                return self
            if state != proc_lock.BUSY or time.time() > deadline:
                return self
            time.sleep(0.02)

    def __exit__(self, *a):
        if self.held:
            self._pl.release(self.fd)
        return False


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


def _owner_alive(rec: dict, age: float) -> bool:
    """소유 세션이 아직 살아 있나 — 대화 기록 파일 갱신 시각 기준 · 기록 경로가 없으면 종전 시간 창."""
    tp = rec.get("transcript")
    if tp:
        try:
            return time.time() - os.path.getmtime(tp) <= _int_env("SESSION_ALIVE_SEC", 7200)
        except OSError:
            return False                               # 대화 기록 파일이 없어짐 = 끝난 세션
    return age <= _window()


def decide(store: dict, key: str, fp: str, sid: str, now: float):
    """판정만 (부작용 없음) → None(통과) 또는 보류 메시지."""
    rec = store.get(key)
    if not isinstance(rec, dict) or rec.get("sid") in ("", sid):
        return None
    age = now - _ts(rec)
    if rec.get("kind") == "reserve":
        if age <= _int_env("SESSION_WRITE_RESERVE_SEC", 120):
            return (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age)}초 전에 쓰기를 예약했습니다 (Writer=1). "
                    "그 쓰기가 끝난 뒤 다시 시도하세요.")
        return None                                    # 예약 만료 = 쓰기 실패·중단 회수
    if _dirty(fp) is not True:
        return None
    if not _owner_alive(rec, age):
        return None
    return (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age // 60)}분 전에 고친 미커밋 파일입니다 (Writer=1). "
            "그 세션이 커밋하거나 인계(session_write_guard.py release <경로>)한 뒤 수정하세요.")


def run_action(ctx, action):
    raw = ctx.raw
    inp = bash_cat(raw)
    fp = grep_key_value_a(inp, "file_path")
    sid = _sid(raw)
    if not fp or not sid:
        return None
    key = _key(fp)
    transcript = str(_parse(raw).get("transcript_path") or "")
    now = time.time()
    with _Locked() as lk:
        d = _load()
        if action == "post":
            d[key] = {"sid": sid, "ts": now, "kind": "write", "transcript": transcript}
            _save(d)
            return None
        msg = decide(d, key, fp, sid, now)
        if msg:
            return Result(2, "", msg)
        if lk.held:                                    # 통과 = 이 세션 예약 (잠금 안에서만 · 원자적)
            prev = d.get(key) if isinstance(d.get(key), dict) else {}
            if not (prev.get("sid") == sid and prev.get("kind") == "write"):
                d[key] = {"sid": sid, "ts": now, "kind": "reserve", "transcript": transcript}
                _save(d)
    return None


def release(path: str) -> bool:
    """명시적 인계 — 그 파일 기록 삭제."""
    with _Locked():
        d = _load()
        k = _key(path)
        if k in d:
            del d[k]
            _save(d)
            return True
    return False


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "release":
        print("인계 완료" if release(sys.argv[2]) else "기록 없음")
        sys.exit(0)
    print("사용: python session_write_guard.py release <경로>")
    sys.exit(2)
