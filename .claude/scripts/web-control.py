#!/usr/bin/env python3
"""90차 웹 관제 — 최소 수직 (읽기 전용 · loopback · 완료 후 닫기).

기존 원장만 읽는다 (새 상태 엔진 X):
  .claude/state/request-ledger.json      이 세션 요청·하위 항목·검증 결과
  .ai-collab/state.json + git HEAD blob  협업 지시 수신(ACK) 버전 일치 여부
  .claude/state/gate-isolated*.running.json · regression-gate.json  회귀 진행·결과
  .claude/logs/merge-to-target-runs.jsonl  전파 대상별 결과

명령:
  serve                 127.0.0.1 동적 포트 서버 (유휴 시 스스로 종료)
  open [--request R]    서버 재사용·없으면 기동 → 열린 탭이 없을 때만 브라우저 1회
  snapshot [--text]     같은 판정을 JSON / 텍스트(GUI 없는 환경)로 출력

계약: 닫기 = 화면만 닫음 (원장·작업·프로세스 변경 X) · 분모 확정 때만 % · 미측정은 UNKNOWN.
끄기: ORCH_WEB_CONTROL=0
"""
from __future__ import annotations

import argparse
import hmac
import html
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STATE = ROOT / ".claude" / "state"
SERVER_FILE = STATE / "web-control.json"
IDLE_S = int(os.environ.get("ORCH_WEB_CONTROL_IDLE_S", "1800"))
TAB_ALIVE_S = 15          # 이 시간 안에 탭이 조회했으면 새 탭을 열지 않음 (탭이 스스로 갱신)
STALE_S = 6 * 3600        # 요청이 이보다 오래 갱신 없으면 STALE
DESC_MAX = 120

sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))


# ── 공통 읽기 ────────────────────────────────────────────────────────────
def _read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _pid_alive(pid) -> bool | None:
    try:
        import proc_lock
        st = proc_lock.pid_state(int(pid))
        return {"alive": True, "dead": False}.get(st)
    except Exception:
        return None


def _git(*args) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", timeout=10,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


_TAG = __import__("re").compile(r"</?[A-Za-z_][\w-]*(?:\s[^<>]*)?>")


def _short(text: str) -> str:
    t = " ".join(_TAG.sub(" ", str(text or "")).split())   # 붙여넣기 표지 등 태그는 표시하지 않음
    return t if len(t) <= DESC_MAX else t[:DESC_MAX] + "…"


# ── 단계 판정 ────────────────────────────────────────────────────────────
DONE, RUN, WAIT, FAIL, NA, UNK = "완료", "진행 중", "대기", "실패", "해당 없음", "미측정"


def _pick_request(ledger: dict, rid: str | None) -> dict | None:
    reqs = [r for r in (ledger or {}).get("requests", []) if isinstance(r, dict)]
    if rid:
        return next((r for r in reversed(reqs) if r.get("id") == rid), None)
    ex = [r for r in reqs if r.get("classification") in ("execute", "redo")]
    open_ = [r for r in ex if r.get("status") not in ("done", "completed", "cancelled")]
    return (open_ or ex or [None])[-1]


def _items(req: dict) -> tuple[int, int] | None:
    items = req.get("items")
    if not isinstance(items, list) or not items:
        return None
    done = sum(1 for i in items if isinstance(i, dict) and i.get("state") in ("done", "na"))
    return done, len(items)


def _start_epoch(v) -> float | None:
    """proc_lock.proc_start 는 Windows FILETIME(1601-01-01 기준 100ns) 문자열 — epoch 초로 바꿔 비교 (12-14 실측: 그대로 비교해 살아 있는 게이트를 재사용 pid 로 오판)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f / 1e7 - 11644473600 if f > 1e14 else f


def _gate() -> dict:
    running, stopped = [], []
    for p in sorted(STATE.glob("gate-isolated*.running.json")):
        d = _read_json(p, {}) or {}
        pid, started = d.get("pid"), d.get("started")
        alive = _pid_alive(pid) if pid else False
        if alive:
            try:
                import proc_lock
                ps = _start_epoch(proc_lock.proc_start(int(pid)))
                if ps and started and ps > float(started) + 5:
                    alive = False          # pid 재사용 (표시 파일보다 늦게 시작한 다른 프로세스)
            except Exception:
                pass
        if alive:
            running.append({"tree": str(d.get("tree", ""))[:12], "since": started})
        elif pid and d.get("tree"):
            # 2026-12-15 R375 d65df684: 실행 표시만 남고 프로세스 없음 + 그 트리 결과 없음 = 중단(취소·강제 종료) · 결과가 있으면 정상 종료 뒤 남은 표시
            tr = str(d.get("tree"))
            if not (STATE / f"regression-gate.{tr[:12]}.json").exists():
                stopped.append({"tree": tr[:12], "since": started})
    last = _read_json(STATE / "regression-gate.json", {}) or {}
    return {"running": running, "stopped": stopped,
            "last_status": last.get("status") or UNK,
            "last_kind": _gate_kind(last),
            "last_tree": str(last.get("tree", ""))[:12],
            "last_reason": _short(last.get("reason", "")),
            "last_at": last.get("tested_at") or last.get("at"),
            "runs": _gate_runs({r["tree"] for r in running})}


def _gate_runs(running: set, limit: int = 3) -> list[dict] | None:
    """d65df684 (12-17) 재시작·중단 구분: 격리 게이트가 실제로 시작할 때 남기는 기록(logs/gate-reuse.log «run»)과 트리별 결과 파일 대조.
    같은 트리 시작이 2번 이상 = 재시작 · 결과 없고 실행 중 아님 = 중단. 기록 파일 없음 = None (미관측)."""
    try:
        with open(ROOT / ".claude" / "logs" / "gate-reuse.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))                       # 끝부분만 (bounded)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    seen: dict[str, dict] = {}
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("event") == "run" and d.get("tree"):
            t = str(d["tree"])[:12]
            n = seen.pop(t, {}).get("starts", 0)                   # 마지막 시작 순서로 다시 넣음
            seen[t] = {"tree": t, "starts": n + 1, "at": d.get("at")}
    out = list(seen.values())[-limit:][::-1]
    for r in out:
        f = STATE / f"regression-gate.{r['tree']}.json"
        r["state"] = ("실행 중" if r["tree"] in running else _gate_kind(_read_json(f, {}) or {}) if f.exists() else "중단(결과 없음)")
        r["restarted"] = r["starts"] > 1
    return out


_TIMEOUT_RX = __import__("re").compile(r"시간\s*초과|TimeoutExpired|rc=-1")
_RESOURCE_RX = __import__("re").compile(r"메모리\s*보류|자원|admission|예약|rc=-2|commit\s*여유")


def _gate_kind(last: dict) -> str:
    """2026-12-15 R375 d65df684 «상태 구분 표시»: 기록된 결과(status·reason)만으로 정상·timeout·자원부족·실패·보류 구분 —
    새로 수집하지 않음 · 재시작은 실행 시작 기록으로 _gate_runs 가 구분 · 결과 없음 = UNKNOWN."""
    st, why = str(last.get("status") or ""), str(last.get("reason") or "")
    if not st:
        return UNK
    if st == "pass":
        return "정상"
    if _TIMEOUT_RX.search(why):
        return "timeout"
    if _RESOURCE_RX.search(why):
        return "자원부족"
    return {"regression": "실패(신규 회귀)", "syntax_error": "실패(문법)", "preexisting": "기존 실패만",
            "blocked": "보류(전체 실행에서만 실패)", "incomplete_staging": "보류(동반 파일 누락)",
            "unverified": "미검증", "skip": "건너뜀"}.get(st, st)


def _collab(head_tree_reader=_git) -> list[dict]:
    st = _read_json(ROOT / ".ai-collab" / "state.json", {}) or {}
    reqs = [(rid, r) for rid, r in (st.get("requests") or {}).items() if isinstance(r, dict) and r.get("answered")]
    reqs.sort(key=lambda x: x[1].get("reported_at") or "", reverse=True)
    reqs = reqs[:8]                                   # 화면 상한을 먼저 (bounded)
    blobs = {}
    lt = head_tree_reader("ls-tree", "HEAD", ".ai-collab/reviews/", ".ai-collab/requests/")   # git 1회 · 보고 대상은 리뷰·지시 둘 다
    for ln in (lt or "").splitlines():
        parts = ln.split(None, 3)
        if len(parts) == 4:
            blobs[parts[3]] = parts[2]
    out = []
    for rid, r in reqs:
        for path, blob in r["answered"].items():
            cur = blobs.get(path) if blobs else head_tree_reader("rev-parse", f"HEAD:{path}")
            if cur is None:
                ack = UNK
            elif cur == blob:
                ack = "최신 지시에 보고함"
            else:
                ack = "새 지시 있음 · 아직 보고 전"
            out.append({"id": rid, "status": r.get("status") or UNK, "ack": ack,
                        "reported_at": r.get("reported_at"), "review_blob": (cur or "")[:8],
                        "acked_blob": str(blob)[:8], "report_head": str(r.get("head_commit", ""))[:8]})
    return out


def _propagation(kit_head: str | None) -> dict:
    p = ROOT / ".claude" / "logs" / "merge-to-target-runs.jsonl"
    latest: dict[str, dict] = {}
    try:
        lines = p.read_text(encoding="utf-8").splitlines()[-400:]   # 끝부분만 (bounded)
    except Exception:
        lines = []
    for ln in lines:
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if isinstance(d, dict) and d.get("target"):
            latest[d["target"]] = d
    targets = []
    for t, d in latest.items():
        same = bool(kit_head) and d.get("head") == kit_head
        if d.get("status") == "ok":
            state = DONE if same else "구버전 적용"
        elif d.get("status") in ("failed", "rolled_back"):
            state = FAIL
        else:
            state = str(d.get("status") or UNK)
        targets.append({"target": Path(t).name or t, "state": state, "head": str(d.get("head", ""))[:8],
                        "at": d.get("at"), "sec": d.get("sec")})
    targets.sort(key=lambda x: x["target"])
    return {"targets": targets, "known": bool(targets)}


_ANSI = __import__("re").compile(r"\x1b\[[0-9;]*m")
HW_STALE_S = 180


def _resources(now: float) -> dict:
    """상태줄 띠와 같은 원천(band-hw.json · 백그라운드 갱신)을 읽기만 — 여기서 새로 수집하지 않음 (중복 수집 X).
    Commit 은 정본 repair_sandbox.commit_memory (ctypes 1회 · 측정 불가 = measured False)."""
    hw = _read_json(STATE / "band-hw.json", {}) or {}
    ts = float(hw.get("ts") or 0)
    age = (now - ts) if ts else None
    out = {"hw": _ANSI.sub("", str(hw.get("hw") or "")) or UNK,
           "llm": _ANSI.sub("", str(hw.get("llm") or "")) or UNK,
           "age_s": round(age) if age is not None else None,
           "stale": age is None or age > HW_STALE_S, "commit": UNK}
    try:
        import repair_sandbox
        cm = repair_sandbox.commit_memory()
        if cm.get("measured", True) and cm.get("limit_gb"):
            out["commit"] = f"{cm.get('used_gb')}/{cm.get('limit_gb')}GB ({cm.get('percent')}%)"
    except Exception:
        pass
    # 2026-12-15 R375 148979f9 «웹관제표시»: 현재 PC admission(대기 이유)·작업 비용·프로세스 수 — 정본 재사용 (새 수집·상주 X) ·
    #   측정 실패 = UNKNOWN (0·정상으로 채우지 않음)
    out["admission"] = {"level": UNK, "max_parallel": UNK, "reason": UNK, "task_est_gb": UNK}
    try:
        import repair_sandbox
        adm = repair_sandbox.memory_admission() or {}
        out["admission"] = {"level": adm.get("level") or UNK,
                            "max_parallel": adm.get("max_parallel") if adm.get("max_parallel") is not None else UNK,
                            "reason": str(adm.get("reason") or UNK),
                            "task_est_gb": (adm.get("thresholds") or {}).get("task_est_gb", UNK)}
    except Exception:
        pass
    out["procs"] = UNK
    try:
        import independent_verifier
        gc = independent_verifier._gate_conditions()
        if "error" not in gc:
            out["procs"] = f"python {gc.get('python_procs')} · claude {gc.get('claude_procs')}"
    except Exception:
        pass
    return out


def _agents(now: float) -> dict:
    """상태줄 기록 active-agents.json (SubagentStart/Stop 훅) — 끝 시각 없음 = 실행 중 · 최근 끝난 것 상한 5."""
    rows = _read_json(STATE / "active-agents.json", []) or []
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    running = [{"desc": _short(r.get("description") or r.get("type")), "type": r.get("type"),
                "since": r.get("start_ts")} for r in rows if not r.get("end_ts")]
    done = [{"desc": _short(r.get("description") or r.get("type")), "type": r.get("type"),
             "end": r.get("end_ts"), "sec": r.get("duration_s")} for r in rows if r.get("end_ts")]
    done.sort(key=lambda x: x.get("end") or "", reverse=True)
    return {"running": running, "recent": done[:5], "known": bool(rows)}


def _next_work() -> dict:
    st = _read_json(ROOT / ".ai-collab" / "state.json", {}) or {}
    run = [{"id": str(r.get("id", "")), "text": _short(r.get("text", ""))}
           for r in (st.get("runnable") or []) if isinstance(r, dict)][:5]
    return {"runnable": run, "last_poll": st.get("last_poll_hit")}


def _epoch(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _events(ledger: dict, gate: dict, prop: dict, limit: int = 12) -> list[dict]:
    """실제 기록된 이벤트만 (원장 요청 · 회귀 결과 · 전파 대상 결과) — 시각 없는 것은 넣지 않음."""
    ev = []
    for r in (ledger or {}).get("requests", [])[-10:]:
        if isinstance(r, dict) and r.get("classification") in ("execute", "redo"):
            ev.append({"t": _epoch(r.get("ts_epoch")), "src": "요청 원장",
                       "text": f"{r.get('id')} {r.get('status')} · {_short(r.get('desc'))[:60]}"})
    if gate.get("last_at"):
        ev.append({"t": _epoch(gate["last_at"]), "src": "회귀 게이트",
                   "text": f"{gate.get('last_tree')} {gate.get('last_status')}"})
    for t in prop.get("targets", []):
        ev.append({"t": _epoch(t.get("at")), "src": "전파", "text": f"{t['target']} {t['state']} ({t['head']})"})
    ev = [e for e in ev if e["t"]]
    ev.sort(key=lambda e: e["t"], reverse=True)
    return ev[:limit]


def _common_extra(ledger, gate, prop, now) -> dict:
    return {"resources": _resources(now), "agents": _agents(now), "next": _next_work(),
            "events": _events(ledger, gate, prop),
            "ledger_open": sum(1 for r in (ledger or {}).get("requests", [])
                               if isinstance(r, dict) and r.get("classification") in ("execute", "redo")
                               and r.get("status") not in ("done", "completed", "cancelled"))}


def snapshot(rid: str | None = None, now: float | None = None, git=_git) -> dict:
    now = now or time.time()
    ledger = _read_json(STATE / "request-ledger.json", {}) or {}
    req = _pick_request(ledger, rid)
    kit_head = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    gate = _gate()
    prop = _propagation(kit_head)
    collab = _collab(git)

    stages = []
    if not req:
        return {"request": None, "stages": [], "progress": None, "complete": False,
                "close_allowed": False, "gate": gate, "propagation": prop, "collab": collab,
                "kit_head": (kit_head or "")[:8], "at": now, "note": "이 PC 원장에 실행 요청 없음",
                **_common_extra(ledger, gate, prop, now)}

    status = req.get("status") or UNK
    ver = req.get("verification")
    items = _items(req)
    ts = req.get("ts_epoch") or 0
    stale = bool(ts) and status not in ("done", "completed") and now - float(ts) > STALE_S \
        and not gate["running"]

    stages.append(("요청", DONE, req.get("ts")))
    stages.append(("수신 확인", DONE if req.get("event_id") else UNK, "원장 등록"))
    stages.append(("해석", DONE if items else NA, f"하위 요구 {items[1]}개" if items else "번호 항목 없음"))
    if status in ("done", "completed"):
        dev = DONE
    elif status == "approval_required":
        dev = "승인 필요"
    elif status == "cancelled":
        dev = "취소"
    else:
        dev = RUN
    stages.append(("개발", dev, status))
    if gate["running"]:
        v = RUN
    elif ver == "PASS":
        v = DONE
    elif ver in ("FAIL",):
        v = FAIL
    elif ver in ("PARTIAL", "BLOCKED"):
        v = ver
    else:
        v = WAIT
    stages.append(("검증", v, ver or ("회귀 실행 중" if gate["running"] else "기록 없음")))
    # 독립 검토: 이 요청이 협업 지시에 묶였다는 기록이 원장에 있을 때만 판정 (없으면 해당 없음 + 근거)
    link = req.get("collab_request") or req.get("review_key")
    if link:
        c = next((c for c in collab if c["id"] == str(link).split("@")[0]), None)
        stages.append(("독립 검토", (DONE if c and c["status"] == "DONE" else WAIT) if c else UNK, str(link)))
    else:
        stages.append(("독립 검토", NA, "협업 지시 연결 기록 없음"))
    # 전파: 커밋 안 된 변경이 있으면 전파 전 · 커밋됐으면 대상별 현재 HEAD 적용 여부
    if dirty:
        p = WAIT
        pd = "커밋 전 변경 있음 (커밋된 판만 전파)"
    elif not prop["known"]:
        p, pd = UNK, "전파 기록 없음"
    elif all(t["state"] == DONE for t in prop["targets"]):
        p, pd = DONE, f"{len(prop['targets'])}개 대상 현재 HEAD 적용"
    elif any(t["state"] == FAIL for t in prop["targets"]):
        p, pd = FAIL, "실패 대상 있음"
    else:
        p, pd = WAIT, "일부 대상 구버전"
    stages.append(("전파", p, pd))

    blocking = [s for s in stages if s[1] not in (DONE, NA)]
    complete = not blocking and not stale
    stages.append(("완료", DONE if complete else WAIT, "" if complete else f"남은 단계 {len(blocking)}개"))

    progress = None
    if items:
        progress = {"done": items[0], "total": items[1], "pct": round(items[0] * 100 / items[1])}
    return {
        "request": {"id": req.get("id"), "desc": _short(req.get("desc")), "status": status,
                    "verification": ver, "ts": req.get("ts"), "stale": stale,
                    "session": str(req.get("session_id", ""))[:8]},
        "stages": [{"name": n, "state": s, "detail": _short(d or "")} for n, s, d in stages],
        "progress": progress, "complete": complete, "close_allowed": complete,
        "gate": gate, "propagation": prop, "collab": collab,
        "kit_head": (kit_head or "")[:8], "at": now,
        **_common_extra(ledger, gate, prop, now),
    }


def text_view(s: dict) -> str:
    out = []
    r = s.get("request")
    out.append(f"[웹 관제] kit {s.get('kit_head')} · {time.strftime('%H:%M:%S', time.localtime(s['at']))}")
    if not r:
        out.append("  " + s.get("note", ""))
    else:
        out.append(f"  요청 {r['id']} · {r['desc']}" + (" · STALE" if r["stale"] else ""))
        for st in s["stages"]:
            out.append(f"   - {st['name']:<6} {st['state']:<8} {st['detail']}")
        pg = s.get("progress")
        out.append(f"  진행: {pg['done']}/{pg['total']} ({pg['pct']}%)" if pg else "  진행: 분모 미확정 — 단계만 표시")
        out.append("  닫기: " + ("가능 (전부 완료)" if s["close_allowed"] else "불가 (미완료 단계 있음)"))
    for c in s.get("collab", [])[:3]:
        out.append(f"  협업 {c['id']}: {c['status']} · {c['ack']}")
    return "\n".join(out)


# ── 서버 ────────────────────────────────────────────────────────────────
PAGE = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>개발 관제</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#0b1220;--card:#131e30;--line:#30425b;--tx:#e5edf9;--sub:#93a9c5;--dim:#a6b5cb;
--ok:#4ade80;--run:#fbbf24;--bad:#f87171;--unk:#38bdf8;--na:#7b8aa3;--acc:#60a5fa}
*{box-sizing:border-box}body{margin:0;padding:20px 24px;background:var(--bg);color:var(--tx);
font:14px/1.45 'Noto Sans KR','Malgun Gothic',system-ui,sans-serif}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:14px}
h1{font-size:24px;margin:0;font-weight:600}.sub{color:var(--sub);font-size:13px}
.req{margin-top:4px;color:var(--dim);font-size:14px;max-width:100%;overflow-wrap:anywhere}
.right{text-align:right}.right b{color:var(--acc);font-weight:600}
.flow{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:22px;margin:6px 0 18px}
.st{position:relative;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;min-height:92px}
.st:not(:last-child)::after{content:'→';position:absolute;right:-17px;top:36px;color:#8195b1;font-size:16px}
.st h3{margin:0 0 6px;font-size:16px;font-weight:600}.st .s{font-size:14px;font-weight:600}
.st .d{font-size:12px;color:var(--sub);margin-top:4px;overflow-wrap:anywhere}
.완료{color:var(--ok)}.진행{color:var(--run)}.실패{color:var(--bad)}.미측정{color:var(--unk)}.대기,.해당{color:var(--dim)}
.st.cur{border-color:var(--run)}.st.fail{border-color:var(--bad)}.st.ok{border-color:#2f6b47}
.grid3{display:grid;grid-template-columns:1fr 1.05fr 1.1fr;gap:16px;margin-bottom:16px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;min-width:0}
.card h2{font-size:17px;margin:0 0 10px;font-weight:600;display:flex;justify-content:space-between;gap:8px}
.card h2 small{font-size:12px;color:var(--sub);font-weight:400}
.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:13px}.kv dt{color:var(--sub)}.kv dd{margin:0;overflow-wrap:anywhere}
.bar{height:10px;background:#0e1726;border:1px solid var(--line);border-radius:6px;overflow:hidden;margin:8px 0 4px}
.bar i{display:block;height:100%;background:var(--ok)}
table{width:100%;border-collapse:collapse;font-size:13px}th{color:var(--sub);font-weight:500;text-align:left}
th,td{padding:6px 8px;border-bottom:1px solid #22324a;vertical-align:top;overflow-wrap:anywhere}
ul{margin:0;padding-left:18px;font-size:13px}li{margin:2px 0}
.ev{display:grid;grid-template-columns:1.4fr 1fr;gap:16px}.ev time{color:var(--sub);font-variant-numeric:tabular-nums;margin-right:8px}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border:1px solid var(--line);border-radius:6px;color:var(--sub);margin-right:6px}
footer{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:4px}
button{background:#1d4ed8;color:#fff;border:0;border-radius:8px;padding:9px 18px;font-size:14px;cursor:pointer}
button[disabled]{background:#26344b;color:#7b8aa3;cursor:not-allowed}
@media (max-width:1280px){.flow{grid-template-columns:repeat(4,minmax(0,1fr))}.st:nth-child(4n)::after{content:''}.grid3{grid-template-columns:1fr 1fr}}
@media (max-width:760px){body{padding:12px}.flow{grid-template-columns:1fr 1fr;gap:14px}.st::after{content:''!important}
.grid3,.grid2,.ev{grid-template-columns:1fr}.right{text-align:left}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style></head><body>
<header><div><h1>개발 관제</h1><div class="req" id="req">불러오는 중…</div></div>
<div class="right sub"><b>로컬 관제</b> · 127.0.0.1 전용<br><span id="head"></span></div></header>
<section class="flow" id="flow" aria-label="작업 흐름"></section>
<section class="grid3">
 <div class="card"><h2>진행률 · 현재 요청 <small id="pscope"></small></h2><div id="prog"></div></div>
 <div class="card"><h2>Agent · 회귀시험 <small id="agsub"></small></h2><div id="ag"></div></div>
 <div class="card"><h2>시스템 자원 <small id="rsub"></small></h2><dl class="kv" id="res"></dl></div>
</section>
<section class="grid2">
 <div class="card"><h2>협업 지시 · 독립 검토 <small>보고한 리뷰 버전 ↔ 현재 리뷰</small></h2><table id="col"></table></div>
 <div class="card"><h2>전파 대상 · 실제 적용 <small>kit 복사 결과 (대상 실행 검증은 별도)</small></h2><table id="prop"></table></div>
</section>
<section class="card"><h2>최근 이벤트 · 다음 작업 <small>기록된 이벤트만</small></h2>
 <div class="ev"><ul id="evl"></ul><ol id="nxt" style="margin:0;padding-left:18px;font-size:13px"></ol></div></section>
<footer><span class="sub" id="cnote">닫기는 전부 완료됐을 때만 — 화면만 닫고 작업·원장은 그대로</span>
<button id="close" disabled>닫기</button></footer>
<script>
const T="__TOKEN__";const $=id=>document.getElementById(id);
const ICON={'완료':'●','진행 중':'◐','실패':'✕','미측정':'?','대기':'○','해당 없음':'–','승인 필요':'!'};
function esc(x){return String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function cls(s){return s.startsWith('진행')?'진행':s.split(' ')[0]}
function tm(t){return t?new Date(t*1000).toLocaleTimeString():''}
function iso(t){if(!t)return '';const d=new Date(t);return isNaN(d)?esc(t):d.toLocaleString()}
async function tick(){if(document.hidden)return;
 try{const r=await fetch('/api/state?t='+T,{cache:'no-store'});const s=await r.json();
 $('head').textContent='kit '+s.kit_head+' · 갱신 '+tm(s.at);
 const q=s.request;$('req').textContent=q?('요청 '+q.id+' · '+q.desc+(q.stale?' · STALE(오래 갱신 없음)':'')):(s.note||'');
 $('flow').innerHTML=s.stages.length?s.stages.map(x=>{const c=cls(x.state);const k=c==='진행'?'cur':c==='실패'?'fail':c==='완료'?'ok':'';
  return '<div class="st '+k+'"><h3>'+esc(x.name)+'</h3><div class="s '+esc(c)+'">'+(ICON[x.state]||'○')+' '+esc(x.state)+'</div><div class="d">'+esc(x.detail)+'</div></div>'}).join(''):'<div class="sub">표시할 요청 없음</div>';
 const pg=s.progress;$('pscope').textContent=q?('범위: 요청 '+q.id):'';
 $('prog').innerHTML=(pg?('<div style="font-size:26px;font-weight:600">'+pg.pct+'%</div><div class="bar"><i style="width:'+pg.pct+'%"></i></div><div class="sub">하위 요구 '+pg.done+'/'+pg.total+' 완료 (분모 = 원장 하위 요구)</div>')
  :'<div style="font-size:16px;font-weight:600;color:var(--dim)">분모 미확정 — 단계만 표시</div><div class="sub">원장에 하위 요구 번호가 없어 % 를 만들지 않음</div>')
  +'<dl class="kv" style="margin-top:10px"><dt>상태</dt><dd>'+esc(q?q.status:'-')+'</dd><dt>검증</dt><dd>'+esc(q&&q.verification||'기록 없음')+'</dd><dt>열린 요청</dt><dd>'+s.ledger_open+'건 (원장 전체)</dd></dl>';
 const a=s.agents,g=s.gate;$('agsub').textContent=a.known?('실행 '+a.running.length):'기록 없음';
 $('ag').innerHTML='<div class="sub" style="margin-bottom:4px">실행 중 Agent</div>'+(a.running.length?'<ul>'+a.running.map(x=>'<li>◐ '+esc(x.desc)+' <span class="sub">'+iso(x.since)+'~</span></li>').join('')+'</ul>':'<div class="sub">없음</div>')
  +'<div class="sub" style="margin:10px 0 4px">회귀 게이트</div><dl class="kv"><dt>실행 중</dt><dd>'+(g.running.length?g.running.map(x=>esc(x.tree)).join(', '):'없음')+'</dd><dt>최근 결과</dt><dd>'+esc(g.last_tree)+' '+esc(g.last_status)+' · '+esc(g.last_kind)+'</dd>'+((g.stopped||[]).length?'<dt>중단(결과 없음)</dt><dd>'+g.stopped.map(x=>esc(x.tree)).join(', ')+'</dd>':'')+'<dt>최근 실행</dt><dd>'+(g.runs==null?'미관측 (실행 기록 없음)':g.runs.length?g.runs.map(x=>esc(x.tree)+' '+esc(x.state)+(x.restarted?' · 재시작 '+esc(x.starts-1)+'회':'')).join('<br>'):'없음')+'</dd>'+(g.last_reason?'<dt>사유</dt><dd>'+esc(g.last_reason)+'</dd>':'')+'</dl>'
  +(a.recent.length?'<div class="sub" style="margin:10px 0 4px">최근 끝난 Agent</div><ul>'+a.recent.slice(0,3).map(x=>'<li>● '+esc(x.desc)+' <span class="sub">'+(x.sec!=null?x.sec+'초':'')+'</span></li>').join('')+'</ul>':'');
 const rs=s.resources;$('rsub').textContent=rs.age_s!=null?((rs.stale?'STALE · ':'')+rs.age_s+'초 전 측정'):'미측정';
 $('res').innerHTML='<dt>하드웨어</dt><dd>'+esc(rs.hw)+'</dd><dt>Commit</dt><dd>'+esc(rs.commit)+'</dd><dt>Local LLM</dt><dd>'+esc(rs.llm)+'</dd>'
  +'<dt>실행 허용</dt><dd>'+esc(String((rs.admission||{}).level))+' · 동시 '+esc(String((rs.admission||{}).max_parallel))+' · 작업당 '+esc(String((rs.admission||{}).task_est_gb))+'GB</dd>'
  +'<dt>대기 이유</dt><dd>'+esc(String((rs.admission||{}).reason))+'</dd><dt>프로세스</dt><dd>'+esc(String(rs.procs))+'</dd><dt>토큰</dt><dd>미측정 (상태줄 원천만 표시)</dd>';
 $('col').innerHTML='<tr><th>요청</th><th>상태</th><th>수신·보고</th><th>보고 head</th></tr>'+(s.collab.length?s.collab.map(c=>'<tr><td>'+esc(c.id)+'</td><td>'+esc(c.status)+'</td><td>'+esc(c.ack)+'</td><td>'+esc(c.report_head)+'</td></tr>').join(''):'<tr><td colspan=4 class="sub">협업 기록 없음</td></tr>');
 $('prop').innerHTML='<tr><th>대상</th><th>상태</th><th>head</th><th>소요</th><th>시각</th></tr>'+(s.propagation.targets.length?s.propagation.targets.map(t=>'<tr><td>'+esc(t.target)+'</td><td class="'+esc(cls(t.state))+'">'+(ICON[t.state]||'○')+' '+esc(t.state)+'</td><td>'+esc(t.head)+'</td><td>'+(t.sec!=null?esc(t.sec)+'초':'')+'</td><td>'+iso(t.at)+'</td></tr>').join(''):'<tr><td colspan=5 class="sub">전파 기록 없음 (미측정)</td></tr>');
 $('evl').innerHTML=s.events.length?s.events.map(e=>'<li><time>'+tm(e.t)+'</time><span class="tag">'+esc(e.src)+'</span>'+esc(e.text)+'</li>').join(''):'<li class="sub">기록 없음</li>';
 $('nxt').innerHTML=s.next.runnable.length?s.next.runnable.map(n=>'<li>'+esc(n.text)+'</li>').join(''):'<li class="sub">실행 가능 후보 없음</li>';
 $('close').disabled=!s.close_allowed;$('cnote').textContent=s.close_allowed?'전부 완료 — 닫아도 작업·원장은 그대로':'닫기는 전부 완료됐을 때만 — 화면만 닫고 작업·원장은 그대로';
 }catch(e){$('req').textContent='관제 서버 응답 없음 — 작업은 계속됨';}}
$('close').onclick=()=>{window.close();document.body.innerHTML='<p style="padding:24px">관제 화면만 닫았습니다. 작업·원장은 그대로입니다.</p>'};
document.addEventListener('visibilitychange',tick);tick();setInterval(tick,3000);
</script></body></html>"""


class _Srv(ThreadingHTTPServer):
    daemon_threads = True
    token = ""
    last_hit = 0.0
    last_tab = 0.0
    rid = None


class _H(BaseHTTPRequestHandler):
    server: _Srv

    def log_message(self, *a):   # 콘솔·로그 오염 X
        pass

    def _deny(self, code=403):
        self.send_response(code)
        self.end_headers()

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host", "") not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{h}" for h in allowed}

    def do_GET(self):
        if not self._host_ok():
            return self._deny(403)
        u = urlparse(self.path)
        tok = (parse_qs(u.query).get("t") or [""])[0]
        if u.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if u.path == "/health":
            self.server.last_hit = time.time()
            body = json.dumps({"ok": True, "tab_age": time.time() - self.server.last_tab}).encode()
            ctype = "application/json"
        elif not hmac.compare_digest(tok, self.server.token):
            return self._deny(403)
        elif u.path == "/":
            self.server.last_hit = time.time()
            body = PAGE.replace("__TOKEN__", html.escape(self.server.token)).encode("utf-8")
            ctype = "text/html; charset=utf-8"
        elif u.path == "/api/state":
            self.server.last_hit = self.server.last_tab = time.time()
            body = json.dumps(snapshot(self.server.rid), ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        else:
            return self._deny(404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)


def serve(rid: str | None = None) -> int:
    srv = _Srv(("127.0.0.1", 0), _H)
    srv.token = secrets.token_urlsafe(24)
    srv.rid = rid
    srv.last_hit = time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    info = {"pid": os.getpid(), "port": srv.server_address[1], "token": srv.token, "started": time.time()}
    tmp = SERVER_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(info), encoding="utf-8")
    os.replace(tmp, SERVER_FILE)

    def _idle():
        while True:
            time.sleep(min(30, IDLE_S))
            if time.time() - srv.last_hit > IDLE_S:
                srv.shutdown()
                return
    threading.Thread(target=_idle, daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        cur = _read_json(SERVER_FILE, {}) or {}
        if cur.get("pid") == os.getpid():
            try:
                SERVER_FILE.unlink()
            except OSError:
                pass
    return 0


def _probe(info: dict) -> dict | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/health", timeout=2) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def _spawn_server(rid: str | None) -> None:
    """창 방지 정본 hooks/prompt/_common.child_creationflags (R363·R376 — DETACHED 는 NO_WINDOW 를 무효화하므로 쓰지 않음)
    · 작업 묶음 밖(BREAKAWAY)으로 띄워 훅 종료 뒤에도 서버가 남게 하고, 막힌 환경이면 한 번 더 (statusline _spawn_refresh 와 같은 방식)."""
    argv = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "serve"]
    if rid:
        argv += ["--request", rid]
    base = 0
    if os.name == "nt":
        try:
            sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
            from _common import child_creationflags
            base = child_creationflags()
        except Exception:
            base = 0x08000000
    for flags in ((base | 0x00000200 | 0x01000000, base | 0x00000200) if os.name == "nt" else (0,)):
        try:
            subprocess.Popen(argv, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, creationflags=flags,
                             start_new_session=(os.name != "nt"))
            return
        except OSError:
            continue


def open_control(rid: str | None = None, browser=None, wait_s: float = 8.0) -> dict:
    """서버 재사용(없으면 기동) → 살아 있는 탭이 없을 때만 브라우저를 연다. 실패해도 개발은 막지 않는다."""
    info = _read_json(SERVER_FILE, {}) or {}
    health = _probe(info) if info.get("port") and _pid_alive(info.get("pid")) else None
    started = False
    if not health:
        _spawn_server(rid)
        started = True
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(0.2)
            info = _read_json(SERVER_FILE, {}) or {}
            if info.get("port") and info.get("pid") and (health := _probe(info)):
                break
    if not health:
        return {"ok": False, "reason": "서버 기동 확인 실패", "started": started}
    url = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
    if health.get("tab_age", 1e9) < TAB_ALIVE_S:
        return {"ok": True, "opened": False, "reason": "열린 탭이 스스로 갱신 중", "url": url, "started": started}
    try:
        if browser is None:
            import webbrowser
            opened = webbrowser.open(url, new=2)
        else:
            opened = browser(url)
    except Exception as e:  # 브라우저 없음 — 개발은 계속
        opened = False
        return {"ok": True, "opened": False, "reason": f"브라우저 실행 실패: {type(e).__name__}", "url": url}
    return {"ok": True, "opened": bool(opened), "url": url, "started": started}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["serve", "open", "snapshot"])
    ap.add_argument("--request")
    ap.add_argument("--text", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return serve(a.request)
    if a.cmd == "open":
        if os.environ.get("ORCH_WEB_CONTROL", "1") == "0":
            return 0
        r = open_control(a.request)
        print(json.dumps({k: v for k, v in r.items() if k != "url"}, ensure_ascii=False))
        return 0
    s = snapshot(a.request)
    print(text_view(s) if a.text else json.dumps(s, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
