"""ops_metrics.py — 운영 관측성 집계 (Phase 15 · 2026-10-30 · 읽기 전용).

기존 기록만 읽는다 (새 기록 경로 X):
  orca-10min-loop.log (scheduler tick) · goals/goal_transitions · self_heal_events · agent_dag_runs ·
  executions · metrics(비용·토큰) · judge-queue · repair_sandbox state/예약 · 디스크.
측정 근거가 없으면 0 이 아니라 "UNKNOWN" (헌장: 미측정 ≠ 정상).
"""
from __future__ import annotations
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict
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

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
DB = _orch_names.state_db_path(ROOT)
LOOP_LOG = ROOT / ".claude" / "logs" / "orca-10min-loop.log"
UNKNOWN = "UNKNOWN"


def _rate(num: int, den: int):
    return round(num / den, 3) if den else UNKNOWN


def _q(c, sql, args=()):
    try:
        return c.execute(sql, args).fetchall()
    except sqlite3.Error:
        return None


def role_model_comparison(c, since: float, min_n: int = 5) -> Dict[str, Any]:
    """R375 개선 11 (2026-12-01): 작업 역할·모델별 성공률·재시도·토큰·지연 비교 → 조정 «후보» (자동 변경·권한 확대 X).
    역할 = metrics.model_id (예: subagent-Explore · claude-opus-5-5) · 역할 미상('?' 포함)·표본 < min_n = UNKNOWN (점수 만들지 않음).
    후보 = 같은 ai 안에서 표본 충분한 역할끼리 성공당 토큰이 가장 적은 역할 (성공률이 최고보다 5%p 이상 낮으면 제외)."""
    rows = _q(c, "SELECT ai, COALESCE(model_id,''), success, COALESCE(retry,0), COALESCE(tokens_in,0)+COALESCE(tokens_out,0), "
                 "latency_ms FROM metrics WHERE recorded_at>=?", (since,))
    if rows is None:
        return {"status": UNKNOWN, "reason": "metrics 표 조회 실패"}
    agg: Dict[tuple, Dict[str, Any]] = {}
    for ai, role, ok, retry, tok, lat in rows:
        a = agg.setdefault((ai or "?", role or "?"), {"n": 0, "ok": 0, "retry": 0, "tok": 0, "lat": [], "tok_n": 0})
        a["n"] += 1
        a["ok"] += 1 if ok else 0
        a["retry"] += 1 if retry else 0
        if tok:
            a["tok"] += tok
            a["tok_n"] += 1
        if isinstance(lat, (int, float)) and lat > 0:
            a["lat"].append(lat)
    roles = []
    for (ai, role), a in sorted(agg.items(), key=lambda kv: -kv[1]["n"]):
        unknown = role.endswith("?") or role in ("", "?") or a["n"] < min_n
        roles.append({"ai": ai, "role": role, "n": a["n"],
                      "status": UNKNOWN if unknown else "measured",
                      "why": ("역할 미상" if role.endswith("?") or role in ("", "?") else "표본 부족 %d<%d" % (a["n"], min_n)) if unknown else "",
                      "success_rate": None if unknown else _rate(a["ok"], a["n"]),
                      "retry_rate": None if unknown else _rate(a["retry"], a["n"]),
                      "tokens_per_success": None if unknown or not a["ok"] or not a["tok_n"] else round(a["tok"] / a["ok"]),
                      "latency_p50_ms": None if unknown or not a["lat"] else sorted(a["lat"])[len(a["lat"]) // 2]})
    cands = []
    for ai in {r["ai"] for r in roles}:
        ms = [r for r in roles if r["ai"] == ai and r["status"] == "measured" and r["tokens_per_success"]]
        if len(ms) < 2:
            continue
        best_sr = max(r["success_rate"] for r in ms)
        ok = [r for r in ms if r["success_rate"] >= best_sr - 0.05]
        pick = min(ok, key=lambda r: r["tokens_per_success"])
        cands.append({"ai": ai, "suggest": pick["role"], "basis": "성공률 %.3f · 성공당 토큰 %d (비교 %d개 역할)" % (
            pick["success_rate"], pick["tokens_per_success"], len(ms)), "auto_apply": False})
    return {"status": "measured" if any(r["status"] == "measured" for r in roles) else UNKNOWN, "min_n": min_n,
            "roles": roles, "candidates": cands, "unknown_rows": sum(r["n"] for r in roles if r["status"] == UNKNOWN)}


def repair_quality(c, since: float) -> Dict[str, Any]:
    """수리 목표의 첫 통과율·재작업 토큰 (R375 8차 검토 P1 · 읽기 전용 · 스키마 변경 없음).
    연결: goal_tasks → tasks(g<목표>-agent-fix · task_file 의 agent_sessions = 라운드별 fix 세션 · judge_session) →
    metrics(task_id = 에이전트 세션 · ai claude-agent:fix|judge). metrics 의 success 는 «프로세스 정상 종료» 라 쓰지 않고
    결과는 목표 상태(VERIFIED·FAILED)로 본다. 세션이 metrics 에 없는 목표(Phase 15 이전)는 토큰을 UNKNOWN 으로 따로 센다."""
    rows = _q(c, "SELECT gt.goal_id, g.status, t.task_file FROM goal_tasks gt JOIN tasks t ON t.task_id=gt.task_id "
                 "JOIN goals g ON g.goal_id=gt.goal_id WHERE t.task_id LIKE 'g%-agent-fix' AND g.created_at>=?", (since,))
    if rows is None:
        return {"status": UNKNOWN}
    met = {}
    for sid, ai, ti, to in _q(c, "SELECT task_id, ai, COALESCE(tokens_in,0), COALESCE(tokens_out,0) FROM metrics "
                                 "WHERE ai IN ('claude-agent:fix','claude-agent:judge')") or []:
        met.setdefault(sid, []).append((ai, ti + to))
    done = first = linked = jlinked = 0
    fix_tok = rework_tok = judge_tok = 0
    for _gid, gst, tf in rows:
        if gst not in ("VERIFIED", "FAILED"):
            continue                                    # 진행 중·차단 = 결과 미정 (분모 X)
        try:
            spec = json.loads(tf or "{}")
        except ValueError:
            spec = {}
        sess = [s for s in (spec.get("agent_sessions") or []) if s]
        done += 1
        if gst == "VERIFIED" and len(sess) == 1:
            first += 1                                  # 수정 1라운드로 통과 = 첫 통과
        toks = [sum(t for _a, t in met.get(s, [])) for s in sess]
        if sess and all(s in met for s in sess):
            linked += 1
            fix_tok += sum(toks)
            rework_tok += sum(toks[1:])                 # 2라운드 이후 = 재작업
            js = spec.get("judge_session")
            if js in met:
                jlinked += 1
                judge_tok += sum(t for _a, t in met[js])
    return {"finished": done, "first_pass": first, "first_pass_rate": _rate(first, done),
            "token_linked_goals": linked, "token_unlinked_goals": done - linked,
            "fix_tokens": fix_tok if linked else UNKNOWN, "rework_tokens": rework_tok if linked else UNKNOWN,
            "judge_tokens": judge_tok if jlinked else UNKNOWN, "judge_linked_goals": jlinked}


def scheduler(since: float) -> Dict[str, Any]:
    """loop START 마다 END 가 있는가 (= tick 완주) · self-heal tick rc 분포."""
    if not LOOP_LOG.exists():
        return {"status": UNKNOWN, "reason": "loop log 없음"}
    starts = ends = 0
    start_ts = []
    interval_s = 600            # Orca_10MinLoop 주기
    heal_rc: Dict[str, int] = {}
    pat = re.compile(r"^\[(\d{4}-\d\d-\d\dT[\d:.]+)\]")
    for line in LOOP_LOG.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = pat.match(line)
        if not m:
            continue
        try:
            ts = time.mktime(time.strptime(m.group(1)[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            continue
        if ts < since:
            continue
        if "10-Min Loop START" in line:
            starts += 1
            start_ts.append(ts)
        elif "10-Min Loop END" in line:
            ends += 1
        elif "self-heal tick rc=" in line:
            rc = line.split("self-heal tick rc=")[1].split(":")[0]
            heal_rc[rc] = heal_rc.get(rc, 0) + 1
    # 실제 실패 (START 후 END 없음) 와 미실행 공백 (PC 꺼짐·절전 · 주기×1.5 초과 간격) 을 분리
    gaps = [b - a for a, b in zip(start_ts, start_ts[1:]) if b - a > interval_s * 1.5]
    span = (start_ts[-1] - start_ts[0]) if len(start_ts) > 1 else 0
    return {"ticks_started": starts, "ticks_completed": ends, "tick_failures": max(starts - ends, 0),
            "tick_success_rate": _rate(ends, starts),
            "observed_span_h": round(span / 3600, 2) if span else UNKNOWN,
            "expected_ticks_in_span": int(span // interval_s) + 1 if span else UNKNOWN,
            "coverage": _rate(starts, int(span // interval_s) + 1) if span else UNKNOWN,
            "idle_gaps": len(gaps), "idle_gap_max_min": round(max(gaps) / 60) if gaps else 0,
            "self_heal_tick_rc": heal_rc or UNKNOWN}


_PS_TASKS = (
    "Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\\Microsoft\\*' } | ForEach-Object { "
    "[pscustomobject]@{Name=$_.TaskName;Path=$_.TaskPath;State=[string]$_.State;"
    "Actions=@($_.Actions | ForEach-Object { [pscustomobject]@{Execute=$_.Execute;Arguments=$_.Arguments;WorkingDirectory=$_.WorkingDirectory} });"
    "Triggers=@($_.Triggers | ForEach-Object { $_.CimClass.CimClassName })} } | ConvertTo-Json -Depth 4 -Compress")
_SCRIPT_RX = re.compile(r"""["']?([^"'\s]+\.(?:py|bat|cmd|ps1|sh|vbs))["']?""", re.I)


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(p.replace("/", os.sep))) if p else ""


def scheduler_registry(tasks=None, root: Path = None) -> Dict[str, Any]:
    """12-21 R375 e6c322c8: 실제 등록된 스케줄러 작업 점검 (읽기 전용 · 등록·삭제 안 함).
    대상 = 이 kit 경로를 실행하거나 이름이 Orca_/Orch_ 로 시작하는 작업 · 판정 = 같은 실행(명령+인자) 중복 ·
    없는 스크립트를 가리키는 action(구형 action 부활·이동 뒤 남음) · 트리거 0개. schtasks CSV 는 OS 언어마다 열 이름이 달라
    PowerShell Get-ScheduledTask JSON 을 쓴다. 조회 실패 = UNKNOWN (정상으로 보지 않음)."""
    root = Path(root or ROOT)
    if tasks is None:
        if os.name != "nt" or not shutil.which("powershell"):
            return {"status": UNKNOWN, "reason": "Windows 작업 스케줄러 조회 불가 환경"}
        import subprocess
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TASKS],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            raw = (r.stdout or "").strip()
            tasks = json.loads(raw) if raw else []
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            return {"status": UNKNOWN, "reason": f"조회 실패: {type(e).__name__}"}
        if isinstance(tasks, dict):
            tasks = [tasks]
    rn = _norm(str(root))
    mine, dup, missing, no_trigger = [], {}, [], []
    for t in tasks or []:
        acts = t.get("Actions") or []
        if isinstance(acts, dict):
            acts = [acts]
        text = " ".join(f"{a.get('Execute') or ''} {a.get('Arguments') or ''}" for a in acts)
        name = str(t.get("Name") or "")
        if not (rn and rn in _norm(text)) and not re.match(r"(?i)orc[ah]_", name):
            continue
        full = (t.get("Path") or "\\") + name
        mine.append(full)
        trig = t.get("Triggers") or []
        if not trig:
            no_trigger.append(full)
        for a in acts:
            key = (_norm(a.get("Execute") or ""), " ".join((a.get("Arguments") or "").split()).lower())
            dup.setdefault(key, []).append(full)
            wd = a.get("WorkingDirectory") or ""
            for m in _SCRIPT_RX.finditer(f"{a.get('Execute') or ''} {a.get('Arguments') or ''}"):
                cand = m.group(1)
                path = Path(cand) if os.path.isabs(cand) or not wd else Path(wd) / cand
                if rn and not _norm(str(path)).startswith(rn) and not os.path.isabs(cand):
                    continue
                if not path.exists():
                    missing.append({"task": full, "script": str(path)})
    dups = [v for v in dup.values() if len(set(v)) > 1]
    ok = not dups and not missing and not no_trigger
    return {"status": "ok" if ok else "issues", "tasks": sorted(set(mine)), "duplicate_actions": dups,
            "missing_scripts": missing, "no_trigger": no_trigger}


def report(window_h: float = 24) -> Dict[str, Any]:
    since = time.time() - window_h * 3600
    out: Dict[str, Any] = {"window_h": window_h, "generated_at": int(time.time()), "scheduler": scheduler(since)}
    if not DB.exists():
        out["db"] = UNKNOWN
        return out
    c = sqlite3.connect(str(DB))
    # goals (기간 안 생성) · 상태 분포 · 복구율
    rows = _q(c, "SELECT status, workflow_type, COUNT(*) FROM goals WHERE created_at>=? GROUP BY 1,2", (since,))
    dist: Dict[str, int] = {}
    for st, wf, n in rows or []:
        dist[st] = dist.get(st, 0) + n
    repair = _q(c, "SELECT status, COUNT(*) FROM goals WHERE workflow_type='REPAIR' AND created_at>=? GROUP BY 1", (since,))
    rep = dict(repair or [])
    rep_done = rep.get("VERIFIED", 0) + rep.get("FAILED", 0)
    out["goals"] = {"by_status": dist or UNKNOWN, "repair_goals": rep or UNKNOWN,
                    "repair_success_rate": _rate(rep.get("VERIFIED", 0), rep_done),
                    "repair_quality": repair_quality(c, since)}
    # 2026-11-01: 기간 이전에 생성된 goal 의 상태 변화 (예: supervisor 24h timeout) 는 위 집계에 안 잡힌다 → goal_transitions 직접
    gt = _q(c, "SELECT from_status, to_status, actor, COUNT(*), GROUP_CONCAT(goal_id) FROM goal_transitions "
               "WHERE ts>=? GROUP BY 1,2,3", (since,))
    out["goals"]["transitions"] = UNKNOWN if gt is None else {
        "count": sum(r[3] for r in gt),
        "by_kind": {f"{r[0]}->{r[1]} ({r[2]})": {"count": r[3], "goal_ids": sorted(int(g) for g in r[4].split(","))}
                    for r in gt}}
    # self-heal 이벤트
    ev = _q(c, "SELECT status, attempts, trigger_source FROM self_heal_events WHERE created_at>=?", (since,))
    if ev is None or not ev:
        out["self_heal"] = {"events": 0 if ev is not None else UNKNOWN, "success_rate": UNKNOWN}
    else:
        fin = [e for e in ev if e[0] in ("repaired", "failed", "blocked")]
        out["self_heal"] = {"events": len(ev), "by_status": {s: sum(1 for e in ev if e[0] == s) for s in {e[0] for e in ev}},
                            "by_trigger": {t: sum(1 for e in ev if e[2] == t) for t in {e[2] for e in ev}},
                            "success_rate": _rate(sum(1 for e in fin if e[0] == "repaired"), len(fin)),
                            "avg_attempts": round(sum(e[1] or 0 for e in ev) / len(ev), 2)}
    # Agent DAG (Agent 별 성공률은 tasks.worker_id = 선택 Agent)
    dag = _q(c, "SELECT metrics FROM agent_dag_runs WHERE created_at>=?", (since,))
    per_agent = _q(c, "SELECT worker_id, status, COUNT(*) FROM tasks WHERE task_id LIKE 'g%-dag-%' "
                      "AND created_at>=? AND worker_id IS NOT NULL GROUP BY 1,2", (since,))
    agents: Dict[str, Dict[str, int]] = {}
    for w, st, n in per_agent or []:
        agents.setdefault(w, {})[st] = n
    runs = [json.loads(r[0]) for r in dag or []]
    out["agents"] = {"dag_runs": len(runs) if dag is not None else UNKNOWN,
                     "dag_cost_usd": round(sum(r.get("cost_usd", 0) for r in runs), 4) if runs else UNKNOWN,
                     "dag_success_rate": _rate(sum(r.get("ok", 0) for r in runs), sum(r.get("nodes", 0) for r in runs)),
                     "per_agent": {a: {**v, "success_rate": _rate(v.get("completed", 0), sum(v.values()))}
                                   for a, v in agents.items()} or UNKNOWN,
                     "max_parallel_observed": max((r.get("max_wave", 0) for r in runs), default=UNKNOWN)}
    # 실행·검증
    ex = _q(c, "SELECT exit_code, verified, duration_ms FROM executions WHERE started_at>=?", (since,))
    if ex:
        durs = sorted(e[2] for e in ex if e[2] is not None)
        out["executions"] = {"count": len(ex), "exit0_rate": _rate(sum(1 for e in ex if e[0] == 0), len(ex)),
                             "verified": sum(1 for e in ex if e[1]),
                             "p50_ms": durs[len(durs) // 2] if durs else UNKNOWN,
                             "p95_ms": durs[int(len(durs) * 0.95) - 1] if durs else UNKNOWN}
    else:
        out["executions"] = {"count": 0 if ex is not None else UNKNOWN}
    # 토큰·비용 (metrics 기록분만 · Agent headless 비용은 dag_cost/self-heal evidence 에 별도)
    # 2026-11-02 행 단위 판정: 측정 = cost_usd 가 있고 (토큰 0·비용 0 동시) 가 아닌 행.
    #   cost NULL = 기록자가 UNKNOWN 으로 저장 (record_call --usage-unknown) ·
    #   토큰 0·비용 0 = 예전 hook 이 0 을 넘겨 추정한 행 (DB 는 그대로 두고 집계에서만 미측정으로 센다).
    #   측정된 행의 0 비용은 0 으로 보인다 (예전 집계는 합계 0 을 UNKNOWN 으로 바꿨다).
    measured = "(cost_usd IS NOT NULL AND NOT (tokens_in=0 AND tokens_out=0 AND cost_usd=0))"
    mt = _q(c, f"SELECT ai, SUM(CASE WHEN {measured} THEN tokens_in END), "
               f"SUM(CASE WHEN {measured} THEN tokens_out END), SUM(CASE WHEN {measured} THEN cost_usd END), "
               f"COUNT(*), SUM(CASE WHEN {measured} THEN 1 ELSE 0 END) FROM metrics "
               "WHERE recorded_at>=? GROUP BY ai", (since,))
    out["tokens_cost"] = {r[0]: {"tokens_in": r[1] if r[5] else UNKNOWN,
                                 "tokens_out": r[2] if r[5] else UNKNOWN,
                                 "cost_usd": round(r[3], 4) if r[5] else UNKNOWN,
                                 "calls": r[4], "measured_calls": r[5], "unmeasured_calls": r[4] - r[5]}
                          for r in mt} if mt else UNKNOWN
    # Judge 결과 (judge-queue 최종 판정)
    jq = ROOT / ".claude" / "state" / "judge-queue"
    finals: Dict[str, int] = {}
    if jq.exists():
        for f in jq.glob("goal-*.json"):
            if f.stat().st_mtime < since:
                continue
            try:
                st = (json.loads(f.read_text(encoding="utf-8")).get("final_verdict") or {}).get("status")
            except Exception:
                st = None
            finals[st or "pending"] = finals.get(st or "pending", 0) + 1
    out["judge"] = finals or UNKNOWN
    # 자원
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    try:
        import repair_sandbox as sb
        st = sb._load_state()
        life: Dict[str, int] = {}
        for e in st.values():
            k = sb.lifecycle(e)
            life[k] = life.get(k, 0) + 1
        act = [e for e in st.values() if sb.lifecycle(e) == "ACTIVE"]
        active_bytes = sum(int(e["est_bytes"]) for e in act if e.get("est_bytes")) if act else 0
        unknown_size = sum(1 for e in act if not e.get("est_bytes"))     # 정책 도입 전 생성분
        out["resources"] = {"disk_free_gb": round(shutil.disk_usage(str(ROOT)).free / 1024 ** 3, 2),
                            "sandbox_lifecycle": life or UNKNOWN,
                            "active_sandbox_est_gb": round(active_bytes / 1024 ** 3, 3) if not unknown_size
                            else f"{round(active_bytes / 1024 ** 3, 3)} + UNKNOWN×{unknown_size}",
                            "reservations_live": len(sb._live_reservations()),
                            "policy": {k: v for k, v in sb._policy().items() if not k.startswith("_")}}
    except Exception as e:
        out["resources"] = {"status": UNKNOWN, "reason": str(e)[:120]}
    # 추적 ID: 최근 실패·복구 연결 (원 goal → event → repair goal → agent/judge 세션)
    tr = _q(c, "SELECT event_id, goal_id, status, repair_goal_id, result FROM self_heal_events "
               "WHERE created_at>=? ORDER BY event_id DESC LIMIT 5", (since,))
    out["recent_recovery_traces"] = [
        {"event_id": t[0], "goal_id": t[1], "status": t[2], "repair_goal_id": t[3],
         **{k: (json.loads(t[4]) if t[4] else {}).get(k) for k in ("agent_sessions", "judge_session", "final_verdict")}}
        for t in tr or []] or UNKNOWN
    return out


if __name__ == "__main__":
    if "--scheduler-registry" in sys.argv:          # 12-21 e6c322c8: 실제 스케줄러 등록 점검 (읽기 전용)
        res = scheduler_registry()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        sys.exit(0 if res.get("status") == "ok" else 1)
    h = float(sys.argv[sys.argv.index("--window-h") + 1]) if "--window-h" in sys.argv else 24
    print(json.dumps(report(h), ensure_ascii=False, indent=2))
