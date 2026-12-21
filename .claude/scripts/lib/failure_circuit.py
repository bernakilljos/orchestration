"""failure_circuit.py — R375 791cb106: 프로세스 생성 실패의 분류 · 제한 재시도 · 회로 차단 · 지문당 요약 1회.

재사용 (새로 만들지 않음):
  - 지문 정규화 = self_healing.failure_signature (숫자·경로·16진수 제거) — 앞에 «범위|분류» 를 붙여 원인이 다르면 다른 지문
  - 이 모듈은 self_healing.failure_policy 가 못 보는 «생성 단계» 신호만 더한다: OSError.winerror · NTSTATUS 종료 코드
    (0xC0000142 DLL 초기화 실패 등) — failure_policy 는 오류 원문 패턴만 본다.
  - lib/backoff.py 는 할당량 복구용 10분~2시간 표라 훅·상태줄의 밀리초 재시도·분 단위 차단 대기에 맞지 않아 쓰지 않는다
    (format_duration 만 요약 문구에 재사용).

분류 (classify_spawn_failure):
  not_found · permission · environment · dll_init · resource_exhausted · timeout · other
  - 작은 종료 코드(2·5·8·13 …)는 프로그램 자신의 종료 코드라 숫자만으로 분류하지 않는다
    (tool-dispatch 에서 rc 2 = 정책 차단 · git rc 128 = 저장소 아님 등). 숫자 분류는 OSError.winerror 와 NTSTATUS 만.

회로 (FailureCircuit.try_bounded_retry):
  같은 지문 1회 = first_occurrence(요약 1줄) → max_retries 회까지 retry(요약 없음) → 넘으면 circuit_open(요약 1줄)
  → 대기(cooldown · 열릴 때마다 2배 · 상한 600초) 동안 is_open=True (호출자는 다시 띄우지 않음)
  → 대기 끝 = 반열림: is_open=False 라 호출자가 탐침 1회 → 실패 = 곧바로 다시 차단 (같은 원인이라 요약 없음)
  · 성공 = mark_success / clear_scope (차단된 적 있으면 회복 1줄)
  요약은 «새 지문» 과 «상태 변화(차단 시작·회복)» 때만 — 같은 원인 반복은 기록하지 않는다.

소유권: 이 모듈은 프로세스를 띄우거나 끝내지 않는다. 호출자가 자기가 띄운 프로세스만 다룬다.
하드 경로 없음: 상태 = <프로젝트>/.claude/state/failure-circuit.json · 요약 로그 = 호출자가 지정.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

# ── 분류 ─────────────────────────────────────────────────────────────
TRANSIENT = frozenset({"dll_init", "resource_exhausted", "timeout"})   # 잠깐 뒤 다시 하면 될 수 있는 것
# 프로세스 코드가 아예 실행되지 않은 실패 — 다시 띄워도 부작용이 겹치지 않는다 (훅 재실행 허용 범위)
NOT_STARTED = frozenset({"dll_init", "resource_exhausted"})

# NTSTATUS (프로세스 종료 코드로 돌아옴 · 부호 있는 값은 & 0xFFFFFFFF 로 맞춤)
_NTSTATUS = {
    0xC0000142: "dll_init",            # STATUS_DLL_INIT_FAILED (git.exe 0xc0000142 · 데스크톱 힙·커밋 부족 때 잦음)
    0xC0000017: "resource_exhausted",  # STATUS_NO_MEMORY
    0xC000012D: "resource_exhausted",  # STATUS_COMMITMENT_LIMIT
    0xC000009A: "resource_exhausted",  # STATUS_INSUFFICIENT_RESOURCES
    0xC0000135: "environment",         # STATUS_DLL_NOT_FOUND
    0xC0000139: "environment",         # STATUS_ENTRYPOINT_NOT_FOUND
    0xC0000022: "permission",          # STATUS_ACCESS_DENIED
}
# OSError.winerror (CreateProcess 단계 실패 · 프로세스가 생기지 않음)
_WINERROR = {
    2: "not_found", 3: "not_found",
    5: "permission", 1314: "permission", 740: "permission",       # 740 = 관리자 권한 필요
    8: "resource_exhausted", 14: "resource_exhausted", 1450: "resource_exhausted", 1455: "resource_exhausted",
    193: "environment", 216: "environment", 14001: "environment",  # 잘못된 실행 파일 · 나란히 실행 구성
}
_ERRNO = {2: "not_found", 13: "permission", 12: "resource_exhausted", 8: "environment"}   # ENOENT·EACCES·ENOMEM·ENOEXEC

_TEXT = [   # 순서 = 우선순위
    (re.compile(r"0xc0000142|dll_init_failed|dll initialization failed", re.I), "dll_init"),
    (re.compile(r"out of memory|\boom\b|commit(ment)? (limit|memory)|paging file|메모리 부족|페이징 파일|not enough memory", re.I),
     "resource_exhausted"),
    (re.compile(r"timeoutexpired|timed out|\btimeout\b", re.I), "timeout"),
    (re.compile(r"permission denied|access is denied|access denied|액세스가 거부", re.I), "permission"),
    (re.compile(r"command not found|filenotfounderror|no such file|not recognized as|찾을 수 없습니다", re.I), "not_found"),
]

_HINT = {
    "not_found": "실행 파일 없음", "permission": "권한 거부", "environment": "실행 환경(DLL·형식) 문제",
    "dll_init": "DLL 초기화 실패(0xC0000142)", "resource_exhausted": "메모리·커밋·핸들 부족",
    "timeout": "시간 초과", "other": "기타",
}


def _u32(rc: Optional[int]) -> Optional[int]:
    if rc is None:
        return None
    try:
        return int(rc) & 0xFFFFFFFF if int(rc) < 0 else int(rc)
    except (TypeError, ValueError):
        return None


def classify(returncode: Optional[int] = None, stderr: str = "", exc: Optional[BaseException] = None,
             exception_type: Optional[str] = None) -> Dict[str, Any]:
    """생성·실행 실패 → {class, returncode, hint, transient, not_started}."""
    cls = None
    if exc is not None:
        if exception_type is None:
            exception_type = type(exc).__name__
        if isinstance(exc, OSError):
            cls = _WINERROR.get(getattr(exc, "winerror", None) or -1) or _ERRNO.get(getattr(exc, "errno", None) or -1)
        if cls is None and type(exc).__name__ == "TimeoutExpired":
            cls = "timeout"
    rc = _u32(returncode)
    if cls is None and rc is not None and rc >= 0xC0000000:
        cls = _NTSTATUS.get(rc)
    if cls is None and rc == 127:   # 셸 관례: 명령 없음
        cls = "not_found"
    if cls is None:
        text = f"{stderr or ''} {exception_type or ''} {exc or ''}"
        cls = next((c for pat, c in _TEXT if pat.search(text)), "other")
    hint = _HINT[cls] if cls != "other" else ((stderr or str(exc or ""))[:100] or _HINT["other"])
    return {"class": cls, "returncode": returncode, "hint": hint,
            "transient": cls in TRANSIENT, "not_started": cls in NOT_STARTED}


# ── 권한 차단 분류 (R375 URGENT-SCHEDULED-RESUME-PERMISSION-20261217 · 관측 전용) ─────────────
# 계층 = 누가 막았나 · 상태 = 성공·일반 실패와 섞지 않는 별도 값. 판정·재시도·권한 변경은 여기서 하지 않는다.
# 이벤트 이름·입력 필드·reason 형식 근거 = Claude Code hooks 문서(2026-12-17 조회) PermissionDenied·PermissionRequest·Notification 절.
BLOCKED_PERMISSION = "BLOCKED_PERMISSION"   # provider(auto mode 분류기)가 거부 — 재시도·우회 대상 아님
BLOCKED_HOOK = "BLOCKED_HOOK"               # 우리 PreToolUse 훅이 차단 (rc 2)
PENDING_PERMISSION = "PENDING_PERMISSION"   # 승인 창이 떠 사용자 결정을 기다리는 중 (거부 아님)
LAYER_PROVIDER = "provider_classifier"
LAYER_SELF_HOOK = "self_hook"
LAYER_PROMPT = "permission_prompt"
LAYER_UNKNOWN = "unknown"
# 문서가 적은 reason 의 세 형식 (그 밖은 unknown — 거부 문구를 추측으로 늘리지 않는다)
_PERM_NO_VERDICT_PREFIX = "Auto mode could not evaluate this action"
_PERM_UNAVAILABLE = "Classifier unavailable"
_PERM_BRACKET = re.compile(r"^\s*\[([^\]\n]{1,120})\]")


def classify_permission(payload: Any) -> Dict[str, Any]:
    """공식 훅 입력(JSON dict) → {event, layer, status, reason_category, reason_label} · 대상이 아니면 status None.
    순수 함수 (파일·프로세스 X). PostToolUseFailure 는 여기 대상이 아니다 — 도구가 실행된 뒤의 실패라 classify() 가 맡는다
    (문서: 권한 거부는 PostToolUseFailure 를 일으키지 않는다)."""
    out = {"event": "", "layer": LAYER_UNKNOWN, "status": None, "reason_category": "unknown", "reason_label": ""}
    if not isinstance(payload, dict):
        return out
    ev = str(payload.get("hook_event_name") or "")
    out["event"] = ev[:40]
    if ev == "PermissionDenied":
        reason = payload.get("reason")
        reason = reason if isinstance(reason, str) else ""
        m = _PERM_BRACKET.match(reason)
        if m:
            cat, label = "classifier_policy", m.group(1).strip()
        elif reason.lstrip().startswith(_PERM_NO_VERDICT_PREFIX):
            cat, label = "classifier_no_verdict", ""
        elif _PERM_UNAVAILABLE in reason:
            cat, label = "classifier_unavailable", ""
        else:
            cat, label = "unknown", ""
        out.update(layer=LAYER_PROVIDER, status=BLOCKED_PERMISSION, reason_category=cat, reason_label=label)
    elif ev == "PermissionRequest":
        out.update(layer=LAYER_PROMPT, status=PENDING_PERMISSION, reason_category="prompt_shown")
    elif ev == "Notification" and payload.get("notification_type") == "permission_prompt":
        out.update(layer=LAYER_PROMPT, status=PENDING_PERMISSION, reason_category="prompt_waiting")
    return out


def fingerprint(scope: str, cls: str, text: str = "") -> str:
    """«범위|분류|정규화 첫 오류 줄» — 정규화는 self_healing.failure_signature 재사용."""
    try:
        from self_healing import failure_signature
    except Exception:  # noqa: BLE001 — 경로 밖에서 불릴 때 (lib 이 sys.path 에 없음)
        import importlib.util
        spec = importlib.util.spec_from_file_location("self_healing", Path(__file__).with_name("self_healing.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)   # type: ignore[union-attr]
        failure_signature = mod.failure_signature
    return f"{scope}|{cls}|{failure_signature(text or '')}"


# ── 회로 ─────────────────────────────────────────────────────────────
_MAX_ENTRIES = 200
LOCK_WAIT_S = 1.0      # 상태 잠금 대기 상한 (훅·상태줄 경로라 짧게 · 넘기면 기록 안 함 = unrecorded)
UNRECORDED = "unrecorded"
PROBE_LEASE_FACTOR = 10   # 살아 있는 탐침 소유자 보호 기간 = cooldown × 10 (최소 PROBE_LEASE_MIN_S) · 넘으면 멈춘 탐침으로 보고 넘겨받음
PROBE_LEASE_MIN_S = 600.0


def _pl():
    """proc_lock 정본 (OS 파일 잠금 · pid 생존·시작 시각) — 다른 모듈과 같은 이름으로 공유 (cli_sentinel._pl 와 같은 방식)."""
    import importlib.util
    import sys
    m = sys.modules.get("_kit_proc_lock")
    if m is None or not all(hasattr(m, a) for a in ("lock_state", "release", "pid_state", "proc_start")):
        spec = importlib.util.spec_from_file_location("_kit_proc_lock", Path(__file__).with_name("proc_lock.py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules["_kit_proc_lock"] = m
        spec.loader.exec_module(m)   # type: ignore[union-attr]
    return m


class FailureCircuit:
    """지문별 제한 재시도 + 회로 차단 (상태 = JSON 1개 · 원자 교체)."""

    def __init__(self, state_path: Path, now: Callable[[], float] = time.time):
        self.state_path = Path(state_path)
        self._now = now
        self.state: Dict[str, Any] = {}
        self._save_failed = False
        self._load()

    def _locked(self, fn: Callable[[], Any], default: Any = None) -> Any:
        """R375 791c 검토: 상태 갱신 = 프로세스 간 잠금 안에서 «다시 읽기 → 변경 → 원자 교체» 한 번에.
        종전 _load(생성 시)→_save(나중) 는 잠금이 없어 동시 프로세스의 갱신을 덮어썼다 (PID별 tmp+replace 는 교체만 원자).
        잠금 = proc_lock.lock_state (커널 잠금 · 주인이 죽으면 OS 가 풂) · LOCK_WAIT_S 안에 못 잡거나 판정 불가면 default (기록 안 함)."""
        pl = _pl()
        lp = self.state_path.with_name(self.state_path.name + ".lock")
        end = time.monotonic() + LOCK_WAIT_S
        while True:
            st, fd = pl.lock_state(lp)
            if st == pl.ACQUIRED:
                break
            if st != pl.BUSY or time.monotonic() >= end:
                return default
            time.sleep(0.005)
        try:
            # R375 791c 게이트 3282b9d4 실측: 잠금 밖 읽기(생성 시 _load · Defender 검사)가 파일을 열고 있으면 Windows 의
            # os.replace 가 PermissionError → 종전엔 조용히 삼키고 «기록됨» 응답 · 읽기 실패는 빈 상태로 덮어씀 = 유실
            # (CPU 부하 16 프로세스 4회 중 4회 200 기록 응답 · 실제 174~190) → 읽기·교체를 잠금 대기 상한 안에서 재시도 ·
            # 끝내 실패하면 default (unrecorded = 기록 안 함 · 거짓 «기록됨» 응답 X)
            if not self._load(strict=True):
                return default
            self._save_failed = False
            r = fn()
            return default if self._save_failed else r
        finally:
            pl.release(fd)

    def _load(self, strict: bool = False) -> bool:
        """상태 읽기 → True. 파일 없음·손상(JSON 오류) = 빈 상태. strict(잠금 안) = 일시 접근 오류는 LOCK_WAIT_S 안에서 재시도 ·
        끝내 못 읽으면 False (빈 상태로 덮어쓰지 않음)."""
        end = time.monotonic() + (LOCK_WAIT_S if strict else 0)
        while True:
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                self.state = data if isinstance(data, dict) else {}
                return True
            except FileNotFoundError:
                self.state = {}
                return True
            except ValueError:
                self.state = {}
                return True
            except OSError:
                if not strict:
                    self.state = {}
                    return True
                if time.monotonic() >= end:
                    return False
                time.sleep(0.01)

    def _save(self) -> None:
        if len(self.state) > _MAX_ENTRIES:   # 오래된 지문부터 버림 (무한 증가 방지)
            keep = sorted(self.state.items(), key=lambda kv: kv[1].get("last_at", 0), reverse=True)[:_MAX_ENTRIES]
            self.state = dict(keep)
        tmp = self.state_path.with_name(f"{self.state_path.name}.{os.getpid()}.tmp")
        end = time.monotonic() + LOCK_WAIT_S
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
            while True:
                try:
                    os.replace(tmp, self.state_path)
                    return
                except PermissionError:   # 다른 읽기 핸들(잠금 밖 읽기·백신 검사) — 잠시 뒤 재시도
                    if self.state_path.is_dir() or time.monotonic() >= end:   # R375 ef8dbc6f: 폴더 자리 = 확정 실패 · 재시도 X
                        raise
                    time.sleep(0.01)
        except OSError:   # 상태 저장 실패가 본 작업을 막지 않게 · 호출 결과는 unrecorded (_locked 가 default 로 바꿈)
            self._save_failed = True
            try:
                tmp.unlink()
            except OSError:
                pass

    # 회로 확인 (띄우기 전) — 상태를 바꾸지 않는다
    def is_open(self, fp: str, cooldown_s: float = 60.0) -> bool:
        e = self.state.get(fp) or {}
        if e.get("action") != "circuit_open":
            return False
        return self._now() - float(e.get("opened_at", 0)) < self._cooldown(e, cooldown_s)

    def open_scope(self, scope: str, cooldown_s: float = 60.0) -> Optional[str]:
        """범위(scope) 안에 차단 중인 지문이 있으면 그 지문 · 없으면 None."""
        pre = scope + "|"
        return next((fp for fp in self.state if fp.startswith(pre) and self.is_open(fp, cooldown_s)), None)

    @staticmethod
    def _cooldown(e: Dict[str, Any], base: float, cap: float = 600.0) -> float:
        opens = max(1, int(e.get("opens", 1)))
        return min(cap, base * (2 ** (opens - 1))) if base > 0 else 0.0

    def try_bounded_retry(self, fingerprint: str, max_retries: int = 2, cooldown_s: float = 60,
                          token: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """실패 1건 기록 → {action, count, should_emit_summary, time_since_last_summary}.
        action: first_occurrence · retry (재시도 허용) · circuit_open (다시 띄우지 말 것 · 대기 끝 뒤 실패면 재차단)
        · unrecorded (상태 잠금 실패 — 기록 안 함 · 호출자는 재시도하지 않음)."""
        return self._locked(lambda: self._record_failure(fingerprint, max_retries, cooldown_s, token),
                            {"action": UNRECORDED, "count": 0, "should_emit_summary": False, "time_since_last_summary": 0})

    def _record_failure(self, fingerprint: str, max_retries: int, cooldown_s: float,
                        token: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        now = self._now()
        e = self.state.get(fingerprint)
        if token and token.get("fp") == fingerprint and not e:
            # R375 fda036d1: 토큰 실행 도중 성공 정리로 기록이 사라짐 = 늦은 실패 → 새 기록을 만들지 않음 (ABA 재사용 방지)
            return {"action": "circuit_open", "count": 0, "should_emit_summary": False,
                    "time_since_last_summary": 0, "stale": True}
        if e and (e.get("probe") or token) and not self._token_may_touch(fingerprint, e, token):
            # R375 8397fe4c: 지금 탐침 세대가 아닌 실행(임대가 끝나 넘겨준 옛 탐침 · 같은 PID 옛 세대 · 다른 살아 있는 소유자)의
            #   늦은 실패 — 횟수만 세고 차단 시각·탐침 소유는 건드리지 않는다 (종전: 다른 소유자의 탐침을 지웠다)
            e["count"] = int(e.get("count", 0)) + 1
            e["last_at"] = now
            self._save()
            return {"action": "circuit_open", "count": e["count"], "should_emit_summary": False,
                    "time_since_last_summary": now - float(e.get("last_summary_at", now)), "stale": True}
        if not e:
            self.state[fingerprint] = {"class": "", "count": 1, "first_at": now, "last_at": now,
                                       "last_summary_at": now, "action": "first_occurrence", "opens": 0}
            self._save()
            return {"action": "first_occurrence", "count": 1, "should_emit_summary": True, "time_since_last_summary": 0}
        e["count"] = int(e.get("count", 0)) + 1
        e["last_at"] = now
        since = now - float(e.get("last_summary_at", now))
        act = e.get("action")
        if act == "circuit_open" and now - float(e.get("opened_at", 0)) < self._cooldown(e, cooldown_s):
            self._save()   # 차단 중 기록 (호출자가 is_open 을 안 본 경우) — 요약 없음
            return {"action": "circuit_open", "count": e["count"], "should_emit_summary": False,
                    "time_since_last_summary": since}
        # 대기가 끝난 뒤의 실패 = 반열림 탐침 실패 → 곧바로 다시 차단 (대기 2배 · 같은 원인이라 요약 없음)
        if act == "circuit_open" or e["count"] > max_retries + 1:
            first_open = int(e.get("opens", 0)) == 0
            e["action"] = "circuit_open"
            e["opened_at"] = now
            e.pop("probe", None)          # 탐침 실패 = 다시 차단 · 탐침 소유 해제
            e["opens"] = int(e.get("opens", 0)) + 1
            if first_open:
                e["last_summary_at"] = now
            self._save()
            return {"action": "circuit_open", "count": e["count"], "should_emit_summary": first_open,
                    "time_since_last_summary": 0 if first_open else since}
        e["action"] = "retry"
        self._save()
        return {"action": "retry", "count": e["count"], "should_emit_summary": False, "time_since_last_summary": since}

    def mark_success(self, fingerprint: str, token: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """성공 → 지문 상태 삭제 · 차단된 적이 있으면 그 기록을 돌려준다 (회복 1줄 용)."""
        def _do():
            e0 = self.state.get(fingerprint)
            if e0 and (e0.get("probe") or token) and not self._token_may_touch(fingerprint, e0, token):
                return None                                   # fencing: 다른 살아 있는 탐침 소유자의 상태를 지우지 않음
            e = self.state.pop(fingerprint, None)
            if e is not None:
                self._save()
            return e
        return self._locked(_do)

    def clear_scope(self, scope: str, token: Optional[Dict[str, Any]] = None) -> list:
        """범위의 모든 지문 성공 처리 → [(지문, 기록)] (차단된 적 있는 것만 회복 줄 대상)."""
        pre = scope + "|"

        def _do():
            # R375 리뷰 bd1da889 fencing: 다른 살아 있는 프로세스가 지금 탐침을 소유한 지문은 지우지 않는다
            #   (임대가 끝나 넘겨받은 새 탐침을 오래된 탐침의 성공 보고가 지우던 것 · 그 결과는 새 소유자가 기록)
            # R375 8397fe4c: 탐침 기록이 있는 지문은 그 탐침 세대의 토큰을 가진 실행만 (늦은 성공·같은 PID 옛 세대 X)
            keys = [k for k in self.state if k.startswith(pre)
                    and self._token_may_touch(k, self.state[k], token)]
            gone = [(fp, self.state.pop(fp)) for fp in keys]
            if gone:
                self._save()
            return gone
        return self._locked(_do, [])

    @staticmethod
    def _probe_owner_alive(pr) -> bool:
        """탐침 기록의 소유 프로세스가 살아 있나 (PID 재사용은 시작 시각으로 구분 · 시작 시각 조회 불가 = 살아 있는 것으로 · 보수)."""
        pl = _pl()
        try:
            pid = int(pr.get("pid"))
        except (TypeError, ValueError):
            return False
        if pl.pid_state(pid) == pl.DEAD:
            return False
        if not pr.get("start"):
            return True
        cur = pl.proc_start(pid)
        return cur is None or cur == pr.get("start")

    def _probe_owned_by_other(self, e) -> bool:
        pr = (e or {}).get("probe") or {}
        if not pr:
            return False
        if pr.get("pid") == os.getpid() and (not pr.get("start") or pr.get("start") == _pl().proc_start(os.getpid())):
            return False
        return self._probe_owner_alive(pr)

    def _token_may_touch(self, fp: str, e: Dict[str, Any], token: Optional[Dict[str, Any]]) -> bool:
        """탐침 기록 e 를 이 실행 결과로 바꿔도 되나 (R375 8397fe4c 세대 fencing).
        토큰(claim 때 받은 지문·세대)이 지금 탐침 세대와 같으면 허용 · 토큰이 다른 세대면 거부(늦은 결과) ·
        토큰 없이 온 결과는 탐침 소유자가 자기 PID(=옛 세대)거나 살아 있는 다른 프로세스면 거부 · 소유자가 끝났으면 허용."""
        pr = e.get("probe") or {}
        if not pr:
            # R375 fda036d1: 토큰 지문인데 탐침 기록이 없음 = 그 탐침은 이미 끝남(재차단·정리) → 늦은 결과 거부 · 다른 지문·토큰 없음은 종전대로
            return not (token and token.get("fp") == fp)
        if token:
            # R375 fda036d1 ABA: 성공 정리로 기록이 지워진 뒤 같은 지문이 다시 생기면 gen 이 1 부터 재사용됨 →
            #   실행마다 유일한 run ID 로 비교 (gen 은 관측용) · run 없는 옛 기록·토큰은 세대로만
            if token.get("fp") != fp or int(token.get("gen", -1)) != int(pr.get("gen", -2)):
                return False
            return (token.get("run") or None) == (pr.get("run") or None)
        if pr.get("pid") == os.getpid():
            return False
        return not self._probe_owner_alive(pr)

    def mark_class(self, fingerprint: str, failure_class: str) -> None:
        def _do():
            if fingerprint in self.state:
                self.state[fingerprint]["class"] = failure_class
                self._save()
        self._locked(_do)

    def claim_probe(self, scope: str, cooldown_s: float = 60.0) -> Optional[str]:
        return self.claim_probe_token(scope, cooldown_s)[0]

    def claim_probe_token(self, scope: str, cooldown_s: float = 60.0):
        """claim_probe 와 같고, 탐침을 소유하면 (None, {"fp","gen"}) — 결과 기록(note_success·note_failure)에 넘겨
        지금 세대인지 확인 (R375 8397fe4c) · 차단·탐침 중이면 (지문, None) · 탐침 대상 없음 (None, None)."""
        """띄우기 전 확인 + 반열림 탐침 소유권 (잠금 안에서 원자적으로).
        → 차단 중이거나 탐침이 진행 중인 지문 = 그 지문 (호출자는 띄우지 않음) · 아니면 None.
        대기가 끝난 차단 지문은 이 호출이 탐침을 «소유» 하고 None (동시 프로세스 중 1개만 탐침 · 791c 검토).

        R375 791c 재판정(217dfdfd) 반례 4건 보완:
        ① 같은 PID 재진입 — 종전엔 자기 PID 탐침을 무시하고 다시 None(두 번째 탐침) → 같은 PID 도 «탐침 중» 으로 본다
        ② 살아 있는 소유자 — 종전엔 cooldown 만 지나면 넘겨받아 중복 실행 → 살아 있으면 PROBE_LEASE_FACTOR×cooldown(최소 600초) 까지 유지
        ③ 시작 시각 조회 UNKNOWN — 종전엔 None ≠ 기록값 이라 «다른 프로세스» 로 보고 넘겨받음 → 판정 불가 = 살아 있는 것으로 (보수)
        ④ 잠금 실패 — 종전엔 생성 시점의 낡은(또는 빈) self.state 로 판정해 None(띄움) 가능 → 잠금 없이 파일을 다시 읽어
           그 범위에 차단 기록(대기 중·대기 끝 모두)이 있으면 차단 · 기록이 없을 때만 None
        탐침마다 세대 번호(gen)를 올려 남긴다 — 넘겨받은 기록과 원래 소유자를 구분 (증거·관측용)."""
        pre = scope + "|"
        pl = _pl()

        _alive = self._probe_owner_alive                           # ③ 조회 불가 = 살아 있는 것으로 (공용)

        def _do():
            now = self._now()
            for fp, e in self.state.items():
                if not fp.startswith(pre) or e.get("action") != "circuit_open":
                    continue
                if now - float(e.get("opened_at", 0)) < self._cooldown(e, cooldown_s):
                    return fp, None                                 # 대기 중
                pr = e.get("probe") or {}
                lease = max(PROBE_LEASE_FACTOR * max(cooldown_s, 1.0), PROBE_LEASE_MIN_S)
                if pr and now - float(pr.get("at", 0)) < lease and _alive(pr):
                    return fp, None                                 # ①② 탐침 진행 중 (같은 PID 포함)
                gen = int(pr.get("gen", 0) or 0) + 1 if pr else int(e.get("probe_gen", 0) or 0) + 1
                run = f"{time.time_ns():x}-{os.getpid()}-{uuid.uuid4().hex[:12]}"   # 실행마다 유일 (재사용 X · fda036d1)
                e["probe"] = {"pid": os.getpid(), "start": pl.proc_start(os.getpid()), "at": now, "gen": gen, "run": run}
                e["probe_gen"] = gen
                self._save()
                return None, {"fp": fp, "gen": gen, "run": run}     # 이 호출이 탐침
            return None, None
        sentinel = object()
        r = self._locked(_do, sentinel)
        if r is sentinel:                                           # ④ 잠금 실패 — 최신 파일로 보수 판정
            # R375 리뷰 bd1da889: 종전 _load(strict=False) 는 접근 오류(OSError)를 «파일 없음» 처럼 빈 상태로 바꿔 None(띄움)
            #   → 접근 실패와 확정된 파일 없음을 구분: 읽지 못하면 «판정 불가» 지문을 돌려 띄우지 않음 (보수)
            if not self._load(strict=True):
                return pre + "UNKNOWN", None
            return next((fp for fp, e in self.state.items()
                         if fp.startswith(pre) and e.get("action") == "circuit_open"), None), None
        return r

    def get_summary_line(self, fingerprint: str, failure_class: str, count: int) -> str:
        return f"[실패 회로] 지문={fingerprint[:80]} · 종류={failure_class} · 발생={count}회"

    # 하위 호환 (기존 시험·호출부)
    def classify_spawn_failure(self, returncode: Optional[int], stderr: str = "",
                               exception_type: Optional[str] = None) -> Dict[str, Any]:
        return classify(returncode, stderr, None, exception_type)


def state_path_for(root) -> Path:
    return Path(root) / ".claude" / "state" / "failure-circuit.json"


def get_circuit(cwd: Optional[Path] = None) -> FailureCircuit:
    root = Path(cwd or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    return FailureCircuit(state_path_for(root))


def append_log(log_path, line: str) -> None:
    """요약 1줄 append (실패는 무시 — 기록 실패가 본 작업을 막지 않게)."""
    try:
        p = Path(log_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {line}\n")
    except OSError:
        pass


def _fmt(sec: float) -> str:
    try:
        from backoff import format_duration
    except Exception:  # noqa: BLE001
        return f"{int(sec)}s"
    return format_duration(int(sec))


def note_failure(root, scope: str, info: Dict[str, Any], text: str = "", *, max_retries: int = 1,
                 retry_classes=TRANSIENT, cooldown_s: float = 60.0, now: Callable[[], float] = time.time,
                 token: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """실패 1건을 회로에 기록 → {fingerprint, action, count, retry(이번에 다시 띄워도 되나), summary(로그 1줄 | None)}.
    summary 는 새 지문·차단 시작 때만 (같은 원인 반복 = None)."""
    circ = FailureCircuit(state_path_for(root), now)
    fp = fingerprint(scope, info["class"], text)
    d = circ.try_bounded_retry(fp, max_retries=max_retries, cooldown_s=cooldown_s, token=token)
    if d["action"] == UNRECORDED:     # 상태 잠금 실패 — 기록·요약 없음 · 다시 띄우지 않음 (회로 우회 방지)
        return {"fingerprint": fp, "action": UNRECORDED, "count": 0, "summary": None, "retry": False}
    if d["action"] == "first_occurrence":
        circ.mark_class(fp, info["class"])
    line = None
    if d["should_emit_summary"]:
        if d["action"] == "circuit_open":
            wait = circ._cooldown(circ.state.get(fp, {}), cooldown_s)
            line = f"[실패 회로] 차단 시작 · {fp[:80]} · {d['count']}회 연속 · {_fmt(wait)} 동안 재시도·재실행 안 함"
        else:
            line = circ.get_summary_line(fp, info["class"], d["count"]) + f" · {info['hint']}"
    return {"fingerprint": fp, "action": d["action"], "count": d["count"], "summary": line,
            "retry": info["class"] in retry_classes and d["action"] in ("first_occurrence", "retry"),
            "stale": bool(d.get("stale"))}                   # 늦은 결과(탐침 세대 아님) 표시 · fda036d1


def _scope_clean(sp: Path, scope: str) -> bool:
    """R375 63df9e89: 상태 파일을 잠금 없이 1번 읽어 이 범위 지문이 하나도 없으면 True — 그때 claim·clear 는 결과가 «없음» 으로 같으므로
    잠금·재읽기(생성자 읽기 + 잠금 안 읽기 = 2회)를 건너뛴다 (상태줄 렌더 1회에 같은 파일 4회 읽던 것 → 2회).
    못 읽음·손상·범위 지문 있음 = False (종전 경로 그대로 · 잠금 안에서 판정)."""
    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    pre = scope + "|"
    return not any(str(k).startswith(pre) for k in data)


def note_success(root, scope: str, now: Callable[[], float] = time.time, token: Optional[Dict[str, Any]] = None) -> list:
    """성공 → 범위의 지문 정리 · 차단된 적 있던 지문만 회복 줄 반환. 상태 파일이 없으면 아무것도 안 함 (성공 경로 비용 = stat 1회)."""
    sp = state_path_for(root)
    if not sp.exists():
        return []
    if token is None and _scope_clean(sp, scope):   # 범위 지문 없음 = 지울 것 없음 (탐침 토큰 있으면 종전 경로)
        return []
    return [f"[실패 회로] 회복 · {fp[:80]} · 누적 {e.get('count')}회"
            for fp, e in FailureCircuit(sp, now).clear_scope(scope, token) if int(e.get("opens", 0)) > 0]


def open_fingerprint(root, scope: str, cooldown_s: float = 60.0, now: Callable[[], float] = time.time) -> Optional[str]:
    """범위가 차단 중(또는 다른 프로세스가 반열림 탐침 중)이면 그 지문 · 아니면 None (이 프로세스가 탐침을 소유할 수 있음).
    상태 파일이 없으면 stat 1회."""
    sp = state_path_for(root)
    if not sp.exists():
        return None
    return FailureCircuit(sp, now).claim_probe(scope, cooldown_s)


def open_probe(root, scope: str, cooldown_s: float = 60.0, now: Callable[[], float] = time.time):
    """open_fingerprint + 탐침 토큰 → (차단 지문 | None, 토큰 | None) (R375 8397fe4c · guarded_run 이 결과 기록에 전달)."""
    sp = state_path_for(root)
    if not sp.exists():
        return None, None
    if _scope_clean(sp, scope):                      # 범위 지문 없음 = 차단·탐침 대상 없음 (잠금·재읽기 X)
        return None, None
    return FailureCircuit(sp, now).claim_probe_token(scope, cooldown_s)


def guarded_run(scope: str, spawn: Callable[[], Any], *, root, log_path, max_retries: int = 1,
                retry_classes=TRANSIENT, backoff_s: float = 0.1, cooldown_s: float = 60.0,
                sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.time):
    """spawn() (subprocess.run 결과 · returncode 0 = 성공) 을 회로 안에서 실행 → (결과 | None, 정보).

    - 상태 파일이 없으면 = 성공 경로: spawn 1회 그대로 · 결과 그대로 (상태 읽기·쓰기 0 · stat 만)
    - 실패: 분류 → retry_classes 이고 회로가 닫혀 있으면 backoff_s 부터 2배씩 최대 max_retries 회 재시도
    - 같은 지문이 max_retries 넘게 이어지면 회로 열림 → 대기 동안 spawn 하지 않고 (None, {"skipped": 지문})
    - 요약은 새 지문·차단 시작·회복 때만 log_path 에 1줄
    - rc≠0 정상 결과(예: 저장소 아님 rc 128)도 결과는 그대로 돌려주고 회로에만 센다 (호출부 판정 불변)."""
    fp_open, tok = open_probe(root, scope, cooldown_s, now)
    if fp_open:
        return None, {"skipped": fp_open}
    attempt, delay = 0, backoff_s
    while True:
        try:
            r, exc = spawn(), None
        except OSError as ex:   # 생성 단계 실패 (WinError 2·5·1455 …)
            r, exc = None, ex
        except Exception as ex:  # noqa: BLE001 — subprocess.TimeoutExpired (run 이 자기 자식을 이미 종료)
            if type(ex).__name__ != "TimeoutExpired":
                raise
            r, exc = None, ex
        if exc is None and getattr(r, "returncode", 1) == 0:
            for ln in note_success(root, scope, now, token=tok):
                append_log(log_path, ln)
            return r, {"ok": True, "attempts": attempt + 1}
        text = getattr(r, "stderr", "") or str(exc or "")
        info = classify(getattr(r, "returncode", None), text if isinstance(text, str) else "", exc)
        d = note_failure(root, scope, info, text if isinstance(text, str) else "", max_retries=max_retries,
                         retry_classes=retry_classes, cooldown_s=cooldown_s, now=now, token=tok)
        if d["summary"]:
            append_log(log_path, d["summary"])
        if d["retry"] and attempt < max_retries:
            attempt += 1
            sleep(delay)
            delay *= 2
            continue
        return r, {**info, **d, "attempts": attempt + 1}
