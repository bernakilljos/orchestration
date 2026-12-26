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
한계(정직): Bash·PowerShell·외부 편집기 쓰기는 이 Hook 이 보지 못함 · git 판정 불가 = 소유 세션이 살아 있으면 pre 보류(81차 · 끝난 세션·post 는 통과·기록) ·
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


def _child_creationflags() -> int:
    """R791 Q01: 자식 창 숨김 정본(_common.child_creationflags) — 콘솔 있으면 0(물려받음) · 없으면 CREATE_NO_WINDOW · 헬퍼 실패 = 숨김."""
    try:
        from _common import child_creationflags
        return child_creationflags(1)
    except Exception:  # noqa: BLE001
        return 0x08000000 if os.name == "nt" else 0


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


def _save(d: dict) -> bool:
    """저장 성공 여부 반환 (55차 검토: 실패를 삼켜 예약 성공 여부를 알 수 없던 것).
    24시간 정리: 오래된 기록이라도 소유 세션이 살아 있으면(대화 기록 갱신) 남긴다 (살아 있는 미커밋 소유 기록 삭제 X)."""
    now = time.time()
    keep = {}
    for k, v in d.items():
        if not isinstance(v, dict):
            continue
        if now - _ts(v) < _KEEP_SEC or (v.get("transcript") and _owner_alive(v, now - _ts(v))):
            keep[k] = v
    try:
        _STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _STORE.with_name(_STORE.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _STORE)
        return True
    except OSError:
        return False


def _diag(event: str, **kw) -> None:
    """진단 기록 (append-only · 공유 원장이 아님) — 잠금 실패·저장 실패·늦은 post 충돌."""
    try:
        p = _ROOT / ".claude" / "logs" / "session-write-guard.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "event": event, **kw}, ensure_ascii=False) + "\n")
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
                           creationflags=_child_creationflags(),
                           encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return _dirty_other(fp)
    return bool(r.stdout.strip())


def _dirty_other(fp: str):
    """git 이 아닌 곳 (R375 환경 묶음 · 종전 = 판정 불가로 통과 → 다른 세션이 고친 파일 보호가 없었다).
    SVN = 그 파일 상태 · 형상관리 없음 = 커밋이 없으니 다른 세션이 쓴 것은 늘 미커밋 · 확인 실패 = None."""
    import importlib.util as ilu
    try:
        spec = ilu.spec_from_file_location("_swg_vcs", str(Path(__file__).resolve().parents[2] / "scripts" / "lib" / "vcs_capability.py"))
        vc = ilu.module_from_spec(spec)
        spec.loader.exec_module(vc)
        # 81차 설계 검증 D5: svn 은 10초→30초 재시도라 디스패치 상한(5+3초)을 넘겨 결과가 버려졌다(판정 없이 통과)
        #   → 이 훅 안에서만 형상관리 조회 전체에 시간 예산 (모듈은 호출마다 새로 적재되므로 다른 사용처에 영향 없음)
        end = time.monotonic() + float(os.environ.get("SESSION_WRITE_VCS_SEC") or 4)
        orig = vc._run

        def _bounded(args, cwd, timeout=None, meta=None):
            left = end - time.monotonic()
            return orig(args, cwd, timeout=left / 4, meta=meta) if left > 0.2 else None   # _run 은 t + 3t 까지 기다림
        vc._run = _bounded
        if vc.detect(_ROOT)["kind"] == "none":
            return True
        r = vc.changes(_ROOT, files=[fp])
        return bool(r["files"]) if r["known"] else None
    except Exception:  # noqa: BLE001
        return None


def _owner_alive(rec: dict, age: float) -> bool:
    """소유 세션이 아직 살아 있나 — 대화 기록 파일 갱신 시각 기준 · 기록 경로가 없으면 종전 시간 창."""
    tp = rec.get("transcript")
    if tp:
        try:
            return time.time() - os.path.getmtime(tp) <= _int_env("SESSION_ALIVE_SEC", 7200)
        except OSError:
            return False                               # 대화 기록 파일이 없어짐 = 끝난 세션
    return age <= _window()


def _other_live_session(store: dict, sid: str, now: float) -> bool:
    """61차 P0: 원장에 다른 세션의 살아 있는 기록이 있나 (동시 세션 = 예약 없이 쓰면 충돌 위험) — 판정만."""
    for v in store.values():
        if isinstance(v, dict) and v.get("sid") not in (None, "", sid) and _owner_alive(v, now - _ts(v)):
            return True
    return False


def _other_active_transcript(transcript: str, now: float) -> bool:
    """12-17 M02-11 (독립 판정 5ec74d3b): 기록이 비었거나 낡으면 실제로 일하는 다른 세션을 못 봐 두 세션이 함께 통과했다 →
    같은 프로젝트 대화 기록 폴더에서 예약 시간(기본 120초) 안에 갱신된 다른 세션 파일이 있나. 예약을 못 했을 때만 부른다.
    창을 짧게 둔 이유 = 이미 닫은 세션 때문에 혼자 쓰는 사용자를 막지 않기 위해 · 폴더를 못 읽으면 종전대로 원장 기록만으로 판정."""
    if not transcript:
        return False
    me = os.path.normcase(os.path.abspath(transcript))
    try:
        with os.scandir(os.path.dirname(me)) as it:
            return any(e.name.endswith(".jsonl") and os.path.normcase(e.path) != me
                       and now - e.stat().st_mtime <= _int_env("SESSION_WRITE_RESERVE_SEC", 120) for e in it)
    except OSError:
        return False


_HOLD_MSG = ("[세션 쓰기 보호] {fp} — 다른 세션이 동시에 작업 중인데 쓰기 예약을 {why}. 충돌을 막기 위해 이번 쓰기를 보류합니다 "
             "(잠시 뒤 같은 작업을 다시 시도하세요 · 진단: logs/session-write-guard.jsonl).")


def decide(store: dict, key: str, fp: str, sid: str, now: float, unknown_holds: bool = True):
    """판정만 (부작용 없음) → None(통과) 또는 보류 메시지.
    unknown_holds: 미커밋 판정 불가일 때 보류할지 (pre = True · post = False — 이미 일어난 쓰기는 기록한다)."""
    rec = store.get(key)
    if not isinstance(rec, dict) or rec.get("sid") in ("", sid):
        return None
    age = now - _ts(rec)
    if rec.get("kind") == "reserve":
        if age <= _int_env("SESSION_WRITE_RESERVE_SEC", 120):
            return (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age)}초 전에 쓰기를 예약했습니다 (Writer=1). "
                    "그 쓰기가 끝난 뒤 다시 시도하세요.")
        return None                                    # 예약 만료 = 쓰기 실패·중단 회수
    # 81차 영역3: 부하로 git 조회가 실패·시간 초과 = 종전엔 판정 불가로 통과해 보호가 꺼졌다 (실패 시 열림)
    #   재시도는 하지 않는다 — 81차 설계 검증 D1·D3: 5초×2 가 디스패치 상한(5+3초)과 잠금 대기(2초)를 넘김
    dirty = _dirty(fp)
    if dirty is False or (dirty is None and not unknown_holds):
        return None
    if not _owner_alive(rec, age):
        return None
    if dirty is None:
        return (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age // 60)}분 전에 고친 파일인데 "
                "미커밋 여부를 판정하지 못했습니다 (git 조회 실패·시간 초과). 충돌을 막기 위해 이번 쓰기를 보류합니다 — 잠시 뒤 다시 시도하세요.")
    return (f"[세션 쓰기 보호] {fp} — 다른 세션({str(rec.get('sid'))[:8]})이 {int(age // 60)}분 전에 고친 미커밋 파일입니다 (Writer=1). "
            "그 세션이 커밋하거나 인계(session_write_guard.py release <경로>)한 뒤 수정하세요.")


def run_action(ctx, action):
    raw = ctx.raw
    inp = bash_cat(raw)
    fp = grep_key_value_a(inp, "file_path")
    sid = _sid(raw)
    if not fp:
        return None
    transcript = str(_parse(raw).get("transcript_path") or "")
    if action == "pre":
        # 12-24 감사 #2 (보안): 세션 기록 = 승인 근거 → 도구로 쓰기 금지 (판정 정본 _common.is_session_transcript_path)
        try:
            from _common import is_session_transcript_path
            hit = is_session_transcript_path(fp, transcript)
        except Exception:  # noqa: BLE001 — 판정 실패 = 경로 모양만으로 보수 판정 (fail closed)
            low = fp.replace("\\", "/").lower()
            hit = "/projects/" in low and low.endswith(".jsonl") and "/.claude" in low
        if hit:
            return Result(2, "", "[세션 기록 보호] %s — Claude Code 세션 기록(승인 근거)은 도구로 고치거나 덧붙일 수 없습니다" % fp)
        # 12-24 위임 모드 보완: 승인어 해시 파일 = 위임 모드 열쇠 (판정 정본 _common.is_approval_secret_path)
        try:
            from _common import is_approval_secret_path
            sec = is_approval_secret_path(fp)
        except Exception:  # noqa: BLE001 — 판정 실패 = 이름 모양만으로 보수 판정 (fail closed)
            sec = "approval-word.sha256" in fp.lower()
        if sec:
            return Result(2, "", "[승인어 보호] %s — 승인어 해시 파일은 사용자만 바꿉니다 (`!` 로 user_approval.py set-word)" % fp)
    if not sid:
        return None
    key = _key(fp)
    now = time.time()
    with _Locked() as lk:
        d = _load()
        if action == "post":
            if not lk.held:                              # 55차: 잠금 없이 공유 원장 변경 X (진단만)
                _diag("post-lock-failed", key=key, sid=sid[:8])
                return None
            cur = d.get(key) if isinstance(d.get(key), dict) else {}
            # 55차: 예약 만료 뒤 늦게 온 post 가 다른 세션의 살아 있는 기록을 덮지 않음 → 충돌 진단 기록 (쓰기 자체는 이미 일어남)
            if cur.get("sid") not in (None, "", sid) and decide(d, key, fp, sid, now, unknown_holds=False):
                _diag("late-post-conflict", key=key, sid=sid[:8], owner=str(cur.get("sid"))[:8], owner_kind=cur.get("kind"))
                return None
            d[key] = {"sid": sid, "ts": now, "kind": "write", "transcript": transcript}
            if not _save(d):
                _diag("post-save-failed", key=key, sid=sid[:8])
            return None
        msg = decide(d, key, fp, sid, now)              # 판정은 잠금 실패여도 읽기로 수행 (충돌이 보이면 보류)
        if msg:
            return Result(2, "", msg)
        # 61차 P0: 예약 불가 = 동시 세션이 살아 있으면 보류(재시도) · 이 세션뿐이면 통과 + 진단 (단일 사용자 오차단 X)
        multi = _other_live_session(d, sid, now)
        if not lk.held:
            multi = multi or _other_active_transcript(transcript, now)
            _diag("pre-lock-failed-no-reservation", key=key, sid=sid[:8], held=bool(multi))
            return Result(2, "", _HOLD_MSG.format(fp=fp, why="잡지 못했습니다(잠금 실패)")) if multi else None
        prev = d.get(key) if isinstance(d.get(key), dict) else {}
        if not (prev.get("sid") == sid and prev.get("kind") == "write"):
            d[key] = {"sid": sid, "ts": now, "kind": "reserve", "transcript": transcript}
            if not _save(d):
                multi = multi or _other_active_transcript(transcript, now)
                _diag("pre-reserve-save-failed", key=key, sid=sid[:8], held=bool(multi))
                if multi:
                    return Result(2, "", _HOLD_MSG.format(fp=fp, why="저장하지 못했습니다(저장 실패)"))
    return None


def release(path: str) -> bool:
    """명시적 인계 — 그 파일 기록 삭제 (55차: 잠금을 잡았을 때만 · 못 잡으면 아무것도 바꾸지 않고 False)."""
    with _Locked() as lk:
        if not lk.held:
            _diag("release-lock-failed", key=_key(path))
            return False
        d = _load()
        k = _key(path)
        if k in d:
            del d[k]
            return _save(d)
    return False


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "release":
        print("인계 완료" if release(sys.argv[2]) else "인계 안 됨 (기록 없음 · 잠금 실패 · 저장 실패 — logs/session-write-guard.jsonl)")
        sys.exit(0)
    print("사용: python session_write_guard.py release <경로>")
    sys.exit(2)
