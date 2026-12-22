"""서브에이전트 진행 추적 -> .claude/state/active-agents.json (상태줄이 등급별 색으로 그린다).

2026-10-16 재작성 — 종전에는 PostToolUse(Agent) 를 «종료» 로 썼다. 그런데 서브에이전트는 기본이
백그라운드라 PostToolUse 가 «실행 직후» (1초) 에 와서, 실제로 몇 분 도는 에이전트가 1초 만에 끝난 것으로
기록됐고 상태줄에 한 번도 보이지 않았다 (ICM 10-16 실측: pre 10:59:10 / post 10:59:11 · duration_s 1).
또 종류 이름(general-purpose)을 키로 써서 같은 종류를 병렬로 띄우면 1개만 남았다.

지금 (디스패처 action):
  pending  PreToolUse Agent       — 설명·모델을 대기열에 적어 둔다 (시작 신호 아님)
  sub      SubagentStart / Stop   — 실제 시작·종료. 키 = agent_id (병렬 같은 종류도 각각)
등급(모델) 은 시작 시점에 정해 기록한다: tool_input.model > .claude/agents/<type>.md 의 model: > 기본표.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone

from _common import project_guard, project_path

_FMT = "%Y-%m-%dT%H:%M:%SZ"
PENDING_TTL_S = 600      # 대기열(설명) 은 10분 안에 시작 신호가 와야 짝을 짓는다
ENDED_KEEP_S = 30        # 끝난 항목은 30초만 남긴다
STALE_OPEN_S = 3 * 3600  # 종료 신호를 못 받은 항목(강제 종료 등)은 3시간 뒤 버린다

# agent 정의 파일에 model 이 없을 때의 기본 (내장 에이전트) — inherit = 메인 세션 모델
#   "" = 정의에 모델 없음 → CLAUDE_CODE_SUBAGENT_MODEL 적용 · "inherit" = 메인 모델 (환경변수 미적용)
#   12-15 실측(두 계정 서브 기록 첫 응답 모델): 지정 없는 general-purpose 21회 haiku(환경변수) · Explore 5/5·claude-code-guide·web-fetch = opus(메인)
_BUILTIN_MODEL = {"explore": "inherit", "plan": "inherit", "general-purpose": "",
                  "fork": "inherit", "claude": "inherit", "statusline-setup": "sonnet",
                  "claude-code-guide": "inherit", "judge": "haiku"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ts(dt: datetime) -> str:
    return dt.strftime(_FMT)


def _parse(s) -> datetime | None:
    try:
        return datetime.strptime(s or "", _FMT)
    except Exception:
        return None


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v:
            return v
    return ""


def _effective(model: str) -> str:
    """모델 지정이 없는(빈 값·default) 서브에이전트의 실제 모델 = CLAUDE_CODE_SUBAGENT_MODEL (있으면) — 상태줄 statusline_context._grade 와 같은 판정.
    12-15 사용자 «(하) general-purpose 🟣상 — 상이 아니라 하자나»: 환경변수가 haiku 인데 설명 접두·기록은 inherit=상 으로 적었다.
    12-15 사용자 «(상) Explore 🟢하 — 상인데 왜 하»: 정의가 inherit(메인 모델)인 내장 에이전트(Explore 등)는 환경변수를 받지 않는다
    (실제 응답 모델 opus) → inherit 는 그대로 상 · 환경변수는 정의에 모델이 없는 경우("")에만."""
    m = (model or "").lower()
    if m in ("", "default"):
        return (os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL") or "inherit").lower()
    return m


def _agent_model(ctx, agent_type: str) -> str:
    """에이전트 정의의 model: 값 (프로젝트 -> 사용자 홈). 없으면 기본표 -> inherit."""
    name = (agent_type or "").split(":")[-1]
    for base in (project_path(ctx, ".claude", "agents"), os.path.join(os.path.expanduser("~"), ".claude", "agents")):
        try:
            for fn in os.listdir(base):
                if not fn.endswith(".md"):
                    continue
                p = os.path.join(base, fn)
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    head = f.read(1500)
                m_name = re.search(r"(?m)^name:\s*['\"]?([\w.:-]+)", head)
                if (m_name.group(1) if m_name else fn[:-3]).lower() != name.lower():
                    continue
                m = re.search(r"(?m)^model:\s*['\"]?([\w.-]+)", head)
                if m:
                    return m.group(1).lower()
        except OSError:
            continue
    return _BUILTIN_MODEL.get(name.lower(), "inherit")


def _load(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save(path: str, data) -> None:
    # 12-22 결함 찾기 #4: 임시 파일 이름이 고정이라 동시 호출 때 WinError 32·Errno 13 → 호출마다 다른 임시 파일 · 교체가 잠깐 막히면 짧게 재시도
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 19:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.02)


def run_action(ctx, action: str):
    if not project_guard(ctx):
        return None
    state_dir = project_path(ctx, ".claude", "state")
    os.makedirs(state_dir, exist_ok=True)
    state_file = os.path.join(state_dir, "active-agents.json")
    pending_file = os.path.join(state_dir, "agent-pending.json")
    hook = ctx.payload
    now = _now()

    if action == "pending":  # PreToolUse Agent
        if _first(hook, "tool_name", "toolName") != "Agent":
            return None
        ti = hook.get("tool_input") or {}
        atype = _first(ti, "subagent_type", "agent_type") or "general-purpose"
        pend = [p for p in _load(pending_file)
                if (now - (_parse(p.get("ts")) or now)).total_seconds() <= PENDING_TTL_S]
        pend.append({"type": atype, "description": (ti.get("description") or atype)[:80],
                     "model": (ti.get("model") or "").lower(), "ts": _ts(now)})
        _save(pending_file, pend[-50:])
        return _tag_description(ctx, ti, atype)
    return _run_sub(ctx, action, hook, state_dir, state_file, pending_file, now)


# R354 (2026-11-24): /tasks 작업 목록(Claude Code 내장 UI)에 등급 표식이 없던 것.
#   내장 목록의 글자색은 플러그인·설정으로 바꿀 공식 방법이 없다 (행 문구 = 작업 설명 또는 모델이 만든 진행 요약) →
#   바꿀 수 있는 «작업 설명» 앞에 등급 표식(색 이모지 + 글자)을 붙인다 (PreToolUse updatedInput · ANSI 를 넣지 않는다).
#   등급 = 사용자 정의 «특·상·중·하» (2026-11-18 · 모델 기준 · 상태줄 서브 줄과 같은 표) — 작업 이름 단어로 추측하지 않는다.
GRADES = (  # (판정 키워드, 표식, 이름) — 상태줄 statusline_context._GRADES 와 같은 순서·같은 표식
    (("fable", "mythos"), "🔴", "특"),
    (("opus", "inherit"), "🟣", "상"),
    (("sonnet",), "🔵", "중"),
    (("haiku",), "🟢", "하"),
)
_TAG_RE = re.compile(r"^\s*(?:🔴|🟣|🔵|🟢)\s*[특상중하]\s")


def grade_tag(model: str) -> str:
    m = (model or "inherit").lower()
    for keys, mark, nm in GRADES:
        if any(k in m for k in keys):
            return f"{mark}{nm}"
    return "🟣상"  # 모르는 값 = 메인 모델 상속 (상태줄과 같은 규칙)


def _tag_description(ctx, ti: dict, atype: str):
    if os.environ.get("AGENT_GRADE_TAG", "1") == "0":   # 끄기 스위치 (기본 켬)
        return None
    desc = ti.get("description")
    if not isinstance(desc, str) or not desc.strip() or _TAG_RE.match(desc):
        return None   # 설명 없음 · 이미 표식 있음 = 그대로 (중복 접두 방지)
    model = _effective((ti.get("model") or "").lower() or _agent_model(ctx, atype))
    from _common import Result
    new = dict(ti)
    new["description"] = f"{grade_tag(model)} {desc}"
    return Result(0, json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": new}},
                                ensure_ascii=False), "")


_TAG_MODEL = (("🔴특", "fable"), ("🟣상", "opus"), ("🔵중", "sonnet"), ("🟢하", "haiku"))


def _official_running(hook) -> dict | None:
    """12-22: 훅 입력의 공식 background_tasks(Claude Code 실행 목록 = mods 패널 정본) 중 실행 중 서브에이전트 {id: 설명} · 필드 없으면 None."""
    bt = hook.get("background_tasks")
    if not isinstance(bt, list):
        return None
    return {str(t.get("id")): str(t.get("description") or t.get("agent_type") or "")
            for t in bt if isinstance(t, dict) and t.get("type") == "subagent" and t.get("status") == "running" and t.get("id")}


_BG_ID_RE = re.compile(r"background with ID: ([A-Za-z0-9_-]+)")


def _running_shells(hook) -> set:
    """공식 background_tasks 중 실행 중 shell id (에이전트가 띄운 백그라운드 명령 포함)."""
    bt = hook.get("background_tasks")
    if not isinstance(bt, list):
        return set()
    return {str(t.get("id")) for t in bt if isinstance(t, dict) and t.get("type") == "shell" and t.get("status") == "running"}


def _own_bg_ids(path: str) -> list:
    """에이전트 기록에서 그 에이전트가 띄운 백그라운드 명령 id («background with ID: <id>»)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return sorted(set(_BG_ID_RE.findall(f.read())))
    except Exception:
        return []


def _model_from_tag(desc: str) -> str:
    for tag, m in _TAG_MODEL:
        if desc.startswith(tag):
            return m
    return ""


def _run_sub(ctx, action, hook, state_dir, state_file, pending_file, now):

    if action != "sub":
        return None
    event = _first(hook, "hook_event_name")
    agent_id = str(_first(hook, "agent_id", "subagent_id", "agentId") or "")
    atype = _first(hook, "agent_type", "subagent_type") or "unknown"
    # 진단용 — 실제 페이로드 필드 확인 (1건만 덮어씀)
    try:
        with open(os.path.join(state_dir, "subagent-last-payload.json"), "w", encoding="utf-8") as f:
            json.dump({k: (v if not isinstance(v, str) else v[:200]) for k, v in hook.items()}, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    agents = _load(state_file)

    if event == "SubagentStart":
        pend = _load(pending_file)
        desc, model = atype, ""
        official = (_official_running(hook) or {}).get(agent_id, "")
        for i, p in enumerate(pend):  # 공식 설명과 같은 대기 건 우선 · 없으면 같은 종류 중 가장 오래된 대기 1건과 짝 (종전)
            if official and (p.get("description") or "") != official:
                continue
            if p.get("type", "").lower() == atype.lower():
                desc, model = p.get("description") or atype, p.get("model") or ""
                del pend[i]
                break
        if official and desc != official:   # 12-22: 짝이 없으면 공식 설명 · 등급 접두로 모델 (한 번에 여럿 띄울 때 뒤바뀌던 것)
            desc, model = official, _model_from_tag(official) or model
        _save(pending_file, pend)
        # 서브에이전트 기록 파일 = <메인 transcript 폴더>/<session_id>/subagents/agent-<agent_id>.jsonl
        #   상태줄이 여기서 토큰·도구 수·마지막 동작을 읽는다 (실측: ICM ca10a4b1 세션)
        tp, sid = hook.get("transcript_path") or "", hook.get("session_id") or ""
        sub_tp = os.path.join(os.path.dirname(tp), sid, "subagents", f"agent-{agent_id}.jsonl") if tp and sid and agent_id else ""
        same = [a for a in agents if agent_id and a.get("id") == agent_id and not a.get("end_ts")]
        if same:   # 12-22: 대기(자기 백그라운드) 중 다시 깨어난 같은 에이전트 — 새 줄을 더하지 않고 그 줄을 실행 중으로
            same[0].pop("bg_ids", None)
            if desc != atype:
                same[0]["description"] = desc
        else:
            agents.append({"id": agent_id or f"{atype}-{_ts(now)}", "type": atype, "description": desc,
                           "model": _effective(model or _agent_model(ctx, atype)), "transcript": sub_tp,
                           "start_ts": _ts(now), "end_ts": None, "duration_s": 0})
    elif event == "SubagentStop":
        hit = None
        for a in agents:
            if not a.get("end_ts") and agent_id and a.get("id") == agent_id:
                hit = a
                break
        if hit is None:  # id 를 못 받은 경우: 같은 종류 중 가장 오래 열린 것
            opens = [a for a in agents if not a.get("end_ts") and a.get("type", "").lower() == atype.lower()]
            hit = opens[0] if opens else None
        if hit is not None:
            # 12-22 사용자 «아래줄에 맞춰»: 턴을 끝냈어도 자기가 띄운 백그라운드 명령이 아직 돌면 Claude Code 목록에 남는다 → 열린 항목(대기)으로 둔다
            own = [b for b in _own_bg_ids(hook.get("agent_transcript_path") or hit.get("transcript") or "")
                   if b in _running_shells(hook)]
            if own:
                hit["bg_ids"] = own
            else:
                st = _parse(hit.get("start_ts")) or now
                hit["end_ts"] = _ts(now)
                hit["duration_s"] = max(0, int((now - st).total_seconds()))
    else:
        return None

    # 12-22: 공식 실행 목록과 맞춤 — 목록에 없는 열린 항목은 종료 · 목록에만 있는 것(SendMessage 로 재개 등 Start 없음)은 추가
    official = _official_running(hook)
    if official is not None:
        seen = set()
        shells = _running_shells(hook)
        for a in agents:
            if a.get("end_ts"):
                continue
            if a.get("id") in official and not (event == "SubagentStop" and a.get("id") == agent_id):
                seen.add(a.get("id"))
                odesc = official[a.get("id")]
                if odesc and a.get("description") != odesc:   # 12-22 결함 #3: Start 때 FIFO 짝으로 뒤바뀐 이름·등급을 공식 목록으로 고침
                    a["description"] = odesc
                    a["model"] = _effective(_model_from_tag(odesc) or a.get("model") or "")
            elif a.get("bg_ids") and set(a["bg_ids"]) & shells:
                seen.add(a.get("id"))   # 자기 백그라운드 명령이 아직 도는 대기 에이전트
            elif a.get("id") == agent_id and event == "SubagentStop":
                pass   # 위에서 이미 판정 (대기면 열린 채 · 아니면 닫힘)
            elif a.get("id") != agent_id or event != "SubagentStart":
                st = _parse(a.get("start_ts")) or now
                a["end_ts"], a["duration_s"] = _ts(now), max(0, int((now - st).total_seconds()))
        tp, sid = hook.get("transcript_path") or "", hook.get("session_id") or ""
        for oid, odesc in official.items():
            if oid in seen or any(a.get("id") == oid and not a.get("end_ts") for a in agents) \
                    or (event == "SubagentStop" and oid == agent_id):   # Stop 입력의 목록엔 끝나는 자신이 아직 running 으로 남는다 (실측)
                continue
            sub_tp = os.path.join(os.path.dirname(tp), sid, "subagents", f"agent-{oid}.jsonl") if tp and sid else ""
            agents.append({"id": oid, "type": "general-purpose", "description": odesc,
                           "model": _effective(_model_from_tag(odesc)), "transcript": sub_tp,
                           "start_ts": _ts(now), "end_ts": None, "duration_s": 0})

    kept = []
    for a in agents:
        ref = _parse(a.get("end_ts")) if a.get("end_ts") else _parse(a.get("start_ts"))
        age = (now - (ref or now)).total_seconds()
        if a.get("end_ts") and age > ENDED_KEEP_S:
            continue
        if not a.get("end_ts") and age > STALE_OPEN_S:
            continue
        kept.append(a)
    try:
        _save(state_file, kept)
    except Exception as e:
        with open(os.path.join(project_path(ctx, ".claude", "logs"), "track-agent-dispatch.err"), "ab") as ef:
            ef.write(f"{type(e).__name__}: {e}\n".encode("utf-8", "replace"))
    return None


def run(ctx):  # 단독 호출 대비 (디스패처는 run_action)
    return run_action(ctx, "sub")
