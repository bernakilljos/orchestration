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
import contextvars
import functools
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
def _model_aliases() -> Dict[str, str]:
    """별칭 → 모델 이름 — 정본은 ai-registry.yaml (12-30 결함 50건 25번 · 못 읽으면 종전 이름)."""
    try:
        from ai_registry import current_model
        return {k: current_model(k) for k in ("opus", "sonnet", "haiku")}
    except Exception:  # noqa: BLE001
        pass
    return {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}


MODEL_ALIAS = _model_aliases()


def _strip_comment(val: str) -> str:
    """Q03 W0(D1): 키 줄 값에서 따옴표 밖 «공백 + #» 이후(YAML 주석)를 버린다 · 따옴표 안 # · 공백 없는 C# 은 보존."""
    if val.startswith("#"):
        return ""
    q = None
    for i, ch in enumerate(val):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'" and (i == 0 or val[i - 1] in " \t[,"):
            q = ch
        elif ch == "#" and val[i - 1] in " \t":
            return val[:i].rstrip()
    return val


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
            key, val = m.group(1), _strip_comment(m.group(2).strip())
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


DEFAULT_MODEL = MODEL_ALIAS["opus"]          # .md 에 model 이 없을 때의 종전 기본값 (선언 파일 항목도 같은 값 · 정본 1곳)
# R794 Q04: 선언 파일(agent_sdk.load_agent_manifest) 소비자 — 이 파일이 있을 때만 읽음 (없으면 종전 동작 그대로 · 새 환경변수 없음)
MANIFEST_CANDIDATES = (ROOT / ".claude" / "config" / "agent-manifest.yaml", ROOT / ".claude" / "config" / "agent-manifest.json")
# Q03 W3: 프로젝트 로컬 선언 (perf-budget.local.json 과 같은 방식 · kit 에는 두지 않음) — activation·binding·write_scope 좁히기·새 역할만
MANIFEST_LOCAL_CANDIDATES = (ROOT / ".claude" / "config" / "agent-manifest.local.yaml",
                             ROOT / ".claude" / "config" / "agent-manifest.local.json")
MANIFEST_ERRORS: List[str] = []             # 마지막 load_agents 의 선언 파일 오류 (조용히 버리지 않음 · 예외 대신 기록)
ROLE_CATALOG: List[Dict[str, Any]] = []     # Q03 W3: 마지막 load_agents 의 역할 카탈로그 (선택 대상 아닌 역할 포함)
INACTIVE_ROLES: Dict[str, Dict[str, Any]] = {}   # 역할 → {reason, specialties} (선택 목록에서 빠진 역할 · 선택 실패 사유용)
LAST_SELECT_REASON = ""                     # 마지막 select_agent 실패 사유 (역할·전문 capability 지정 때)
GENERATED_MARK = "<!-- 생성본: agent-manifest 선언에서 agent_registry.py render-md 로 생성 · 손으로 고치지 말 것 -->"


def _sdk():
    try:
        import agent_sdk                     # 지연 import (agent_sdk 가 이 모듈을 import 함 · 순환 방지)
    except ImportError:
        if str(LIB) not in sys.path:
            sys.path.insert(0, str(LIB))
        import agent_sdk
    return agent_sdk


def _manifest_raw():
    """선언 파일(+ 로컬) → (경로|None, 레코드 목록, 오류 목록) · 파일 없음 = (None, [], [])."""
    path = next((p for p in MANIFEST_CANDIDATES if p.exists()), None)
    if path is None:
        return None, [], []
    local = next((p for p in MANIFEST_LOCAL_CANDIDATES if p.exists()), None)
    raw, errs = _sdk().load_agent_manifest(str(path), str(local) if local else None)
    return path, raw, errs


def _role_tools(a: Dict[str, Any]) -> List[str]:
    tools = set(a.get("tools") or [])
    return sorted(tools or set().union(*(TOOL_CAPS[c] for c in a.get("capabilities") or [])))


def render_md_text(a: Dict[str, Any]) -> str:
    """Q03 W3: surface=subagent 역할 선언 → .md 본문 (머리말 name·description·tools·model + instructions) · 결정적 출력."""
    con = a.get("contract") or {}
    desc = " ".join(str(a.get("description") or "").split())
    lines = ["---", f"name: {a['name']}", f"description: {desc}", "tools: " + ", ".join(_role_tools(a))]
    if a.get("model"):
        lines.append(f"model: {a['model']}")
    lines += ["---", GENERATED_MARK, "", (con.get("instructions") or desc).rstrip(), ""]
    return "\n".join(lines)


def _method(con: Dict[str, Any]) -> str:
    if con.get("implemented_by"):
        return "머리말 추가" if con.get("selection") == "opt_in" else "연결"
    if con.get("activation") == "main":
        return "메인"
    if con.get("activation") != "active":
        return "선언만 · 비활성"
    return "자체 선언 + .md 생성" if con.get("surface") == "subagent" else "자체 선언(등록기 전용)"


def _attach(rec: Dict[str, Any], con: Dict[str, Any]) -> None:
    """기존 Agent 레코드에 역할·계약만 붙임 (tools·model·body 불변)."""
    rec.setdefault("roles", [])
    if con["role"] not in rec["roles"]:
        rec["roles"].append(con["role"])
    rec.setdefault("contracts", {})[con["role"]] = con
    rec["specialties"] = sorted(set(rec.get("specialties") or []) | set(con.get("specialties") or []))
    if con.get("selection") == "opt_in":
        rec["opt_in"] = True


def _manifest_agents(md_names: set, md_agents: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """선언 파일 항목을 .md 항목과 같은 모양으로 정규화. run_dag 가 쓰는 body·model·tools 를 채운다.
    - 같은 name 이 .md 에 있으면 .md 우선 (선언 파일 항목은 제외 + 오류 기록 · 기존 에이전트를 덮지 않음)
    - tools 비면 선언 capabilities 로 도구를 정함 · tools 가 있으면 capabilities 가 그 도구로 충족돼야 함 (권한보다 큰 능력 선언 거부)
    - 알 수 없는 도구 이름 = 거부 · model 없음 = DEFAULT_MODEL · body = description (시스템 프롬프트)
    Q03 W3 역할 선언(contract 있음): opt_in(역할·전문 capability 지정 때만 후보) · body = instructions ·
    activation != active = 선택 목록 밖(카탈로그만) · implemented_by = 그 .md 레코드에 roles·contract 만 붙임 ·
    surface=subagent 이고 같은 이름 .md 가 생성본과 같으면 그 .md 에 계약을 붙임 (그 밖의 이름 겹침 = 종전대로 .md 우선 + 오류)."""
    MANIFEST_ERRORS.clear()
    ROLE_CATALOG.clear()
    INACTIVE_ROLES.clear()
    path, raw, errs = _manifest_raw()
    if path is None:
        return []
    MANIFEST_ERRORS.extend(f"{path.name}: {e}" for e in errs)
    md_by = {a["name"]: a for a in (md_agents or [])}
    out = []

    def cat(con, selectable, reason=""):
        ROLE_CATALOG.append({"name": con["role"], "group": con["group"], "source": con["source"],
                             "activation": con["activation"], "surface": con["surface"], "method": _method(con),
                             "implemented_by": con["implemented_by"], "specialties": con["specialties"],
                             "judged_by": con["eval"]["judged_by"], "selectable": selectable, "reason": reason})
        if not selectable:
            INACTIVE_ROLES[con["role"]] = {"reason": reason, "specialties": con["specialties"]}
    for a in raw:
        name = a["name"]
        con = a.get("contract")
        if con and con["activation"] == "main":
            cat(con, False, "메인 Claude 가 맡는 역할 (선택 대상 아님)")
            continue
        if con and con["activation"] != "active":
            cat(con, False, f"비활성: 연결 필요 (activation={con['activation']})")
            continue
        if con and con["implemented_by"]:
            missing = [m for m in con["implemented_by"] if m not in md_by]
            if missing:
                MANIFEST_ERRORS.append(f"{path.name}: role '{name}': implemented_by 대상 .md 없음 {missing}")
                cat(con, False, f"연결 대상 없음 {missing}")
                continue
            short = [m for m in con["implemented_by"] if not set(a["capabilities"]) <= set(md_by[m]["capabilities"])]
            if short:
                MANIFEST_ERRORS.append(f"{path.name}: role '{name}': 선언 capabilities 가 연결 .md {short} 능력보다 큼")
                cat(con, False, f"연결 대상 능력 부족 {short}")
                continue
            for m in con["implemented_by"]:
                _attach(md_by[m], con)
            cat(con, True)
            continue
        if name in md_names or name in {o["name"] for o in out}:
            if con and con["surface"] == "subagent" and name in md_by:
                try:
                    same = (AGENTS_DIR / md_by[name]["file"]).read_text(encoding="utf-8") == render_md_text(a)
                except OSError:
                    same = False
                if same:
                    _attach(md_by[name], con)
                    md_by[name]["opt_in"] = True        # 생성본 .md = 이 선언으로 생긴 Agent → 역할 지정 때만 후보
                    cat(con, True)
                    continue
            MANIFEST_ERRORS.append(f"{path.name}: agent '{name}': 이름 중복 — 기존 항목 유지, 이 항목 제외")
            if con:
                cat(con, False, "이름 중복 — 기존 .md 유지")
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
            if con:
                cat(con, False, "capabilities 가 tools 로 충족되지 않음")
            continue
        m = a.get("model")
        rec = {"name": name, "file": a.get("file", path.name), "description": a.get("description", ""),
               "tools": sorted(tools), "capabilities": sorted(caps),
               "model": MODEL_ALIAS.get(m or "", m or DEFAULT_MODEL),
               "body": ((con or {}).get("instructions") or a.get("description") or "").strip(),
               "source": "manifest:" + path.name}
        for k in ("platform", "toolchain"):        # Q04 능력 필드 (선언했을 때만)
            if k in a:
                rec[k] = a[k]
        if con:
            _attach(rec, con)
            rec["opt_in"] = True
            cat(con, True)
        out.append(rec)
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
    agents.extend(_manifest_agents({a["name"] for a in agents}, agents))
    return agents


def load_role_catalog() -> List[Dict[str, Any]]:
    """Q03 W3: 전 역할 카탈로그 — 이름·group·source·activation·surface·구현 방식·selectable·사유 (선언 파일 없음 = [])."""
    load_agents()
    return [dict(r) for r in ROLE_CATALOG]


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9가-힣]+", (text or "").lower()) if len(w) > 1}


# 그 일을 하지 않는다는 문장 — «NOT for code review» · «설계(architect)·서버 감시(monitor) 용도 아님» · «구현에는 부르지 않음»
_NOT_MY_JOB_RX = re.compile(r"(?i)\bnot for\b[^.\n]*|[^.\n]*(?:용도(?:가|는)?\s*아님|(?:부르|쓰|사용하)지\s*않(?:음|는다))")


def _skill_hits(want: set, have: set) -> int:
    """요청한 기술 낱말 중 설명에 있는 것의 수 — 영어는 하는 사람·하는 일 꼴도 같은 말(review = reviewer) · java 와 javascript 는 다른 말."""
    return sum(1 for w in want if w in have or (len(w) > 3 and w.isascii() and any(w + e in have for e in ("s", "er", "ers", "ing"))))


def _select(needs: List[str], skills: List[str], agents: List[Dict[str, Any]], role: Optional[str] = None,
            specialties: Optional[List[str]] = None) -> (Optional[Dict[str, Any]], str):
    """선택 본체 → (Agent|None, 실패 사유). 역할·전문 capability 를 주지 않으면 opt_in(역할 선언으로 생긴) 항목을 빼고 종전 계산.
    주면 그것을 가진 활성 Agent 만 후보 · 없으면 None + 사유 (조용히 다른 Agent 로 대체하지 않음 · § 3.3)."""
    spec = list(specialties or [])
    want = _words(" ".join(skills))

    def score(a):
        extra = len(set(a["capabilities"]) - set(needs))
        overlap = _skill_hits(want, _words(a["name"] + " " + _NOT_MY_JOB_RX.sub(" ", a["description"])))
        return (extra, -overlap, a["name"])
    if not role and not spec:
        cands = [a for a in agents if not a.get("opt_in") and set(needs) <= set(a["capabilities"])]
        if not cands:
            return None, f"no agent with capabilities {needs}"
        if any(str(s).strip() for s in skills):   # c#·R 처럼 낱말로 안 잡히는 기술도 «기술을 요청함» 이다 · 12-30 결함 50건 15번: 요청한 기술과 하나도 안 겹치면 이름순 첫 Agent(brainstorming-partner)가 java·sql 작업을 맡았다
            cands = [a for a in cands if score(a)[1]]
            if not cands:
                near = sorted({r for a in agents if a.get("opt_in") and set(needs) <= set(a["capabilities"]) and score(a)[1]
                               for r in (a.get("roles") or [a["name"]])})
                return None, (f"기술 {sorted(want) or list(skills)} 에 맞는 Agent 없음 — 메인이 직접 처리"
                              + (f" (역할을 지정하면 쓸 수 있음: {', '.join(near)})" if near else ""))
        best = sorted(cands, key=score)[0]
        return {**best, "selection": {"extra_caps": score(best)[0], "skill_overlap": -score(best)[1],
                                      "candidates": len(cands)}}, ""
    if role:
        pool = [(a, role) for a in agents if role in (a.get("roles") or [])]
        if not pool:
            if role in INACTIVE_ROLES:
                return None, f"{role}: {INACTIVE_ROLES[role]['reason'] or '비활성: 연결 필요'}"
            return None, f"역할 없음: {role}"
    else:
        pool = [(a, r) for a in agents for r in (a.get("roles") or [])]

    def have(a, r):
        return set(((a.get("contracts") or {}).get(r) or {}).get("specialties") or [])
    cands = [(a, r) for a, r in pool if set(spec) <= have(a, r) and set(needs) <= set(a["capabilities"])]
    if not cands:
        owned = set().union(*(have(a, r) for a, r in pool)) if pool else set()
        missing = sorted(set(spec) - owned)
        inactive = sorted(r for r, v in INACTIVE_ROLES.items() if set(spec) & set(v.get("specialties") or []))
        if missing and inactive and not role:
            return None, f"비활성: 연결 필요 — 전문 capability {missing} 는 비활성 역할 {inactive} 에만 있음"
        if missing:
            return None, f"부족한 역량: {missing}"
        return None, f"능력 부족: needs {needs} 를 가진 '{role or spec}' Agent 없음"
    a, r = sorted(cands, key=lambda x: score(x[0]) + (x[1],))[0]
    return {**a, "selection": {"extra_caps": score(a)[0], "skill_overlap": -score(a)[1], "candidates": len(cands),
                               "role": r}}, ""


def select_agent(needs: List[str], skills: List[str], agents: List[Dict[str, Any]], role: Optional[str] = None,
                 specialties: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    global LAST_SELECT_REASON
    ag, why = _select(needs, skills, agents, role, specialties)
    LAST_SELECT_REASON = why
    return ag


def _changed_files(cwd: str) -> Optional[List[str]]:
    """커밋 안 된 파일 · git 이 실패하면 None (변경 0 과 구분)."""
    import subprocess
    try:
        r = subprocess.run(["git", "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=all"], cwd=cwd, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return None
    out, rows = [], iter(r.stdout.split("\0"))      # -z: 한글 이름을 그대로 · 새 폴더는 파일마다 · 이름 변경은 뒤에 옛 이름이 한 칸 더 온다
    for x in rows:
        if len(x) > 3:
            out.append(x[3:])
            if "R" in x[:2] or "C" in x[:2]:
                out.append(next(rows, ""))      # 옛 이름도 바뀐 파일이다 (범위 밖 파일을 옮겨 온 것을 놓치지 않게)
    return [x for x in out if x]


def _head_sha(cwd: str) -> Optional[str]:
    """지금 HEAD · 커밋이 없으면 "" · 확인 못 하면 None."""
    import subprocess
    try:
        r = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else "" if r.returncode == 1 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _committed_between(cwd: str, old: Optional[str], new: Optional[str]) -> Optional[List[str]]:
    """두 HEAD 사이에 바뀐 파일 — 작업이 고치고 커밋까지 하면 상태 목록에는 남지 않는다. 비교 못 하면 None."""
    import subprocess
    if old == new:
        return [] if old is not None else None
    if old is None or not new:
        return None
    try:                                     # 커밋이 없던 저장소의 첫 커밋 = 그 안의 파일 전부
        r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", old, new] if old else ["git", "ls-tree", "-r", "--full-tree", "--name-only", "-z", new], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return [x for x in r.stdout.split("\0") if x] if r.returncode == 0 else None


def _file_marks(cwd: str, files: List[str]) -> Dict[str, Optional[str]]:
    """파일마다 내용 지문 (없음 = "" · 못 읽음 = None · 큰 파일은 크기와 수정 시각) — 시작 전에 이미 고쳐져 있던 파일을 작업이 또 고쳤는지 가린다."""
    if not files:
        return {}
    import hashlib
    import subprocess
    try:                                     # git 은 저장소 최상위 기준 경로를 준다 (cwd 가 하위 폴더일 수 있음)
        up = subprocess.run(["git", "rev-parse", "--show-cdup"], cwd=cwd, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        up = ""
    marks = {}
    for f in files:
        p = Path(cwd) / up / f
        if f.endswith("/") or p.is_dir():    # 중첩 저장소·서브모듈은 폴더 이름 하나로만 나온다 → 그 안의 HEAD 와 상태로 비교
            try:
                r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(p), capture_output=True, timeout=60)
                s = subprocess.run(["git", "status", "--porcelain", "-z", "-uall"], cwd=str(p), capture_output=True, timeout=60)
                marks[f] = hashlib.sha1(r.stdout + s.stdout).hexdigest() if s.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                marks[f] = None
            continue
        try:
            st = p.stat()
            marks[f] = hashlib.sha1(p.read_bytes()).hexdigest() if st.st_size <= 5_000_000 else f"{st.st_size}:{st.st_mtime_ns}"
        except FileNotFoundError:
            marks[f] = ""
        except OSError:
            marks[f] = None
    return marks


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


# ── 12-29 R375 945b2878 (7ef56c5b 에서 이관): 같은 goal 을 앞 실행이 아직 돌리는데 다시 재개하면 같은 작업이 두 번 돌았다 ──
# | 만드는 시점 | 정상 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 |
# | 기록을 읽기 전 OS 잠금(state/dag-goal-<id>.lock · 0바이트) | 해제 · 파일은 남김 | finally 에서 해제 | OS 가 해제 | 잡히면 진행 · 남이 쥐고 있으면 시작 0 |
# 파일을 지우지 않는 이유: 지우는 순간 다른 실행이 열면 Windows 가 거부해 «확인 못 함» 이 된다 (2개 프로세스 반복 약 3,200회 중 440~473회 실측 · 안 지우면 0).
# 강제 종료된 실행의 하위 AI 프로세스: 재개 명령(CLI)은 Windows 작업 객체로 함께 끝낸다(proc_lock.kill_tree_on_exit). 다른 OS 는 남을 수 있다.
def _goal_lock(goal_id: int):
    import proc_lock as _pl
    path = Path(DB).parent / f"dag-goal-{int(goal_id)}.lock"
    return _pl.lock_state(path)


def _goal_unlock(fd) -> None:
    import proc_lock as _pl
    _pl.release(fd)


class PriorUnreadable(Exception):
    """직전 실행 기록을 읽지 못함 — «기록 없음» 으로 보면 끝난 작업을 다시 돌린다 (DB 를 25초 잠근 채 재개해 재현)."""


# 실행마다의 기준 폴더 (작업 cwd 가 없을 때 git 색인·compose 파일을 찾는 곳). 모듈 변수 하나로 두면 끝난 실행의 값이 남거나(12-28 필수 Windows CI 실패),
# 겹쳐 도는 다른 실행의 값을 지운다 → 실행 문맥마다 따로 두고, 정상·예외 어느 쪽으로 끝나도 되돌린다.
_DAG_CTX: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("dag_cwd", default=None)


def _base_cwd() -> str:
    return str(_DAG_CTX.get() or _DAG_CWD or os.getcwd())


def _with_base_cwd(fn):
    @functools.wraps(fn)
    def run(tasks, cwd, *a, **kw):
        tok = _DAG_CTX.set(cwd)
        try:
            return fn(tasks, cwd, *a, **kw)
        finally:
            _DAG_CTX.reset(tok)
    return run


def _goal_busy(tasks: List[Dict[str, Any]], goal_id: int, state: str) -> Dict[str, Any]:
    """작업을 하나도 시작하지 않은 결과 — 기록도 하지 않는다 (진행 중인 실행의 기록을 덮지 않게)."""
    why = {"busy": f"같은 목표(goal {goal_id})를 다른 실행이 진행 중 — 중복 실행하지 않음 · 끝난 뒤 다시 재개",
           "unreadable": f"목표(goal {goal_id})의 직전 실행 기록을 읽지 못함 — 끝난 작업을 다시 돌리지 않게 시작하지 않음 · 잠시 뒤 다시 재개",
           }.get(state, f"목표(goal {goal_id})의 실행 잠금을 확인하지 못함 — 중복 실행을 피해 시작하지 않음")
    results = {t["id"]: {"status": "skipped", "deferred": True, "reason": why} for t in tasks}
    return {"busy": True, "lock_state": state, "reason": why, "layers": [], "waves": [], "results": results, "changed_files": [], "changed_files_known": True, "memory_admission": [],
            "upper_control": [], "wave_states": [], "review_pending": [], "resumed": [], "unclaimed_changes": [], "spawned": [],
            "metrics": _metrics(results, [], 0.0)}


@_with_base_cwd
def run_dag(tasks: List[Dict[str, Any]], cwd: str, max_parallel: Optional[int] = None,
            dispatch=None, goal_id: Optional[int] = None, max_dynamic: int = 3,
            upper_check=None, task_check=None, review_check=None,
            prior_results: Optional[Dict[str, Dict[str, Any]]] = None, _goal_held: bool = False) -> Dict[str, Any]:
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
    다시 판정(승인 이벤트 → 후속 진행 · 반려 → 후속 skip · 여전히 없음 = 대기 유지) · skipped(deferred · 상위 멈춤·메모리 보류)는 다시 실행.
    R375 7ef56c5b (3d2a1090 반례): goal_id 가 있으면 작업마다 시작 때 running, 끝나는 즉시 결과를 기록 — 맨 끝에 한 번만 적어 실행 중
    강제 종료되면 끝난 작업까지 다시 돌던 것. running 으로 남은 작업 = 결과 미확인(unconfirmed) → 그것만 다시 실행.
    | 만드는 시점 | 정상 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 |
    | 실행 전 전체 작업을 «시작 전» 으로 | 결과로 교체 | 실패하면 중간 기록을 하지 않음(맨 끝에만) | «시작 전» 남음 | 다시 실행 |
    | 시작 직전 running | 결과로 교체 | failed 로 교체 | running 남음 | 결과 미확인 = 다시 실행 |
    | 종료 직후 결과(검토 필요 = review pending · 후속 생성 = followups 원문 포함) | 맨 끝 전체 기록 | 기록 실패는 record_errors · 실행은 계속 | 그대로 남음 | 이어받음 · 검토 재판정 · 후속 복원 |"""
    sys.path.insert(0, str(LIB))
    if goal_id and not _goal_held:        # goal 이 있는 실행은 한 번에 하나 (945b2878) · 다른 실행이 돌면 시작 0
        state, fd = _goal_lock(goal_id)
        if fd is None:
            return _goal_busy(tasks, goal_id, state)
        try:
            return run_dag(tasks, cwd, max_parallel=max_parallel, dispatch=dispatch, goal_id=goal_id, max_dynamic=max_dynamic,
                           upper_check=upper_check, task_check=task_check, review_check=review_check,
                           prior_results=prior_results, _goal_held=True)
        finally:
            _goal_unlock(fd)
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

    import uuid as _uuid
    # a9a4cd89: 오래 기다리면 뒤에 온 작업보다 먼저 · 같은 goal 은 같은 이름 → 이번에 못 들어가 보류돼도 다시 올 때 기다린 시각을 잇는다
    wait_id = f"run_dag:goal:{int(goal_id)}" if goal_id else f"run_dag:{os.getpid()}:{_uuid.uuid4().hex[:12]}"

    def admit_wave(want: int):
        t_start = time.monotonic()
        delay = 2.0
        while True:
            want_n = want if cap_parallel is None else min(want, max(0, int(cap_parallel)))
            adm = _sbp.reserve_memory(want_n, owner=f"run_dag:{goal_id}", wait_id=wait_id)
            n = int(adm.get("max_parallel") or 0)
            mem_log.append({"level": adm.get("level"), "start": n, "reserved": adm.get("reserved"),
                            "others_gb": adm.get("reserved_gb_others")})
            if n > 0 or time.monotonic() - t_start >= mem_wait:
                if n <= 0:
                    _sbp.cancel_wait(wait_id, keep_since=bool(goal_id))
                return n, list(adm.get("granted") or [])
            time.sleep(min(delay, max(0.0, mem_wait - (time.monotonic() - t_start))))
            delay = min(delay * 2, 30.0)
    if dispatch is None:
        import real_repair_chain as _rc
        dispatch = _rc.dispatch_agent
    agents = load_agents()
    by_id = {t["id"]: t for t in tasks}
    results: Dict[str, Dict[str, Any]] = {}
    # R375 12-08: 같은 ID 가 둘이면 앞 작업이 조용히 사라지고 ok 로 보고됐다 → 그 ID 는 실행하지 않고 실패 · 후속만 skip · 독립 작업은 계속
    all_ids = [t["id"] for t in tasks]
    for tid in {i for i in all_ids if all_ids.count(i) > 1}:
        results[tid] = {"status": "failed", "reason": f"duplicate task id: {tid} ({all_ids.count(tid)}건)"}
    before = _changed_files(cwd)
    marks = _file_marks(cwd, before or [])
    head0 = _head_sha(cwd)
    resumed: List[str] = []
    seq_of = {tid: i for i, tid in enumerate(by_id)}
    record_errors: List[str] = []
    note_on = [bool(goal_id)]
    unconfirmed = {k for k, v in (prior_results or {}).items() if isinstance(v, dict) and v.get("unconfirmed")}

    def _note(*pairs) -> None:
        """(작업 id, 결과) 를 한 트랜잭션으로 바로 기록 — 실패해도 실행은 계속 (강제 종료되면 그 작업만 다시 실행됨)."""
        if not note_on[0] or not pairs:
            return
        try:
            _record_nodes(goal_id, [(seq_of.setdefault(i, len(seq_of)), by_id[i], r) for i, r in pairs])
        except Exception as e:  # noqa: BLE001
            record_errors.append(f"{pairs[0][0]}: {type(e).__name__}: {e}"[:200])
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
        kw = ({"role": t.get("role"), "specialties": list(t.get("specialties") or [])}
              if (t.get("role") or t.get("specialties")) else {})    # Q03 W3: 역할 지정 작업만 새 인자 (종전 호출 모양 유지)
        ag = select_agent(t.get("needs") or [], t.get("skills") or [], agents, **kw)
        if not ag:   # 역할·전문 capability 지정 실패는 그 사유 (스레드 안전 — 전역 대신 다시 계산) · 종전 작업은 종전 문구
            return {"status": "failed", "reason": _select(t.get("needs") or [], t.get("skills") or [], agents, **kw)[1]
                    if kw or t.get("skills") else f"no agent with capabilities {t.get('needs')}"}
        # 권한 = 작업에 필요한 능력의 도구만 (Agent 선언 도구와 교집합) · 셸은 작업이 execute 를 요구할 때만
        tools = sorted(set(ag["tools"]) & set().union(*(TOOL_CAPS[n] for n in t.get("needs") or [])))
        dep_out = "\n".join(f"[{d}] {results[d].get('result', '')[-800:]}" for d in t.get("depends_on") or [])
        prompt = t["prompt"] + (f"\n\nResults of tasks you depend on:\n{dep_out}" if dep_out else "")
        if t.get("allow_paths"):
            prompt += f"\n\nYou may modify only: {', '.join(t['allow_paths'])}."
        sel = ag.get("selection")
        con = (ag.get("contracts") or {}).get(sel.get("role") or "") if isinstance(sel, dict) else None
        if con:    # Q03 W3: 계약 있는 역할 선택 = 출력 블록 형식을 지시에 덧붙임 (연결 역할은 .md 본문이 그대로라)
            import role_contract as _rc_mod
            prompt += _rc_mod.contract_prompt(con)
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
        if con and r.get("ok"):    # Q03 W3: 계약 있는 역할만 role-output 검사 (계약 없는 기존 .md 호출은 검사 없음 · 종전 동작)
            chk = _rc_mod.check_output(con, r.get("result") or "", base_dir=cwd, eval_types=con.get("eval_types"),
                                       capture_index=_rc_mod.load_capture_index(
                                           os.environ.get("DESIGN_REVIEW_ROOT") or str(ROOT / ".ai-collab" / "evidence" / "design")))
            out["role"] = con["role"]
            out["contract"] = chk
            if chk["status"] == "violated" and con["eval"].get("enforce", True):
                out["status"] = "failed"
                out["reason"] = "contract: " + "; ".join(chk["errors"][:5])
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
    spawned = 0

    def _spawn(tid: str) -> List[str]:
        """may_spawn 작업의 후속을 새 작업으로 추가 → 추가한 id (결과의 spawned_tasks = 재개 때 그대로 복원할 정의)."""
        nonlocal spawned
        t, r, added = by_id[tid], results[tid], []
        for fu in (r.pop("followups", None) or _followups(r.get("result", ""))):
            if spawned >= max_dynamic:
                r.setdefault("spawn_rejected", []).append("max_dynamic reached")
                break
            nid = f"{tid}.{fu.get('id') or spawned}"
            if nid in by_id or not fu.get("prompt"):
                continue
            nt = {"id": nid, "needs": fu.get("needs") or ["read"], "skills": fu.get("skills") or [],
                  "depends_on": [tid], "prompt": fu["prompt"],
                  "allow_paths": [a for a in fu.get("allow_paths") or [] if a in (t.get("spawn_allow_paths") or [])],
                  "spawned_by": tid}
            if "edit" in nt["needs"] and not nt["allow_paths"]:
                r.setdefault("spawn_rejected", []).append(f"{nid}: edit without permitted paths")
                continue
            # R795 Q05 최소권한: 모델 출력이 부모보다 큰 능력을 요구하면 거부 · edit 는 위 spawn_allow_paths 로 이미 제한
            # 허용 = 부모 needs ∪ read ∪ 부모 spawn_needs(사전 허락) · 알 수 없는 능력은 거부(DAG 전체가 죽지 않게)
            allowed = set(t.get("needs") or []) | {"read", "edit"} | set(t.get("spawn_needs") or [])
            over = sorted(set(nt["needs"]) - (allowed & set(TOOL_CAPS)))
            if over:
                r.setdefault("spawn_rejected", []).append(f"{nid}: 부모 권한 초과 needs {over}")
                continue
            by_id[nid] = nt
            tasks.append(nt)
            spawned += 1
            r.setdefault("spawned", []).append(nid)
            r.setdefault("spawned_tasks", []).append(nt)
            added.append(nid)
        return added

    def _adopt(nid: str) -> None:
        pr = (prior_results or {}).get(nid)
        if isinstance(pr, dict) and pr.get("status") in ("ok", "failed"):
            results[nid] = {**{k: v for k, v in pr.items() if k not in ("started", "ended")}, "resumed": True}
            resumed.append(nid)

    respawned: List[str] = []
    for tid in list(resumed):      # 7ef56c5b: 이어받은 may_spawn 작업의 후속 복원 (그 작업을 다시 돌리지 않으므로 여기서 되살림)
        if results[tid].get("status") != "ok" or not by_id[tid].get("may_spawn"):
            continue
        defs = [d for d in results[tid].get("spawned_tasks") or [] if isinstance(d, dict) and d.get("id") and d["id"] not in by_id]
        if not results[tid].get("spawned_tasks"):
            if results[tid].get("followups"):          # 후속을 만들기 전에 끊김
                for nid in _spawn(tid):
                    _adopt(nid)
                respawned.append(tid)
            continue
        for nt in defs:
            by_id[nt["id"]] = nt
            tasks.append(nt)
            spawned += 1
            _adopt(nt["id"])
    pending = {t["id"]: t for t in tasks if t["id"] not in results}
    # 감독기(supervisor._all_tasks_verified)는 «기록된 작업이 모두 completed» 면 목표 달성으로 본다 → 끝난 것만 먼저 적으면 아직 시작 안 한
    #   작업을 모른 채 달성으로 오판한다 → 전체를 먼저 등록하고, 그 등록이 실패하면 중간 기록을 하지 않는다 (맨 끝 기록만 = 종전 동작)
    #   후속을 다시 만든 부모도 같은 트랜잭션에 적는다 (빠지면 두 번째 끊김 뒤 끝난 후속이 다시 돈다 · 12-28 설계 검증 결함 1)
    _note(*[(tid, results[tid]) for tid in respawned],
          *[(tid, {"status": "skipped", "deferred": True, "reason": "시작 전", "unconfirmed": tid in unconfirmed}) for tid in pending])
    note_on[0] = note_on[0] and not record_errors
    waves: List[List[str]] = []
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
                _note((tid, {"status": "running"}))
                try:
                    r = run_one(tid)
                except Exception as e:
                    _note((tid, {"status": "failed", "reason": f"{type(e).__name__}: {e}"}))
                    raise
                if tid in unconfirmed and r.get("started"):
                    r["rerun_unconfirmed"] = True      # 직전 실행이 기록 전에 끊겨 다시 돌린 작업 (시작 전 취소는 해당 없음)
                snap = dict(r)
                if r.get("status") == "ok" and by_id[tid].get("review_required"):
                    snap["review"] = "pending"         # 검토 판정 전에 끊겨도 승인된 것으로 이어받지 않게
                    snap["status"], snap["finished"] = "running", True      # 판정 전에는 감독기에 completed 로 보이지 않게
                if r.get("status") == "ok" and by_id[tid].get("may_spawn"):
                    snap["followups"] = _followups(r.get("result", ""))
                    if snap["followups"]:
                        snap["status"] = "running"         # 후속을 등록하기 전엔 completed 로 보이지 않게 (목표 달성 오판 방지)
                        snap["finished"] = True
                _note((tid, snap))
                return r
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
                    if results[tid].get("review") in ("approved", "rejected"):
                        fus = _followups(results[tid].get("result", "")) if by_id[tid].get("may_spawn") else []
                        _note((tid, {**results[tid], "followups": fus, "status": "running", "finished": True}
                               if fus and results[tid]["status"] == "ok" else results[tid]))
        finally:                           # executor 생성·submit 실패에도 예약 회수 · 관측 peak (단일 작업 wave 만 · 병렬은 귀속 불명)
            peak_one["v"] = watch.stop()
            left = [held.pop(t) for t in batch if t in held]
            if left:
                _sbp.release_memory(left, observed_gb=peak_one["v"] if len(batch) == 1 else None)
            if grants[len(batch):]:
                _sbp.release_memory(list(grants[len(batch):]))
            mem_log[-1]["peak_tree_gb"] = peak_one["v"]
        for tid in batch:
            if results[tid].get("status") != "ok" or not by_id[tid].get("may_spawn"):
                continue
            added = _spawn(tid)
            pending.update({n: by_id[n] for n in added})
            _note((tid, results[tid]), *[(n, {"status": "skipped", "deferred": True, "reason": "후속 작업 — 시작 전"}) for n in added])
    # 작업별 범위 검사 (병렬 작업이 서로의 파일을 건드렸는지)
    after = _changed_files(cwd)
    #   앞이나 뒤 하나라도 못 봤으면 작업이 바꾼 파일을 알 수 없다 — «변경 없음» 이나 «전부 이 작업이 바꿈» 으로 적지 않는다
    done = _committed_between(cwd, head0, _head_sha(cwd))      # 시작 HEAD 를 못 봤으면(None) 결과도 None = 모름
    unseen = before is None or after is None or done is None
    #   이미 고쳐져 있던 파일은 내용이 달라졌으면 바뀐 것 (목록 차이만 보면 «변경 없음» 이 된다)
    now = {} if unseen else _file_marks(cwd, list(before))
    unseen = unseen or None in now.values() or None in marks.values()      # 읽지 못한 파일은 «안 바뀜» 이 아니다
    #   원래 고쳐져 있던 것을 내용 그대로 커밋만 한 파일은 이 작업이 바꾼 것이 아니다
    changed = [] if unseen else sorted(((set(after) | set(done)) - set(before)) | {f for f in before if now.get(f) != marks.get(f)})
    for tid, t in by_id.items():
        if not unseen and t.get("allow_paths") and results.get(tid, {}).get("status") == "ok":
            results[tid]["files_changed"] = [p for p in changed if p in t["allow_paths"]]
    claimed = {p for t in tasks for p in (t.get("allow_paths") or [])}
    for tid in unconfirmed:        # 이번에도 못 돌린 작업은 «결과 미확인» 을 다음 재개까지 유지
        if (results.get(tid) or {}).get("status") == "skipped":
            results[tid]["unconfirmed"] = True
    metrics = _metrics(results, waves, time.time() - t0)
    metrics["changed_files_known"] = not unseen      # 저장된 실행 기록에서도 «못 봄» 과 «0» 을 가린다
    if goal_id:
        _record_tasks(goal_id, tasks, results)
        _record_run(goal_id, metrics)
    return {"layers": waves, "waves": waves, "results": results, "changed_files": changed, "changed_files_known": not unseen,
            "memory_admission": mem_log[-20:],
            "upper_control": upper_log[-20:],
            "wave_states": state_log[-50:],
            "review_pending": sorted(k for k, v in results.items() if v.get("review") == "pending"),
            "resumed": resumed,
            **({"unconfirmed_rerun": sorted(k for k in unconfirmed if (results.get(k) or {}).get("rerun_unconfirmed"))} if unconfirmed else {}),
            **({"record_errors": record_errors[:20]} if record_errors else {}),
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
_DB_RX = re.compile(r"(?<![\w./\\:-])[\w./\\:-]+\.(?:db|sqlite3?)\b", re.I)   # 127차 결함2: 시작을 낱말 첫머리로 고정 (같은 결과 · 공백 없는 긴 반복도 선형)
_DB_WRITE_RX = re.compile(r"\b(?:insert|update|delete|drop|alter|create\s+table|replace\s+into|vacuum|migrat\w*)\b|쓰기|수정|삭제|기록", re.I)
# 12-21 a4ca50f0 잔여: 계정·환경 변수·worktree·git 색인 (실행되는 명령 모양만 · 낱말 하나로 잡지 않음)
_ACCT_W_RX = re.compile(r"\b(gh|az|aws|gcloud|npm|docker)\s+(?:auth\s+(?:login|logout|switch|refresh)|login|logout|configure|config\s+set)\b", re.I)
_ACCT_R_RX = re.compile(r"(?:^|[;&|(\s])(gh|az|aws|gcloud)\s+(?!auth\b|login\b|logout\b|configure\b)[a-z]", re.I)
_GIT_GLOBAL_RX = re.compile(r"\bgit\s+config\s+--(?:global|system)\b", re.I)
_ENV_W_RX = re.compile(r"\bsetx\s+(?:/m\s+)?([A-Za-z_]\w*)|\[Environment\]::SetEnvironmentVariable\(\s*['\"]([A-Za-z_]\w*)['\"]\s*,[^)]*['\"](?:User|Machine)['\"]", re.I)
_WORKTREE_RX = re.compile(r"\bgit\s+worktree\s+(?:add|remove|move)\s+(?:-{1,2}\S+\s+)*([^\s;&|]+)", re.I)
# 12-23 a4ca50f0 잔여(오판 정정): git 전역 옵션(-C·-c·--git-dir 등)을 묶어 잡고 · 앞선 cd·동적 경로는 아래 _git_where 가 판정
_GIT_TOK = r"(?:\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
_GIT_INDEX_W_RX = re.compile(r"\bgit((?:\s+-{1,2}[A-Za-z][\w.-]*(?:=" + _GIT_TOK + r")?(?:\s+(?!-)" + _GIT_TOK + r")??){0,16})"
                             r"\s+(?:add|commit|checkout|switch|merge|rebase|stash(?!\s+(?:list|show)\b)|reset|restore|cherry-pick|pull)(?![\w-])", re.I)
# 125차 C: git 전역 옵션 반복을 상한 없이 잡아 «git -C » 수천 개 한 줄이 제곱 시간(3000개 7초) → 16개까지 (실제 명령은 몇 개)
# 124차 결함8: 끝 \b 가 - 앞에서도 성립해 merge-base·commit-tree·checkout-index(읽기·보조 명령)를 색인 쓰기로 봤다 · stash list/show 는 읽기
_GIT_C_RX = re.compile(r"(?:^|\s)-C\s+(" + _GIT_TOK + r")")                     # -C 만 (대문자 · -c 는 설정 값)
_GIT_DIR_OPT_RX = re.compile(r"(?:^|\s)--(?:git-dir|work-tree)\b", re.I)
_GIT_ENV_RX = re.compile(r"\bGIT_(?:DIR|WORK_TREE|INDEX_FILE)\s*=")
_CD_RX = re.compile(r"(?:^|[;&|({\n])\s*(?:cd|pushd|chdir|Set-Location|sl)\b(?![-.\w])"
                    r"(?:[ \t]+(?:/d[ \t]+|--[ \t]+|-(?:Path|LiteralPath)[ \t]+)?(\"[^\"]*\"|'[^']*'|[^\s;&|)]+))?", re.I | re.M)
_CD_BACK_RX = re.compile(r"(?:^|[;&|({\n])\s*(?:popd|Pop-Location)\b", re.I | re.M)
# 12-27 r1148 보완 a4ca50f0: 셸 문자열 안의 cd(bash -c 'cd X && git add') = 범위를 글자로 확정 못 함 → UNKNOWN ·
#   git 바로 앞 env -C X / --chdir=X = 그 폴더 (env 의 VAR=값 사이 허용)
_QUOTED_CD_RX = re.compile(r"[\"']\s*(?:cd|pushd|chdir|Set-Location|sl)\b(?![-.\w])", re.I)
_ENV_CHDIR_RX = re.compile(r"\benv((?:\s+(?:-[A-Za-z]+|--[\w-]+(?:=" + _GIT_TOK + r")?|[A-Za-z_]\w*=" + _GIT_TOK + r"|" + _GIT_TOK + r"))*?)\s*$", re.I)
_ENV_C_OPT_RX = re.compile(r"(?:^|\s)(?:-C\s+|--chdir(?:=|\s+))(" + _GIT_TOK + r")")
GIT_INDEX_UNKNOWN = "?"          # 대상 저장소를 실행 전에는 확정 못 함 → 모든 git 색인과 충돌 가능으로 취급 (보수 = 직렬)
# 12-22 b14ada78: 서버형 DB(MySQL·MariaDB·PostgreSQL) · 서비스 재시작 (실행 명령·접속 문자열 모양만)
_SVC_RX = re.compile(r"\b(?:net\s+(?:stop|start)|sc(?:\.exe)?\s+(?:stop|start)|systemctl\s+(?:stop|start|restart|reload)|service\s+(\S+)\s+(?:stop|start|restart)|(?:Restart|Stop|Start)-Service\s+(?:-Name\s+)?)\s*(?(1)|([\"']?[\w.@-]+[\"']?))", re.I)
_SRV_DB_URL_RX = re.compile(r"\b(?:jdbc:)?(mysql|mariadb|postgres(?:ql)?)://(?:[^@/\s]+@)?([\w.\-\[\]:$%{}]+?)(?::\d{2,5})?/([\w$%{}-]+)", re.I)   # 135차 A1: $H·/$DB·${DB} 도 읽어 불명(@?)으로
_SRV_KIND = {"mysql": "mysql", "mariadb": "mysql", "postgres": "postgres", "postgresql": "postgres", "psql": "postgres"}


def _fold(s: str) -> str:
    return s.replace("\u0130", "i").casefold().replace("\u0131", "i")


def _srv_kind(name: str) -> str:
    """정규식(re.I)이 받아들인 이름 → 종류. re.I 는 ſ·ı 도 s·i 로 보지만 lower() 는 그대로 둬 KeyError 로 자원 판정 전체가 죽었다."""
    return _SRV_KIND[_fold(name)]


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0")


# 12-27 사용자 결정 b14ada78 «보완 필요»: 서비스 명령 밖의 서버 중지·재시작 꼴 (docker·compose·프로세스 종료·DB 자체 종료 명령)
# 123차 D6: podman · docker 전역 옵션(-H·--context·--host 값) · 옵션 값(--signal=KILL·-t 10) · $(…) 같은 동적 목록 = 전체(container:*)
_DOCKER_GLOBAL = r"(?:\s+(?:-H|--host|--context|-c|--config|-l|--log-level)(?:=|\s+)\S+|\s+--(?:debug|tls\w*)\b|\s+-D\b)*"
_DOCKER_RX = re.compile(r"\b(?:docker|podman)" + _DOCKER_GLOBAL + r"\s+(?:container\s+)?(restart|stop|kill|rm)\b([^;&|\n]*)", re.I)
_DOCKER_VAL_OPTS = {"-t", "--time", "-s", "--signal", "--timeout"}
# 124차 결함1: 앞 옵션을 정규식 반복(옵션 값 선택)으로 잡아 «compose -a -a … zzz» 에서 지수 역추적 → 정규식은 compose 뒤 줄만 잡고 낱말은 _compose_verb 가 한 번 훑음
_COMPOSE_RX = re.compile(r"\b(?:docker|podman)" + _DOCKER_GLOBAL + r"(?:\s+|-)compose\b([^;&|\n]*)", re.I)
_COMPOSE_VERBS = ("restart", "stop", "down", "kill")
_COMPOSE_VAL_OPTS = {"-t", "--timeout", "--rmi", "-s", "--signal"}       # 124차 결함4: 서비스 이름이 아닌 옵션 값
# 123차 D4: taskkill /IM·/FI "IMAGENAME eq x" · Stop-Process 인자 어디든 -Name a,b · Get-Process x | Stop-Process · pkill·killall
_PKILL_RX = re.compile(r"\b(?:taskkill\b[^;&|\n]*?(?:/IM\s+[\"']?|IMAGENAME\s+eq\s+)([\w.-]+)|(?:pkill|killall)\s+(?:-\w+\s+)*([\w.-]+))", re.I)
_STOPPROC_RX = re.compile(r"\bStop-Process\b([^;&|\n]*)", re.I)
_GETPROC_STOP_RX = re.compile(r"\bGet-Process\s+(?:-Name\s+)?([\w.\-\"', ]{1,200}?)\s*\|\s*Stop-Process\b", re.I)  # 124차 결함3: 이름 목록 길이 상한(제곱 시간 방지)
_DB_SHUTDOWN_RX = re.compile(r"\b(?:(mysqladmin)\b[^;&|\n]*?\bshutdown\b|(pg_ctl)\b[^;&|\n]*?\b(?:stop|restart)\b)", re.I)
_PROC_DB = (("mysqld", "mysql"), ("mariadbd", "mysql"), ("mysql", "mysql"), ("mariadb", "mysql"), ("postgres", "postgres"), ("postmaster", "postgres"))
# 12-27 122차 결함1: 경로가 붙은 실행 파일("C:/…/bin/mysql.exe" · /usr/bin/mysql)도 잡는다 (앞 글자 / \ " ' 허용 · 닫는 따옴표 허용)
# 124차 결함2: 인자를 정규식으로 줄 끝까지 잡으면 같은 줄의 mysql 마다 줄 전체를 다시 훑어 제곱 시간 → 이름까지만 잡고 인자는 _CLI_REST_MAX 글자까지
_CLI_SEG_RX = re.compile(r"(?:^|[\s;&|(/\\\"'])(mysql|mariadb|psql)(?:\.exe)?[\"']?[ \t]+", re.I)
_CLI_REST_MAX = 1000
# 122차 결함2: mysql 의 -p 는 값을 붙여 쓸 때만 암호 (띄우면 다음 낱말 = DB 이름) · psql 의 -p 만 포트 값 · psql -W 는 값 없음
# 124차 결함5: mysql 의 -c(--comments)·-f(--force)·-U(--safe-updates) 는 값 없는 플래그 · --password 는 = 로 붙일 때만 값 → psql 쪽으로
_CLI_ARG_OPTS = {"-u", "-h", "-P", "-e", "-S", "--user", "--host", "--port", "--execute",
                 "--socket", "-D", "-d", "--database", "--dbname"}
_CLI_ARG_OPTS_PG = {"-p", "-v", "--variable", "--set", "-o", "--output", "-L", "--log-file", "-F", "-R", "-T",
                    "-U", "-c", "-f", "--command", "--file", "--username"}
# 123차: 값을 띄어 쓰는 흔한 긴 옵션 (--default-character-set utf8 → utf8 은 DB 아님)
_CLI_ARG_OPTS |= {"--default-character-set", "--ssl-mode", "--ssl-ca", "--ssl-cert", "--ssl-key", "--protocol", "--login-path",
                  "--defaults-file", "--defaults-extra-file", "--init-command", "--connect-timeout", "--tls-version",
                  "--plugin-dir", "--character-sets-dir", "--bind-address", "--max-allowed-packet", "-O", "--set-variable"}


def _compose_verb(words: list) -> Optional[list]:
    """compose 뒤 낱말 → 중지·재시작 동사 뒤 인자 목록 · 그 동사가 아니면 None (compose up 등).
    앞 옵션(--profile x · -f a.yml · --verbose)은 값을 하나 받을 수 있음 — 다음 낱말이 동사·옵션이면 값 없음 (122차 의미 유지 · 정규식 반복 없이 한 번 훑음)."""
    i = 0
    while i < len(words):
        w = words[i]
        if w.startswith("-"):
            nxt = words[i + 1] if i + 1 < len(words) else ""
            i += 2 if ("=" not in w and nxt and not nxt.startswith("-") and nxt.lower() not in _COMPOSE_VERBS) else 1
            continue
        return words[i + 1:] if w.lower() in _COMPOSE_VERBS else None
    return None


_COMPOSE_TOK_RX = re.compile(r"(?:\"[^\"]*\"|'[^']*'|[^\s\"']|[\"'])+")      # 따옴표 안 공백은 한 낱말 (-f "my dir/x.yml")
_COMPOSE_REDIR_RX = re.compile(r"\d*[<>]+[ \t]*\S*")                        # 2>/dev/null 은 서비스 이름 아님
# 기본 파일 이름과 우선순위 · 상위 폴더 탐색 · 같은 폴더 override 합침 = Docker 공식 문서(compose-application-model · envvars#COMPOSE_FILE · merge)
_COMPOSE_NAMES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
_COMPOSE_OVERRIDES = ("compose.override.yaml", "compose.override.yml", "docker-compose.override.yml", "docker-compose.override.yaml")
_COMPOSE_MAX_BYTES = 1_000_000
_COMPOSE_MAX_LOOKUPS = 20      # 한 작업에서 파일로 확인하는 compose 명령 수 상한 · 넘으면 확인 안 함 = UNKNOWN (긴 글에서 제곱 시간 방지)
_IMAGE_DB = (("percona", "mysql"), ("postgis", "postgres"), ("timescale", "postgres"), ("pgvector", "postgres"))
_DB_DATA_HINT_RX = re.compile(r"/var/lib/(?:mysql|postgresql)|(?:^|:)(?:3306|5432)(?:/tcp)?$", re.I)


def _compose_files(words: list, where: Optional[str], base: str, text: str) -> Optional[List[str]]:
    """compose 명령이 읽을 파일 목록 · 확정 못 하면 None (동적 경로 · COMPOSE_FILE · --project-directory/--env-file · 파일 없음)."""
    if where is None:
        return None
    root = os.path.abspath(os.path.join(base, where) if where else base)
    given, other, i = [], False, 0
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        name, eq, val = w.partition("=")
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if name in ("-f", "--file"):
            given.append(val if eq else nxt)
            i += 1 if eq else 2
            continue
        if w.startswith("-f") and not w.startswith("--"):
            given.append(w[2:])
        other = other or name in ("--project-directory", "--env-file", "--workdir")
        i += 2 if (not eq and nxt and not nxt.startswith("-") and nxt.lower() not in _COMPOSE_VERBS) else 1
    if given:
        paths = [None if g.strip("\"'") == "-" else _static_dir(g) for g in given]
        if any(p is None or p.startswith("//") or "://" in p for p in paths):
            return None
        return [os.path.join(root, p) for p in paths]
    if other or os.environ.get("COMPOSE_FILE") or "COMPOSE_FILE" in text:
        return None
    try:
        with open(os.path.join(root, ".env"), encoding="utf-8", errors="replace") as fh:
            if "COMPOSE_FILE" in fh.read(_COMPOSE_MAX_BYTES):
                return None
    except FileNotFoundError:
        pass
    except OSError:
        return None
    cur = root
    while True:
        main = next((n for n in _COMPOSE_NAMES if os.path.isfile(os.path.join(cur, n))), "")
        if main:
            over = next((n for n in _COMPOSE_OVERRIDES if os.path.isfile(os.path.join(cur, n))), "")
            return [os.path.join(cur, n) for n in (main, over) if n]
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _compose_services(files: Optional[List[str]]) -> Optional[Dict[str, List[dict]]]:
    """서비스 이름 → 파일 순서대로의 정의 목록 · 하나라도 못 읽으면 None (일부만 읽고 단정하지 않음)."""
    if not files:
        return None
    out: Dict[str, List[dict]] = {}
    try:
        import yaml
        for f in files:
            if os.path.getsize(f) > _COMPOSE_MAX_BYTES:
                return None
            with open(f, encoding="utf-8-sig") as fh:
                doc = yaml.safe_load(fh)
            svcs = (doc or {}).get("services") or {}
            for name, d in svcs.items():
                out.setdefault(str(name).lower(), []).append(d if isinstance(d, dict) else {"extends": True})
    except Exception:  # noqa: BLE001 — yaml 없음·문법 오류·모르는 태그·권한·인코딩 = 모두 «확인 못 함»
        return None
    return out


def _compose_db_kind(defs: Optional[List[dict]]) -> Optional[str]:
    """서비스 정의 → 서버형 DB 종류 · DB 아님 '' · 모름 None (정의 없음 · build · extends · 이름이 변수인 이미지 · DB 데이터 폴더/포트만 보임)."""
    if not defs:
        return None
    image = next((str(d["image"]) for d in reversed(defs) if d.get("image")), "").lower()
    kind = _db_server_of(image) or next((k for n, k in _IMAGE_DB if n in image), "")
    if kind:
        return kind
    head = image.split("$", 1)[0]
    if not image or any(d.get("build") or d.get("extends") for d in defs) or ("$" in image and ":" not in head.rsplit("/", 1)[-1]):
        return None
    if re.search(r"db|sql", head.rsplit("/", 1)[-1].split(":", 1)[0]):       # corp/icm-db 처럼 종류를 알 수 없는 DB 이미지
        return None
    for d in defs:
        for key in ("volumes", "ports", "expose"):
            for v in (d.get(key) if isinstance(d.get(key), list) else []):
                v = v.get("target") if isinstance(v, dict) else v
                if isinstance(v, (str, int)) and _DB_DATA_HINT_RX.search(re.sub(r":(?:ro|rw|z)$", "", str(v))):
                    return None
    return ""


def _proc_db_kind(name: str) -> str:
    n = name.lower()
    n = n[:-4] if n.endswith(".exe") else n
    return next((k for p, k in _PROC_DB if n == p), "")


_CLI_PUNCT = ";&|()<>"
_CLI_HOST_DB_OPTS = frozenset({"-h", "--host", "-D", "-d", "--database", "--dbname"})
_CLI_HOST_DB_TAIL = tuple(sorted(_CLI_HOST_DB_OPTS))
# 131차 D4·D5: 종류별 호스트·DB 옵션 (mysql 에 -d 없음 · psql 에 -D 없음) — 앞 명령이 실제로 그 값을 읽었는지 판정에 씀
_CLI_HOST_DB_OPTS_BY_KIND = {"mysql": frozenset({"-h", "--host", "-D", "--database"}),
                             "postgres": frozenset({"-h", "--host", "-d", "--dbname"})}


_CMD_SUBST_RX = re.compile(r"\$\([^()\n]{0,200}\)")
_CLI_UNKNOWN = "@?"     # 값을 실행 전에 확정 못 함 ($(…)·$VAR) → 같은 종류 전부와 충돌 (_res_overlap · 보수 = 과차단)


def _mask_cmd_subst(s: str) -> str:
    """D3: 낱말에 붙은 $(…)(-p$(cat f) · 중첩 세 겹)을 같은 길이 % 로 가림 — 괄호를 명령 끝으로 보면 뒤 -D prod 를 놓침 ·
    길이를 지켜 400자 창 위치 계산이 어긋나지 않음 · 안쪽 mysql 은 바깥 반복이 원문에서 따로 봄."""
    if "$(" not in s:
        return s
    for _ in range(3):
        s, n = _CMD_SUBST_RX.subn(lambda m: "%" * len(m.group(0)), s)
        if not n:
            break
    return s


def _cli_unknown(v: str) -> bool:
    """135차 A1·A2: 낱말 중간 $(app_$ENV · db-$N · icm_${ENV})·백틱·%VAR%·가린 $(…) 도 실행 전 값을 모름 (앞머리 $ 만 보면 가짜 이름으로 확정)."""
    return any(c in v for c in "%$`{")


# 137차: shlex(posix · whitespace_split · punctuation_chars=_CLI_PUNCT · 주석 #) 와 같은 낱말을 내는 정규식 분해기
#   (shlex 는 글자마다 StringIO.read · 위치마다 150µs → 8000회 반복 상한 3초를 부하 때 넘김 · 무작위 20만 건 차등 비교 차이 0)
#   지연 생성: 닫히지 않은 따옴표·끝의 \ 는 그 낱말에 닿을 때 ValueError (shlex 와 같은 시점)
_CLI_LEX_RX = re.compile(r"""[ \t\r\n]+|\#[^\n]*\n?|([""" + re.escape(_CLI_PUNCT) + r"""]+)|((?:[^ \t\r\n#""" + re.escape(_CLI_PUNCT)
                         + r"""'"\\]|'[^']*'|"(?:[^"\\]|\\[\s\S])*"|\\[\s\S])+)""")
_CLI_LEX_PIECE = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\[\s\S])*)"|\\([\s\S])|([^'"\\]+)""")
_CLI_LEX_DQ = re.compile(r"\\([\s\S])")


def _cli_unquote(w: str) -> str:
    if "'" not in w and '"' not in w and "\\" not in w:
        return w
    if w[0] == "'" and w.find("'", 1) == len(w) - 1:             # '…' 하나뿐인 낱말 (12-29 상수 비용)
        return w[1:-1]
    out = []
    for p in _CLI_LEX_PIECE.finditer(w):
        a, b, c, d = p.groups()
        if a is not None:
            out.append(a)
        elif b is not None:
            out.append(_CLI_LEX_DQ.sub(lambda m_: m_.group(1) if m_.group(1) in '"\\' else "\\" + m_.group(1), b))
        else:
            out.append(c if c is not None else d)
    return "".join(out)


def _cli_lex_iter(s: str):
    pos, n = 0, len(s)
    while pos < n:
        m = _CLI_LEX_RX.match(s, pos)
        if not m:
            raise ValueError("No closing quotation")
        pos = m.end()
        if m.group(1):
            yield m.group(1)
        elif m.group(2) is not None:
            if pos < n and s[pos] in "'\"\\":
                raise ValueError("No closing quotation")
            yield _cli_unquote(m.group(2))


def _cli_tokens(rest: str, val_opts: frozenset = frozenset()) -> list:
    """mysql·psql 뒤 인자 낱말 — 따옴표 밖 ; & | ( ) 에서 명령 끝 · < > 리다이렉션 대상은 인자 아님.
    123차 D3: 따옴표 안 ; 는 인자 · 따옴표 밖 ; & | 에서 명령 끝.
    124차 결함6: $(mysql icm)·(mysql icm) 의 닫는 괄호가 낱말에 붙어 DB 를 놓침 → ( ) 도 끝 · 결함7: > out·< dump 는 DB 이름 아님.
    짝 안 맞는 따옴표 = 셸 문자열 끝(bash -c 'mysql … icm') → 오른쪽 따옴표부터 하나씩 잘라 다시 읽음(최대 4번) ·
    그래도 안 되면 따옴표 떼고 낱말로 (124차 결함6: 종전엔 첫 ; 에서 잘라 -e \"select 1; select 2\" 의 1 을 DB 로 봄)."""
    def _lex(s):
        toks, skip, absorbed = [], False, 0
        for t_ in _cli_lex_iter(s):                              # 137차: shlex 대신 같은 결과의 정규식 분해기 (상수 비용 40% 감소)
            if t_ and not t_.strip(_CLI_PUNCT):                  # 전부 구분 문자
                if not t_.strip("<>"):
                    skip = True                                  # 리다이렉션 다음 낱말 = 파일
                    continue
                break
            if skip:
                skip = False
                continue
            if len(toks) >= 64:
                break
            if (not t_.isalnum() or "sql" in t_.casefold() or "db" in t_.casefold()) and _CLI_SEG_RX.search(" " + t_ + " "):   # b31 재게이트: match 는 «/mysql» 꼴을 못 봐 64낱말씩 읽음
                # 126차 C1~C3: DB·호스트 이름 mysql(-D mysql · -h mysql · -u root mysql)을 다음 명령으로 보고 끊어 DB 를 놓침
                #   → 값 받는 옵션 뒤 = 값(계속) · 경로 없는 낱말 = DB 후보로 넣고 끊음(보수 = 과차단) · 경로 꼴 = 다음 명령
                if toks and toks[-1] in val_opts and re.fullmatch(r"[\w.$-]+", t_):
                    toks.append(t_)                              # 127차 결함1: 값은 맨 낱말만 (따옴표 문자열 안 mysql 은 계속 읽지 않음 · 선형 시간)
                    continue
                if toks and toks[-1] in val_opts and absorbed < 4:
                    toks.append(t_)                              # 132차 결함1: -e·--execute 의 따옴표 값 안 mysql 은 값 (뒤 icm·-D real 계속) · 한 번만 (반복 입력 선형)
                    absorbed += 1                                # 133차 결함1: 한 번뿐이면 -e "…mysql…" -e "…mysql…" icm 의 icm 누락 · 4번까지 (반복 입력 선형)
                    continue
                if not re.search(r"[/\\]", t_):
                    toks.append(t_)
                break                                            # 124차 결함2: 다음 mysql·psql 낱말은 바깥 반복이 따로 봄 · 낱말 상한 (선형 시간)
            toks.append(t_)
        return toks

    rest = _mask_cmd_subst(rest)
    try:
        return _lex(rest)
    except ValueError:
        pass
    cut = len(rest)
    for _ in range(4):
        cut = max(rest.rfind("'", 0, cut), rest.rfind('"', 0, cut))
        if cut < 0:
            break
        try:
            return _lex(rest[:cut])
        except ValueError:
            continue
    return [w.strip("\"'") for w in re.split(r"[;&|()]", rest, 1)[0].split()]


def _cli_open_quote(pre: str, _at: list = None) -> str:
    """줄 머리부터 s1 앞까지 셸 따옴표 상태 → 열린 따옴표 문자("·') 또는 "" · 큰따옴표 안 \\" 는 닫지 않음 · 따옴표 밖 \\ 는 다음 글자 건넘 ·
    137차 F3: 따옴표 밖에서 글자 사이에 낀 ' (don't · it's) 는 아포스트로피로 봄 — 종전 홀짝 계산은 echo don't; /usr/bin/mysql icm 의 mysql 을 따옴표 속 폴더로 보고 놓침."""
    q, i, n, o = "", 0, len(pre), -1
    while i < n:
        c = pre[i]
        if q:
            if q == '"' and c == "\\":
                i += 2
                continue
            if c == q:
                q = ""
        elif c == "\\":
            i += 2
            continue
        elif c == '"':
            q, o = c, i
        elif c == "'" and not (0 < i < n - 1 and pre[i - 1].isalnum() and pre[i + 1].isalnum()):
            q, o = c, i
        i += 1
    if _at is not None:
        _at.append(o if q else -1)                              # 144차 D1: 열린 따옴표의 시작 위치 (pre.rfind 는 안쪽 \" 를 가리킴)
    return q


# 142차 A: 앞쪽 따옴표 안 ; & | 는 명령 경계가 아님 (ssh h "a && b" '/usr/bin/mysql icm' 놓침) → 따옴표 내용을 같은 길이로 가린 뒤 판정
# 142차 B: c 결합 플래그는 소문자 짧은 묶음만 (-lc·-xc·-cl·-lic · -Recurse·-Force 같은 긴 옵션 뒤 따옴표 폴더를 명령으로 읽던 과차단)
# 142차 A3: 따옴표 낱말이 명령 조각 첫머리면 실행 파일 (ssh h 'a' ; '/usr/bin/mysql icm')
_CLI_QCMD_RX = re.compile(
    r"(?:^|\s)(?:(?-i:-[a-z]{0,2}c[a-z]{0,2})|/c|/k|-Command)\s*$"
    r"|(?:^|[\s;&|(])(?:(?:eval|iex|Invoke-Expression)\s*|(?:ssh|watch)\s[^;&|\n]*)$"
    r"|(?:^|[;&|(\n])\s*$", re.I)
_CLI_QSPAN_RX = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")


def _mask_quoted(s: str) -> str:
    """닫힌 따옴표 구간을 같은 길이의 x 로 바꾼다 (경계 판정용 · 길이·위치 그대로)."""
    return _CLI_QSPAN_RX.sub(lambda m: "x" * len(m.group(0)), s)


_PG_KV_RX = re.compile(r"(\w+)\s*=\s*('(?:[^'\\]|\\.)*'|(?:[^\s'\\]|\\.)+)")


def _pg_conninfo(s: str):
    """144차 D2~D4: libpq 키=값 연결 문자열 → (host 또는 None, dbname 또는 None, 확정 불가 여부) ·
    작은따옴표 값·역슬래시 이스케이프 풀기 · hostaddr 가 있으면 그 주소 · 소켓 폴더(/…) = localhost ·
    여러 host(a,b)·service= 는 서버 확정 불가 (보수)."""
    kv = {}
    for k, v in _PG_KV_RX.findall(s):
        if v[:1] == "'" and v[-1:] == "'" and len(v) >= 2:
            v = v[1:-1]
        kv[k.lower()] = re.sub(r"\\(.)", r"\1", v)
    host = kv.get("hostaddr") or kv.get("host")
    if host and host.startswith("/"):
        host = "localhost"
    unk = "service" in kv or bool(host and "," in host)
    return host, kv.get("dbname"), unk


def _cli_db_targets(text: str) -> list:
    """mysql·mariadb·psql 명령 → [(종류, host, db)] — -D/--database·--dbname·psql -d 값 또는 첫 위치 인자(DB 이름) ·
    -h/--host 값이 있으면 그 host (없으면 localhost) · 옵션 값(-u root 등)은 DB 이름으로 보지 않음 · DB 를 못 찾으면 빈 목록."""
    out = []
    pos = 0
    text = re.sub(r"[\\`][ \t]*\r?\n", " ", text)           # 123차 D2: 줄 이음(\ · PowerShell `) 은 한 명령
    while True:
        m = _CLI_SEG_RX.search(text, pos)
        if not m:
            break
        pos = m.end(1)
        s1 = m.start(1)
        nx = text[m.end(1):m.end(1) + 5].lower()
        if text[s1 - 1:s1] in ("/", "\\"):                      # 123차 D1: 따옴표 판정은 경로 뒤에서만 (bash -c "mysql …" · don't 뒤 mysql 은 명령)
            pre = text[max(text.rfind("\n", max(0, s1 - 400), s1) + 1, s1 - 400):s1]   # 136차: 줄 머리 찾기도 400자 안만 (줄바꿈 없는 긴 입력에서 매번 앞 전체를 훑던 제곱 시간)   # 124차 결함2: 앞 전체 복사 대신 그 줄만 · 125차 B: 최대 400자 (긴 한 줄 반복도 선형)
            q = next((c for c in "\"'" if pre.count(c) % 2), "")
            _qa = []
            if q != _cli_open_quote(pre, _qa):
                q = ""                                          # 137차 F3·139차 F1: 홀짝 수와 셸 따옴표 상태(낱말 속 ' 는 아포스트로피)가 둘 다 «따옴표 안» 일 때만 폴더로 봄 —
                                                                #   한쪽만이면 모호 → 명령으로 읽음 (보수) · don't 는 홀짝만 · a'b c' · -p'secret' 는 상태 계산만 «안» 이라 둘 다 놓치던 것
            if q and not (nx.startswith(q) or nx.startswith(".exe" + q)) \
                    and not _CLI_QCMD_RX.search(_mask_quoted(pre[:_qa[0] if _qa and _qa[0] >= 0 else pre.rfind(q)])):   # 140차 1·2: -lc·-xc·-ec 결합 플래그 · ssh 원격 명령 문자열도 명령 · 141차: -cl 순서·eval·watch · ssh·watch 는 같은 명령 조각 안일 때만 (뒤 명령의 따옴표 폴더까지 명령으로 읽던 과차단)   # 139차: bash -c '/usr/bin/mysql icm' · cmd /c "…\\mysql.exe -D icm" 의 따옴표는 명령 문자열
                continue                                        # 따옴표 경로 안의 폴더 이름 («…/MySQL Server 8.0/…») · 실행 파일 아님
        # 128차: 같은 명령 조각(줄바꿈·; & | 뒤 아님) 안에 앞선 mysql·psql 이 있을 때만 옵션 값 (watch -d mysql · 앞 줄 -h 는 명령)
        _w0 = max(0, s1 - 400)
        # 12-29: 바로 앞 낱말이 호스트·DB 옵션으로 끝날 때만 앞 400자를 분석 (아래 판정의 필요 조건 · 결과 같음 · 반복 입력 상한 3초에 여유)
        _near = text[_w0:s1] if text[s1 - 1:s1] in (" ", "\t") else ""
        _raw = _mask_cmd_subst(_near) if _near.rstrip().endswith(_CLI_HOST_DB_TAIL) else ""   # D3: $(…) 괄호는 명령 경계 아님 (길이 같음)
        if _raw and _w0 and not re.match(r"[\s;&|()<>`\"'/\\]", text[_w0 - 1]):
            _raw = re.sub(r"^\S*", "", _raw)                    # 132차 결함2: 400자 창이 낱말 중간에서 시작하면 그 조각(Xmysql 의 mysql)을 명령으로 보지 않음
        _seg = re.split(r"[;&|()<>`\n]", _raw)[-1]   # 129차 결함1: _cli_tokens 끊는 문자(_CLI_PUNCT)·백틱과 같은 경계 — $(mysql a) -d mysql b 의 b 누락 방지
        _pw = _seg.split()
        _lm = None
        for _lm in _CLI_SEG_RX.finditer(_seg):
            pass
        # 131차 D1·D2·130차 A: 앞 mysql 이 이 낱말을 «옵션 값» 으로 실제로 읽었을 때만 건너뜀
        #   (짝 없는 따옴표·닫힌 따옴표 뒤·64낱말 상한 넘음·종류에 없는 옵션이면 앞 명령이 못 읽으니 새 명령으로 읽음)
        if _pw and _lm and text[s1 - 1:s1] in (" ", "\t") and _pw[-1] in _CLI_HOST_DB_OPTS:   # 127차 결함3: time -p mysql 등 다른 명령 옵션 뒤는 명령
            _pk = _srv_kind(_lm.group(1))
            _p0 = s1 - len(_seg) + _lm.end()
            _popts = _CLI_ARG_OPTS | (_CLI_ARG_OPTS_PG if _pk == "postgres" else set())
            _pt = _cli_tokens(text[_p0:m.end(1)], frozenset(_popts))   # 132차 결함4: 앞 명령부터 이 낱말까지만 읽음 (줄 끝까지 다시 읽어 상수 10배 · 최대 400자)
            _nm = m.group(1).lower()
            _hd = _CLI_HOST_DB_OPTS_BY_KIND[_pk]
            if len(_pt) >= 2 and _pt[-2] in _hd and _pt[-1].lower() == _nm:
                continue                                        # 126차 C3b: -h mysql · -D mysql 의 mysql 은 옵션 값 (새 명령 아님)
        kind = _srv_kind(m.group(1))
        eol = text.find("\n", m.end(), m.end() + _CLI_REST_MAX)   # 136차: 상한 안에서만 찾음 (줄바꿈 없는 긴 입력에서 매번 뒤 전체를 훑던 제곱 시간) · 124차 결함2: 뒤 전체 복사 대신 그 줄 끝까지 · 상한 _CLI_REST_MAX
        rest = text[m.end():eol if eol >= 0 else m.end() + _CLI_REST_MAX]   # 136차: 줄바꿈이 없으면 뒤 전체를 복사한 뒤 자르던 제곱 시간 (상한까지만 자름)
        opts = _CLI_ARG_OPTS | (_CLI_ARG_OPTS_PG if kind == "postgres" else set())
        toks = _cli_tokens(rest, frozenset(opts))                              # 123차 D3: 따옴표 안 ; 는 인자 · 따옴표 밖 ; & | 에서 명령 끝 · 짝 안 맞는 따옴표 = 셸 문자열 끝(bash -c 'mysql … icm')
        host, dbs, i = "localhost", [], 0
        _hosts, _ci_unk = [], False                             # 144차 D4: -h 와 연결 문자열 host 가 다르면 어느 쪽인지 확정 못 함 (보수)
        while i < len(toks):
            tk = toks[i]
            name, eq, val = tk.partition("=")
            if tk.startswith("--") and eq:
                if kind == "postgres" and name == "--dbname" and "=" in val:
                    toks[i] = val                               # 144차 D2: --dbname=«연결 문자열» → 다음 회차에서 판독
                    continue
                if name in ("--host",):
                    host = val
                    _hosts.append(val)
                elif name in ("--database", "--dbname"):
                    dbs.append(val)
                i += 1
                continue
            if tk in opts:
                val = toks[i + 1] if i + 1 < len(toks) else ""
                if tk in ("-h", "--host"):
                    host = val
                    _hosts.append(val)
                elif kind == "postgres" and tk in ("-d", "--dbname") and "=" in val:
                    i += 1                                      # 144차 D2: psql -d "dbname=… host=…" = 연결 문자열 → 다음 회차에서 판독
                    continue
                elif tk in ("-D", "--database", "--dbname") or (tk == "-d" and kind == "postgres"):
                    dbs.append(val)
                i += 2
                continue
            if len(tk) > 2 and tk[0] == "-" and tk[1] in "hDdupUP" and tk[1] != "-":       # -hHOST · -Dicm · -uroot (붙여 쓰기)
                if tk[1] == "h":
                    host = tk[2:]
                    _hosts.append(tk[2:])
                elif tk[1] in "Dd" and not (tk[1] == "d" and kind != "postgres"):
                    dbs.append(tk[2:])
                i += 1
                continue
            if tk.startswith("-"):
                i += 1
                continue
            if kind == "postgres" and re.match(r"\w+\s*=", tk):   # 143차 6: psql 위치 인자 연결 문자열 «dbname=fin host=h» (libpq 키=값)
                _ch, _cd, _cu = _pg_conninfo(tk)
                if _ch:
                    host = _ch
                    _hosts.append(_ch)
                _ci_unk = _ci_unk or _cu
                if _cd and not re.fullmatch(r"[A-Za-z0-9_$-]+", _cd):
                    _cd = "$?"                                  # 144차 D2: 공백·특수문자 든 DB 이름 = 확정 못 함 (빈 결과로 «충돌 없음» 단정 X)
                dbs.append(_cd if _cd is not None else "$?")    # 144차 D3: 연결 문자열에 dbname 이 없으면 DB 확정 못 함 (보수)
                i += 1
                continue
            dbs.append(tk)                                      # 위치 인자 = DB 이름 후보 (mysql·psql 공통)
            i += 1                                              # 122차 보완: 모르는 옵션 값(--default-character-set utf8)과 구분 못 하므로 후보 전부 (보수 = 과차단)
        h = host.lower().strip("[]")
        h = "localhost" if h in _LOCAL_HOSTS or h == "::1" else h
        _hn = {("localhost" if x.lower().strip("[]") in _LOCAL_HOSTS or x.lower().strip("[]") in ("::1",) or x.startswith("/") else x.lower().strip("[]")) for x in _hosts}
        if _ci_unk or len(_hn) > 1 or _cli_unknown(h):          # 144차 D3·D4: service=·여러 host·-h 와 연결 문자열 host 불일치
            out.append((kind, _CLI_UNKNOWN, ""))               # D3: 호스트를 확정 못 함(-h$(cat h)) → 그 종류 DB 전부와 충돌
            continue
        _cut = eol < 0 and m.end() + _CLI_REST_MAX < len(text)  # 상한에서 잘린 때만 아래 판정에 씀
        _bare = "" if not _cut else re.sub(r"""\\[\s\S]|'[^']*'|"(?:[^"\\]|\\[\s\S])*\"""", "", rest)   # 138차 D2: 따옴표 안 ; | ( ) 는 명령 끝이 아님 · 139차 F2: 역슬래시 이스케이프(\; \| \()도 명령 끝 아님
        if len(toks) >= 64 or (_cut and ("'" in _bare or '"' in _bare or not re.search(r"[;&|()]", _bare))) \
                or "$(" in _mask_cmd_subst(rest):               # 138차 D3: 네 겹 이상 $(…) 는 가리지 못해 ( 에서 명령이 끊김 → 뒤 -D 를 못 읽음
            out.append((kind, _CLI_UNKNOWN, ""))               # 137차 F2: 낱말 64개·1000자 상한에서 명령이 잘림(따옴표 안에서 잘림 포함) → 뒤 -h·-D 를 못 읽고 끝 이름이 잘림(tgt → tg) · 그 종류 전부와 충돌 (보수)
        for db in dict.fromkeys(dbs):
            if db and "://" in db and _SRV_DB_URL_RX.search(db):
                continue                                        # 136차 D1: 위치 인자 접속 URL 은 URL 판독(_SRV_DB_URL_RX)이 host/DB 로 읽음 · 비밀번호 $ 때문에 localhost/@? 를 더 만들던 과차단
            if db and _cli_unknown(db):
                out.append((kind, h, _CLI_UNKNOWN))            # D3: DB 를 확정 못 함(-D $(cat f) · -D $DB) → 그 host DB 전부와 충돌
            elif db and re.fullmatch(r"[A-Za-z0-9_$-]+", db):   # 124차 결함7-a: 한글 낱말(«서버를»·«주세요») 은 DB 이름 아님 (\w 는 한글도 맞음)
                out.append((kind, h, db.lower()))
    return out


def _db_server_of(service: str) -> str:
    """서비스 이름 → 서버형 DB 종류 (MySQL80·mariadb·postgresql-x64-16 등) · 해당 없으면 ''."""
    s = service.lower()
    if "mysql" in s or "mariadb" in s:
        return "mysql"
    if "postgres" in s:
        return "postgres"
    return ""


def _static_dir(p: Optional[str]) -> Optional[str]:
    """명령에 적힌 폴더가 글자 그대로 확정되면 정규화한 경로 · 실행해 봐야 아는 모양(변수·명령 치환·~·-·glob·빈 cd)이면 None.
    Windows 에서 Git Bash 경로 /c/x 는 c:/x 로 · 그 밖의 / 시작 경로는 셸마다 뜻이 달라 None."""
    if p is None:
        return None
    p = p.strip().strip("\"'").replace("\\", "/")
    if not p or p == "-" or p.startswith("~") or re.search(r"[$%`*?!<>]", p):
        return None
    if os.name == "nt":
        m = re.match(r"^/([A-Za-z])(/.*)?$", p)
        if m:
            p = f"{m.group(1)}:{m.group(2) or '/'}"
        elif p.startswith("/") and not p.startswith("//"):
            return None
    return p


def _git_where(text: str, m: "re.Match") -> Optional[str]:
    """R375 a4ca50f0 잔여: 한 git 명령이 어느 폴더 기준으로 도는지 — 앞선 cd/pushd/Set-Location 과 -C 를 순서대로 이어 붙인다.
    '' = 작업 cwd 그대로 · None = 확정 불가(UNKNOWN): 동적 경로 · 빈 cd · popd · cd 뒤 괄호 닫힘(하위 셸 범위 불명) ·
    --git-dir/--work-tree · GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE 지정."""
    opts, pre = m.group(1) or "", text[:m.start()]
    cds = list(_CD_RX.finditer(pre))
    if _GIT_ENV_RX.search(text) or _GIT_DIR_OPT_RX.search(opts):
        return None
    where = _cmd_where(pre, cds, opts)
    return where if where is None else where.lower()


def _cmd_where(pre: str, cds: list, opts: str = "") -> Optional[str]:
    """명령 앞 글(pre)의 cd·env -C 와 git 의 -C(opts)를 이어 붙인 폴더 — git·compose 공용 · 대소문자는 그대로(Linux 파일 찾기)."""
    if cds and (_CD_BACK_RX.search(pre) or ")" in pre[cds[0].end():]):
        return None
    if _QUOTED_CD_RX.search(pre):
        return None
    envc = []
    seg = pre.rsplit("\n", 1)[-1][-400:]                         # 123차 D5: 따옴표 안 ( ; 로 자르지 않음 (_GIT_TOK 가 따옴표 단위)
    me = _ENV_CHDIR_RX.search(seg)
    if me:
        envc = [c.group(1) for c in _ENV_C_OPT_RX.finditer(me.group(1))]
    cur = ""
    for raw in [c.group(1) for c in cds] + envc + [c.group(1) for c in _GIT_C_RX.finditer(opts)]:
        s = _static_dir(raw)
        if s is None:
            return None
        cur = s if (not cur or s.startswith("/") or re.match(r"^[A-Za-z]:", s)) else cur.rstrip("/") + "/" + s
    if re.match(r"^[A-Za-z]:$", cur.rstrip("/")):
        return cur.rstrip("/") + "/"
    return cur.rstrip("/") or cur


def derive_resources(t: Dict[str, Any]) -> Dict[str, str]:
    """R375 a4ca50f0: 작업 정의(prompt·command·args)에서 실제 자원을 동적으로 도출 — 선언이 없어도 충돌 판정에 들어가게.
    · 포트: --port N·port=N·PORT=N·-p N = 그 포트를 띄움(쓰기) · localhost:N 등 = 그 서버 사용(읽기)
    · SQLite 파일(*.db·*.sqlite): 쓰기 SQL·쓰기/수정/삭제/기록 낱말이 있으면 쓰기, 없으면 읽기 (파일 이름 기준 · 대소문자 무시)
    도출은 보조 — 작업이 resources 로 같은 이름을 선언하면 선언이 우선 (_resource_sets)."""
    text = " ".join(str(t.get(k) or "") for k in ("prompt", "command", "args", "cmd"))
    out: Dict[str, str] = {}
    # 12-29: 정규식마다 글 전체를 훑는 비용을 줄임 — 그 정규식이 맞으려면 꼭 있어야 하는 낱말이 없으면 건너뜀 (결과 같음 · 2.4MB 입력의 상한 3초에 여유)
    low = _fold(text)              # re.I 는 ſ·K·ı·İ 도 s·k·i 로 봄 → 같은 기준으로 맞춤

    def _find(rx, *need):
        return rx.finditer(text) if any(w in low for w in need) else ()

    for m in _find(_PORT_USE_RX, "localhost:", "127.0.0.1:", "0.0.0.0:", "[::1]:"):
        out.setdefault(f"port:{int(m.group(1))}", "r")
    for m in _find(_PORT_BIND_RX, "port", "-p"):
        out[f"port:{int(m.group(1))}"] = "w"
    wr = any(True for _ in _find(_DB_WRITE_RX, "insert", "update", "delete", "drop", "alter", "create", "replace", "vacuum", "migrat",
                                  "쓰기", "수정", "삭제", "기록"))
    for m in _find(_DB_RX, ".db", ".sqlite"):
        name = m.group(0).replace("\\", "/").rsplit("/", 1)[-1].lower()
        key = f"db:{name}"
        out[key] = "w" if wr or out.get(key) == "w" else "r"
    # 12-21 a4ca50f0 잔여 (계정·환경 변수·worktree 자동 도출 · 실행 명령 모양만):
    #   계정 로그인·전환·설정 = account:<도구> 쓰기 · 같은 도구 일반 사용 = 읽기 · git config --global/--system = account:git 쓰기
    #   setx·[Environment]::SetEnvironmentVariable(User/Machine) = env:<이름> 쓰기 (영구 환경 변수만 · 한 프로세스 안 변수는 충돌 아님)
    #   git worktree add/remove/move <경로> = worktree:<경로> 쓰기 · 같은 저장소 색인을 바꾸는 git 명령 = git:index 쓰기 (index.lock 경쟁)
    for m in _find(_ACCT_R_RX, "gh", "az", "aws", "gcloud"):
        out.setdefault(f"account:{m.group(1).lower()}", "r")
    for m in _find(_ACCT_W_RX, "login", "logout", "auth", "config"):
        out[f"account:{m.group(1).lower()}"] = "w"
    if _GIT_GLOBAL_RX.search(text):
        out["account:git"] = "w"
    for m in _find(_ENV_W_RX, "setx", "setenvironmentvariable"):
        out[f"env:{(m.group(1) or m.group(2)).lower()}"] = "w"
    for m in _find(_WORKTREE_RX, "worktree"):
        out[f"worktree:{m.group(1).strip(chr(34) + chr(39)).replace(chr(92), '/').rstrip('/').lower()}"] = "w"
    # -C <경로>·앞선 cd 가 있으면 그 저장소 색인만 (다른 저장소끼리는 충돌 아님) · 12-23: 확정 못 하면 git:index:? (UNKNOWN)
    #   필드는 줄바꿈으로 이어 붙여 본다 (명령 맨 앞 cd 를 문장 중간 낱말과 구분)
    gtext = "\n".join(str(t.get(k) or "") for k in ("prompt", "command", "args", "cmd"))
    for m in _GIT_INDEX_W_RX.finditer(gtext):
        where = _git_where(gtext, m)
        out["git:index" + (f":{GIT_INDEX_UNKNOWN}" if where is None else f":{where}" if where else "")] = "w"
    # 12-22 b14ada78: 서버형 DB 는 포트·앱이 달라도 같은 host·DB 이름이면 같은 자원 (db:<종류>:<host>/<db> · 접속 포트 무시 = 보수)
    #   그 DB 를 쓰는 작업은 서버(db-server:<종류>)를 읽기로 잡고 · 그 서버 서비스 재시작·중지 = db-server 쓰기 → 긴 시험과 재시작이 같은 wave 에 안 들어감
    for m in _find(_SRV_DB_URL_RX, "://"):
        kind = _srv_kind(m.group(1))
        host = m.group(2).lower().strip("[]")
        host = "localhost" if host in _LOCAL_HOSTS or host == "::1" else host
        _udb = m.group(3).lower()
        key = (f"db:{kind}:{_CLI_UNKNOWN}" if _cli_unknown(host)
               else f"db:{kind}:{host}/" + (_CLI_UNKNOWN if _cli_unknown(_udb) else _udb))   # 135차 A1: URL 의 $H·/$DB 는 가짜 이름 아님
        out[key] = "w" if wr or out.get(key) == "w" else "r"
        out.setdefault(f"db-server:{kind}", "r")
    for kind, host, db in _cli_db_targets(text):              # 12-27: 위치 인자 DB 이름 · -h/--host 값 (종전: -D 만 · 늘 localhost)
        key = f"db:{kind}:{host}" + (f"/{db}" if db else "")    # D3: 호스트 불명 = db:<종류>:@?
        out[key] = "w" if wr or out.get(key) == "w" else "r"
        out.setdefault(f"db-server:{kind}", "r")
    for m in _find(_SVC_RX, "stop", "start", "reload"):
        name = (m.group(1) or m.group(2) or "").strip("\"'").lower()
        if not name:
            continue
        out[f"service:{name}"] = "w"
        kind = _db_server_of(name)
        if kind:
            out[f"db-server:{kind}"] = "w"
    # 12-27 b14ada78 보완: docker 컨테이너·compose 서비스 중지/재시작 · DB 프로세스 강제 종료 · DB 자체 종료 명령 = 그 서버 쓰기
    for m in _find(_DOCKER_RX, "docker", "podman"):
        if m.group(1).lower() == "rm" and not re.search(r"(?:^|\s)(?:-\w*f\w*|--force)\b", m.group(2)):
            continue                                     # rm 은 강제(-f)일 때만 실행 중 컨테이너를 멈춤
        args, skip = m.group(2).split(), False
        for j, c in enumerate(args):
            if skip:
                skip = False
                continue
            if c in _DOCKER_VAL_OPTS:
                skip = True
                continue
            if c.startswith("-"):
                continue
            if "$" in c or "`" in c:                     # $(docker ps -q) 등 = 대상 모름 → 전체
                out["container:*"] = "w"
                out["db-server:mysql"] = out["db-server:postgres"] = "w"
                break
            c = c.strip("\"'()").lower()
            if not c:
                continue
            out[f"container:{c}"] = "w"
            if _db_server_of(c):
                out[f"db-server:{_db_server_of(c)}"] = "w"
    gm = list(_COMPOSE_RX.finditer(gtext))               # cd 는 줄 맨 앞만 인정하므로 폴더는 필드별 글(gtext)에서 판정
    cm = list(_COMPOSE_RX.finditer(text))
    lookups = 0
    for i, m in enumerate(cm):
        words = _COMPOSE_TOK_RX.findall(_COMPOSE_REDIR_RX.sub(" ", m.group(1)))
        verb_args = _compose_verb(words)
        if verb_args is None:
            continue
        svcs, skip = [], False
        for s in verb_args:                              # 124차 결함4: down -t 10 · restart --timeout 30 의 값은 서비스 아님
            if skip:
                skip = False
                continue
            if s in _COMPOSE_VAL_OPTS:
                skip = True
                continue
            s = s.strip("\"'`()").lower()
            if s and not s.startswith("-"):
                svcs.append(s)
        if not svcs:                                     # 서비스 이름 없음 = 전체 (모든 서버형 DB 포함 · 보수)
            out["compose:*"] = "w"
            out["db-server:mysql"] = out["db-server:postgres"] = "w"
        # 12-28 b14ada78 완료 조건: 이름만으로 모르는 서비스는 compose 파일의 image 로 판정 · 확인 못 하면 UNKNOWN(db-server:@?) = 모든 서버형 DB 와 충돌
        defs: Any = False
        for s in svcs:
            out[f"container:{s}"] = "w"
            kind = _db_server_of(s)
            if not kind:
                if defs is False and lookups >= _COMPOSE_MAX_LOOKUPS:
                    defs = None
                if defs is False:
                    lookups += 1
                    pre = gtext[:gm[i].start()] if len(gm) == len(cm) else None
                    where = None if pre is None else _cmd_where(pre, list(_CD_RX.finditer(pre)))
                    defs = _compose_services(_compose_files(words, where, str(t.get("cwd") or _base_cwd()), text))
                kind = _compose_db_kind((defs or {}).get(s))
            if kind != "":
                out[f"db-server:{kind or _CLI_UNKNOWN}"] = "w"
    names = [m.group(1) or m.group(2) or "" for m in _find(_PKILL_RX, "kill")]
    for m in _find(_STOPPROC_RX, "stop-process"):
        a = m.group(1)
        mn = re.search(r"-Name\s+((?:[\"']?[\w.-]+[\"']?\s*,\s*)*[\"']?[\w.-]+[\"']?)", a, re.I)
        if mn:
            names += re.split(r"\s*,\s*", mn.group(1))
        else:
            names += [w for w in a.split() if not w.startswith("-")][:1]
    for m in _find(_GETPROC_STOP_RX, "get-process"):
        names += re.split(r"[\s,]+", m.group(1))
    for n in names:
        kind = _proc_db_kind(n.strip("\"' "))
        if kind:
            out[f"db-server:{kind}"] = "w"
    for m in _find(_DB_SHUTDOWN_RX, "mysqladmin", "pg_ctl"):
        out["db-server:" + ("mysql" if m.group(1) else "postgres")] = "w"
    return out


_DAG_CWD: Optional[str] = None   # run_dag 밖에서 자원을 판정할 때 지정하는 기준 폴더 (실행 중에는 _DAG_CTX 가 우선)


def _git_index_identity(key: str, t: Dict[str, Any]) -> str:
    """R375 a4ca50f0 보완: git:index[:<-C 경로>] 를 실제 색인 정체로 정규화 — 같은 저장소 별칭(-C 없음 · -C . · 상대 · 절대 · 대소문자)이
    다른 이름으로 병렬되던 반례 차단. 기준 = 작업 cwd → run_dag cwd → 현재 폴더 · 위로 올라가며 .git 을 찾아
    폴더면 그 .git(본 저장소 색인) · 파일(연결 worktree)이면 gitdir 줄이 가리키는 폴더(그 worktree 전용 색인).
    .git 을 못 찾으면(없는 경로 = git 자체가 실패) 절대 경로로 정규화 — 같은 경로 별칭은 여전히 같은 이름."""
    where = key[len("git:index"):].lstrip(":")
    if where:      # 12-23 a4ca50f0 잔여: 선언·도출 경로가 동적(변수 등)·UNKNOWN 이면 글자 그대로 잇지 않는다 → 불명 색인
        where = _static_dir(where)
        if where is None:
            return "git:index@" + GIT_INDEX_UNKNOWN
    base = str(t.get("cwd") or _base_cwd())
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


def _res_overlap(xs: set, ys: set) -> bool:
    """자원 이름 집합이 겹치는지 — 이름 정확 일치 + 불명 자원(<종류>@?)은 같은 종류 전부와 겹침 (12-23 a4ca50f0 잔여:
    확정 못 한 대상을 «충돌 없음» 으로 단정하지 않음 · 보수 = 다음 wave 로 직렬)."""
    if xs & ys:
        return True
    for a, b in ((xs, ys), (ys, xs)):
        for k in a:
            p = k[:-len("@" + GIT_INDEX_UNKNOWN)]
            if k.endswith("@" + GIT_INDEX_UNKNOWN) and any(o.startswith(p) and (p[-1:] in (":", "/") or o[len(p):len(p) + 1] in ("", "@", ":")) for o in b):   # 135차 A6: git:index 접두가 git:indexfoo 와 겹치지 않게 경계   # D3: db:mysql:@? · db:mysql:h/@? 도 같은 규칙 (접두 = @? 앞)
                return True
    return False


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
                or _res_overlap(xw, res_w | res_r) or _res_overlap(xr, res_w)):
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
                or _res_overlap(axw, bxw | bxr) or _res_overlap(axr, bxw))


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
    _record_nodes(goal_id, [(seq, t, results.get(t["id"], {})) for seq, t in enumerate(tasks)])


def _record_nodes(goal_id: int, rows: List[tuple]) -> None:
    """[(순서, 작업, 결과)] 를 한 트랜잭션으로 기록 — run_dag 가 작업 시작·종료마다, 그리고 맨 끝에 전체로 부른다."""
    import sqlite3
    status_map = {"ok": "completed", "failed": "failed", "skipped": "skipped", "running": "running"}
    with sqlite3.connect(str(DB)) as c:
        for seq, t, r in rows:
            spec = {"kind": "agent", "dag_node": t["id"], "needs": t.get("needs"), "depends_on": t.get("depends_on"),
                    "agent": r.get("agent"), "agent_session_id": r.get("agent_session_id"),
                    "selection": r.get("selection"), "reason": r.get("reason"),
                    # 873b4541 운영 재개: 검토 상태·보류·결과 꼬리 = 다음 실행 prior_results 정본 (load_prior_results)
                    "review": r.get("review"), "deferred": bool(r.get("deferred")),
                    "result": (r.get("result") or "")[-800:]}
            for k in ("spawned_tasks", "followups", "finished", "unconfirmed"):      # 7ef56c5b: 이어받은 작업의 후속 복원용
                if r.get(k):
                    spec[k] = r[k]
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


_ST_BACK = {"completed": "ok", "failed": "failed", "skipped": "skipped", "pending": "skipped"}   # pending = 감독기가 재시도로 되돌림 → 다시 실행


def _dag_rows(goal_id: int, strict: bool = False) -> Dict[str, Dict[str, Any]]:
    """goal 의 DAG 노드 기록(tasks 표 · _record_tasks 정본) → {node: spec+status} · 표 없음·손상 행은 건너뜀.
    strict = 표가 없는 것 말고 읽기에 실패하면 PriorUnreadable (재개용 · 조회용은 종전대로 빈 값)."""
    import sqlite3
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with sqlite3.connect(str(DB)) as c:
            rows = c.execute("SELECT task_id, task_file, status FROM tasks WHERE task_id LIKE ?",
                             (f"g{int(goal_id)}-dag-%",)).fetchall()
    except sqlite3.Error as e:
        if strict and "no such table" not in str(e):
            raise PriorUnreadable(f"{type(e).__name__}: {e}") from e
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


def load_prior_results(goal_id: int, strict: bool = False) -> Dict[str, Dict[str, Any]]:
    """R375 873b4541 운영 재개: 직전 실행 기록(tasks 표)을 run_dag(prior_results=) 입력으로 복원.
    ok·failed 는 이어받고 skipped(보류) 는 run_dag 가 다시 실행 · 검토 대기는 review=pending 그대로 넘겨 재판정."""
    prior: Dict[str, Dict[str, Any]] = {}
    for node, s in _dag_rows(goal_id, strict).items():
        r = {"status": _ST_BACK.get(s.get("_status"), "failed"), "agent": s.get("agent"),
             "reason": s.get("reason"), "result": s.get("result") or ""}
        if s.get("_status") == "running" and s.get("finished"):      # 끝났지만 후속 등록 전에 끊김 = 이어받음
            r["status"] = "ok"
        elif s.get("_status") == "running":      # 7ef56c5b: 시작만 기록되고 끝이 없음 = 직전 실행이 끊김 → 결과 미확인 · 다시 실행 대상
            prior[node] = {"status": "skipped", "deferred": True, "unconfirmed": True, "reason": "결과 미확인 — 실행 중 끊김"}
            continue
        for k in ("spawned_tasks", "followups"):
            if s.get(k):
                r[k] = s[k]
        if s.get("review"):
            r["review"] = s["review"]
        if s.get("deferred") or s.get("_status") == "pending":
            r["deferred"] = True
        if r["status"] == "skipped" and s.get("unconfirmed"):
            r["unconfirmed"] = True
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
    """goal DAG 4상태 단일 조회: done(ok) · failed(선행 실패로 건너뜀 포함) · review_pending · deferred(보류·재실행 대상).
    시작만 기록된 작업(실행 중이거나 끊김)이 있으면 unconfirmed 로 따로 (없으면 키 없음)."""
    out: Dict[str, List[str]] = {"done": [], "failed": [], "review_pending": [], "deferred": []}
    for node, s in sorted(_dag_rows(goal_id).items()):
        st = _ST_BACK.get(s.get("_status"), "failed")
        if s.get("_status") == "running" and s.get("finished"):
            st = "ok"
        if (s.get("_status") == "running" and not s.get("finished")) or (st == "skipped" and s.get("unconfirmed")):
            out.setdefault("unconfirmed", []).append(node)
        elif st == "ok" and s.get("review") == "pending":
            out["review_pending"].append(node)
        elif st == "ok":
            out["done"].append(node)
        elif st == "skipped" and (s.get("deferred") or s.get("_status") == "pending"):     # 보류(상위 멈춤·메모리·검토 대기) = 재실행 대상
            out["deferred"].append(node)
        else:
            out["failed"].append(node)
    return {"goal_id": int(goal_id), **out}


def resume_dag(goal_id: int, tasks: List[Dict[str, Any]], cwd: str, **kw) -> Dict[str, Any]:
    """운영 재개 진입점: 기록 복원(load_prior_results) + 사람 결정 판정(db_review_check) → run_dag.
    이미 끝난 작업 재실행 0 · 승인된 검토 대기의 후속만 진행 · 결과는 같은 goal 로 다시 기록."""
    kw.setdefault("review_check", db_review_check(goal_id))
    sys.path.insert(0, str(LIB))
    state, fd = _goal_lock(goal_id)        # 기록을 읽기 «전» 에 잡는다 — 읽은 뒤 앞 실행이 끝나면 옛 기록으로 끝난 작업을 다시 돌리게 됨
    if fd is None:
        return _goal_busy(tasks, int(goal_id), state)
    try:
        try:
            prior = load_prior_results(goal_id, strict=True)
        except PriorUnreadable:
            return _goal_busy(tasks, int(goal_id), "unreadable")
        return run_dag(tasks, cwd, goal_id=int(goal_id), prior_results=prior, _goal_held=True, **kw)
    finally:
        _goal_unlock(fd)


def _cli(argv):
    if len(argv) >= 3 and argv[1] == "dag-status":
        print(json.dumps(dag_status(int(argv[2])), ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 4 and argv[1] == "resume":
        tasks = json.loads(Path(argv[3]).read_text(encoding="utf-8"))
        sys.path.insert(0, str(LIB))
        import proc_lock as _pl
        job, err = _pl.kill_tree_on_exit(os.getpid(), breakaway=True)      # 이 명령이 강제 종료되면 하위 AI 도 함께 끝남 — 산 채로 남아 다음 재개와 같은 작업을 겹쳐 하지 않게
        if err:
            print(f"[dag] 하위 프로세스 정리 연결 실패({err}) — 강제 종료하면 하위 AI 가 남을 수 있음", file=sys.stderr)
        out = resume_dag(int(argv[2]), tasks, argv[4] if len(argv) > 4 else str(ROOT))
        # 정상으로 마침 = 작업은 모두 기록됨 → 훅이 분리 실행한 뒷작업까지 끝내지 않게 푼다 (예외로 나가면 풀지 않음 — 하위 AI 가 남아 겹치지 않게)
        if not _pl.release_tree(job):
            print("[dag] 하위 프로세스 정리 연결을 풀지 못함 — 이 명령이 끝나면 분리 실행한 뒷작업도 함께 끝날 수 있음", file=sys.stderr)
        print(json.dumps({k: out[k] for k in ("busy", "reason", "resumed", "review_pending", "metrics") if k in out}, ensure_ascii=False, indent=2))
        return 3 if out.get("busy") else 0        # 3 = 시작하지 않음 (다른 실행 진행 중 · 잠금이나 기록을 확인 못 함 — 이유는 reason) · 나중에 다시 재개
    if len(argv) >= 2 and argv[1] == "list":
        print(json.dumps([{k: a[k] for k in ("name", "capabilities", "model", "file")} for a in load_agents()],
                         ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 2 and argv[1] == "select":
        args, opt = list(argv[2:]), {}
        for flag in ("--role", "--specialties"):     # Q03 W3
            if flag in args:
                i = args.index(flag)
                if i + 1 >= len(args):
                    print(f"{flag} 값 없음")
                    return 2
                opt[flag] = args[i + 1]
                del args[i:i + 2]
        needs = args[0].split(",") if len(args) > 0 and args[0] else []
        skills = args[1].split(",") if len(args) > 1 else []
        spec = [x for x in opt.get("--specialties", "").split(",") if x]
        a = select_agent(needs, skills, load_agents(), role=opt.get("--role"), specialties=spec)
        print(json.dumps({k: a[k] for k in ("name", "capabilities", "tools", "selection")} if a
                         else (None if not opt else {"selected": None, "reason": LAST_SELECT_REASON}),
                         ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 2 and argv[1] == "roles":        # Q03 W3: 역할 카탈로그 + 합계
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        cat = load_role_catalog()
        names = {a["name"] for a in load_agents()}
        from collections import Counter
        print(json.dumps({"roles": cat, "total": len(cat),
                          "by_group": dict(Counter(r["group"] for r in cat)),
                          "by_method": dict(Counter(r["method"] for r in cat)),
                          "selectable_roles": sum(1 for r in cat if r["selectable"]),
                          "declared_only": sum(1 for r in cat if r["method"] == "선언만 · 비활성"),
                          "main": sum(1 for r in cat if r["method"] == "메인"),
                          "selectable_agents": len(names),
                          "manifest_errors": list(MANIFEST_ERRORS)}, ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 3 and argv[1] == "render-md":    # Q03 W3: surface=subagent 역할의 .md 본문 (표준 출력)
        _p, raw, _e = _manifest_raw()
        a = next((x for x in raw if x["name"] == argv[2] and (x.get("contract") or {}).get("surface") == "subagent"
                  and not (x.get("contract") or {}).get("implemented_by")), None)
        if a is None:
            print(f"surface=subagent 역할 선언 없음: {argv[2]}", file=sys.stderr)
            return 2
        sys.stdout.flush()
        sys.stdout.buffer.write(render_md_text(a).encode("utf-8"))   # 바이트 그대로 (콘솔 인코딩·줄바꿈 변환 없음)
        sys.stdout.buffer.flush()
        return 0
    print("usage: agent_registry.py {list|roles|render-md <역할>|select <needs,csv> [skills,csv] [--role R] [--specialties a,b]"
          "|dag-status <goal_id>|resume <goal_id> <tasks.json> [cwd]}")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
