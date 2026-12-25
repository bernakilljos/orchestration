#!/usr/bin/env python3
"""
Lightweight OpenTelemetry-inspired tracing without external dependencies.

Pure Python implementation for:
- Trace ID generation and propagation
- Span tracking (start/end timing)
- Context correlation across function calls
- Integration with structured_logger

Usage:
    from lib.trace import Tracer, get_trace_id, set_trace_id

    tracer = Tracer(__name__)
    with tracer.span("operation_name"):
        # Code to trace
        pass

    # Or manual tracing
    set_trace_id("custom-trace-id")
    tracer.span_start("my_span")
    # ... do work ...
    tracer.span_end("my_span")
"""

import time
import json
from pathlib import Path
from typing import Dict, Optional, Any
from datetime import datetime
import threading
from contextlib import contextmanager

_SL = None


def _structured_logger():
    """R293 structured_logger(logging 포함 ~24ms) 는 Tracer·trace_id 함수를 실제로 쓸 때만 불러온다.
    상태줄은 get_current·events 만 쓰는데 렌더마다 logging 까지 불러왔다 · 공개 이름·동작은 그대로."""
    global _SL
    if _SL is None:
        try:
            from . import structured_logger as _m
        except ImportError:   # 명령줄 직접 실행 (python lib/trace.py show …) · 훅의 파일 로드
            import importlib.util as _ilu
            _sl_spec = _ilu.spec_from_file_location("_trace_structured_logger", str(Path(__file__).with_name("structured_logger.py")))
            _m = _ilu.module_from_spec(_sl_spec)
            _sl_spec.loader.exec_module(_m)
        _SL = _m
    return _SL


def get_trace_id(*a, **k):
    return _structured_logger().get_trace_id(*a, **k)


def set_trace_id(*a, **k):
    return _structured_logger().set_trace_id(*a, **k)


def new_trace_id(*a, **k):
    return _structured_logger().new_trace_id(*a, **k)


def get_logger(*a, **k):
    return _structured_logger().get_logger(*a, **k)

class Span:
    """Represents a single span (unit of work)."""

    def __init__(self, trace_id: str, span_id: str, name: str, start_time: float):
        self.trace_id = trace_id
        self.span_id = span_id
        self.name = name
        self.start_time = start_time
        self.end_time: Optional[float] = None
        self.attributes: Dict[str, Any] = {}
        self.status = "UNSET"  # UNSET, OK, ERROR
        self.error: Optional[str] = None

    def set_attribute(self, key: str, value: Any):
        """Set a span attribute."""
        self.attributes[key] = value

    def set_status(self, status: str, error: Optional[str] = None):
        """Set span status (OK, ERROR)."""
        self.status = status
        if error:
            self.error = error

    def end(self):
        """Mark span as ended."""
        self.end_time = time.time()

    @property
    def duration_ms(self) -> Optional[float]:
        """Get span duration in milliseconds."""
        if self.end_time is None:
            return None
        return (self.end_time - self.start_time) * 1000

    def to_dict(self) -> Dict[str, Any]:
        """Convert span to dict (for JSON export)."""
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "name": self.name,
            "start_time": datetime.fromtimestamp(self.start_time).isoformat() + "Z",
            "end_time": datetime.fromtimestamp(self.end_time).isoformat() + "Z" if self.end_time else None,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error": self.error,
            "attributes": self.attributes,
        }

class Tracer:
    """Tracer for creating and managing spans."""

    def __init__(self, name: str):
        self.name = name
        self.logger = get_logger(name)
        self.spans: Dict[str, Span] = {}
        self.trace_id = new_trace_id()
        set_trace_id(self.trace_id)

    def set_trace_id(self, trace_id: str):
        """Set custom trace ID."""
        self.trace_id = trace_id
        set_trace_id(trace_id)

    def span_start(self, name: str, **attributes) -> str:
        """
        Start a new span.

        Args:
            name: Span name
            **attributes: Initial span attributes

        Returns:
            span_id
        """
        span_id = f"{len(self.spans):04d}"
        span = Span(self.trace_id, span_id, name, time.time())

        for key, value in attributes.items():
            span.set_attribute(key, value)

        self.spans[span_id] = span
        self.logger.debug(
            f"Span start: {name}",
            span_id=span_id,
            trace_id=self.trace_id
        )
        return span_id

    def span_end(self, span_id: str, status: str = "OK", error: Optional[str] = None):
        """
        End a span.

        Args:
            span_id: Span ID (returned by span_start)
            status: 'OK' or 'ERROR'
            error: Error message (if status=ERROR)
        """
        if span_id not in self.spans:
            self.logger.warning(f"Span not found: {span_id}")
            return

        span = self.spans[span_id]
        span.end()
        span.set_status(status, error)

        self.logger.debug(
            f"Span end: {span.name}",
            span_id=span_id,
            trace_id=self.trace_id,
            duration_ms=span.duration_ms,
            status=status
        )

    @contextmanager
    def span(self, name: str, **attributes):
        """
        Context manager for span creation.

        Usage:
            with tracer.span("my_operation", user_id=42):
                # Code here
                pass
        """
        span_id = self.span_start(name, **attributes)
        try:
            yield span_id
            self.span_end(span_id, status="OK")
        except (OSError, IOError, ValueError, KeyError, TypeError, json.JSONDecodeError, AttributeError, FileNotFoundError) as e:
            self.span_end(span_id, status="ERROR", error=str(e))
            raise

    def set_span_attribute(self, span_id: str, key: str, value: Any):
        """Set an attribute on a span."""
        if span_id not in self.spans:
            return
        self.spans[span_id].set_attribute(key, value)

    def export_spans(self) -> str:
        """Export all spans as JSON."""
        spans = [span.to_dict() for span in self.spans.values()]
        return json.dumps(
            {
                "trace_id": self.trace_id,
                "name": self.name,
                "span_count": len(spans),
                "spans": spans,
            },
            indent=2,
            default=str
        )

    def save_spans(self, filename: Optional[str] = None):
        """Save spans to a JSON file."""
        if filename is None:
            log_dir = Path(__file__).parent.parent / "logs"
            log_dir.mkdir(exist_ok=True)
            filename = log_dir / f"traces-{self.trace_id}.json"

        with open(filename, 'w', encoding='utf-8') as f:
            f.write(self.export_spans())

        self.logger.info(f"Traces exported", file=str(filename), span_count=len(self.spans))

# ─────────────────────────────────────────────────────────────────────────────
# 2026-11-11 §78 요청 단위 추적 — 요청 접수부터 단계·시도(실패→대체→성공)·시간·근거를 같은 추적번호로 기록
#   추적번호 = Ledger 등록 때 만드는 event_id (R 번호는 별칭 · clear 시 재사용되므로 정본 아님)
#   정본 저장 = orca.db trace_events (표가 있을 때만) · 없으면 logs/trace-events.jsonl (운영 DB 스키마 변경은 별도 승인)
#   기록 실패는 본 작업을 멈추지 않는다 (fail-safe) · 문자열은 redact.mask 로 가림
# ─────────────────────────────────────────────────────────────────────────────
import os as _os
import sqlite3 as _sqlite3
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

_KIT_ROOT = Path(__file__).resolve().parents[3]
TRACE_SCHEMA = """CREATE TABLE IF NOT EXISTS trace_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT NOT NULL, ts REAL NOT NULL, kind TEXT NOT NULL,
  step TEXT, status TEXT, attempt INTEGER, duration_ms REAL, error TEXT, evidence TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_trace_events_tid ON trace_events(trace_id, ts);"""
_STATUSES = {"start", "success", "fail", "retry", "fallback", "reuse", "blocked", "partial", "unknown", "info",
             "blocked_permission", "pending_permission"}   # 12-17: provider 권한 거부·승인 대기 = 성공·일반 실패·자체 훅 차단과 분리


def _root() -> Path:
    return Path(_os.environ.get("CLAUDE_PROJECT_DIR") or _KIT_ROOT)


def _test_writes_operational(base: Optional[Path] = None) -> bool:
    """12-23 실측: 시험(test_hook_resource_r375 20건)이 운영 trace-events.jsonl 에 «blocked» 7건을 남김 — 12월 tool blocked 874건 중
    348건이 시험 입력(«git commit -m x»). 원인 = 시험 맥락에서 운영 DB 쓰기가 막히면(gate117 state_db fail closed) emit 이
    운영 logs/ jsonl 로 우회. 판정은 state_db 와 같은 명시 컨텍스트(ORCH_RUN_CONTEXT=test + ORCH_PROTECTED_STATE_DB) ·
    대상 kit 의 state DB 가 보호 대상과 같을 때만 참 (임시 프로젝트로 돌리는 시험은 그대로 기록)."""
    if _os.environ.get("ORCH_RUN_CONTEXT", "").strip().lower() != "test":
        return False
    prot = _os.environ.get("ORCH_PROTECTED_STATE_DB", "").strip()
    if not prot:
        return False
    try:
        db = _orch_names.state_db_path(Path(base) if base else _root())
        canon = lambda x: _os.path.normcase(_os.path.realpath(str(x)))
        return canon(db) == canon(prot)
    except Exception:  # noqa: BLE001 — 판정 불가 = 운영 보호 쪽 (쓰지 않음)
        return True


def _mask(text):
    if text is None:
        return None
    try:
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("_trace_redact", str(Path(__file__).with_name("redact.py")))
        m = ilu.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m.mask(str(text))
    except Exception:  # noqa: BLE001 — 가림 실패 = 원문 대신 버림 (원문 저장 금지)
        return "[가림 실패로 생략]"


def set_current(trace_id: str, rid: str = "", desc: str = "") -> None:
    if _test_writes_operational():
        return
    try:
        p = _root() / ".claude" / "state" / "current-trace.json"
        p.write_text(json.dumps({"trace_id": trace_id, "rid": rid, "desc": _mask(desc or "")[:160],
                                 "started_at": time.time()}, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def get_current() -> Optional[Dict[str, Any]]:
    try:
        d = json.loads((_root() / ".claude" / "state" / "current-trace.json").read_text(encoding="utf-8"))
        return d if d.get("trace_id") else None
    except Exception:  # noqa: BLE001
        return None


def _db_has_table(db: Path) -> bool:
    if not db.is_file():
        return False
    try:
        c = _sqlite3.connect(str(db), timeout=1)
        try:
            return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='trace_events'").fetchone())
        finally:
            c.close()
    except Exception:  # noqa: BLE001
        return False


def emit(kind: str, step: str = "", status: str = "info", trace_id: Optional[str] = None, attempt: Optional[int] = None,
         duration_ms: Optional[float] = None, error: Optional[str] = None, evidence: Optional[str] = None,
         detail: Any = None) -> str:
    """이벤트 1건 기록 · 돌려주는 값 = 'db' | 'jsonl' | 'none' (기록 실패해도 예외 X).
    추적번호가 없으면 현재 요청(current-trace.json) · 그것도 없으면 'none' (꾸며 넣지 않음)."""
    tid = trace_id or (get_current() or {}).get("trace_id")
    if not tid:
        return "none"
    if _test_writes_operational():
        return "none"   # 시험 맥락 → 운영 DB·운영 jsonl 어디에도 쓰지 않음 (우회 기록 X)
    st = status if status in _STATUSES else "unknown"
    row = {"trace_id": tid, "ts": time.time(), "kind": kind, "step": _mask(step)[:200] if step else None, "status": st,
           "attempt": attempt, "duration_ms": round(duration_ms, 1) if isinstance(duration_ms, (int, float)) else None,
           "error": _mask(error)[:1000] if error else None, "evidence": _mask(evidence)[:300] if evidence else None,
           "detail": _mask(json.dumps(detail, ensure_ascii=False, default=str))[:2000] if detail is not None else None}
    db = _orch_names.state_db_path(_root())
    if _db_has_table(db):
        try:
            c = _sqlite3.connect(str(db), timeout=2)
            try:
                c.execute("INSERT INTO trace_events(trace_id,ts,kind,step,status,attempt,duration_ms,error,evidence,detail)"
                          " VALUES(:trace_id,:ts,:kind,:step,:status,:attempt,:duration_ms,:error,:evidence,:detail)", row)
                c.commit()
                return "db"
            finally:
                c.close()
        except Exception:  # noqa: BLE001 — DB 잠김·손상 → 파일로 (유실 방지)
            pass
    try:
        p = _root() / ".claude" / "logs" / "trace-events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return "jsonl"
    except Exception:  # noqa: BLE001
        return "none"


# ── 권한 차단 관측 기록 (R375 URGENT-SCHEDULED-RESUME-PERMISSION-20261217) ─────────────────────
# 요청 추적번호가 없어도 남는 append 기록 (emit 은 추적번호가 없으면 'none') · 새 DB·상주 프로세스 없음.
# 기록만 한다 — 판정·재시도·권한 변경 없음. 도구 입력 원문은 저장하지 않고 지문(sha256 앞 16자)과 키 이름만.
PERMISSION_LOG_REL = (".claude", "logs", "permission-blocks.jsonl")
PERMISSION_SEEN_REL = (".claude", "state", "permission-blocks.d")
PERMISSION_DEDUP_SEC = 24 * 3600.0     # 같은 사건 표식 유효 기간 (승인 요청 만료 24시간과 같은 값) · 지나면 새 사건으로 다시 알림
PERMISSION_LOG_MAX_BYTES = 5 * 1024 * 1024
_PERM_TRACE_STATUS = {"BLOCKED_PERMISSION": "blocked_permission", "PENDING_PERMISSION": "pending_permission",
                      "BLOCKED_HOOK": "blocked"}


def _fp(value) -> str:
    import hashlib
    try:
        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001
        raw = repr(value)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]


def _short(text, n: int) -> str:
    return (_mask(str(text)) or "")[:n] if text else ""


def permission_record(payload: dict, cls: dict, now: Optional[float] = None) -> Dict[str, Any]:
    """훅 입력 + 분류(failure_circuit.classify_permission 또는 같은 모양) → 저장할 한 줄 (가림·지문 적용 · 파일 X).
    같은 사건 키 = 세션·계층·도구·사유 분류·사유 이름·입력 지문 (시각·tool_use_id 는 키에 넣지 않아 반복 시도가 한 사건으로 묶인다)."""
    t = time.time() if now is None else float(now)
    ti = payload.get("tool_input")
    sid = str(payload.get("session_id") or "")[:64]
    tool = str(payload.get("tool_name") or "")[:80]
    label = _short(cls.get("reason_label"), 120)
    reason = payload.get("reason")
    rec = {
        "at": round(t, 3),
        "at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)),
        "at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t)),
        "event": str(cls.get("event") or "")[:40],
        "layer": str(cls.get("layer") or "unknown")[:40],
        "status": cls.get("status") or "UNKNOWN",
        "tool": tool,
        "tool_use_id": str(payload.get("tool_use_id") or "")[:64] or None,
        "permission_mode": str(payload.get("permission_mode") or "")[:24] or None,
        # 12-23 R375 05d5f0da «하위 에이전트 실제 PreToolUse permission_mode 관측 미확인»: 기록 203건에 메인/하위 구분이 없었다 →
        #   공식 훅 입력 agent_id(하위 에이전트 안에서만 있음 · 메인은 없음 · claude-code BaseHookInput)·agent_type 을 함께 남긴다
        "agent_id": str(payload.get("agent_id") or "")[:64] or None,
        "agent_type": str(payload.get("agent_type") or "")[:64] or None,
        "session": sid or None,
        "prompt_id": str(payload.get("prompt_id") or "")[:64] or None,
        "reason_category": str(cls.get("reason_category") or "unknown")[:40],
        "reason_label": label or None,
        "reason_fp": _fp(reason) if isinstance(reason, str) and reason else None,
        "input_fp": _fp(ti) if ti not in (None, "", {}) else None,
        "input_keys": sorted(str(k)[:40] for k in ti)[:12] if isinstance(ti, dict) else None,
        "what": _short(ti.get("description"), 80) if isinstance(ti, dict) else "",
    }
    if rec["event"] == "Notification":
        rec["what"] = _short(payload.get("message"), 80)
    rec["key"] = _fp("|".join([sid, rec["layer"], tool, rec["reason_category"], label, rec["input_fp"] or ""]))
    return rec


def record_permission_event(rec: Dict[str, Any], root: Optional[Path] = None, mark: bool = True) -> Dict[str, Any]:
    """한 줄 append + 같은 사건 표식 → {stored, first, key, error}.
    first = True(이 사건의 첫 기록 → 호출자가 1회 표시) · False(반복 · 표시 생략) · None(표식을 못 써 알 수 없음).
    저장 실패도 예외 없이 돌려준다 (호출자가 다른 통로에 남김) · 요청 추적번호가 있으면 trace_events 에도 연결."""
    base = Path(root) if root else _root()
    res: Dict[str, Any] = {"stored": False, "first": None, "key": rec.get("key"), "error": None}
    if _test_writes_operational(base):
        res["error"] = "시험 맥락 — 운영 기록 차단"
        return res
    try:
        p = base.joinpath(*PERMISSION_LOG_REL)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > PERMISSION_LOG_MAX_BYTES:
            _os.replace(str(p), str(p) + ".1")
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        res["stored"] = True
    except Exception as e:  # noqa: BLE001
        res["error"] = f"기록 실패 {type(e).__name__}"
    try:
        if not mark:                       # 표시가 필요 없는 기록(자체 훅 차단 — 차단 사유가 이미 모델에 전달됨)은 표식을 만들지 않음
            raise StopIteration
        d = base.joinpath(*PERMISSION_SEEN_REL)
        d.mkdir(parents=True, exist_ok=True)
        m = d / (str(rec.get("key") or "nokey") + ".json")
        try:
            fd = _os.open(str(m), _os.O_CREAT | _os.O_EXCL | _os.O_WRONLY)   # 원자적 «처음인가» 판정 (잠금 없이)
            with _os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({"first_at": rec.get("at"), "layer": rec.get("layer"), "tool": rec.get("tool")}))
            res["first"] = True
        except FileExistsError:
            age = time.time() - m.stat().st_mtime
            if age > PERMISSION_DEDUP_SEC:
                _os.utime(str(m), None)
                res["first"] = True
            else:
                res["first"] = False
    except StopIteration:
        pass
    except Exception as e:  # noqa: BLE001
        res["error"] = (res["error"] + " · " if res["error"] else "") + f"표식 실패 {type(e).__name__}"
    try:
        emit("permission", step=rec.get("tool") or rec.get("event") or "", status=_PERM_TRACE_STATUS.get(rec.get("status"), "unknown"),
             evidence=rec.get("tool_use_id"), error=rec.get("reason_label") or rec.get("reason_category"),
             detail={k: rec.get(k) for k in ("layer", "event", "reason_category", "input_fp", "key", "permission_mode")})
    except Exception:  # noqa: BLE001
        pass
    return res


def permission_incidents(root: Optional[Path] = None, since: float = 0.0) -> list:
    """기록을 사건(key)별로 묶음 → [{key, layer, status, tool, reason_category, reason_label, count, first_at, last_at}] (읽기 전용)."""
    base = Path(root) if root else _root()
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with open(base.joinpath(*PERMISSION_LOG_REL), encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except Exception:  # noqa: BLE001
                    continue
                if not isinstance(r, dict) or float(r.get("at") or 0) < since:
                    continue
                e = out.setdefault(str(r.get("key")), {**{k: r.get(k) for k in ("key", "layer", "status", "tool", "reason_category",
                                                                              "reason_label")}, "count": 0, "first_at": r.get("at")})
                e["count"] += 1
                e["last_at"] = r.get("at")
    except OSError:
        return []
    return list(out.values())


def _resolve(ref: str) -> str:
    """R 번호 → 같은 세션 Ledger 의 event_id (없으면 ref 그대로)."""
    if not ref.upper().startswith("R"):
        return ref
    try:
        data = json.loads((_root() / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
        for r in data.get("requests", []):
            if r.get("id") == ref.upper() and r.get("event_id"):
                return r["event_id"]
    except Exception:  # noqa: BLE001
        pass
    return ref


def _lines_containing(p: Path, needle: bytes, chunk: int = 1 << 22):
    """파일에서 needle 을 포함한 줄(바이트 · 끝 줄바꿈 제외)만 차례로 돌려준다 — 4MB 덩어리 + bytes.find (C 속도).
    덩어리 끝의 잘린 줄은 다음 덩어리 앞에 붙여 이어 본다 · 메모리 상한 ≈ 덩어리 + 가장 긴 줄."""
    if not needle:
        return
    tail = b""
    with open(p, "rb") as f:
        while True:
            blk = f.read(chunk)
            if not blk:
                break
            buf = tail + blk
            cut = buf.rfind(b"\n")
            if cut < 0:
                tail = buf
                continue
            tail = buf[cut + 1:]
            yield from _scan(buf, needle, cut)
    if tail and needle in tail:
        yield tail.rstrip(b"\r")


def _scan(buf: bytes, needle: bytes, end: int):
    """buf[:end] 안에서 needle 이 든 줄만 — 줄 경계는 b'\\n' (같은 줄에 여러 번 있어도 1회)."""
    pos = buf.find(needle, 0, end)
    while pos >= 0:
        s = buf.rfind(b"\n", 0, pos) + 1
        e = buf.find(b"\n", pos, end + 1)
        if e < 0:
            e = end
        yield buf[s:e].rstrip(b"\r")
        pos = buf.find(needle, e + 1, end)


def events(ref: str) -> list:
    tid = _resolve(ref)
    out = []
    db = _orch_names.state_db_path(_root())
    if _db_has_table(db):
        try:
            c = _sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=2)
            c.row_factory = _sqlite3.Row
            out += [dict(r) for r in c.execute("SELECT * FROM trace_events WHERE trace_id=? ORDER BY ts", (tid,))]
            c.close()
        except Exception:  # noqa: BLE001
            pass
    p = _root() / ".claude" / "logs" / "trace-events.jsonl"
    if p.is_file():
        # 12-23 R375 a60ef0ea: 매 프롬프트 등록(ledger_auto_register)이 부르는데 파일 전체를 read_text 로
        #   올리던 것(36MB · 중앙 337ms) → 줄 단위로 읽고 바이트 선필터 (R289) 뒤 일치 줄만 해석 · 결과 동일
        # R289 선필터: 다른 요청 줄은 디코딩·json 파싱 생략 (일치 판정은 아래에서 그대로)
        for raw in _lines_containing(p, str(tid).encode("utf-8", errors="replace")):
            try:
                r = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("trace_id") == tid:
                out.append(r)
    return sorted(out, key=lambda r: r.get("ts") or 0)


def chains(evs: list) -> list:
    """같은 단계에서 실패 뒤 성공 = '실패 → 대체 → 성공' 연결 (기록에서 계산 · 없는 연결은 만들지 않음)."""
    res, open_fail = [], {}
    for e in evs:
        key = (e.get("kind"), e.get("step"))
        if e.get("status") == "fail":
            open_fail.setdefault(key, []).append(e)
        elif e.get("status") in ("success", "fallback") and open_fail.get(key):
            res.append({"step": e.get("step"), "kind": e.get("kind"), "failures": open_fail.pop(key), "success": e})
    for key, fs in open_fail.items():
        res.append({"step": key[1], "kind": key[0], "failures": fs, "success": None})
    return res


# ─────────────────────────────────────────────────────────────────────────────
# 2026-12-17 자가 재구성 (설계 .ai-collab/design/self-reconstruction-20261217.md A안 §3.1~3.5)
#   흩어진 기록(원장·협업 state·trace·세션 DB·게이트·git)을 «읽기만» 해서 잇는다 · 표준 출력만 · 파일·원장·DB·git 쓰기 없음
#   모든 줄 = 등급 + 출처 · 기록이 없는 연결은 만들지 않고 UNKNOWN · 판정 낱말은 «기록값:» 뒤에만 옮김
# ─────────────────────────────────────────────────────────────────────────────
_RC_GRADES = ("관측", "유도", "추정-글자", "추정-시간", "UNKNOWN")   # 앞쪽이 강한 등급 · 사슬 = 가장 약한 연결
_RC_GIT_READ = ("rev-parse", "cat-file", "log")                       # 읽기 명령만 허용
_RC_NO_SESSION = ("", "unknown", "batch", "none")                     # 원장의 «세션 모름» 표기


def _rc_git(args, stdin=None):
    """git 읽기 명령만 실행 · git 없음·저장소 아님·실패 = None (예외 없음 · 창 없음 · 잠금 파일 안 만듦)."""
    if not args or args[0] not in _RC_GIT_READ:
        return None
    try:
        import subprocess
        root = _root()
        env = dict(_os.environ, GIT_OPTIONAL_LOCKS="0", GIT_CEILING_DIRECTORIES=root.parent.as_posix())
        p = subprocess.run(["git", "-C", str(root)] + list(args), input=stdin, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30, env=env,
                           creationflags=0x08000000 if _os.name == "nt" else 0)
        return p.stdout if p.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _rc_mem_hold() -> str:
    """기존 RAM 표(repair_sandbox.agent_counts_by_memory · sandbox-policy.json)가 «신규 0» 구간이면 보류 사유 · 아니면 ''.
    새 임계 숫자를 두지 않는다 · 측정·정책 불가 = 보류하지 않음."""
    try:
        if not (_root() / ".claude" / "config" / "sandbox-policy.json").is_file():
            return ""
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("_trace_repair_sandbox", str(Path(__file__).with_name("repair_sandbox.py")))
        m = ilu.module_from_spec(spec)
        spec.loader.exec_module(m)
        c = m.agent_counts_by_memory("multiagent")
        if c.get("measured") and c.get("max") == 0:
            return f"물리 RAM {c.get('phys_percent')}% — 기존 RAM 표의 신규 0 구간"
    except Exception:  # noqa: BLE001
        pass
    return ""


def reconstruct(ref: str) -> dict:
    """식별자(R 번호·event_id·커밋 SHA·검토 key) 하나에서 기록을 읽기 전용으로 이어 본다.
    돌려주는 값 = {"ref", "lines"[등급·출처가 붙은 줄], "linked", "broken", "rejected", "ambiguous", "weakest"}.
    쓰기 없음: 파일·원장·state 저장, 이벤트 기록, 현재 요청 변경, git 쓰기 명령을 부르지 않는다 (DB 는 mode=ro)."""
    import re
    from datetime import timezone as _tz
    root = _root()
    ref = str(ref or "").strip()
    rows, seen_rows = [], set()

    def add(grade, text, src, rec="", kind="info"):
        key = (grade, text, src, rec)
        if key in seen_rows:
            return
        seen_rows.add(key)
        rows.append((grade, text, src, rec, "broken" if grade == "UNKNOWN" else kind))

    def iso(t):
        try:
            return datetime.fromtimestamp(float(t), _tz.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:  # noqa: BLE001
            return "시각 기록 없음"

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def load(rel, what):
        p = root / rel
        if not p.is_file():
            add("UNKNOWN", f"{what}: 기록 없음(파일 없음)", rel)
            return None
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("객체 아님")
            return d
        except Exception as e:  # noqa: BLE001
            add("UNKNOWN", f"{what}: 읽기 실패({type(e).__name__})", rel)
            return None

    LEDGER, STATE, TRACE = ".claude/state/request-ledger.json", ".ai-collab/state.json", ".claude/logs/trace-events.jsonl"
    led = load(LEDGER, "요청 원장")
    reqs = [r for r in (led.get("requests") if isinstance(led, dict) else None) or [] if isinstance(r, dict)]
    st = load(STATE, "협업 state")
    st = st if isinstance(st, dict) else {}
    hold = _rc_mem_hold()

    def hexes(text):
        return set(re.findall(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])", str(text or "")))

    def commits_of(tokens):
        """글자로 뽑은 16진 토큰 → 실제 커밋 전체 SHA (git 으로 실재 확인 · 날짜·blob·없는 값은 None)."""
        toks = sorted(tokens)
        if not toks:
            return {}
        out = _rc_git(["cat-file", "--batch-check"], stdin="".join(t + "^{commit}\n" for t in toks))
        if out is None:
            add("UNKNOWN", f"16진 토큰 {len(toks)}개의 커밋 실재 확인: 읽기 실패(git 조회 불가 또는 git 저장소 아님)", "git cat-file --batch-check")
            return {}
        res = {}
        for t, line in zip(toks, out.splitlines()):
            f = line.split()
            res[t] = f[0] if len(f) >= 2 and f[1] == "commit" else None
        return res

    def mention(text, full):
        """text 안에서 이 커밋을 가리키는 토큰 수 · 앞 7자는 같으나 다른 값으로 갈라지는 토큰 목록."""
        ok, other = 0, []
        for t in hexes(text):
            if t[:7] == full[:7]:
                if full.startswith(t):
                    ok += 1
                else:
                    other.append(t)
        return ok, other

    def scan(substr, ok=None):
        """trace 파일 1회 훑기 → 다른 trace 의 언급 {trace_id: 줄 수} · 이 trace_id 자신의 파일 순서 시간 역전 수."""
        hits, inv, bad, last = {}, 0, 0, None
        p = root / TRACE
        if not p.is_file():
            add("UNKNOWN", "trace 파일: 기록 없음(파일 없음)", TRACE)
            return hits, inv
        try:
            body = p.read_text(encoding="utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            add("UNKNOWN", f"trace 파일: 읽기 실패({type(e).__name__})", TRACE)
            return hits, inv
        for line in body.splitlines():
            s = line.strip()
            if not s:
                continue
            if not (s.startswith("{") and s.endswith("}")):
                bad += 1
                continue
            if substr not in s:
                continue
            try:
                r = json.loads(s)
            except ValueError:
                bad += 1
                continue
            if not isinstance(r, dict):
                bad += 1
                continue
            tid = str(r.get("trace_id") or "")
            if tid == substr:
                ts = num(r.get("ts"))
                if ts is not None:
                    inv += 1 if (last is not None and ts < last) else 0
                    last = ts
                continue
            if ok is None or ok(s):
                hits[tid] = hits.get(tid, 0) + 1
        if bad:
            add("관측", f"trace 파일의 손상 줄 {bad}개는 건너뜀(연결에 쓰지 않음)", TRACE)
        return hits, inv

    def sdb(sql, args):
        rel = ".claude/state/sessions.db"
        if hold:
            add("UNKNOWN", f"세션 DB 조회: 자원 보류({hold})", rel)
            return None
        p = root / rel
        if not p.is_file():
            add("UNKNOWN", "세션 DB: 기록 없음(파일 없음)", rel)
            return None
        try:
            c = _sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                return c.execute(sql, args).fetchall()
            finally:
                c.close()
        except Exception as e:  # noqa: BLE001
            add("UNKNOWN", f"세션 DB: 읽기 실패({type(e).__name__})", rel)
            return None

    # 요청 구간 = 요청 시작 ~ 같은 세션의 다음 요청 시작 (기록에서만 얻음 · 고정 창 없음)
    wins, bad_sess, by_sess = [], set(), {}
    for r in reqs:
        sid, t = str(r.get("session_id") or "").strip(), num(r.get("ts_epoch"))
        if sid.lower() in _RC_NO_SESSION or t is None:
            wins.append((r, t, None, ""))
            continue
        prev = by_sess.setdefault(sid, [])
        if prev and t < prev[-1][1]:
            bad_sess.add(sid)                     # 원장 순서와 시각이 어긋남 = 그 세션의 구간은 믿지 않음
        prev.append((r, t))
    for sid, lst in by_sess.items():
        lst = sorted(lst, key=lambda x: x[1])
        for i, (r, t) in enumerate(lst):
            wins.append((r, t, lst[i + 1][1] if i + 1 < len(lst) else None, sid))
    win_of = {id(r): (s, e, sid) for r, s, e, sid in wins}
    by_event = {}
    for r in reqs:
        if r.get("event_id"):
            by_event.setdefault(str(r["event_id"]), []).append(r)

    def rname(r):
        return f"{r.get('id') or 'R?'}(event_id {r.get('event_id') or '없음'})"

    def time_cands(t):
        return [r for r, s, e, sid in wins if sid and s is not None and e is not None and s <= t < e]

    _log = {}

    def all_commits():
        if "v" not in _log:
            out = _rc_git(["log", "--format=%H %ct"])
            if out is None:
                add("UNKNOWN", "커밋 목록: 읽기 실패(git 조회 불가 또는 git 저장소 아님)", "git log --format=%H %ct")
            _log["v"] = [(f[0], num(f[1])) for f in (ln.split() for ln in (out or "").splitlines()) if len(f) >= 2]
        return _log["v"]

    def gates_for(full, tree, parents):
        rel = ".claude/state/regression-gate.<tree12>.json"
        if hold:
            add("UNKNOWN", f"커밋 {full[:12]} ↔ 게이트 기록: 자원 보류({hold})", rel)
            return
        gdir = root / ".claude" / "state"
        files = sorted(gdir.glob("regression-gate.*.json")) if gdir.is_dir() else []
        heads = {full: "이 커밋"}
        for p_ in parents:
            heads.setdefault(p_, "부모 커밋")
        # 부모 커밋 시각 ~ 이 커밋 시각 = 기록에서 얻은 구간 (고정 창 아님) — 그 사이에 기록된 다른 tree 의 게이트를 «거부» 로 보여 준다
        tmap = dict(all_commits())
        ct, pts = tmap.get(full), [tmap[p_] for p_ in parents if tmap.get(p_) is not None]
        pt = max(pts) if pts else None
        found = 0
        for f in files:
            parts = f.name.split(".")
            t12 = parts[1] if len(parts) == 3 else ""
            name_hit = len(t12) >= 7 and tree.startswith(t12)
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception as e:  # noqa: BLE001
                add("UNKNOWN", f"게이트 파일 {f.name}: 읽기 실패({type(e).__name__})", f".claude/state/{f.name}")
                continue
            try:
                g = json.loads(text)
                if not isinstance(g, dict):
                    raise ValueError("객체 아님")
            except ValueError:
                add("UNKNOWN", f"게이트 파일 {f.name}: 읽기 실패(손상된 JSON) — 연결에 쓰지 않음", f".claude/state/{f.name}")
                continue
            gtree = str(g.get("tree") or "")
            iso_ = g.get("isolated") if isinstance(g.get("isolated"), dict) else {}
            ghead = str(iso_.get("head") or "")
            ns = g.get("node_sets") if isinstance(g.get("node_sets"), dict) else {}
            cnt = lambda v: len(v) if isinstance(v, (list, dict)) else v   # noqa: E731
            rec = (f"status={g.get('status')} · isolated.head={ghead[:12] or '없음'} · node_sets planned={cnt(ns.get('planned'))}"
                   f" executed={cnt(ns.get('executed'))} reused={cnt(ns.get('reused'))} missing={cnt(ns.get('missing'))}")
            src = f".claude/state/{f.name}:tree·isolated.head"
            if gtree and gtree == tree:
                found += 1
                add("유도", f"커밋 {full[:12]} ↔ 게이트 {f.name}: 게이트 tree = 커밋 tree {tree[:12]}", src + " + git log %T", rec, "link")
            elif name_hit:
                add("관측", f"게이트 {f.name}: 파일명 tree 는 커밋 tree 앞자리와 같으나 파일 안 tree({gtree[:12] or '없음'})가 다름 → 충돌 · 잇지 않음(거부)",
                    src, rec, "reject")
            elif ghead in heads:
                add("관측", f"게이트 {f.name}: isolated.head 가 {heads[ghead]} {ghead[:12]} 이나 게이트 tree {gtree[:12] or '없음'} ≠ 커밋 {full[:12]} 의 tree {tree[:12]}"
                    f" → 다른 tree 기준 기록이므로 이 커밋의 근거로 잇지 않음(거부)", src, rec, "reject")
            elif ct is not None and pt is not None and num(g.get("at")) is not None and pt < num(g.get("at")) <= ct:
                add("추정-시간", f"게이트 {f.name}: 기록 시각 {iso(g.get('at'))} 이 부모 커밋 시각 ~ 커밋 {full[:12]} 시각 사이이나 게이트 tree {gtree[:12] or '없음'} ≠ 커밋 tree {tree[:12]}"
                    f" → 다른 tree 의 기록이므로 이 커밋의 근거로 잇지 않음(거부)", f".claude/state/{f.name}:at·tree + git log %ct", rec, "reject")
        if not found:
            add("UNKNOWN", f"커밋 {full[:12]} 의 tree {tree[:12]} 와 같은 tree 의 게이트 기록 없음(파일 {len(files)}개 확인) → 어느 실행에서 시험됐는지 기록 없음", rel)

    def sec_commit(full):
        fmt = "git log -1 --format=%H %T %ct %P"
        out = _rc_git(["log", "-1", "--format=%H %T %ct %P", full])
        f = (out or "").split()
        if len(f) < 3:
            add("UNKNOWN", f"커밋 {full[:12]}: 읽기 실패(git 조회 불가)", fmt)
            return
        tree, ct, parents = f[1], num(f[2]), f[3:]
        add("유도", f"커밋 {full[:12]} → tree {tree[:12]} · 부모 {len(parents)}개 · 커밋 시각 {iso(ct)}", fmt, "", "link")
        add("UNKNOWN", f"커밋 {full[:12]} → 만든 세션·추적번호: 커밋 기록에 그 필드가 없음(기록 없음) · 다른 작업본·다른 PC 의 기록은 범위 밖이라 채우지 않음", fmt)
        gates_for(full, tree, parents)
        for a in st.get("review_approvals") or []:
            if isinstance(a, dict) and full in (a.get("evidence_sha"), a.get("commit")):
                which = "evidence_sha" if a.get("evidence_sha") == full else "commit"
                add("관측", f"커밋 {full[:12]} ↔ 검토 key {a.get('key')}: review_approvals.{which} 일치", STATE + ":review_approvals[]",
                    f"rid={a.get('rid')} · at={a.get('at')}", "link")
        for rid, v in (st.get("requests").items() if isinstance(st.get("requests"), dict) else []):
            if isinstance(v, dict):
                for k in ("head_commit", "base_commit", "range_tip"):
                    if v.get(k) == full:
                        add("관측", f"커밋 {full[:12]} ↔ 협업 요청 {rid}: requests.{k} 일치", STATE + ":requests", f"status={v.get('status')}", "link")
        for cid, v in (st.get("claim_owner").items() if isinstance(st.get("claim_owner"), dict) else []):
            h = str(v.get("head") or "") if isinstance(v, dict) else ""
            if len(h) >= 7 and full.startswith(h):
                add("관측", f"커밋 {full[:12]} ↔ 배정 {cid}: claim_owner.head 일치 · 세션 {v.get('sid')}", STATE + ":claim_owner", f"at={v.get('at')}", "link")
        # 글자 일치 — 원장
        cands, split = [], []
        for r in reqs:
            fields = [k for k in ("evidence", "desc", "items") if mention(json.dumps(r.get(k), ensure_ascii=False, default=str), full)[0]]
            split += mention(json.dumps(r, ensure_ascii=False, default=str), full)[1]
            if fields:
                cands.append((r, fields))
        for r, fields in cands:
            s = win_of.get(id(r), (None,))[0]
            order = "요청 시작이 커밋 시각보다 뒤(사후 언급)" if (s is not None and ct is not None and s > ct) else "요청 시작이 커밋 시각보다 앞"
            amb = f"모호(후보 {len(cands)}개) · " if len(cands) > 1 else ""
            add("추정-글자", f"{amb}커밋 {full[:12]} ↔ 요청 {rname(r)}: 원장 {'·'.join(fields)} 글자에 SHA 있음 · {order}",
                LEDGER + ":requests[]." + "/".join(fields) + " + git cat-file", "", "ambig" if len(cands) > 1 else "link")
        if not cands:
            add("UNKNOWN", f"커밋 {full[:12]} ↔ 요청(글자): 원장 근거·본문에 이 SHA 를 적은 요청 기록 없음", LEDGER)
        # 글자 일치 — trace
        hits, _inv = scan(full[:7], lambda s: mention(s, full)[0] > 0)
        for tid, n in sorted(hits.items()):
            owner = by_event.get(tid) or []
            who = " · ".join(rname(r) for r in owner) if owner else "원장에 없는 trace_id"
            amb = f"모호(후보 {len(hits)}개) · " if len(hits) > 1 else ""
            add("추정-글자", f"{amb}커밋 {full[:12]} ↔ trace {tid}: 이벤트 {n}줄의 글자에 SHA 있음 → {who}",
                TRACE + ":detail/step/evidence" + (" + " + LEDGER + ":event_id" if owner else ""), "", "ambig" if len(hits) > 1 else "link")
        if not hits:
            add("UNKNOWN", f"커밋 {full[:12]} ↔ trace(글자): 이 SHA 를 적은 trace 이벤트 기록 없음", TRACE)
        # 글자 일치 — 세션 DB
        got = sdb("SELECT session_id, input_brief FROM tool_calls WHERE input_brief LIKE ?", ("%" + full[:7] + "%",))
        if got is not None:
            per = {}
            for sid, brief in got:
                ok_, other_ = mention(brief, full)
                split += other_
                if ok_:
                    per[sid] = per.get(sid, 0) + 1
            for sid, n in sorted(per.items()):
                amb = f"모호(후보 {len(per)}개) · " if len(per) > 1 else ""
                add("추정-글자", f"{amb}커밋 {full[:12]} ↔ 세션 {sid}: 도구 호출 {n}건의 입력 글자에 SHA 있음",
                    ".claude/state/sessions.db:tool_calls.input_brief", "", "ambig" if len(per) > 1 else "link")
            if not per:
                add("UNKNOWN", f"커밋 {full[:12]} ↔ 세션(글자): 이 SHA 를 적은 도구 호출 기록 없음", ".claude/state/sessions.db:tool_calls.input_brief")
        for t in sorted(set(split)):
            add("유도", f"글자 토큰 {t}: 앞자리는 같으나 커밋 {full[:12]} 의 SHA 와 다른 값 → 다른 SHA 이므로 잇지 않음(거부)", "글자 비교 + git log %H", "", "reject")
        # 시간 — 커밋 시각이 들어가는 요청 구간
        tc = time_cands(ct) if ct is not None else []
        for r in tc:
            sid = win_of[id(r)][2]
            if sid in bad_sess:
                add("UNKNOWN", f"커밋 {full[:12]} ↔ 요청 {rname(r)}(시간): 그 세션의 원장 시각이 역전돼 구간을 믿을 수 없음(시각 불신)", LEDGER + ":ts_epoch")
                continue
            amb = f"모호(후보 {len(tc)}개) · " if len(tc) > 1 else ""
            add("추정-시간", f"{amb}커밋 {full[:12]} ↔ 요청 {rname(r)}: 커밋 시각이 이 요청 구간(시작~같은 세션 {sid} 의 다음 요청 시작) 안",
                LEDGER + ":ts_epoch·session_id + git log %ct", "", "ambig" if len(tc) > 1 else "link")
        if not tc:
            add("UNKNOWN", f"커밋 {full[:12]} ↔ 요청(시간): 커밋 시각을 포함하는 «세션이 기록된 닫힌 요청 구간» 없음", LEDGER + ":ts_epoch·session_id")

    def sec_request(r, tid):
        if r is not None:
            add("관측", f"요청 {rname(r)} · 세션 {r.get('session_id') or '없음'} · 시작 {iso(r.get('ts_epoch'))}", LEDGER + ":requests[]",
                f"status={r.get('status')} · verification={r.get('verification')}", "link")
            its = [i for i in (r.get("items") or []) if isinstance(i, dict)]
            if its:
                tally = {}
                for i in its:
                    tally[str(i.get("state"))] = tally.get(str(i.get("state")), 0) + 1
                add("관측", f"요청 {r.get('id')} 하위 항목 {len(its)}개", LEDGER + ":requests[].items",
                    " · ".join(f"state={k} {v}개" for k, v in sorted(tally.items())))
            if not tid:
                add("UNKNOWN", f"요청 {r.get('id')} ↔ trace: 원장에 event_id 가 없음(기록 없음) → trace 로 잇지 못함", LEDGER + ":requests[].event_id")
                return
        evs_raw = events(tid)
        evs, sig = [], set()
        for e in evs_raw:
            k = (e.get("trace_id"), e.get("ts"), e.get("kind"), e.get("step"), e.get("status"))
            if k not in sig:
                sig.add(k)
                evs.append(e)
        _hits, inv = scan(tid)
        who = ("요청 " + str(r.get("id"))) if r is not None else ("trace " + tid)
        if not evs:
            add("UNKNOWN", f"trace {tid}: 이벤트 0건(기록 없음 · 이 PC 의 trace 에 없음)", TRACE + ":trace_id")
        else:
            kinds = {}
            for e in evs:
                kinds[str(e.get("kind"))] = kinds.get(str(e.get("kind")), 0) + 1
            add("관측", f"{who + ' ↔ ' if r is not None else ''}trace {tid}: 이벤트 {len(evs)}건 ("
                + " · ".join(f"{k} {v}" for k, v in sorted(kinds.items())) + f") · {iso(evs[0].get('ts'))} ~ {iso(evs[-1].get('ts'))}",
                (LEDGER + ":event_id = " if r is not None else "") + TRACE + ":trace_id", "", "link")
        if len(evs_raw) != len(evs):
            add("관측", f"trace {tid}: 같은 (trace_id·ts·kind·step·status) 중복 {len(evs_raw) - len(evs)}건을 1건으로 접음", TRACE)
        if inv:
            add("관측", f"trace {tid}: 파일 순서 기준 시간 역전 {inv}건 → 이 요청의 시간 추정 연결은 내지 않음", TRACE + ":ts")
        w_s, w_e, w_sid = win_of.get(id(r), (None, None, "")) if r is not None else (None, None, "")
        if w_sid and w_s is not None and w_e is not None:
            late = sum(1 for e in evs if num(e.get("ts")) is not None and not (w_s <= num(e.get("ts")) < w_e))
            if late:
                add("관측", f"trace {tid}: 이벤트 {late}건의 시각이 요청 구간({iso(w_s)} ~ {iso(w_e)}) 밖 → 다른 요청·세션의 작업이 같은 추적번호에 섞였을 수 있음(세션 혼합 · 어느 세션 것인지 기록 없음)",
                    TRACE + ":ts + " + LEDGER + ":ts_epoch·session_id")
        ch = chains(evs)
        ok_n, open_n = sum(1 for c in ch if c["success"]), sum(1 for c in ch if not c["success"])
        if ok_n:
            add("관측", f"trace {tid}: 같은 단계에서 실패 기록 뒤 이어진 기록이 있는 단계 {ok_n}개 (기록된 순서만 · 원인 단정 아님)", TRACE + " (chains)")
        if open_n:
            add("UNKNOWN", f"trace {tid}: 실패 기록 뒤 같은 단계의 뒤 기록이 없는 단계 {open_n}개(기록 없음)", TRACE + " (chains)")
        sid = str((r or {}).get("session_id") or "").strip()
        if r is not None and sid.lower() in _RC_NO_SESSION:
            add("UNKNOWN", f"요청 {r.get('id')} ↔ 세션: 원장 session_id 가 «{sid or '없음'}»(기록 없음)", LEDGER + ":session_id")
        elif r is not None:
            got = sdb("SELECT started_at, ended_at, n_turns FROM sessions WHERE session_id=?", (sid,))
            if got:
                add("관측", f"요청 {r.get('id')} ↔ 세션 {sid}: 세션 DB 에 같은 session_id", LEDGER + ":session_id = .claude/state/sessions.db:sessions.session_id",
                    f"started_at={got[0][0]} · ended_at={got[0][1]} · n_turns={got[0][2]}", "link")
            elif got is not None:
                add("UNKNOWN", f"요청 {r.get('id')} ↔ 세션 {sid}: 세션 DB 에 그 session_id 기록 없음", ".claude/state/sessions.db:sessions.session_id")
        tu = [str(e.get("evidence"))[len("transcript:"):] for e in evs if str(e.get("evidence") or "").startswith("transcript:")]
        tu = sorted({x for x in tu if x})
        if tu:
            hit = 0
            for x in tu:
                g = sdb("SELECT 1 FROM tool_calls WHERE tool_use_id=?", (x,))
                if g is None:
                    hit = None
                    break
                hit += 1 if g else 0
            if hit is not None:
                add("관측" if hit else "UNKNOWN", f"trace {tid} ↔ 도구 호출: tool_use_id {len(tu)}개 중 세션 DB 와 일치 {hit}개"
                    + ("" if hit else "(기록 없음)"), TRACE + ":evidence(transcript:) = .claude/state/sessions.db:tool_calls.tool_use_id",
                    "", "link" if hit else "info")
        tests = [e for e in evs if e.get("kind") == "test"]
        if tests:
            add("UNKNOWN", f"trace {tid} 의 시험(게이트) 이벤트 {len(tests)}건 ↔ 게이트 기록: 이벤트가 tree·커밋을 싣지 않아 어느 실행인지 기록 없음", TRACE + ":kind=test·evidence")
        # 글자 — 이 요청의 trace·원장 근거에 적힌 16진 토큰 중 git 에 실재하는 커밋 / 게이트 파일 tree
        text = " ".join(str(e.get(k) or "") for e in evs for k in ("step", "error", "evidence", "detail"))
        toks = hexes(text) | hexes(json.dumps((r or {}).get("evidence"), ensure_ascii=False, default=str))
        toks.discard(tid)
        real = commits_of(toks)
        shas = sorted({v for v in real.values() if v})
        for full in shas:
            amb = f"모호(후보 {len(shas)}개) · " if len(shas) > 1 else ""
            add("추정-글자", f"{amb}{who} ↔ 커밋 {full[:12]}: trace·원장 근거 글자에 SHA 있음(git 에 실재)",
                TRACE + ":detail + " + LEDGER + ":evidence + git cat-file --batch-check", "", "ambig" if len(shas) > 1 else "link")
        gdir = root / ".claude" / "state"
        gnames = {}
        if gdir.is_dir():
            for f in gdir.glob("regression-gate.*.json"):
                parts = f.name.split(".")
                if len(parts) == 3 and len(parts[1]) >= 7:
                    gnames[parts[1]] = f.name
        gt = sorted({gnames[k] for t in toks for k in gnames if t.startswith(k)})
        for name in gt:
            amb = f"모호(후보 {len(gt)}개) · " if len(gt) > 1 else ""
            add("추정-글자", f"{amb}{who} ↔ 게이트 {name}: trace·원장 글자에 그 tree 앞자리 있음",
                TRACE + ":detail + .claude/state/" + name + "(파일명)", "", "ambig" if len(gt) > 1 else "link")
        not_commit = sorted(t for t, v in real.items() if not v and not any(t.startswith(k) for k in gnames))
        if not_commit:
            add("유도", f"{who} 의 글자 토큰 {len(not_commit)}개는 git 에 커밋으로 실재하지 않음(날짜·다른 식별자일 수 있음) → 커밋으로 잇지 않음(거부)",
                "git cat-file --batch-check", "예: " + " ".join(not_commit[:5]), "reject")
        # 시간 — 이 요청 구간 안의 커밋
        if r is None:
            add("UNKNOWN", f"trace {tid} ↔ 커밋(시간): 원장에 이 추적번호의 요청이 없어 세션·구간을 알 수 없음", LEDGER + ":event_id")
            return
        s, e_, wsid = win_of.get(id(r), (None, None, ""))
        if not wsid or s is None:
            add("UNKNOWN", f"요청 {r.get('id')} ↔ 커밋(시간): 세션 또는 시작 시각 기록 없음 → 시간 추정 안 함", LEDGER + ":session_id·ts_epoch")
        elif inv or wsid in bad_sess:
            add("UNKNOWN", f"요청 {r.get('id')} ↔ 커밋(시간): 시간 역전이 있어 시각을 믿을 수 없음(시각 불신) → 시간 추정 안 함", LEDGER + ":ts_epoch + " + TRACE + ":ts")
        elif e_ is None:
            add("UNKNOWN", f"요청 {r.get('id')} ↔ 커밋(시간): 같은 세션의 다음 요청이 없어 구간 끝 기록 없음 → 시간 추정 안 함", LEDGER + ":ts_epoch·session_id")
        else:
            inside = [(h, t) for h, t in all_commits() if t is not None and s <= t < e_]
            for h, t in inside:
                tc = time_cands(t)
                amb = f"모호(후보 {len(tc)}개: {' · '.join(str(x.get('id')) for x in tc)}) · " if len(tc) > 1 else ""
                add("추정-시간", f"{amb}요청 {r.get('id')} ↔ 커밋 {h[:12]}: 커밋 시각 {iso(t)} 이 요청 구간({iso(s)} ~ {iso(e_)} · 같은 세션의 다음 요청 시작) 안",
                    LEDGER + ":ts_epoch·session_id + git log --format=%H %ct", "", "ambig" if len(tc) > 1 else "link")
            if not inside and all_commits():
                add("UNKNOWN", f"요청 {r.get('id')} ↔ 커밋(시간): 요청 구간({iso(s)} ~ {iso(e_)}) 안에 커밋 기록 없음", "git log --format=%H %ct")

    _rv = {}

    def review_blocks(key):
        """검토 원문(.ai-collab/reviews/*.md)의 판정 블록 중 이 key 의 것 · 손상 블록 수 · key 를 적은 파일."""
        if "v" not in _rv:
            blocks, broken, files = [], [], []
            d = root / ".ai-collab" / "reviews"
            for f in (sorted(d.glob("*.md")) if d.is_dir() else []):
                try:
                    body = f.read_text(encoding="utf-8", errors="replace")
                except Exception as e:  # noqa: BLE001
                    add("UNKNOWN", f"검토 원문 {f.name}: 읽기 실패({type(e).__name__})", ".ai-collab/reviews/" + f.name)
                    continue
                files.append((f.name, body))
                for m in re.finditer(r"```ai-collab-approval\s*\n(.*?)```", body, re.S):
                    try:
                        b = json.loads(m.group(1))
                        if not isinstance(b, dict):
                            raise ValueError("객체 아님")
                        blocks.append((f.name, b))
                    except ValueError:
                        broken.append(m.group(1))
            _rv["v"] = (blocks, broken, files)
        blocks, broken, files = _rv["v"]
        return [(n, b) for n, b in blocks if b.get("key") == key], sum(1 for x in broken if key in x), [n for n, body in files if key in body]

    def state_key_tables(key):
        return {n: st[n][key] for n in ("review_items_seen", "review_items_required", "review_items_criteria", "review_items_done")
                if isinstance(st.get(n), dict) and key in st[n]}

    def sec_key(key):
        tabs = state_key_tables(key)
        seen = tabs.get("review_items_seen")
        if isinstance(seen, dict):
            add("관측", f"검토 key {key}: 협업 state 에 접수 기록", STATE + ":review_items_seen", f"rid={seen.get('rid')} · prio={seen.get('prio')}", "link")
        rq = tabs.get("review_items_required")
        req_names = sorted(str(x) for x in (rq.get("names") or [])) if isinstance(rq, dict) else []
        crit = tabs.get("review_items_criteria") if isinstance(tabs.get("review_items_criteria"), dict) else {}
        if req_names:
            add("관측", f"검토 key {key}: 요구 기준 {len(req_names)}개", STATE + ":review_items_required.names", " · ".join(req_names), "link")
        if crit:
            add("관측", f"검토 key {key}: 기준별 기록 {len(crit)}개", STATE + ":review_items_criteria",
                " · ".join(f"{n}: state={v.get('state') if isinstance(v, dict) else v}" for n, v in sorted(crit.items())), "link")
        if req_names and crit and set(req_names) != set(crit):
            add("관측", f"검토 key {key}: 요구 기준 이름과 기록된 기준 이름이 갈라짐 → 충돌 · 어느 쪽이 맞는지 고르지 않음",
                STATE + ":review_items_required.names ≠ review_items_criteria",
                f"요구에만: {' · '.join(sorted(set(req_names) - set(crit))) or '없음'} / 기록에만: {' · '.join(sorted(set(crit) - set(req_names))) or '없음'}", "reject")
        hist = [h for h in st.get("review_items_history") or [] if isinstance(h, dict) and h.get("key") == key]
        if hist:
            add("관측", f"검토 key {key}: 기준 변경 이력 {len(hist)}건", STATE + ":review_items_history[]", f"첫 at={hist[0].get('at')} · 끝 at={hist[-1].get('at')}")
        blocks, bad, files = review_blocks(key)
        ev_shas = set()
        for name, b in blocks:
            c = b.get("criteria") if isinstance(b.get("criteria"), dict) else {}
            ev_shas.add(str(b.get("evidence_sha") or ""))
            add("관측", f"검토 key {key}: 검토 원문 {name} 에 key 가 같은 판정 블록 · 기준 {len(c)}개", ".ai-collab/reviews/" + name + ":ai-collab-approval{key}",
                f"verdict={b.get('verdict')} · request_id={b.get('request_id')} · evidence_sha={str(b.get('evidence_sha') or '')[:12] or '없음'} · 기준: "
                + " · ".join(f"{n}={v.get('verdict') if isinstance(v, dict) else v}" for n, v in sorted(c.items())), "link")
            if crit and set(c) != set(crit):
                add("관측", f"검토 key {key}: 판정 블록({name})의 기준 이름과 state 기록의 기준 이름이 갈라짐 → 충돌 · 고르지 않음",
                    ".ai-collab/reviews/" + name + " ≠ " + STATE + ":review_items_criteria",
                    f"블록에만: {' · '.join(sorted(set(c) - set(crit))) or '없음'} / state 에만: {' · '.join(sorted(set(crit) - set(c))) or '없음'}", "reject")
        if len(blocks) > 1:
            add("관측", f"검토 key {key}: 판정 블록이 {len(blocks)}개 → 모호(후보 {len(blocks)}개)"
                + (" · evidence_sha 가 서로 달라 충돌" if len(ev_shas) > 1 else ""), ".ai-collab/reviews/*.md:ai-collab-approval", "", "ambig")
        if bad:
            add("UNKNOWN", f"검토 key {key}: 이 key 를 적은 판정 블록 {bad}개가 손상된 JSON(읽기 실패) → 쓰지 않음", ".ai-collab/reviews/*.md:ai-collab-approval")
        if not blocks:
            add("UNKNOWN", f"검토 key {key}: 검토 원문에 key 가 같은 판정 블록 기록 없음(이 작업본의 파일 기준 · key 를 적은 파일 {len(files)}개)", ".ai-collab/reviews/*.md")
        used = [a for a in st.get("review_approvals") or [] if isinstance(a, dict) and a.get("key") == key]
        for a in used:
            ev_shas.add(str(a.get("evidence_sha") or ""))
            add("관측", f"검토 key {key}: 판정 블록을 처리한 기록", STATE + ":review_approvals[]",
                f"evidence_sha={str(a.get('evidence_sha') or '')[:12]} · commit={str(a.get('commit') or '')[:12]} · at={a.get('at')}", "link")
        done = tabs.get("review_items_done")
        if not used:
            add("UNKNOWN", f"검토 key {key}: 판정 블록을 처리한 기록 없음(review_approvals 에 이 key 0건 · review_items_done 에 {'있음' if done is not None else '없음'})",
                STATE + ":review_approvals[]·review_items_done")
        elif done is not None:
            add("관측", f"검토 key {key}: review_items_done 에 기록 있음", STATE + ":review_items_done", f"rid={done.get('rid') if isinstance(done, dict) else ''}")
        # evidence_sha → 커밋 → 게이트
        for sha in sorted(x for x in ev_shas if x):
            real = commits_of({sha.lower()}) if re.fullmatch(r"[0-9a-fA-F]{7,40}", sha) else {}
            full = real.get(sha.lower())
            if not full:
                add("UNKNOWN", f"검토 key {key} 의 evidence_sha {sha[:12]}: git 에 커밋으로 실재하는지 확인 못 함(기록 없음 또는 git 조회 불가)", "git cat-file --batch-check")
                continue
            out = _rc_git(["log", "-1", "--format=%H %T %ct %P", full])
            f = (out or "").split()
            if len(f) < 3:
                continue
            add("유도", f"검토 key {key} 의 evidence_sha {full[:12]}: git 에 커밋으로 실재 · tree {f[1][:12]}", "git cat-file --batch-check + git log %T", "", "link")
            gates_for(full, f[1], f[3:])
        # 기준 근거 글자 → 커밋·시험 파일
        ev_text = " ".join(str(v.get("evidence") or "") for v in crit.values() if isinstance(v, dict))
        ev_text += " " + " ".join(str(v.get("evidence") or "") for _n, b in blocks
                                  for v in (b.get("criteria") if isinstance(b.get("criteria"), dict) else {}).values() if isinstance(v, dict))
        real = commits_of(hexes(ev_text) - {key})
        shas = sorted({v for v in real.values() if v})
        for full in shas:
            amb = f"모호(후보 {len(shas)}개) · " if len(shas) > 1 else ""
            add("추정-글자", f"{amb}검토 key {key} 의 기준 근거 ↔ 커밋 {full[:12]}: 근거 글자에 SHA 있음(git 에 실재)",
                STATE + ":review_items_criteria.evidence + git cat-file --batch-check", "", "ambig" if len(shas) > 1 else "link")
        not_commit = sorted(t for t, v in real.items() if not v)
        if not_commit:
            add("유도", f"검토 key {key} 의 기준 근거 글자 토큰 {len(not_commit)}개는 git 에 커밋으로 실재하지 않음(날짜·다른 식별자일 수 있음) → 커밋으로 잇지 않음(거부)",
                "git cat-file --batch-check", "예: " + " ".join(not_commit[:5]), "reject")
        tests = sorted(set(re.findall(r"test_[A-Za-z0-9_]+\.py", ev_text)))
        for t in tests:
            if (root / ".claude" / "scripts" / "tests" / t).is_file():
                add("추정-글자", f"검토 key {key} 의 기준 근거 ↔ 시험 파일 {t}: 근거 글자에 이름 있음 · 파일 존재", STATE + ":review_items_criteria.evidence + .claude/scripts/tests/", "", "link")
            else:
                add("UNKNOWN", f"검토 key {key} 의 기준 근거에 적힌 시험 파일 {t}: 이 작업본에 파일 기록 없음", ".claude/scripts/tests/")
        if crit or blocks:
            add("UNKNOWN", f"검토 key {key}: 기준 ↔ 그 기준을 실제로 돌린 시험 실행(nodeid): 근거가 자유 문장이라 실행 기록으로 잇는 필드 없음(기록 없음)", STATE + ":review_items_criteria.evidence")
        # key 를 적은 원장·trace
        cands = [r for r in reqs if key in json.dumps(r, ensure_ascii=False, default=str)]
        for r in cands:
            amb = f"모호(후보 {len(cands)}개) · " if len(cands) > 1 else ""
            add("추정-글자", f"{amb}검토 key {key} ↔ 요청 {rname(r)}: 원장 글자에 key 있음", LEDGER + ":requests[]", "", "ambig" if len(cands) > 1 else "link")
        hits, _inv = scan(key)
        for tid, n in sorted(hits.items()):
            owner = by_event.get(tid) or []
            who = " · ".join(rname(r) for r in owner) if owner else "원장에 없는 trace_id"
            amb = f"모호(후보 {len(hits)}개) · " if len(hits) > 1 else ""
            add("추정-글자", f"{amb}검토 key {key} ↔ trace {tid}: 이벤트 {n}줄의 글자에 key 있음 → {who}", TRACE + ":detail/step/evidence", "",
                "ambig" if len(hits) > 1 else "link")
        if not cands and not hits:
            add("UNKNOWN", f"검토 key {key} ↔ 요청·trace(글자): 이 key 를 적은 원장·trace 기록 없음", LEDGER + " · " + TRACE)

    # ── 입력 분류 ──
    if not ref:
        add("UNKNOWN", "식별자가 비어 있음 → 재구성할 대상 없음", "명령 인자")
    elif re.fullmatch(r"[Rr]\d+", ref):
        ents = [r for r in reqs if str(r.get("id") or "").upper() == ref.upper()]
        if not ents:
            add("UNKNOWN", f"요청 {ref.upper()}: 원장에 그 R 번호 기록 없음", LEDGER + ":requests[].id")
        elif len(ents) > 1:
            for r in ents:
                add("관측", f"모호(후보 {len(ents)}개) · R 번호 {ref.upper()} 가 원장에 여러 번 있음(재사용) → 하나를 고르지 않음: {rname(r)} · 세션 {r.get('session_id') or '없음'}",
                    LEDGER + ":requests[].id", "", "ambig")
            for r in ents:
                sec_request(r, str(r.get("event_id") or ""))
        else:
            tid = _resolve(ref)
            sec_request(ents[0], tid if ents[0].get("event_id") else "")
    else:
        hexlike = bool(re.fullmatch(r"[0-9a-fA-F]{7,40}", ref))
        full = commits_of({ref.lower()}).get(ref.lower()) if hexlike else None
        is_key = bool(state_key_tables(ref)) or any(isinstance(a, dict) and a.get("key") == ref for a in st.get("review_approvals") or []) \
            or (hexlike and bool(review_blocks(ref)[0]))
        ents = by_event.get(ref) or []
        has_trace = bool(ents) or bool(events(ref))
        kinds = [k for k, v in (("커밋", full), ("검토 key", is_key), ("추적번호", has_trace)) if v]
        if len(kinds) > 1:
            add("관측", f"모호(후보 {len(kinds)}개) · 입력 {ref} 가 여러 종류의 식별자와 일치({' · '.join(kinds)}) → 전부 따로 재구성", "git · " + STATE + " · " + LEDGER, "", "ambig")
        if full:
            sec_commit(full)
        if is_key:
            sec_key(ref)
        if len(ents) > 1:
            for r in ents:
                add("관측", f"모호(후보 {len(ents)}개) · event_id {ref} 가 원장 요청 여러 개에 있음 → 충돌 · 고르지 않음: {r.get('id')}", LEDGER + ":requests[].event_id", "", "ambig")
        if has_trace:
            for r in ents or [None]:
                sec_request(r, ref)
        if hexlike and not kinds:
            add("유도", f"입력 {ref}: git 에 커밋으로 실재하지 않음(또는 git 조회 불가·앞자리 중복) → 커밋으로 다루지 않음(거부)", "git cat-file --batch-check", "", "reject")
        if not kinds:
            add("UNKNOWN", f"입력 {ref}: 커밋·검토 key·원장 event_id·trace_id 어느 기록과도 일치하지 않음(기록 없음)", "git · " + STATE + " · " + LEDGER + " · " + TRACE)

    stat = {k: sum(1 for x in rows if x[4] == k) for k in ("link", "broken", "reject", "ambig")}
    linked = [x[0] for x in rows if x[4] == "link"]
    weakest = max(linked, key=_RC_GRADES.index) if linked else "UNKNOWN"
    add("유도", f"요약: 이은 연결 {stat['link']} · 끊긴 연결(UNKNOWN) {stat['broken']} · 거부 {stat['reject']} · 모호 {stat['ambig']}"
        f" · 이은 연결 중 가장 약한 등급 = {weakest}", "위 줄 집계")
    head = f"재구성 결과 · 증거 아님 [유도] 입력 {ref or '(없음)'} · 아래 줄은 기록을 읽어 이은 것이며 판정이 아님 (출처: trace.py reconstruct · 읽기 전용)"
    lines = [head] + [f"[{g}] {t} (출처: {s})" + (f" 기록값: {rec}" if rec else "") for g, t, s, rec, _k in rows]
    # 가림: 사용자 홈 경로 → <HOME> · 비밀 → redact.mask (가림 실패면 원문 대신 버림)
    homes = {str(Path.home()), Path.home().as_posix()}
    out = []
    for ln in lines:
        ln = ln.replace("\r", " ").replace("\n", " ")
        for h in homes:
            if len(h) > 3:
                ln = ln.replace(h, "<HOME>")
        ln = re.sub(r"(?i)\b[A-Z]:[\\/]+Users[\\/]+[^\\/\s\"']+", "<HOME>", ln)
        ln = re.sub(r"(?<![\w.])/(?:home|Users)/[^/\s\"']+", "<HOME>", ln)
        out.append(ln)
    masked = str(_mask("\n".join(out))).split("\n")
    if len(masked) != len(out):
        masked = [out[0].split(" [유도]")[0] + " [UNKNOWN] 출력 가림 실패로 나머지 줄 생략 (출처: lib/redact.py)"]
    return {"ref": ref, "lines": masked, "linked": stat["link"], "broken": stat["broken"], "rejected": stat["reject"],
            "ambiguous": stat["ambig"], "weakest": weakest}


def _fmt(e: dict) -> str:
    t = datetime.fromtimestamp(e.get("ts") or 0).strftime("%H:%M:%S")
    ms = f" {e['duration_ms']:.0f}ms" if isinstance(e.get("duration_ms"), (int, float)) else ""
    err = f" · 오류: {e['error'][:120]}" if e.get("error") else ""
    ev = f" · 근거: {e['evidence']}" if e.get("evidence") else ""
    return f"{t} [{e.get('kind')}] {e.get('step') or ''} → {e.get('status')}{ms}{err}{ev}"


def _cli(argv: list) -> int:
    import sys as _sys
    cmd = argv[0] if argv else "show"
    if cmd == "init-db":   # 표 만들기 — 운영 orca.db 에는 승인 후에만 (격리 사본·시험은 경로 지정)
        db = Path(argv[1]) if len(argv) > 1 else _orch_names.state_db_path(_root())
        c = _sqlite3.connect(str(db))
        c.executescript(TRACE_SCHEMA)
        c.close()
        print(f"trace_events 준비: {db}")
        return 0
    if cmd == "emit":
        a = json.loads(argv[1]) if len(argv) > 1 else {}
        print(emit(**a))
        return 0
    if cmd == "hook-failure":   # PostToolUseFailure 훅 입력(stdin) → 실패 시도 기록
        try:
            p = json.loads(_sys.stdin.read() or "{}")
        except ValueError:
            p = {}
        ti = p.get("tool_input") or {}
        brief = ti.get("command") or ti.get("file_path") or ""
        # 12-26 R375 B14: 가린 뒤 자른다 (먼저 자르면 경계에 걸친 토큰이 20자 미만 조각으로 남아 가림 패턴에 안 걸림)
        # 12-26 설계 검증 5차 D7: 가림 정규식이 긴 본문에서 제곱으로 느려짐(64KB 15초) → 자를 길이 + 여유 약 3KB 까지만 가림
        emit("tool", step=p.get("tool_name") or "tool", status="fail", error=_mask(str(p.get("error") or p.get("tool_response") or "")[:4096])[:1000],
             detail={"input": _mask(str(brief)[:3372])[:300]}, evidence="transcript:" + str(p.get("tool_use_id") or ""))
        return 0
    if cmd == "current":
        print(json.dumps(get_current(), ensure_ascii=False))
        return 0
    if cmd == "show":
        ref = argv[1] if len(argv) > 1 else (get_current() or {}).get("trace_id", "")
        if not ref:
            print("추적번호 없음 (current-trace.json 비어 있음)")
            return 1
        evs = events(ref)
        print(f"== 추적 {ref} → {_resolve(ref)} · 이벤트 {len(evs)}건")
        for e in evs:
            print("  " + _fmt(e))
        for ch in chains(evs):
            fails = " / ".join((f.get("error") or "오류 기록 없음")[:60] for f in ch["failures"])
            ok = _fmt(ch["success"]) if ch["success"] else "성공 기록 없음 (UNKNOWN)"
            print(f"  ⤷ 실패 {len(ch['failures'])}회 [{ch['kind']}:{ch['step']}] ({fails}) → {ok}")
        return 0
    if cmd == "reconstruct":   # 읽기 전용 재구성 — 표준 출력만 (파일·원장·DB·git 에 쓰지 않음)
        if len(argv) < 2:
            print("사용: trace.py reconstruct <R번호|event_id|커밋 SHA|검토 key>")
            return 64
        try:
            _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        print("\n".join(reconstruct(argv[1])["lines"]))
        return 0
    if cmd == "demo":
        return _demo()
    print("사용: trace.py show [추적번호|R번호] | reconstruct <R번호|event_id|커밋 SHA|검토 key> | current | init-db [db] | emit '{json}' | hook-failure < stdin")
    return 64


def _demo():
    tracer = Tracer(__name__)
    tracer.logger.info("Tracer initialized", trace_id=tracer.trace_id)

    # Test span operations
    with tracer.span("test_operation_1", component="demo") as span_id:
        time.sleep(0.1)
        tracer.set_span_attribute(span_id, "status", "in_progress")

    # Manual span
    sid = tracer.span_start("test_operation_2", retry_count=0)
    time.sleep(0.05)
    tracer.set_span_attribute(sid, "result", "success")
    tracer.span_end(sid)

    # Export
    print("\n=== Trace Summary ===")
    print(f"Trace ID: {tracer.trace_id}")
    print(f"Total spans: {len(tracer.spans)}")
    for span in tracer.spans.values():
        print(f"  - {span.name} ({span.duration_ms:.1f}ms) [{span.status}]")

    tracer.save_spans()
    print("\n[OK] Traces saved to: .claude/logs/")


    return 0


if __name__ == "__main__":
    import sys as _s
    raise SystemExit(_cli(_s.argv[1:]))
