#!/usr/bin/env python3
"""유휴 시간 동적 컨텍스트 압축 판단·보존·측정 (2026-12-14 사용자 지시 · R792 토큰 최적화 · R796 Durable Execution · R799 Memory OS 연결).

메인 턴이 끝났고(= 할 독립 작업이 없어 멈춤) 회귀 게이트·백그라운드 에이전트 결과를 기다리는 중일 때만 판단한다.
고정 사용률 하나로 압축하지 않는다 — 사용률·대화 비중·증가 속도·캐시 상태·예상 후속 턴·압축 비용을 함께 본다.
압축 실행은 token-band mod 가 공식 API($.session.compact · /compact 와 같은 호출 · 턴 사이에서만)로 한다 — 이 스크립트는 판단·보존·기록만.

  decide  --json '<지표>'  → {"compact": bool, "reasons": [...], "instructions": "...", "handoff": {...}} (압축이면 handoff 저장)
  record  --json '<결과>'  → .claude/logs/auto-compact.jsonl 한 줄 추가 (전후 크기·비용·지연·보존율)
  brief                    → 압축 뒤 재조회 안내 (PostCompact · request-ledger compact-brief 뒤)

정책 값 = .claude/config/sandbox-policy.json «context_compaction» (코드에 숫자 박지 않음 · 없으면 판단 UNKNOWN → 압축 안 함).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STATE = ROOT / ".claude" / "state"
POLICY = ROOT / ".claude" / "config" / "sandbox-policy.json"
HANDOFF = STATE / "compact-handoff.json"
LOG = ROOT / ".claude" / "logs" / "auto-compact.jsonl"
LIB = ROOT / ".claude" / "scripts" / "lib"
_NO_WIN = 0x08000000 if os.name == "nt" else 0


def policy() -> dict | None:
    try:
        p = json.loads(POLICY.read_text(encoding="utf-8")).get("context_compaction")
        return p if isinstance(p, dict) else None
    except (OSError, ValueError):
        return None


def gate_runs() -> list[str]:
    """실행 중인 격리 회귀 게이트 (진행 표시는 끝나도 남음 → 주인 pid 생존 + 표시보다 먼저 시작 = pid 재사용 제외 · 정본 proc_lock)."""
    sys.path.insert(0, str(LIB))
    try:
        import proc_lock as p
    except Exception:  # noqa: BLE001
        return []
    out = []
    for f in glob.glob(str(STATE / "gate-isolated*.running.json")):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            pid, st = int(d["pid"]), int(d["started"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if p.pid_state(pid) != p.ALIVE:
            continue
        ps = p.proc_start(pid) if os.name == "nt" else ""
        if ps and int(ps) / 1e7 - 11644473600 > st + 5:
            continue
        out.append(f"{str(d.get('tree', ''))[:12]}:{st}")
    return sorted(out)


def _git(*a: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=15, creationflags=_NO_WIN)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _approvals() -> list[str]:
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "approval-gate.py"), "list"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                           creationflags=_NO_WIN)
        rows = json.loads(r.stdout or "[]")
        return [f"{x.get('task_id')}:{x.get('status')}" for x in rows if isinstance(x, dict)][:20]
    except (OSError, ValueError, subprocess.SubprocessError):
        return ["UNKNOWN"]


def _open_requests() -> list[str]:
    try:
        d = json.loads((STATE / "request-ledger.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["UNKNOWN"]
    # 12-23 Fable 호출 계약 검증 7: 종전 {"completed","cancelled","superseded"} — 뒤 둘은 원장에 없는 값 · deferred·out_of_scope·
    #   invalid_registration 누락 → 정본 request-ledger.GATE_PASS_STATUS 와 같은 집합 (시험 test_ledger_closed_status_sync 대조)
    done = {"completed", "deferred", "out_of_scope", "invalid_registration"}
    return [f"{r.get('id')}:{r.get('status')}" for r in d.get("requests", [])
            if isinstance(r, dict) and r.get("status") not in done][-30:]


def handoff(agents: list[dict], gates: list[str], sid: str) -> dict:
    """압축 전 보존 (R796 체크포인트 · 기존 영속 저장소 = state/ 파일 · 새 DB 없음)."""
    wts = [ln[len("worktree "):] for ln in _git("worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]
    nxt = ""
    try:
        nxt = (STATE / "next-actions.md").read_text(encoding="utf-8")[:1500]
    except OSError:
        pass
    return {
        "sid": sid, "at": int(time.time()), "head": _git("rev-parse", "HEAD"),
        "staged_files": len([x for x in _git("diff", "--cached", "--name-only").splitlines() if x]),
        "gates": gates, "agents": agents, "worktrees": wts,
        "open_requests": _open_requests(), "approvals": _approvals(), "next_actions": nxt,
    }


def keep_ids(h: dict) -> list[str]:
    """보존율 측정 대상 식별자 (요약에 남아야 하는 것)."""
    ids = [g.split(":")[0] for g in h.get("gates", [])]
    ids += [str(a.get("id") or a.get("name")) for a in h.get("agents", []) if a.get("id") or a.get("name")]
    ids += [r.split(":")[0] for r in h.get("open_requests", []) if r != "UNKNOWN"]
    return [i for i in ids if i and i != "None"]


def decide(m: dict, pol: dict | None, gates: list[str], now: float) -> dict:
    """순수 판단 (시험 대상). m = mod 가 준 지표: pct·tokens·msg_share·growth_pct_per_turn·cache_left_ms·agents·last_auto_at."""
    reasons: list[str] = []
    agents = [a for a in (m.get("agents") or []) if isinstance(a, dict)]
    pending = len(gates) + len(agents)
    if pol is None:
        return {"compact": False, "reasons": ["정책(context_compaction) 없음 · 판단 UNKNOWN"]}
    if pending == 0:
        return {"compact": False, "reasons": ["기다리는 작업 없음 → 저비용 대기"]}
    pct = m.get("pct")
    if not isinstance(pct, (int, float)):
        return {"compact": False, "reasons": ["컨텍스트 사용률 UNKNOWN"]}
    gap = now - float(m.get("last_auto_at") or 0)
    if gap < float(pol["min_gap_sec"]):
        return {"compact": False, "reasons": [f"직전 자동 압축 {int(gap)}초 전 (< {pol['min_gap_sec']})"]}
    if pct < pol["min_pct"]:
        return {"compact": False, "reasons": [f"사용률 {pct:.0f}% < 최소 {pol['min_pct']}%"]}
    share = m.get("msg_share")
    if isinstance(share, (int, float)) and share < pol["min_message_share"]:
        return {"compact": False, "reasons": [f"대화 비중 {share:.0%} < {pol['min_message_share']:.0%} (압축해도 줄 것 적음)"]}
    exp_turns = pending * float(pol["turns_per_pending_result"])
    reasons.append(f"대기 {pending}건(게이트 {len(gates)}·에이전트 {len(agents)}) → 예상 후속 {exp_turns:.0f}턴")
    if pct >= pol["hard_pct"]:
        return {"compact": True, "reasons": reasons + [f"사용률 {pct:.0f}% ≥ {pol['hard_pct']}%"]}
    g = m.get("growth_pct_per_turn")
    if isinstance(g, (int, float)) and g > 0:
        need = g * exp_turns
        room = float(pol["headroom_cap_pct"]) - pct
        reasons.append(f"증가 {g:.1f}%/턴 × {exp_turns:.0f}턴 = {need:.0f}% · 여유 {room:.0f}%")
        if need >= room:
            return {"compact": True, "reasons": reasons + ["후속 작업 중 자동 압축 한도 도달 예상"]}
    tokens = float(m.get("tokens") or 0)
    s = float(share) if isinstance(share, (int, float)) else float(pol["min_message_share"])
    warm = float(m.get("cache_left_ms") or 0) > 0
    rate = float(pol["cache_read_rate"]) if warm else 1.0       # 캐시가 살아 있으면 그대로 두는 턴이 싸다
    benefit = tokens * s * float(pol["expected_reduction"]) * exp_turns * rate
    cost = tokens * float(pol["compaction_cost_ratio"])
    reasons.append(f"절감 {benefit/1000:.0f}K vs 압축 비용 {cost/1000:.0f}K (캐시 {'유지' if warm else '만료'})")
    return {"compact": benefit > cost, "reasons": reasons + ([] if benefit > cost else ["이득 < 비용 → 대기"])}


INSTR = ("자동 압축(유휴 대기 중). 아래 보존 목록은 요약에 식별자 그대로 남겨라 — 진행 중 회귀 게이트 트리·백그라운드 에이전트 id·"
         "worktree·검증 SHA·스테이징 묶음 구분·미완료 원장 요청·승인 상태·다음 작업. 압축 뒤 첫 동작 = 게이트·에이전트 상태 재조회 후 이어서 진행.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["decide", "record", "brief"])
    ap.add_argument("--json", default="{}")
    a = ap.parse_args()
    try:
        m = json.loads(a.json)
    except ValueError:
        m = {}
    if a.cmd == "decide":
        gates = gate_runs()
        r = decide(m, policy(), gates, time.time())
        r["gates"] = gates
        if r["compact"]:
            h = handoff(m.get("agents") or [], gates, str(m.get("sid") or ""))
            try:
                STATE.mkdir(parents=True, exist_ok=True)
                HANDOFF.write_text(json.dumps(h, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                r = {"compact": False, "reasons": r["reasons"] + ["보존 저장 실패 → 압축 안 함"], "gates": gates}
            else:
                r["instructions"] = INSTR + "\n보존 목록: " + json.dumps(
                    {k: h[k] for k in ("head", "staged_files", "gates", "agents", "worktrees", "open_requests", "approvals")},
                    ensure_ascii=False)[:6000]
                r["keep_ids"] = keep_ids(h)
        print(json.dumps(r, ensure_ascii=False))
        return 0
    if a.cmd == "record":
        m.setdefault("at", int(time.time()))
        summ = str(m.pop("summary_text", "") or "")
        ids = m.get("keep_ids") or []
        if ids:
            kept = [i for i in ids if i in summ]
            m["preserved"] = f"{len(kept)}/{len(ids)}"
            m["lost"] = [i for i in ids if i not in summ][:20]
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
        except OSError:
            return 1
        return 0
    try:
        h = json.loads(HANDOFF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if time.time() - float(h.get("at") or 0) > 6 * 3600:
        return 0
    print("[자동 압축 직전 보존 · 재조회 후 이어서] " + json.dumps(
        {k: h.get(k) for k in ("head", "staged_files", "gates", "agents", "worktrees", "approvals")}, ensure_ascii=False)[:2500])
    print("→ 게이트 = state/gate-isolated*.running.json·regression-gate 결과 · 에이전트 = 완료 알림/TaskList 로 상태 재확인 · 중복 배정 금지")
    return 0


if __name__ == "__main__":
    sys.exit(main())
