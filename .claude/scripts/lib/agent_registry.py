"""agent_registry.py — Multi-Agent Capability Registry + DAG 실행 (Phase 12 · 2026-10-30).

기존 자산 재사용:
  - Agent 정의 = .claude/agents/*.md frontmatter (name·description·tools·model) + 본문(역할 지시)
  - 실행 = real_repair_chain.dispatch_agent (headless claude -p · invocation=auto)
  - 검증 = runner(pytest) + independent_verifier 는 호출자가 결합

능력(capability)은 Agent 이름을 하드코딩하지 않고 선언된 tools 에서 도출한다:
  read(Read/Grep/Glob) · edit(Edit/Write/MultiEdit) · execute(Bash/PowerShell) · web(WebSearch/WebFetch)
선택 = 필요 능력을 모두 가진 Agent 중 (1) 불필요 권한이 가장 적고 (2) task.skills 와 설명 단어가 많이 겹치는 것.

DAG: depends_on 으로 층(layer) 을 만들고 층 안 작업은 병렬. 실패한 작업의 후속만 skip, 독립 작업은 계속.
"""
from __future__ import annotations
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
try:
    from . import orch_names as _orch_names
except ImportError:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
DB = _orch_names.state_db_path(ROOT)   # 12-21 R375 9243a099: 기록 경로 1곳 (시험은 이 상수를 임시 DB 로 교체 · supervisor·runner 와 같은 방식)
AGENTS_DIR = ROOT / ".claude" / "agents"
LIB = ROOT / ".claude" / "scripts" / "lib"

TOOL_CAPS = {
    "read": {"Read", "Grep", "Glob"},
    "edit": {"Edit", "Write", "MultiEdit"},
    "execute": {"Bash", "PowerShell"},
    "web": {"WebSearch", "WebFetch"},
}
ALL_TOOLS = set().union(*TOOL_CAPS.values())
MODEL_ALIAS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}


def _parse_frontmatter(text: str) -> (Dict[str, str], str):
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    # R375 12-08: 여러 줄 설명(| · >)과 목록형 tools 도 읽는다 — 종전엔 설명이 '|' 한 글자로, 목록형 tools 는 '미선언=전체 권한' 으로 처리됐다
    meta, key = {}, None
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if re.fullmatch(r"[|>][+-]?", val):
                val = ""
            elif val.startswith("[") and val.endswith("]"):
                val = ", ".join(v.strip().strip("\"'") for v in val[1:-1].split(","))
            meta[key] = val.strip('"')
        elif key and line.strip() and not line.lstrip().startswith("#"):
            item = re.match(r"^\s*-\s+(.*)$", line)
            part, sep = (item.group(1).strip().strip("\"'"), ", ") if item else (line.strip(), " ")
            meta[key] = f"{meta[key]}{sep}{part}" if meta[key] else part
    return meta, text[end + 4:].lstrip("-\n")


DEFAULT_MODEL = "claude-opus-5-5"          # .md 에 model 이 없을 때의 종전 기본값 (선언 파일 항목도 같은 값 · 정본 1곳)
# R794 Q04: 선언 파일(agent_sdk.load_agent_manifest) 소비자 — 이 파일이 있을 때만 읽음 (없으면 종전 동작 그대로 · 새 환경변수 없음)
MANIFEST_CANDIDATES = (ROOT / ".claude" / "config" / "agent-manifest.yaml", ROOT / ".claude" / "config" / "agent-manifest.json")
MANIFEST_ERRORS: List[str] = []             # 마지막 load_agents 의 선언 파일 오류 (조용히 버리지 않음 · 예외 대신 기록)


def _manifest_agents(md_names: set) -> List[Dict[str, Any]]:
    """선언 파일 항목을 .md 항목과 같은 모양으로 정규화. run_dag 가 쓰는 body·model·tools 를 채운다.
    - 같은 name 이 .md 에 있으면 .md 우선 (선언 파일 항목은 제외 + 오류 기록 · 기존 에이전트를 덮지 않음)
    - tools 비면 선언 capabilities 로 도구를 정함 · tools 가 있으면 capabilities 가 그 도구로 충족돼야 함 (권한보다 큰 능력 선언 거부)
    - 알 수 없는 도구 이름 = 거부 · model 없음 = DEFAULT_MODEL · body = description (시스템 프롬프트)"""
    MANIFEST_ERRORS.clear()
    path = next((p for p in MANIFEST_CANDIDATES if p.exists()), None)
    if path is None:
        return []
    try:
        import agent_sdk                     # 지연 import (agent_sdk 가 이 모듈을 import 함 · 순환 방지)
    except ImportError:
        if str(LIB) not in sys.path:
            sys.path.insert(0, str(LIB))
        import agent_sdk
    raw, errs = agent_sdk.load_agent_manifest(str(path))
    MANIFEST_ERRORS.extend(f"{path.name}: {e}" for e in errs)
    out = []
    for a in raw:
        name = a["name"]
        if name in md_names or name in {o["name"] for o in out}:
            MANIFEST_ERRORS.append(f"{path.name}: agent '{name}': 이름 중복 — 기존 항목 유지, 이 항목 제외")
            continue
        tools = set(a.get("tools") or [])
        unknown = sorted(tools - ALL_TOOLS)
        if unknown:
            MANIFEST_ERRORS.append(f"{path.name}: agent '{name}': 알 수 없는 도구 {unknown}")
            continue
        caps = set(a["capabilities"])
        if not tools:
            tools = set().union(*(TOOL_CAPS[c] for c in caps))
        elif not caps <= {c for c, ts in TOOL_CAPS.items() if tools & ts}:
            MANIFEST_ERRORS.append(f"{path.name}: agent '{name}': capabilities {sorted(caps)} 가 tools 로 충족되지 않음")
            continue
        m = a.get("model")
        out.append({"name": name, "file": a.get("file", path.name), "description": a.get("description", ""),
                    "tools": sorted(tools), "capabilities": sorted(caps),
                    "model": MODEL_ALIAS.get(m or "", m or DEFAULT_MODEL),
                    "body": (a.get("description") or "").strip(), "source": "manifest:" + path.name})
    return out


def load_agents() -> List[Dict[str, Any]]:
    agents = []
    for f in sorted(AGENTS_DIR.glob("*.md")):
        meta, body = _parse_frontmatter(f.read_text(encoding="utf-8", errors="replace"))
        if not meta.get("name"):
            continue
        tools = ({t.strip() for t in meta["tools"].split(",") if t.strip()}
                 if "tools" in meta else set(ALL_TOOLS))        # tools 키 없음 = 전체 도구 · 빈 값 = 권한 없음
        caps = sorted(c for c, ts in TOOL_CAPS.items() if tools & ts)
        agents.append({"name": meta["name"], "file": f.name, "description": meta.get("description", ""),
                       "tools": sorted(tools), "capabilities": caps,
                       "model": MODEL_ALIAS.get(meta.get("model", ""), meta.get("model") or DEFAULT_MODEL),
                       "body": body.strip()})
    agents.extend(_manifest_agents({a["name"] for a in agents}))
    return agents


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9가-힣]+", (text or "").lower()) if len(w) > 1}


def select_agent(needs: List[str], skills: List[str], agents: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    cands = [a for a in agents if set(needs) <= set(a["capabilities"])]
    if not cands:
        return None
    want = _words(" ".join(skills))

    def score(a):
        extra = len(set(a["capabilities"]) - set(needs))
        overlap = len(want & _words(a["name"] + " " + a["description"]))
        return (extra, -overlap, a["name"])
    best = sorted(cands, key=score)[0]
    return {**best, "selection": {"extra_caps": score(best)[0], "skill_overlap": -score(best)[1],
                                  "candidates": len(cands)}}


def _changed_files(cwd: str) -> List[str]:
    import subprocess
    out = subprocess.run(["git", "status", "--porcelain"], cwd=cwd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    return [l[3:].strip().strip('"').replace("\\", "/") for l in out.splitlines() if l.strip()]


_LEDGER_DONE = ("completed", "deferred", "out_of_scope", "invalid_registration")   # request-ledger.GATE_PASS_STATUS 와 같은 집합


def _user_stop(sid: Optional[str] = None, ledger: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """R375 7ef56c5b: 사용자 «멈춰»(원장 report_mode=stop · request-ledger.detect_report_mode 정본)가 이 세션의 열린 요청에 있으면 멈춤.
    세션 = CLAUDE_CODE_SESSION_ID (Stop 입력 session_id 와 같은 값) · 세션 모름·원장 읽기 실패 = 판정 없음(None · 멈추지 않음 · 사유는 상위가 기록)
    · 다른 세션의 «멈춰» 는 이 실행을 멈추지 않는다 (세션별 지시)."""
    sid = (sid if sid is not None else os.environ.get("CLAUDE_CODE_SESSION_ID", "")).strip()
    if not sid:
        return None
    p = ledger or (ROOT / ".claude" / "state" / "request-ledger.json")
    try:
        reqs = json.loads(p.read_text(encoding="utf-8")).get("requests") or []
    except (OSError, ValueError, AttributeError):
        return None
    # 이 세션의 가장 최근 열린 요청 기준 — «멈춰» 뒤 새 지시(새 요청)가 오면 그 지시를 따른다 (옛 stop 이 영구 멈춤이 되지 않게)
    open_ = [r for r in reqs if isinstance(r, dict) and r.get("session_id") == sid and r.get("status") not in _LEDGER_DONE]
    if open_ and open_[-1].get("report_mode") == "stop":
        return {"stop": True, "state": "USER_STOP", "reason": f"사용자 멈춤 지시(원장 {open_[-1].get('id')} report_mode=stop)"}
    return {"stop": False, "state": "USER_GO", "reason": ""}


def _upper_stop() -> Dict[str, Any]:
    """R375 7ef56c5b H3: 상위 멈춤 판정 — ① 사용자 «멈춰»(원장 report_mode=stop · 이 세션) ② 사용량 멈춤선(usage_offload.usage_trust EXHAUSTED = 유효 키가 STOP_PCT 이상).
    UNKNOWN·STALE·판정 실패는 멈추지 않고 그 사유를 기록만 한다(사용량을 지어내지 않음 · 메모리 admission 은 별도로 계속 강제)."""
    try:
        us = _user_stop()
        if us and us.get("stop"):
            return us
    except Exception:  # noqa: BLE001 — 사용자 신호 판정 실패가 사용량 판정을 막지 않음
        pass
    try:
        sys.path.insert(0, str(LIB))
        import usage_offload as _uo
        tr = _uo.usage_trust()
        st = tr.get("state")
        if st == "EXHAUSTED":
            return {"stop": True, "state": st, "reason": f"사용량 멈춤선 {_uo.STOP_PCT}% 이상 · {tr.get('reason', '')}".strip(" ·")}
        return {"stop": False, "state": st, "reason": tr.get("reason", "")}
    except Exception as e:  # noqa: BLE001
        return {"stop": False, "state": "UNKNOWN", "reason": f"상위 판정 실패({type(e).__name__}) — 멈추지 않음"}


def run_dag(tasks: List[Dict[str, Any]], cwd: str, max_parallel: Optional[int] = None,
            dispatch=None, goal_id: Optional[int] = None, max_dynamic: int = 3,
            upper_check=None, task_check=None, review_check=None,
            prior_results: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """tasks: [{id, needs, skills, depends_on, prompt, allow_paths, may_spawn, spawn_allow_paths}]
    → 결과·선택·wave·지표. may_spawn 작업의 JSON 결과 {"followups":[...]} 는 새 작업으로 추가된다
    (편집 범위는 spawn_allow_paths 안으로 제한).
    R375 7ef56c5b 보완: task_check = 작업 시작 직전·종료 직후 상위 멈춤 재확인 (기본 = upper_check 생략 시 _upper_stop · 지정 시 그 함수 ·
    upper_check 만 지정하면 호출 횟수 계약 유지를 위해 사용 안 함). 시작 전이면 dispatch 없이 취소(skipped·deferred) ·
    실행 중 작업은 강제 종료하지 않고 끝까지 둔 뒤 결과에 upper_stop_during_run=True 로 구분.
    R375 873b4541 review-pending: review_required 작업이 ok 로 끝나면 review_check(tid, result) → True 승인 · False 반려(failed) ·
    None/미지정 = 검토 대기(review=pending · 상태 ok 유지) — 그 작업에 의존하는 작업은 시작하지 않고 deferred(재실행 시 재개) ·
    review_required 없는 작업은 종전 그대로.
    R375 873b4541 보완(리뷰 62edd73a): prior_results = 직전 실행의 results — 재개 때 이미 ok 인 작업·실패(반려·예외 포함)는
    다시 dispatch 하지 않고 그대로 이어받음(resumed=True · 중복 실행 0) · 검토 대기(review=pending)였던 작업은 review_check 로
    다시 판정(승인 이벤트 → 후속 진행 · 반려 → 후속 skip · 여전히 없음 = 대기 유지) · skipped(deferred · 상위 멈춤·메모리 보류)는 다시 실행."""
    sys.path.insert(0, str(LIB))
    import repair_sandbox as _sbp
    if task_check is None and upper_check is None:
        task_check = _upper_stop
    # R375 독립 검토: 시작 때 한 번이 아니라 wave 마다 공통 admission 재판정 · 명시 max_parallel 도 상한일 뿐 판정을 건너뛰지 않음
    #   · blocked(0) 를 1 로 바꾸지 않고 보류 → 회복 대기(상한 있는 backoff) → 그래도 blocked 면 남은 작업 deferred (재실행으로 재개)
    cap_parallel = max_parallel
    _bad: List[str] = []   # R375 2차 검토: 대기 값 NaN·음수·무한 = 기본값 (공통 _num 재사용) · 대기 마감은 monotonic (시계 변경 무관)
    mem_wait = _sbp._num(_sbp._policy().get("dag_mem_wait_sec", 60), 60, 0, 3600, _bad, "dag_mem_wait_sec")
    _dag_wait_env = _sbp._names.env_get("ORCH_DAG_MEM_WAIT_SEC")   # ORCH_ 우선 · 레거시 alias 는 orch_names 한 곳
    if _dag_wait_env is not None:      # 환경 값이 잘못되면 정책값 유지
        mem_wait = _sbp._num(_dag_wait_env, mem_wait, 0, 3600, _bad, "ORCH_DAG_MEM_WAIT_SEC")
    mem_log: List[Dict[str, Any]] = []
    upper_log: List[Dict[str, Any]] = []
    state_log: List[Dict[str, Any]] = []
    held: Dict[str, Any] = {}   # tid → 예약 id (프로세스 간 공통 장부 · 작업 끝·실패·예외에 해제)

    def admit_wave(want: int):
        t_start = time.monotonic()
        delay = 2.0
        while True:
            want_n = want if cap_parallel is None else min(want, max(0, int(cap_parallel)))
            adm = _sbp.reserve_memory(want_n, owner=f"run_dag:{goal_id}")
            n = int(adm.get("max_parallel") or 0)
            mem_log.append({"level": adm.get("level"), "start": n, "reserved": adm.get("reserved"),
                            "others_gb": adm.get("reserved_gb_others")})
            if n > 0 or time.monotonic() - t_start >= mem_wait:
                return n, list(adm.get("granted") or [])
            time.sleep(min(delay, max(0.0, mem_wait - (time.monotonic() - t_start))))
            delay = min(delay * 2, 30.0)
    if dispatch is None:
        import real_repair_chain as _rc
        dispatch = _rc.dispatch_agent
    agents = load_agents()
    global _DAG_CWD
    _DAG_CWD = cwd          # a4ca50f0: git 색인 정체 판정 기준 (작업 cwd 없을 때)
    by_id = {t["id"]: t for t in tasks}
    results: Dict[str, Dict[str, Any]] = {}
    # R375 12-08: 같은 ID 가 둘이면 앞 작업이 조용히 사라지고 ok 로 보고됐다 → 그 ID 는 실행하지 않고 실패 · 후속만 skip · 독립 작업은 계속
    all_ids = [t["id"] for t in tasks]
    for tid in {i for i in all_ids if all_ids.count(i) > 1}:
        results[tid] = {"status": "failed", "reason": f"duplicate task id: {tid} ({all_ids.count(tid)}건)"}
    before = set(_changed_files(cwd))
    resumed: List[str] = []
    for tid, pr in (prior_results or {}).items():
        if tid not in by_id or tid in results or not isinstance(pr, dict):
            continue
        if pr.get("status") in ("ok", "failed"):     # 이미 끝난 작업 = 이어받기 (skipped·deferred 는 다시 실행)
            keep = {k: v for k, v in pr.items() if k not in ("started", "ended")}   # 지표는 이번 실행 것만
            keep["resumed"] = True
            results[tid] = keep
            resumed.append(tid)

    def _task_stop() -> Optional[Dict[str, Any]]:
        if task_check is None:
            return None
        try:
            u = task_check()
        except Exception:  # noqa: BLE001 — 판정 실패는 멈추지 않음 (wave 판정과 같은 원칙)
            return None
        return u if isinstance(u, dict) and u.get("stop") else None

    def run_one(tid: str) -> Dict[str, Any]:
        t = by_id[tid]
        failed_deps = [d for d in t.get("depends_on") or [] if results.get(d, {}).get("status") != "ok"]
        if failed_deps:
            return {"status": "skipped", "reason": f"dependency failed: {failed_deps}"}
        review_deps = [d for d in t.get("depends_on") or [] if results.get(d, {}).get("review") == "pending"]
        if review_deps:   # 873b4541: 선행 결과가 검토 대기 — 실패 아님 · 검토 뒤 재실행 시 재개
            return {"status": "skipped", "deferred": True, "reason": f"선행 작업 검토 대기: {review_deps}"}
        ag = select_agent(t.get("needs") or [], t.get("skills") or [], agents)
        if not ag:
            return {"status": "failed", "reason": f"no agent with capabilities {t.get('needs')}"}
        # 권한 = 작업에 필요한 능력의 도구만 (Agent 선언 도구와 교집합) · 셸은 작업이 execute 를 요구할 때만
        tools = sorted(set(ag["tools"]) & set().union(*(TOOL_CAPS[n] for n in t.get("needs") or [])))
        dep_out = "\n".join(f"[{d}] {results[d].get('result', '')[-800:]}" for d in t.get("depends_on") or [])
        prompt = t["prompt"] + (f"\n\nResults of tasks you depend on:\n{dep_out}" if dep_out else "")
        if t.get("allow_paths"):
            prompt += f"\n\nYou may modify only: {', '.join(t['allow_paths'])}."
        pre = _task_stop()
        if pre:   # wave 판정 뒤(메모리 admission 대기 등) 멈춤이 왔다 → 시작 전 취소 (실패 아님 · 재실행 시 재개)
            return {"status": "skipped", "deferred": True,
                    "reason": f"상위 멈춤({pre.get('reason')}) — 시작 전 취소 · 재실행 시 재개"}
        started = time.time()
        r = dispatch(prompt, cwd, ag["model"], tools, role=f"dag:{tid}",
                     system_prompt=ag["body"][:6000])
        post = _task_stop()
        if r.get("deferred"):       # 자원 부족으로 시작 보류 — 실패가 아니다
            return {"status": "skipped", "deferred": True, "agent": ag["name"], "reason": r.get("error")}
        out = {"status": "ok" if r.get("ok") else "failed", "agent": ag["name"],
               "selection": ag["selection"], "tools": tools, "model": ag["model"],
               "agent_session_id": r.get("agent_session_id"), "invocation": r.get("invocation"),
               "cost_usd": r.get("cost_usd"), "started": round(started, 1),
               "ended": round(time.time(), 1), "result": (r.get("result") or "")[-1500:]}
        if post:   # 실행 중 멈춤이 도착 — 작업은 끝까지 수행됨(강제 종료 X) · 결과만 구분 표기
            out["upper_stop_during_run"] = True
            out["upper_stop_reason"] = post.get("reason")
        return out

    # 동적 스케줄러 (2026-10-30 Phase 13): 준비된 작업 중 쓰기 범위가 겹치지 않는 것만 같은 wave 로 병렬 ·
    # max_parallel 상한 · may_spawn 작업은 결과의 followups 로 새 작업 추가 (max_dynamic 상한).
    def _review(tid: str) -> None:
        r = results.get(tid) or {}
        if r.get("status") != "ok" or not by_id[tid].get("review_required"):
            return
        verdict = None
        if review_check is not None:
            try:
                verdict = review_check(tid, r)
            except Exception as e:  # noqa: BLE001 — 검토 판정 실패 = 대기 (승인으로 보지 않음)
                r["review_error"] = f"{type(e).__name__}: {e}"
        if verdict is True:
            r["review"] = "approved"
        elif verdict is False:
            r.update(status="failed", review="rejected", reason="review rejected")
        else:
            r["review"] = "pending"
        if state_log:
            state_log[-1].setdefault("review_pending", [])
            if r["review"] == "pending":
                state_log[-1]["review_pending"].append(tid)

    for tid in resumed:      # 검토 대기였던 작업 = 승인 이벤트 재판정
        if results[tid].get("review") == "pending":
            results[tid].pop("review", None)
            results[tid].pop("review_error", None)
            _review(tid)
    tasks = list(tasks)
    pending = {t["id"]: t for t in tasks if t["id"] not in results}
    waves: List[List[str]] = []
    spawned = 0
    t0 = time.time()
    while pending:
        known = set(by_id)
        ready = []
        for tid, t in pending.items():
            deps = t.get("depends_on") or []
            unknown = [d for d in deps if d not in known]
            if unknown:
                results[tid] = {"status": "skipped", "reason": f"unknown dependency: {unknown}"}
            elif all(d in results for d in deps):
                ready.append(tid)
        for tid in [k for k in pending if k in results]:
            pending.pop(tid)
        if not ready:
            for tid in list(pending):
                results[tid] = {"status": "skipped", "reason": "dependency cycle"}
                pending.pop(tid)
            break
        cand = _conflict_free(sorted(ready), by_id)
        up = (upper_check or _upper_stop)()     # R375 7ef56c5b H3: 하위 실행이 상위 멈춤(사용량 멈춤선)을 우회하지 않게 wave 마다 확인
        upper_log.append(up)
        if up.get("stop"):
            for tid in sorted(pending):
                results[tid] = {"status": "skipped", "deferred": True,
                                "reason": f"상위 멈춤({up.get('reason')}) — 새 wave 시작 X · 재실행 시 재개"}
            pending.clear()
            break
        n_start, grants = admit_wave(len(cand))
        if n_start <= 0:            # 메모리 blocked 지속 — 새 작업 시작 X · 실패 아님 (재실행으로 재개)
            for tid in sorted(pending):
                results[tid] = {"status": "skipped", "deferred": True,
                                "reason": f"메모리 admission blocked ({mem_wait:.0f}초 대기 후에도) — 재실행 시 재개"}
            pending.clear()
            break
        batch = cand[:n_start]
        waves.append(batch)
        state_log.append(wave_states(ready, cand, batch, pending, by_id))   # 873b4541: wave 마다 상태 단일 조회
        for tid, rid in zip(batch, grants):
            held[tid] = rid

        watch = _TreeWatch([held[t] for t in batch if t in held], _sbp)
        peak_one = {"v": None}

        def run_held(tid: str) -> Dict[str, Any]:
            try:
                return run_one(tid)
            finally:                       # 시작 실패·예외·정상 종료 모두 해제 (부모가 죽으면 자식 생존 동안 유지 · 전부 종료 시 만료)
                if len(batch) > 1:         # 병렬 wave = 끝난 작업부터 바로 반환 · 단일 작업 wave 는 peak 측정 뒤 아래에서 관측값과 함께
                    rid = held.pop(tid, None)
                    if rid:
                        watch.discard(rid)
                        _sbp.release_memory(rid)
        try:
            watch.start()
            with ThreadPoolExecutor(max_workers=len(batch)) as ex:
                futs = {tid: ex.submit(run_held, tid) for tid in batch}
                for tid, f in futs.items():
                    try:
                        results[tid] = f.result()
                    except Exception as e:
                        results[tid] = {"status": "failed", "reason": f"{type(e).__name__}: {e}"}
                    pending.pop(tid, None)
                    _review(tid)
        finally:                           # executor 생성·submit 실패에도 예약 회수 · 관측 peak (단일 작업 wave 만 · 병렬은 귀속 불명)
            peak_one["v"] = watch.stop()
            left = [held.pop(t) for t in batch if t in held]
            if left:
                _sbp.release_memory(left, observed_gb=peak_one["v"] if len(batch) == 1 else None)
            if grants[len(batch):]:
                _sbp.release_memory(list(grants[len(batch):]))
            mem_log[-1]["peak_tree_gb"] = peak_one["v"]
        for tid in batch:
            t = by_id[tid]
            if results[tid].get("status") != "ok" or not t.get("may_spawn"):
                continue
            for fu in _followups(results[tid].get("result", "")):
                if spawned >= max_dynamic:
                    results[tid].setdefault("spawn_rejected", []).append("max_dynamic reached")
                    break
                nid = f"{tid}.{fu.get('id') or spawned}"
                if nid in by_id or not fu.get("prompt"):
                    continue
                nt = {"id": nid, "needs": fu.get("needs") or ["read"], "skills": fu.get("skills") or [],
                      "depends_on": [tid], "prompt": fu["prompt"],
                      "allow_paths": [a for a in fu.get("allow_paths") or [] if a in (t.get("spawn_allow_paths") or [])],
                      "spawned_by": tid}
                if "edit" in nt["needs"] and not nt["allow_paths"]:
                    results[tid].setdefault("spawn_rejected", []).append(f"{nid}: edit without permitted paths")
                    continue
                # R795 Q05 최소권한: 모델 출력이 부모보다 큰 능력을 요구하면 거부 · edit 는 위 spawn_allow_paths 로 이미 제한
                # 허용 = 부모 needs ∪ read ∪ 부모 spawn_needs(사전 허락) · 알 수 없는 능력은 거부(DAG 전체가 죽지 않게)
                allowed = set(t.get("needs") or []) | {"read", "edit"} | set(t.get("spawn_needs") or [])
                over = sorted(set(nt["needs"]) - (allowed & set(TOOL_CAPS)))
                if over:
                    results[tid].setdefault("spawn_rejected", []).append(f"{nid}: 부모 권한 초과 needs {over}")
                    continue
                by_id[nid] = nt
                tasks.append(nt)
                pending[nid] = nt
                spawned += 1
                results[tid].setdefault("spawned", []).append(nid)
    # 작업별 범위 검사 (병렬 작업이 서로의 파일을 건드렸는지)
    changed = sorted(set(_changed_files(cwd)) - before)
    for tid, t in by_id.items():
        if t.get("allow_paths") and results.get(tid, {}).get("status") == "ok":
            results[tid]["files_changed"] = [p for p in changed if p in t["allow_paths"]]
    claimed = {p for t in tasks for p in (t.get("allow_paths") or [])}
    metrics = _metrics(results, waves, time.time() - t0)
    if goal_id:
        _record_tasks(goal_id, tasks, results)
        _record_run(goal_id, metrics)
    return {"layers": waves, "waves": waves, "results": results, "changed_files": changed,
            "memory_admission": mem_log[-20:],
            "upper_control": upper_log[-20:],
            "wave_states": state_log[-50:],
            "review_pending": sorted(k for k, v in results.items() if v.get("review") == "pending"),
            "resumed": resumed,
            "unclaimed_changes": [p for p in changed if p not in claimed], "spawned": spawned,
            "metrics": metrics}


def _write_set(t: Dict[str, Any]) -> set:
    if "edit" not in (t.get("needs") or []):
        return set()
    return set(t.get("allow_paths") or ["*"])        # 범위 미지정 편집 = 전체 잠금 (단독 실행)


class _TreeWatch:
    """wave 동안 이 프로세스의 자식 트리를 측정 (R375 4차 검토 반영).
    - 자식 PID 를 예약에 붙인다 (부모 종료 후에도 자식 생존 동안 유지 · 256개 초과면 truncated → 소유 상태 unknown 으로 보수 유지)
    - 실사용 차감은 진행 중 예약이 1개일 때만 (작업별 귀속 확실) · commit = private bytes · 물리 = RSS 분리 ·
      여러 작업이 동시에 돌면 귀속 불명 → 실사용을 기록하지 않아 예약 전체 유지
    - 처음 몇 초는 0.5초 간격 (부모가 첫 측정 전에 죽는 구간 축소) · 해제된 예약은 분모에서 뺀다
    - 측정 실패·stop 시간 초과 = peak 신뢰 불가 → None (관측 기록 안 함)"""
    def __init__(self, rids, sbp, interval: float = 2.0):
        self.rids, self.sbp, self.interval = [r for r in rids if r], sbp, interval
        self.peak, self.failed, self._stop, self._th = None, False, threading.Event(), None
        self._lock = threading.Lock()

    def discard(self, rid):
        with self._lock:
            if rid in self.rids:
                self.rids.remove(rid)

    def _sample(self):
        try:
            import psutil
            kids = psutil.Process().children(recursive=True)
            rss = priv = 0
            for k in kids:
                try:
                    mi = k.memory_info()
                    rss += mi.rss
                    priv += getattr(mi, "private", None) or k.memory_full_info().uss
                except psutil.NoSuchProcess:
                    pass
            gb, pgb = round(rss / 1024 ** 3, 3), round(priv / 1024 ** 3, 3)
            self.peak = max(gb, pgb) if self.peak is None else max(self.peak, gb, pgb)
            with self._lock:
                rids = list(self.rids)
            if rids:
                pids = [k.pid for k in kids]
                self.sbp.update_reservations(rids, pids=pids[:256], used_commit_gb=pgb, used_phys_gb=gb,
                                             exact=len(rids) == 1, pids_truncated=len(pids) > 256)
        except Exception:  # noqa: BLE001 — 측정 실패: 실행에는 영향 없음 · 관측은 신뢰 불가로 표시
            self.failed = True

    def _run(self):
        n = 0
        while not self._stop.wait(0.5 if n < 6 else self.interval):
            n += 1
            self._sample()

    def start(self):
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=5)
            if self._th.is_alive():
                self.failed = True
        return None if self.failed else self.peak


def _read_set(t: Dict[str, Any]) -> set:
    """R375 873b4541: 선택 필드 read_paths (읽는 자원) — 없으면 빈 집합 (종전 동작 그대로)."""
    return set(t.get("read_paths") or [])


def _norm_scope(p: str) -> str:
    p = str(p).replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lower() if os.name == "nt" else p


def _static_prefix(p: str) -> str:
    m = re.search(r"[*?\[]", p)
    return p if m is None else p[:m.start()]


def _scopes_overlap(a: str, b: str) -> bool:
    """두 범위가 같은 파일을 가리킬 수 있으면 True — 판단 불명은 겹침(보수: 직렬화는 안전 · 동시 쓰기는 위험).
    R375 873b4541 반례: 종전 집합 교집합(글자 같음)만 봐서 'src/*'·'src/a.py', 'docs/'·'docs/x.md' 를 같은 wave 로 병렬."""
    import fnmatch
    a, b = _norm_scope(a), _norm_scope(b)
    if a in ("*", "") or b in ("*", "") or a == b:
        return True
    for x, y in ((a, b), (b, a)):
        if y.startswith(x.rstrip("/") + "/") or fnmatch.fnmatchcase(y, x):
            return True
    pa, pb = _static_prefix(a), _static_prefix(b)
    if (pa != a) or (pb != b):          # 와일드카드 포함 = 고정 앞부분이 서로 앞부분이면 겹칠 수 있음
        return pa.startswith(pb) or pb.startswith(pa)
    return False


def _any_overlap(xs: set, ys: set) -> bool:
    return any(_scopes_overlap(x, y) for x in xs for y in ys)


_PORT_BIND_RX = re.compile(r"(?:--port[ =]|\bport\s*[=:]\s*|\bPORT=|-p\s+)(\d{2,5})\b", re.I)
_PORT_USE_RX = re.compile(r"\b(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])[:](\d{2,5})\b", re.I)
_DB_RX = re.compile(r"[\w./\\:-]+\.(?:db|sqlite3?)\b", re.I)
_DB_WRITE_RX = re.compile(r"\b(?:insert|update|delete|drop|alter|create\s+table|replace\s+into|vacuum|migrat\w*)\b|쓰기|수정|삭제|기록", re.I)
# 12-21 a4ca50f0 잔여: 계정·환경 변수·worktree·git 색인 (실행되는 명령 모양만 · 낱말 하나로 잡지 않음)
_ACCT_W_RX = re.compile(r"\b(gh|az|aws|gcloud|npm|docker)\s+(?:auth\s+(?:login|logout|switch|refresh)|login|logout|configure|config\s+set)\b", re.I)
_ACCT_R_RX = re.compile(r"(?:^|[;&|(\s])(gh|az|aws|gcloud)\s+(?!auth\b|login\b|logout\b|configure\b)[a-z]", re.I)
_GIT_GLOBAL_RX = re.compile(r"\bgit\s+config\s+--(?:global|system)\b", re.I)
_ENV_W_RX = re.compile(r"\bsetx\s+(?:/m\s+)?([A-Za-z_]\w*)|\[Environment\]::SetEnvironmentVariable\(\s*['\"]([A-Za-z_]\w*)['\"]\s*,[^)]*['\"](?:User|Machine)['\"]", re.I)
_WORKTREE_RX = re.compile(r"\bgit\s+worktree\s+(?:add|remove|move)\s+(?:-{1,2}\S+\s+)*([^\s;&|]+)", re.I)
_GIT_INDEX_W_RX = re.compile(r"\bgit\s+(?:-C\s+(\"[^\"]+\"|'[^']+'|\S+)\s+)?(?:add|commit|checkout|switch|merge|rebase|stash|reset|restore|cherry-pick|pull)\b", re.I)
# 12-22 b14ada78: 서버형 DB(MySQL·MariaDB·PostgreSQL) · 서비스 재시작 (실행 명령·접속 문자열 모양만)
_SVC_RX = re.compile(r"\b(?:net\s+(?:stop|start)|sc(?:\.exe)?\s+(?:stop|start)|systemctl\s+(?:stop|start|restart|reload)|service\s+(\S+)\s+(?:stop|start|restart)|(?:Restart|Stop|Start)-Service\s+(?:-Name\s+)?)\s*(?(1)|([\"']?[\w.@-]+[\"']?))", re.I)
_SRV_DB_URL_RX = re.compile(r"\b(?:jdbc:)?(mysql|mariadb|postgres(?:ql)?)://(?:[^@/\s]+@)?([\w.\-\[\]:]+?)(?::\d{2,5})?/([\w$-]+)", re.I)
_SRV_DB_CLI_RX = re.compile(r"\b(mysql|mariadb|psql)\b[^;&|\n]*?(?:--database[= ]|--dbname[= ]|\s-D\s*|\s-d\s+)([\w$-]+)", re.I)
_SRV_KIND = {"mysql": "mysql", "mariadb": "mysql", "postgres": "postgres", "postgresql": "postgres", "psql": "postgres"}
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0")


def _db_server_of(service: str) -> str:
    """서비스 이름 → 서버형 DB 종류 (MySQL80·mariadb·postgresql-x64-16 등) · 해당 없으면 ''."""
    s = service.lower()
    if "mysql" in s or "mariadb" in s:
        return "mysql"
    if "postgres" in s:
        return "postgres"
    return ""


def derive_resources(t: Dict[str, Any]) -> Dict[str, str]:
    """R375 a4ca50f0: 작업 정의(prompt·command·args)에서 실제 자원을 동적으로 도출 — 선언이 없어도 충돌 판정에 들어가게.
    · 포트: --port N·port=N·PORT=N·-p N = 그 포트를 띄움(쓰기) · localhost:N 등 = 그 서버 사용(읽기)
    · SQLite 파일(*.db·*.sqlite): 쓰기 SQL·쓰기/수정/삭제/기록 낱말이 있으면 쓰기, 없으면 읽기 (파일 이름 기준 · 대소문자 무시)
    도출은 보조 — 작업이 resources 로 같은 이름을 선언하면 선언이 우선 (_resource_sets)."""
    text = " ".join(str(t.get(k) or "") for k in ("prompt", "command", "args", "cmd"))
    out: Dict[str, str] = {}
    for m in _PORT_USE_RX.finditer(text):
        out.setdefault(f"port:{int(m.group(1))}", "r")
    for m in _PORT_BIND_RX.finditer(text):
        out[f"port:{int(m.group(1))}"] = "w"
    wr = bool(_DB_WRITE_RX.search(text))
    for m in _DB_RX.finditer(text):
        name = m.group(0).replace("\\", "/").rsplit("/", 1)[-1].lower()
        key = f"db:{name}"
        out[key] = "w" if wr or out.get(key) == "w" else "r"
    # 12-21 a4ca50f0 잔여 (계정·환경 변수·worktree 자동 도출 · 실행 명령 모양만):
    #   계정 로그인·전환·설정 = account:<도구> 쓰기 · 같은 도구 일반 사용 = 읽기 · git config --global/--system = account:git 쓰기
    #   setx·[Environment]::SetEnvironmentVariable(User/Machine) = env:<이름> 쓰기 (영구 환경 변수만 · 한 프로세스 안 변수는 충돌 아님)
    #   git worktree add/remove/move <경로> = worktree:<경로> 쓰기 · 같은 저장소 색인을 바꾸는 git 명령 = git:index 쓰기 (index.lock 경쟁)
    for m in _ACCT_R_RX.finditer(text):
        out.setdefault(f"account:{m.group(1).lower()}", "r")
    for m in _ACCT_W_RX.finditer(text):
        out[f"account:{m.group(1).lower()}"] = "w"
    if _GIT_GLOBAL_RX.search(text):
        out["account:git"] = "w"
    for m in _ENV_W_RX.finditer(text):
        out[f"env:{(m.group(1) or m.group(2)).lower()}"] = "w"
    for m in _WORKTREE_RX.finditer(text):
        out[f"worktree:{m.group(1).strip(chr(34) + chr(39)).replace(chr(92), '/').rstrip('/').lower()}"] = "w"
    for m in _GIT_INDEX_W_RX.finditer(text):   # -C <경로> 가 있으면 그 저장소 색인만 (다른 저장소끼리는 충돌 아님)
        where = (m.group(1) or "").strip(chr(34) + chr(39)).replace(chr(92), "/").rstrip("/").lower()
        out["git:index" + (f":{where}" if where else "")] = "w"
    # 12-22 b14ada78: 서버형 DB 는 포트·앱이 달라도 같은 host·DB 이름이면 같은 자원 (db:<종류>:<host>/<db> · 접속 포트 무시 = 보수)
    #   그 DB 를 쓰는 작업은 서버(db-server:<종류>)를 읽기로 잡고 · 그 서버 서비스 재시작·중지 = db-server 쓰기 → 긴 시험과 재시작이 같은 wave 에 안 들어감
    for m in _SRV_DB_URL_RX.finditer(text):
        kind = _SRV_KIND[m.group(1).lower()]
        host = m.group(2).lower().strip("[]")
        host = "localhost" if host in _LOCAL_HOSTS or host == "::1" else host
        key = f"db:{kind}:{host}/{m.group(3).lower()}"
        out[key] = "w" if wr or out.get(key) == "w" else "r"
        out.setdefault(f"db-server:{kind}", "r")
    for m in _SRV_DB_CLI_RX.finditer(text):
        kind = _SRV_KIND[m.group(1).lower()]
        key = f"db:{kind}:localhost/{m.group(2).lower()}"
        out[key] = "w" if wr or out.get(key) == "w" else "r"
        out.setdefault(f"db-server:{kind}", "r")
    for m in _SVC_RX.finditer(text):
        name = (m.group(1) or m.group(2) or "").strip("\"'").lower()
        if not name:
            continue
        out[f"service:{name}"] = "w"
        kind = _db_server_of(name)
        if kind:
            out[f"db-server:{kind}"] = "w"
    return out


_DAG_CWD: Optional[str] = None   # run_dag 실행 중 작업 기준 폴더 (작업 cwd 가 없을 때 git 색인 정체 판정 기준)


def _git_index_identity(key: str, t: Dict[str, Any]) -> str:
    """R375 a4ca50f0 보완: git:index[:<-C 경로>] 를 실제 색인 정체로 정규화 — 같은 저장소 별칭(-C 없음 · -C . · 상대 · 절대 · 대소문자)이
    다른 이름으로 병렬되던 반례 차단. 기준 = 작업 cwd → run_dag cwd → 현재 폴더 · 위로 올라가며 .git 을 찾아
    폴더면 그 .git(본 저장소 색인) · 파일(연결 worktree)이면 gitdir 줄이 가리키는 폴더(그 worktree 전용 색인).
    .git 을 못 찾으면(없는 경로 = git 자체가 실패) 절대 경로로 정규화 — 같은 경로 별칭은 여전히 같은 이름."""
    where = key[len("git:index"):].lstrip(":")
    base = str(t.get("cwd") or _DAG_CWD or os.getcwd())
    path = os.path.abspath(os.path.join(base, where) if where else base)
    cur = path
    while True:
        dotgit = os.path.join(cur, ".git")
        if os.path.isdir(dotgit):
            ident = dotgit
            break
        if os.path.isfile(dotgit):
            ident = dotgit
            try:
                with open(dotgit, encoding="utf-8", errors="replace") as fh:
                    line = fh.readline().strip()
                if line.lower().startswith("gitdir:"):
                    ident = os.path.join(cur, line.split(":", 1)[1].strip())
            except OSError:
                pass
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            ident = path
            break
        cur = parent
    return "git:index@" + os.path.normcase(os.path.realpath(ident)).replace("\\", "/")


def _resource_sets(t: Dict[str, Any]) -> tuple:
    """R375 a4ca50f0: 파일 밖 자원 선언 resources = {"port:8080": "w", "db:orca": "r", "account:gh": "w", ...}
    (값 r·read = 읽기 · 그 밖·빈 값 = 쓰기 — 모르면 보수적으로 쓰기) · 이름은 대소문자·앞뒤 공백 무시 · 선언 없으면 빈 집합(종전 동작)."""
    res = t.get("resources") or {}
    if isinstance(res, (list, tuple)):          # ["port:8080"] = 전부 쓰기
        res = {k: "w" for k in res}
    merged = dict(derive_resources(t))          # a4ca50f0: 도출분 + 선언 (같은 이름은 선언 우선)
    if isinstance(res, dict):
        merged.update({str(k).strip().lower(): v for k, v in res.items()})
    rs, ws = set(), set()
    if isinstance(merged, dict):
        for k, mode in merged.items():
            key = str(k).strip().lower()
            if not key:
                continue
            if key == "git:index" or key.startswith("git:index:"):
                key = _git_index_identity(key, t)
            (rs if str(mode or "").strip().lower() in ("r", "read", "ro") else ws).add(key)
    return rs, ws


def _conflict_free(ready: List[str], by_id: Dict[str, Dict[str, Any]]) -> List[str]:
    """같은 파일을 쓰는 작업은 같은 wave 에 넣지 않는다 (먼저 온 것 우선 · 나머지는 다음 wave).
    R375 873b4541: 쓰기-쓰기 · 쓰기-읽기 충돌 모두 (경로 앞부분·glob 겹침 포함) · 읽기-읽기는 병렬 허용.
    R375 a4ca50f0: 파일 밖 자원(포트·DB·계정·서버 인스턴스 등 resources 선언)도 같은 규칙 (이름 정확 일치) ·
      작업 종류·«시험 중» 만으로 전역 대기하지 않음 — 선언·경로가 실제로 겹치는 작업만 다음 wave."""
    taken_w: set = set()
    taken_r: set = set()
    res_w: set = set()
    res_r: set = set()
    batch = []
    for tid in ready:
        ws, rs = _write_set(by_id[tid]), _read_set(by_id[tid])
        xr, xw = _resource_sets(by_id[tid])
        if (_any_overlap(ws, taken_w | taken_r) or _any_overlap(rs, taken_w)
                or (xw & (res_w | res_r)) or (xr & res_w)):
            continue
        batch.append(tid)
        taken_w |= ws
        taken_r |= rs
        res_w |= xw
        res_r |= xr
    return batch


def _conflicts(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """두 작업이 같은 wave 에 못 들어가는지 (_conflict_free 와 같은 규칙 · 대칭)."""
    aw, ar_ = _write_set(a), _read_set(a)
    bw, br = _write_set(b), _read_set(b)
    axr, axw = _resource_sets(a)
    bxr, bxw = _resource_sets(b)
    return bool(_any_overlap(aw, bw | br) or _any_overlap(ar_, bw)
                or (axw & (bxw | bxr)) or (axr & bxw))


def wave_states(ready: List[str], cand: List[str], batch: List[str], pending: Dict[str, Any],
                by_id: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """R375 873b4541: 한 wave 시점의 작업 상태 단일 조회 — running(이번 wave 시작) · admission_wait(충돌 없지만 자원 상한으로 다음 wave) ·
    conflict_wait({작업: [막은 작업]} 쓰기/읽기·자원 충돌만) · dependency_wait({작업: [끝나지 않은 선행]}) · 상태는 서로 겹치지 않음."""
    run = list(batch)
    adm = [t for t in cand if t not in batch]
    conf = {t: sorted(c for c in cand if _conflicts(by_id[t], by_id[c])) for t in ready if t not in cand}
    dep = {t: sorted(d for d in (by_id[t].get("depends_on") or []) if d in pending)
           for t in sorted(pending) if t not in ready}
    return {"running": run, "admission_wait": adm, "conflict_wait": conf, "dependency_wait": dep}


def _followups(text: str) -> List[Dict[str, Any]]:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        return []
    fu = data.get("followups") if isinstance(data, dict) else None
    return [f for f in fu if isinstance(f, dict)] if isinstance(fu, list) else []


def _metrics(results: Dict[str, Dict[str, Any]], waves: List[List[str]], wall_s: float) -> Dict[str, Any]:
    st = [r.get("status") for r in results.values()]
    ran = [r for r in results.values() if r.get("started")]
    busy = sum((r["ended"] - r["started"]) for r in ran)
    return {"nodes": len(results), "ok": st.count("ok"), "failed": st.count("failed"),
            "skipped": st.count("skipped"), "success_rate": round(st.count("ok") / max(1, len(st)), 3),
            "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in results.values()), 4),
            # 실행됐지만 비용이 기록되지 않은 노드 수 — cost_usd 는 측정된 노드 합계일 뿐 (0 ≠ 미측정)
            "cost_unknown_nodes": sum(1 for r in ran if r.get("cost_usd") is None),
            "deferred": sum(1 for r in results.values() if r.get("deferred")),
            "wall_s": round(wall_s, 1), "agent_busy_s": round(busy, 1),
            "parallel_speedup": round(busy / wall_s, 2) if wall_s else None,
            "waves": len(waves), "max_wave": max((len(w) for w in waves), default=0)}


def _record_run(goal_id: int, metrics: Dict[str, Any]) -> None:
    import sqlite3
    with sqlite3.connect(str(DB)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS agent_dag_runs (run_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                  "goal_id INTEGER, metrics TEXT, created_at INTEGER)")
        c.execute("INSERT INTO agent_dag_runs (goal_id, metrics, created_at) VALUES (?, ?, ?)",
                  (goal_id, json.dumps(metrics), int(time.time())))


def _record_tasks(goal_id: int, tasks: List[Dict[str, Any]], results: Dict[str, Dict[str, Any]]) -> None:
    """DAG 노드를 goal 의 task 로 기록 (선택 Agent·세션·상태 추적)."""
    import sqlite3
    status_map = {"ok": "completed", "failed": "failed", "skipped": "skipped"}
    with sqlite3.connect(str(DB)) as c:
        for seq, t in enumerate(tasks):
            r = results.get(t["id"], {})
            spec = {"kind": "agent", "dag_node": t["id"], "needs": t.get("needs"), "depends_on": t.get("depends_on"),
                    "agent": r.get("agent"), "agent_session_id": r.get("agent_session_id"),
                    "selection": r.get("selection"), "reason": r.get("reason"),
                    # 873b4541 운영 재개: 검토 상태·보류·결과 꼬리 = 다음 실행 prior_results 정본 (load_prior_results)
                    "review": r.get("review"), "deferred": bool(r.get("deferred")),
                    "result": (r.get("result") or "")[-800:]}
            tid = f"g{goal_id}-dag-{t['id']}"
            row = c.execute("SELECT task_file FROM tasks WHERE task_id=?", (tid,)).fetchone()
            try:      # 사람 검토 결정(decide_review)은 재기록에도 보존
                old = json.loads(row[0]) if row else {}
            except (TypeError, ValueError):
                old = {}
            if isinstance(old, dict) and old.get("review_decision"):
                spec["review_decision"] = old["review_decision"]
            c.execute("INSERT OR REPLACE INTO tasks (task_id, task_file, status, created_at, retry_count, worker_id) "
                      "VALUES (?, ?, ?, ?, 0, ?)", (tid, json.dumps(spec, ensure_ascii=False),
                                                    status_map.get(r.get("status"), "failed"), int(time.time()),
                                                    r.get("agent")))
            c.execute("INSERT OR IGNORE INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, ?, ?)",
                      (goal_id, tid, seq))


_ST_BACK = {"completed": "ok", "failed": "failed", "skipped": "skipped"}


def _dag_rows(goal_id: int) -> Dict[str, Dict[str, Any]]:
    """goal 의 DAG 노드 기록(tasks 표 · _record_tasks 정본) → {node: spec+status} · 표 없음·손상 행은 건너뜀."""
    import sqlite3
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with sqlite3.connect(str(DB)) as c:
            rows = c.execute("SELECT task_id, task_file, status FROM tasks WHERE task_id LIKE ?",
                             (f"g{int(goal_id)}-dag-%",)).fetchall()
    except sqlite3.Error:
        return out
    pre = f"g{int(goal_id)}-dag-"
    for task_id, tf, st in rows:
        if not str(task_id).startswith(pre):
            continue
        try:
            spec = json.loads(tf)
        except (TypeError, ValueError):
            continue
        if isinstance(spec, dict):
            spec["_status"] = st
            out[str(task_id)[len(pre):]] = spec
    return out


def load_prior_results(goal_id: int) -> Dict[str, Dict[str, Any]]:
    """R375 873b4541 운영 재개: 직전 실행 기록(tasks 표)을 run_dag(prior_results=) 입력으로 복원.
    ok·failed 는 이어받고 skipped(보류) 는 run_dag 가 다시 실행 · 검토 대기는 review=pending 그대로 넘겨 재판정."""
    prior: Dict[str, Dict[str, Any]] = {}
    for node, s in _dag_rows(goal_id).items():
        r = {"status": _ST_BACK.get(s.get("_status"), "failed"), "agent": s.get("agent"),
             "reason": s.get("reason"), "result": s.get("result") or ""}
        if s.get("review"):
            r["review"] = s["review"]
        if s.get("deferred"):
            r["deferred"] = True
        prior[node] = r
    return prior


def db_review_check(goal_id: int):
    """검토 대기 작업의 사람 결정(decide_review 기록) → True 승인 · False 반려 · None 결정 없음(대기 유지)."""
    def check(tid: str, _r: Dict[str, Any]) -> Optional[bool]:
        d = (_dag_rows(goal_id).get(tid) or {}).get("review_decision") or {}
        return {"approve": True, "reject": False}.get(d.get("decision"))
    return check


def decide_review(goal_id: int, node: str, decision: str, by: str, reason: str = "") -> Dict[str, Any]:
    """검토 대기(review=pending) 노드에 사람 결정을 기록 — 실행은 하지 않음(다음 resume 이 반영).
    자동화 식별자·대기 아닌 노드·잘못된 결정은 거부 (platform_api.decide 의 사람 판정과 같은 기준)."""
    import sqlite3
    by_l = (by or "").strip().lower()
    automated = ("agent", "claude", "heal", "self-healing", "supervisor", "scheduler", "auto", "bot")
    if not by_l or any(by_l.startswith(a) for a in automated):
        return {"ok": False, "error": f"사람 식별자만 결정 가능 (by={by!r})"}
    if decision not in ("approve", "reject"):
        return {"ok": False, "error": "decision must be approve|reject"}
    spec = _dag_rows(goal_id).get(node)
    if not spec:
        return {"ok": False, "error": f"노드 없음: g{goal_id}-dag-{node}"}
    if spec.get("review") != "pending":
        return {"ok": False, "error": f"검토 대기 아님 (review={spec.get('review')!r})"}
    spec.pop("_status", None)
    spec["review_decision"] = {"decision": decision, "by": by.strip(), "reason": reason[:500], "at": int(time.time())}
    with sqlite3.connect(str(DB)) as c:
        n = c.execute("UPDATE tasks SET task_file=? WHERE task_id=?",
                      (json.dumps(spec, ensure_ascii=False), f"g{int(goal_id)}-dag-{node}")).rowcount
    return {"ok": n == 1, "goal_id": int(goal_id), "node": node, "decision": decision}


def dag_status(goal_id: int) -> Dict[str, Any]:
    """goal DAG 4상태 단일 조회: done(ok) · failed(선행 실패로 건너뜀 포함) · review_pending · deferred(보류·재실행 대상)."""
    out: Dict[str, List[str]] = {"done": [], "failed": [], "review_pending": [], "deferred": []}
    for node, s in sorted(_dag_rows(goal_id).items()):
        st = _ST_BACK.get(s.get("_status"), "failed")
        if st == "ok" and s.get("review") == "pending":
            out["review_pending"].append(node)
        elif st == "ok":
            out["done"].append(node)
        elif st == "skipped" and s.get("deferred"):     # 보류(상위 멈춤·메모리·검토 대기) = 재실행 대상
            out["deferred"].append(node)
        else:
            out["failed"].append(node)
    return {"goal_id": int(goal_id), **out}


def resume_dag(goal_id: int, tasks: List[Dict[str, Any]], cwd: str, **kw) -> Dict[str, Any]:
    """운영 재개 진입점: 기록 복원(load_prior_results) + 사람 결정 판정(db_review_check) → run_dag.
    이미 끝난 작업 재실행 0 · 승인된 검토 대기의 후속만 진행 · 결과는 같은 goal 로 다시 기록."""
    kw.setdefault("review_check", db_review_check(goal_id))
    return run_dag(tasks, cwd, goal_id=int(goal_id), prior_results=load_prior_results(goal_id), **kw)


def _cli(argv):
    if len(argv) >= 3 and argv[1] == "dag-status":
        print(json.dumps(dag_status(int(argv[2])), ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 4 and argv[1] == "resume":
        tasks = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
        out = resume_dag(int(argv[2]), tasks, argv[4] if len(argv) > 4 else str(ROOT))
        print(json.dumps({k: out.get(k) for k in ("resumed", "review_pending", "metrics")}, ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 2 and argv[1] == "list":
        print(json.dumps([{k: a[k] for k in ("name", "capabilities", "model", "file")} for a in load_agents()],
                         ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 2 and argv[1] == "select":
        needs = argv[2].split(",") if len(argv) > 2 else []
        skills = argv[3].split(",") if len(argv) > 3 else []
        a = select_agent(needs, skills, load_agents())
        print(json.dumps({k: a[k] for k in ("name", "capabilities", "tools", "selection")} if a else None,
                         ensure_ascii=False, indent=2))
        return 0
    print("usage: agent_registry.py {list|select <needs,csv> [skills,csv]|dag-status <goal_id>|resume <goal_id> <tasks.json> [cwd]}")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
