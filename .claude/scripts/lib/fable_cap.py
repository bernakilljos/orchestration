#!/usr/bin/env python3
"""fable_cap.py — Fable 계열(Fable·Mythos) 주간 사용 비중 상한 (계정 단위 · 2026-12-18 R375 긴급 설계).

왜 새로 두나 (실측 재현 2026-12-18):
  종전 route.py --check 의 Fable 상한은 «일 USD 한도 × 50%» 라서 ① 모델 id 별로 따로 합산(5.2 $3 + 5.1 $3 허용)
  ② 일 한도 NULL 이면 상한 자체가 없음 ③ 비용 NULL 은 $0 취급 ④ 프로젝트·계정 경계 없음.
  Anthropic 요금제의 Fable 상한은 «주간 사용량의 50%» 라서 일 USD 와 다른 척도 — 혼용 금지.

정의 (정책 기록 = 매 판정 결과에 포함):
  범위   : 이 계정(CLAUDE_CONFIG_DIR) 의 모든 프로젝트 — 원장 <설정폴더>/state/fable-weekly.db
  분모   : 같은 기간 모든 모델의 기록된 비용(USD) 합 + 미정산 예약액
  분자   : Fable 계열(이름에 fable|mythos · 또는 registry tier mythos_class/access_gated) 합산 + 미정산 예약액
  기간   : rate-limits.json seven_day.resets_at 이 유효하면 (resets_at-7일 .. 지금) · 없으면 최근 7일 이동창
  상한   : ai-registry.yaml fable_weekly_policy.cap_pct (기본 50 · 코드가 올리지 않음) · FABLE_WEEKLY_CAP_PCT 로 명시 설정 시만 다른 값
  보류   : 현재 비중 >= 상한 · 예약 반영 비중 > 상한 · 비용 불명(토큰 있는데 cost NULL · 예약 추정 비용 없음) ·
           원장·metrics 읽기 실패 · 분모 0 · 원장이 오래됨(--check 경로) → 신규 Fable 자동 호출 보류 + 대체 모델 안내
예약 : reserve(request_id) → 같은 request_id 재시도는 같은 예약(이중 계산 X) → settle(request_id, usd) 실측 정산(재정산도 1건).
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_env import config_dir  # noqa: E402

FALLBACK = "claude-opus-5-5"
_FAMILY_RE = re.compile(r"fable|mythos", re.I)
_DEFAULT = {"version": "default-2026-12-18", "cap_pct": 50.0, "window_days": 7, "stale_seconds": 21600,
            "reservation_ttl_s": 1800}


def policy() -> dict:
    """정책값 = ai-registry.yaml fable_weekly_policy (없으면 기본) · 환경변수는 명시 설정일 때만."""
    p = dict(_DEFAULT)
    try:
        from ai_registry import _load
        for k, v in ((_load().get("fable_weekly_policy")) or {}).items():
            if v is not None:
                p[k] = v
    except Exception:  # noqa: BLE001
        pass
    env = os.environ.get("FABLE_WEEKLY_CAP_PCT", "").strip()
    if env:
        try:
            p["cap_pct"], p["version"] = float(env), f"{p['version']}+env-override"
        except ValueError:
            pass
    p["cap_pct"] = float(p["cap_pct"])
    return p


def is_fable_family(name: str | None) -> bool:
    if not name:
        return False
    if _FAMILY_RE.search(name):
        return True
    try:
        from ai_registry import get_model
        return ((get_model(name) or {}).get("tier") in ("mythos_class", "access_gated"))
    except Exception:  # noqa: BLE001
        return False


def ledger_path() -> Path:
    env = os.environ.get("FABLE_LEDGER_DB", "").strip()
    return Path(env) if env else config_dir() / "state" / "fable-weekly.db"


def window_start(now: float, days: int) -> tuple[float, str]:
    """(시작 epoch, 기준 설명). 주간 리셋 시각이 유효하면 그 기준 · 아니면 이동창."""
    try:
        import json
        rc = Path(os.environ.get("USAGE_RATE_CACHE") or config_dir() / "state" / "rate-limits.json")
        r = ((json.loads(rc.read_text(encoding="utf-8")) or {}).get("rate_limits") or {}).get("seven_day") or {}
        ra = r.get("resets_at")
        if isinstance(ra, (int, float)) and ra > now:
            return float(ra) - days * 86400, f"plan_reset({int(ra)})"
    except Exception:  # noqa: BLE001
        pass
    return now - days * 86400, "rolling"


def _connect() -> sqlite3.Connection:
    p = ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=15000")
    c.executescript("""
      CREATE TABLE IF NOT EXISTS spend(event_id TEXT PRIMARY KEY, project TEXT, model TEXT, fable INTEGER NOT NULL,
        usd REAL, unknown INTEGER NOT NULL DEFAULT 0, ts REAL NOT NULL, task_id TEXT);
      CREATE TABLE IF NOT EXISTS reservation(request_id TEXT PRIMARY KEY, project TEXT, model TEXT, est_usd REAL,
        status TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, settled_usd REAL, unknown INTEGER NOT NULL DEFAULT 0,
        settled_at REAL);
      CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
    """)
    return c


def _project_id() -> str:
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("ORCHESTRATION_ROOT") or os.getcwd()
    from paths import canon   # 12-24 뿌리 2: 경로 정본 (lib/paths.py · 이 모듈은 lib 를 sys.path 에 넣음)
    return hashlib.sha1(canon(root).encode()).hexdigest()[:10]


def sync_project_metrics(c: sqlite3.Connection, since: float) -> int:
    """이 프로젝트 orca.db metrics → 계정 원장 (event_id 고정 · 여러 번 돌려도 1회만). 읽기 실패는 예외 (호출자가 보류)."""
    from state_db import get_db
    pid, n = _project_id(), 0
    with get_db() as src:
        rows = src.execute("SELECT id, ai, model_id, tokens_in, tokens_out, cost_usd, recorded_at, task_id FROM metrics "
                           "WHERE recorded_at >= ?", (int(since),)).fetchall()
    for r in rows:
        name = r[2] or r[1]
        unknown = 1 if (r[5] is None and ((r[3] or 0) + (r[4] or 0)) > 0) else 0
        usd = float(r[5]) if r[5] is not None else (None if unknown else 0.0)
        cur = c.execute("INSERT OR IGNORE INTO spend(event_id,project,model,fable,usd,unknown,ts,task_id) VALUES(?,?,?,?,?,?,?,?)",
                        (f"{pid}:m:{r[0]}", pid, name, 1 if (is_fable_family(r[2]) or is_fable_family(r[1])) else 0,
                         usd, unknown, float(r[6]), r[7]))
        n += cur.rowcount
    c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_sync',?)", (str(time.time()),))
    return n


def _totals(c, start: float, now: float) -> dict:
    s = c.execute("SELECT COALESCE(SUM(CASE WHEN fable=1 THEN usd END),0) f, COALESCE(SUM(usd),0) t, "
                  "COALESCE(SUM(unknown),0) u, COUNT(CASE WHEN fable=1 THEN 1 END) fn FROM spend WHERE ts>=?",
                  (start,)).fetchone()
    # 미정산 예약 = 추정액을 분자·분모에 함께 (만료된 미정산도 추정액 유지 = 강제 종료 후에도 보수적)
    r = c.execute("SELECT COALESCE(SUM(est_usd),0), COALESCE(SUM(unknown),0) FROM reservation WHERE status='open' AND created>=?",
                  (start,)).fetchone()
    # 정산된 예약 = 실측액(불명이면 추정액). 같은 호출이 metrics 에도 task_id=request_id 로 남으면 metrics 쪽이 정본 → 예약 쪽은 제외(이중 계산 X)
    st = c.execute("SELECT COALESCE(SUM(COALESCE(settled_usd,est_usd)),0), COALESCE(SUM(unknown),0) FROM reservation r "
                   "WHERE status='settled' AND created>=? AND NOT EXISTS (SELECT 1 FROM spend s WHERE s.task_id=r.request_id)",
                   (start,)).fetchone()
    fable = float(s["f"]) + float(r[0]) + float(st[0])
    total = float(s["t"]) + float(r[0]) + float(st[0])
    unknown = int(s["u"]) + int(r[1]) + int(st[1])
    return {"fable_usd": fable, "total_usd": total, "unknown": unknown, "fable_events": int(s["fn"])}


def _verdict(c, now: float, est: float | None, pol: dict, require_est: bool, check_stale: bool) -> dict:
    start, basis = window_start(now, int(pol["window_days"]))
    t = _totals(c, start, now)
    cap = pol["cap_pct"]
    out = {"cap_pct": cap, "policy_version": pol["version"], "scope": "account", "window_basis": basis,
           "window_start": int(start), "denominator": "all_models_cost_usd_7d+open_reservations",
           "fable_usd": round(t["fable_usd"], 6), "total_usd": round(t["total_usd"], 6), "unknown_events": t["unknown"],
           "fallback": FALLBACK}
    reason = None
    cur = (100.0 * t["fable_usd"] / t["total_usd"]) if t["total_usd"] > 0 else None
    out["share_pct"] = None if cur is None else round(cur, 4)
    if t["unknown"] > 0:
        reason = "UNKNOWN: 비용 불명 이벤트 포함 — 비중 확정 불가"
    elif cur is None:
        reason = "UNKNOWN: 기간 내 기록된 비용 0 — 분모 없음"
    elif check_stale and t["fable_events"] > 0:
        row = c.execute("SELECT v FROM meta WHERE k='last_sync'").fetchone()
        if row is None or now - float(row[0]) > float(pol["stale_seconds"]):
            reason = "STALE: 원장 동기화가 오래됨 — reserve 로 갱신 필요"
    if reason is None and cur >= cap:
        reason = f"CAP: 현재 비중 {cur:.2f}% >= 상한 {cap:g}%"
    if reason is None and require_est:
        if est is None or est <= 0:
            reason = "UNKNOWN: 예약 추정 비용 없음/0 — 호출 전 비중 확정 불가"
        else:
            proj = 100.0 * (t["fable_usd"] + est) / (t["total_usd"] + est)
            out["projected_pct"] = round(proj, 4)
            if proj > cap:
                reason = f"CAP: 이 호출 반영 시 {proj:.2f}% > 상한 {cap:g}%"
    out["ok"], out["reason"] = reason is None, reason
    return out


def check(now: float | None = None) -> dict:
    """가벼운 조회 (원장만 읽음 · metrics 동기화 안 함). 신규 호출 직전 권위 경로는 reserve()."""
    now = time.time() if now is None else now
    try:
        if not ledger_path().exists():      # 원장이 아직 없음 = 이 계정에서 reserve 경로를 한 번도 안 탐 → 미측정 표기 (파일을 만들지 않는다)
            return {"ok": True, "measured": False, "reason": "NOT_MEASURED: 원장 없음 — 신규 Fable 호출은 --fable-reserve 필수",
                    "fallback": FALLBACK}
        c = _connect()
        try:
            return _verdict(c, now, None, policy(), require_est=False, check_stale=True)
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"UNKNOWN: 원장 읽기 실패 ({type(e).__name__}: {e})", "fallback": FALLBACK}


def reserve(request_id: str, model: str, est_usd: float | None, now: float | None = None) -> dict:
    """원자적 예약 (BEGIN IMMEDIATE: 두 프로젝트·프로세스가 동시에 불러도 순서대로). 같은 request_id 재시도 = 같은 예약."""
    now = time.time() if now is None else now
    pol = policy()
    try:
        c = _connect()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"UNKNOWN: 원장 열기 실패 ({type(e).__name__}: {e})", "fallback": FALLBACK}
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            start, _ = window_start(now, int(pol["window_days"]))
            sync_project_metrics(c, start)
            old = c.execute("SELECT * FROM reservation WHERE request_id=?", (request_id,)).fetchone()
            if old is not None:
                v = _verdict(c, now, None, pol, require_est=False, check_stale=False)
                if old["status"] == "open":                       # 강제 종료 뒤 재시도 = 같은 예약 연장 (이중 계산 X)
                    c.execute("UPDATE reservation SET expires=? WHERE request_id=?", (now + pol["reservation_ttl_s"], request_id))
                v.update(reused=True, request_id=request_id, status=old["status"])
                if old["status"] == "released":
                    v.update(ok=False, reason="이미 해제된 예약 — 새 request_id 로 요청")
                c.execute("COMMIT")
                return v
            v = _verdict(c, now, est_usd, pol, require_est=True, check_stale=False)
            if v["ok"]:
                c.execute("INSERT INTO reservation(request_id,project,model,est_usd,status,created,expires) VALUES(?,?,?,?, 'open',?,?)",
                          (request_id, _project_id(), model, float(est_usd), now, now + pol["reservation_ttl_s"]))
                v.update(request_id=request_id, status="open", reused=False)
            c.execute("COMMIT")
            return v
        except Exception:
            c.execute("ROLLBACK")
            raise
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"UNKNOWN: 예약 실패 ({type(e).__name__}: {e})", "fallback": FALLBACK}
    finally:
        c.close()


def settle(request_id: str, usd: float | None, now: float | None = None) -> dict:
    """실측 정산. usd=None 이면 비용 불명 — 예약 추정액 유지 + unknown 표시(이후 신규 Fable 보류).
    같은 request_id 재정산 = 그 1건을 덮어씀(합산 X · 중복 이벤트·재시도 안전). metrics 에 task_id=request_id 로 같은 호출이
    남으면 metrics 쪽이 정본이라 예약 정산액은 집계에서 빠진다."""
    now = time.time() if now is None else now
    try:
        c = _connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM reservation WHERE request_id=?", (request_id,)).fetchone()
            if row is None:
                c.execute("ROLLBACK")
                return {"ok": False, "reason": "예약 없음"}
            if usd is None:
                c.execute("UPDATE reservation SET status='settled', unknown=1, settled_at=? WHERE request_id=?", (now, request_id))
            else:
                c.execute("UPDATE reservation SET status='settled', unknown=0, settled_usd=?, settled_at=? WHERE request_id=?",
                          (float(usd), now, request_id))
            c.execute("COMMIT")
            return {"ok": True, "request_id": request_id, "status": "settled", "unknown": usd is None}
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"정산 실패 ({type(e).__name__}: {e})"}


def release(request_id: str) -> dict:
    """호출을 시작하지 않았을 때 예약 해제 (0 정산)."""
    try:
        c = _connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            n = c.execute("UPDATE reservation SET status='released', settled_usd=0, unknown=0 WHERE request_id=? AND status='open'",
                          (request_id,)).rowcount
            c.execute("COMMIT")
            return {"ok": n == 1, "request_id": request_id}
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"해제 실패 ({type(e).__name__}: {e})"}
