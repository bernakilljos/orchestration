"""tech_discovery.py — 2026-10-26 외부 AI P0 (Universal Technology Discovery · 최소 실행 루프 scaffold).

목표: 수천 기술 하드코딩 X · 프로젝트 받으면 관련 기술 자동 탐색 · 기능 격차 발굴.

최소 종단 간 흐름 (MVP):
  1. Project Discovery   — 소스·README·package 분석 → 도메인 추정
  2. Domain Discovery    — 상위 20 기술 영역 중 매칭
  3. Technology Research — WebSearch (상위 N 쿼리) · 최신 제품·오픈소스 수집
  4. Capability Inventory — 현재 소스 실측 기능 추출
  5. Gap Analysis        — TO-BE 기능 vs AS-IS → 누락 리스트
  6. Innovation          — 조합 아이디어 (경쟁사 복제 X)
  7. Evidence Save       — orca.db + .claude/state/tech-discovery/ 저장

외부 AI 원칙 반영:
- 기술 이름 하드코딩 X · 상위 20 분류만 seed
- Coverage Gate · Innovation Gate · Discovery Gate (future)
- 기존 Supervisor·Unified Runner·CAS·Memory 재사용 (중복 X)
- WebSearch · WebFetch 로 실시간 조사
- Evidence (출처·버전·날짜) 필수

사용:
  python tech_discovery.py analyze <project_path>
  python tech_discovery.py domain-list
  python tech_discovery.py research "<domain>" [--depth N]
  python tech_discovery.py gap <project_path> <domain>
  python tech_discovery.py evidence <topic> --source URL --version X --date YYYY-MM-DD

scaffold 수준:
- 상위 20 도메인 seed (seed only · 자동 확장 설계)
- orca.db.tech_evidence 테이블 신규
- WebSearch 호출은 Claude 가 agent 내 사용 (이 scaffold 는 저장·조회만)
- 다음 단계: Supervisor REPAIR workflow 처럼 DISCOVERY workflow 추가
"""
from __future__ import annotations
import os
import sys
import json
import re
import sqlite3
import time
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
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
STATE_DIR = ROOT / ".claude" / "state" / "tech-discovery"


# 외부 AI 상위 20 도메인 (seed only · 자동 확장)
SEED_DOMAINS = {
    "ai-model":           ["LLM", "SLM", "MoE", "추론최적화", "파인튜닝"],
    "ai-agent":           ["Agentic", "멀티에이전트", "MCP", "A2A", "도구호출"],
    "ai-memory":          ["mem0", "GraphMemory", "계층기억", "검색·망각"],
    "search-rag":         ["VectorDB", "HybridSearch", "GraphRAG", "Re-ranking"],
    "document-ai":        ["OCR", "IDP", "LayoutAnalysis", "표·수식·필기"],
    "multimodal":         ["Vision", "Audio", "Video", "Speech", "TTS"],
    "rpa-automation":     ["녹화", "ComputerUse", "Workflow", "BPM", "스케줄"],
    "backend":            ["API", "마이크로서비스", "메시징", "캐시", "이벤트"],
    "frontend":           ["React", "Vue", "Svelte", "렌더링", "상태관리"],
    "ui-ux":              ["디자인시스템", "접근성", "VisualQA", "반응형"],
    "data-engineering":   ["ETL", "CDC", "Streaming", "Lakehouse"],
    "database":           ["RDBMS", "NoSQL", "GraphDB", "NewSQL"],
    "security":           ["IAM", "OAuth", "ZeroTrust", "Secrets", "SAST", "DAST"],
    "cloud":              ["AWS", "Azure", "GCP", "Serverless", "Edge"],
    "devops":             ["CI/CD", "GitOps", "Docker", "Kubernetes", "IaC"],
    "quality-testing":    ["Unit", "E2E", "PropertyTesting", "Mutation"],
    "observability":      ["Logs", "Metrics", "Trace", "OpenTelemetry", "SRE"],
    "mobile-desktop":     ["iOS", "Android", "Electron", "Tauri", "Windows"],
    "distributed":        ["Queue", "Consensus", "Saga", "EventSourcing"],
    "business-platform":  ["SaaS", "결제", "멀티테넌시", "과금", "라이선스"],
}


def _ensure_schema() -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(DB), timeout=10) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tech_domains (
          domain_id TEXT PRIMARY KEY,
          display_name TEXT,
          seed_capabilities TEXT,
          created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tech_evidence (
          evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
          domain_id TEXT,
          topic TEXT NOT NULL,
          technology TEXT,
          capability TEXT,
          source_url TEXT,
          version TEXT,
          confirmed_at TEXT,
          summary TEXT,
          saved_at INTEGER NOT NULL,
          FOREIGN KEY (domain_id) REFERENCES tech_domains(domain_id)
        );
        CREATE INDEX IF NOT EXISTS idx_evidence_domain ON tech_evidence(domain_id, saved_at DESC);
        CREATE TABLE IF NOT EXISTS tech_gaps (
          gap_id INTEGER PRIMARY KEY AUTOINCREMENT,
          project_path TEXT NOT NULL,
          domain_id TEXT NOT NULL,
          as_is TEXT,
          to_be TEXT,
          gap_description TEXT,
          priority TEXT CHECK(priority IN ('low','medium','high','critical')),
          verified INTEGER DEFAULT 0,
          saved_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gaps_project ON tech_gaps(project_path, priority, saved_at DESC);
        CREATE TABLE IF NOT EXISTS tech_discovery_runs (
          run_id INTEGER PRIMARY KEY AUTOINCREMENT,
          project_path TEXT NOT NULL,
          domains_scanned INTEGER,
          evidence_count INTEGER,
          gaps_found INTEGER,
          innovations_proposed INTEGER,
          coverage_score REAL,
          started_at INTEGER NOT NULL,
          ended_at INTEGER,
          status TEXT CHECK(status IN ('running','completed','failed'))
        );
        """)
        # seed domains 적재 (idempotent)
        now = int(time.time())
        for did, caps in SEED_DOMAINS.items():
            c.execute(
                "INSERT OR IGNORE INTO tech_domains (domain_id, display_name, seed_capabilities, created_at) "
                "VALUES (?, ?, ?, ?)",
                (did, did.replace("-", " ").title(), json.dumps(caps, ensure_ascii=False), now)
            )


def _detect_project_signals(project_path: Path) -> Dict[str, List[str]]:
    """프로젝트 소스에서 도메인 추정 signal 추출.
    (최소 scaffold — package.json·requirements.txt·README 키워드 매칭)"""
    signals = {}
    candidates = [
        ("package.json", "frontend"),
        ("tsconfig.json", "frontend"),
        ("requirements.txt", "backend"),
        ("pyproject.toml", "backend"),
        ("go.mod", "backend"),
        ("Dockerfile", "devops"),
        ("docker-compose.yml", "devops"),
        (".github/workflows", "devops"),
        ("terraform/", "cloud"),
        ("k8s/", "cloud"),
        ("README.md", None),
    ]
    for name, suggested_domain in candidates:
        p = project_path / name
        if p.exists():
            if suggested_domain:
                signals.setdefault(suggested_domain, []).append(name)
            if name == "README.md":
                try:
                    text = p.read_text(encoding="utf-8", errors="ignore").lower()
                    kw_domain = {
                        "ocr": "document-ai", "mem0": "ai-memory", "rag": "search-rag",
                        "llm": "ai-model", "agent": "ai-agent", "mcp": "ai-agent",
                        "react": "frontend", "vue": "frontend", "svelte": "frontend",
                        "postgresql": "database", "mongodb": "database",
                        "oauth": "security", "jwt": "security",
                        "pytest": "quality-testing", "jest": "quality-testing",
                    }
                    for kw, dom in kw_domain.items():
                        if kw in text:
                            signals.setdefault(dom, []).append(f"README:{kw}")
                except Exception:
                    pass
    return signals


# 12-30 4단계 Discovery: 끝나지 않은 실행이 «running» 으로 영영 남던 것 (끝난 시각 없음).
#   분석(analyze·trigger) = 그 자리에서 끝나는 일 → 정상으로 끝나면 completed 로 마감한다.
#   조사(discover) = 분석 뒤 Agent 호출까지가 한 실행 → 시작할 때 표식 파일을 두고, 끝나면(성공·실패·예외) 마감하고 표식을 지운다.
#   강제 종료로 마감하지 못한 조사만 표식이 남는다 → 조사 1회 상한(AGENT_TIMEOUT_SEC)의 두 배가 지나면 다음 실행 때 failed.
#   표식이 없는 옛 «running» 은 무엇이었는지 알 수 없으므로 건드리지 않는다 (근거 없이 실패로 기록하지 않음).
AGENT_TIMEOUT_SEC = 900
RUN_STALE_SEC = AGENT_TIMEOUT_SEC * 2


def _save_json(path: Path, obj) -> None:
    """임시 이름에 다 쓴 뒤 바꿔 끼운다 — 끊겨도 반쪽 결과가 정식 이름으로 남지 않는다."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _marker(run_id: int) -> Path:
    return STATE_DIR / f"discover-{int(run_id)}.running"


def _close_run(run_id: int, status: str = "failed") -> None:
    with sqlite3.connect(str(DB), timeout=10) as c:
        c.execute("UPDATE tech_discovery_runs SET status=?, ended_at=? WHERE run_id=? AND status='running'",
                  (status, int(time.time()), run_id))


def _close_stale_runs() -> int:
    """표식이 남은(끊긴 조사) «running» 중 상한이 지난 것만 failed 로 마감 → 마감한 수."""
    now = int(time.time())
    with sqlite3.connect(str(DB), timeout=10) as c:
        old = [r[0] for r in c.execute("SELECT run_id FROM tech_discovery_runs WHERE status='running' AND started_at < ?",
                                       (now - RUN_STALE_SEC,))]
    n = 0
    for rid in old:
        if _marker(rid).is_file():
            _close_run(rid)
            _marker(rid).unlink(missing_ok=True)
            n += 1
    return n


def analyze_project(project_path: str, keep_open: bool = False) -> Dict[str, Any]:
    """1. Project Discovery → 관련 도메인 자동 추정. keep_open = 조사(run_discovery)가 이어서 쓰는 실행 (마감은 그쪽이 한다)."""
    _ensure_schema()
    pp = Path(project_path).resolve()
    if not pp.exists():
        return {"ok": False, "reason": f"path 없음: {pp}"}

    signals = _detect_project_signals(pp)
    _close_stale_runs()
    now = int(time.time())
    # 행·표식·결과 파일을 한 트랜잭션 안에서 만든다 — 도중에 죽으면 행이 확정되지 않아 표식 없는 «running» 이 남지 않는다
    with sqlite3.connect(str(DB), timeout=10) as c:
        run_id = c.execute(
            "INSERT INTO tech_discovery_runs "
            "(project_path, domains_scanned, evidence_count, gaps_found, innovations_proposed, "
            " started_at, ended_at, status) VALUES (?, ?, 0, 0, 0, ?, ?, ?)",
            (str(pp), len(signals), now, None if keep_open else now, "running" if keep_open else "completed")
        ).lastrowid
        if keep_open:
            _marker(run_id).write_text(str(now), encoding="utf-8")
        else:
            _marker(run_id).unlink(missing_ok=True)      # 확정 전에 죽은 조사가 같은 번호로 남긴 표식
        _save_json(STATE_DIR / f"analyze-{run_id}.json",
                   {"project_path": str(pp), "signals": signals, "run_id": run_id,
                    "ts": datetime.now().isoformat(timespec='seconds')})
    return {"ok": True, "run_id": run_id, "signals": signals, "detected_domains": list(signals.keys()),
            "next": "research <domain> for each detected domain"}


def list_domains() -> List[Dict[str, Any]]:
    _ensure_schema()
    with sqlite3.connect(str(DB), timeout=10) as c:
        rows = c.execute(
            "SELECT domain_id, display_name, seed_capabilities FROM tech_domains ORDER BY domain_id"
        ).fetchall()
    return [{"domain_id": r[0], "display_name": r[1],
             "seed_capabilities": json.loads(r[2]) if r[2] else []} for r in rows]


def save_evidence(domain_id: str, topic: str, technology: str = "", capability: str = "",
                  source_url: str = "", version: str = "", confirmed_at: str = "",
                  summary: str = "") -> int:
    """3. Technology Research 결과 저장 (Claude 가 WebSearch 후 호출)."""
    _ensure_schema()
    now = int(time.time())
    with sqlite3.connect(str(DB), timeout=10) as c:
        cur = c.execute(
            "INSERT INTO tech_evidence "
            "(domain_id, topic, technology, capability, source_url, version, confirmed_at, summary, saved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (domain_id, topic, technology, capability, source_url, version,
             confirmed_at or datetime.now().strftime("%Y-%m-%d"), summary, now)
        )
        return cur.lastrowid or 0


def save_gap(project_path: str, domain_id: str, as_is: str, to_be: str,
             gap_description: str, priority: str = "medium") -> int:
    """5. Gap Analysis 저장."""
    _ensure_schema()
    with sqlite3.connect(str(DB), timeout=10) as c:
        cur = c.execute(
            "INSERT INTO tech_gaps "
            "(project_path, domain_id, as_is, to_be, gap_description, priority, saved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_path, domain_id, as_is, to_be, gap_description, priority, int(time.time()))
        )
        return cur.lastrowid or 0


def trigger_discovery_prompt(project_path: str, max_queries: int = 5) -> Dict[str, Any]:
    """R42 (R4) 2026-10-27 사용자 외부 AI 지시 "WebSearch 실제 연결" fix.

    tech_discovery.py 는 Python · WebSearch tool 직접 호출 불가 (Claude agent 전용).
    대신 Claude agent 가 받아서 수행할 **구조화된 WebSearch 지시 프롬프트** 생성.

    흐름:
        1. analyze_project() 로 도메인 추정
        2. 각 도메인별 WebSearch 쿼리 N개 생성
        3. prompt + queries dict 반환 → Claude agent 가 WebSearch 호출
        4. 결과를 save_evidence() 로 저장

    Returns:
        {
            "project": str,
            "domains": [...],
            "websearch_queries": [{"domain_id": ..., "queries": [...], "max_depth": N}],
            "instruction": "Claude agent: 각 query 에 WebSearch 호출 후 save_evidence 저장",
        }
    """
    analysis = analyze_project(project_path)
    if not analysis.get("ok"):
        return analysis
    queries = []
    for did in analysis["detected_domains"]:
        queries.append({
            "domain_id": did,
            "queries": [
                f"{did} 최신 기술 2026",
                f"{did} 오픈소스 top 10 github",
                f"{did} AS-IS vs TO-BE 비교",
                f"{did} 경쟁 제품 비교 2026",
                f"{did} 신기능 로드맵",
            ][:max_queries],
            "max_depth": 2,
        })
    return {
        "project": str(project_path),
        "domains_detected": len(queries),
        "websearch_queries": queries,
        "instruction": (
            "Claude agent 는 각 query 에 WebSearch tool 을 호출하고 "
            "결과를 tech_discovery.save_evidence() 로 저장. "
            "evidence 저장 후 coverage_audit() 로 gap 측정 · gap 발견율 ≥30% 이면 "
            "supervisor.create_goal(workflow_type='REPAIR') 로 자동 백로그 생성."
        ),
        "next_step": "claude agent -> WebSearch -> save_evidence -> coverage_audit",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Phase 12 (2026-10-30): 실제 조사 실행.
#   AS-IS = 프로젝트 manifest 의존성 + 설치 버전 (기술명 하드코딩 X)
#   조사 = headless Agent (WebSearch/WebFetch) · 근거(URL·확인일) 없는 결과는 저장 거부
#   후보 = gap 마다 tech_candidates(proposed) · approve_candidate 한 것만 goal 큐로
# ─────────────────────────────────────────────────────────────────────────────

def project_inventory(project_path: str) -> List[Dict[str, str]]:
    """requirements*.txt · pyproject [project].dependencies · package.json 에서 의존성 추출 + 설치 버전."""
    import re as _re
    pp = Path(project_path)
    deps: Dict[str, Dict[str, str]] = {}

    def add(name, spec, src):
        name = name.strip().lower()
        if name and name not in deps:
            deps[name] = {"name": name, "declared": spec.strip(), "source": src}
    for req in sorted(pp.glob("requirements*.txt")):
        for line in req.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.split("#")[0].split(";")[0].strip()
            m = _re.match(r"^([A-Za-z0-9_.\-\[\]]+)\s*(.*)$", line)
            if m:
                add(m.group(1).split("[")[0], m.group(2), req.name)
    pj = pp / "package.json"
    if pj.exists():
        try:
            d = json.loads(pj.read_text(encoding="utf-8"))
            for sec in ("dependencies", "devDependencies"):
                for k, v in (d.get(sec) or {}).items():
                    add(k, str(v), f"package.json:{sec}")
        except Exception:
            pass
    try:
        from importlib import metadata as _md
        for d in deps.values():
            try:
                d["installed"] = _md.version(d["name"])
            except Exception:
                d["installed"] = ""
    except Exception:
        pass
    return list(deps.values())


def _ensure_candidate_schema() -> None:
    with sqlite3.connect(str(DB), timeout=10) as c:
        c.execute("CREATE TABLE IF NOT EXISTS tech_candidates ("
                  " candidate_id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, gap_id INTEGER,"
                  " title TEXT NOT NULL, rationale TEXT, evidence_urls TEXT, priority TEXT,"
                  " status TEXT NOT NULL DEFAULT 'proposed', goal_id INTEGER,"
                  " created_at INTEGER NOT NULL, decided_at INTEGER, decided_by TEXT)")


def run_discovery(project_path: str, max_items: int = 5, model: str = "claude-sonnet-5-5",
                  dispatch=None) -> Dict[str, Any]:
    """analyze → inventory → Agent 웹 조사 → 근거 검증 → evidence/gap/candidate 저장."""
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    if dispatch is None:
        import real_repair_chain as _rc
        dispatch = _rc.dispatch_agent
    _ensure_candidate_schema()
    an = analyze_project(project_path, keep_open=True)
    if not an.get("ok"):
        return an
    run_id = an["run_id"]
    try:
        result = _discover(project_path, run_id, an, max_items, model, dispatch)
    except BaseException:            # Agent 호출·결과 처리 어디서 죽든 이 실행을 failed 로 마감하고 그대로 올린다
        try:
            _close_run(run_id)
            _marker(run_id).unlink(missing_ok=True)
        except (sqlite3.Error, OSError):
            pass                     # 마감을 못 했으면 표식을 남긴다 → 상한이 지난 뒤 다음 실행이 failed 로 마감
        raise
    _marker(run_id).unlink(missing_ok=True)
    return result


def _discover(project_path: str, run_id: int, an: Dict[str, Any], max_items: int, model: str, dispatch) -> Dict[str, Any]:
    inv = project_inventory(project_path)
    today = datetime.now().strftime("%Y-%m-%d")
    prompt = (
        f"Today is {today}. You are researching a software project's dependencies.\n"
        f"Detected domains: {an.get('detected_domains')}\n"
        f"Dependency inventory (name, declared constraint, installed version):\n"
        + "\n".join(f"- {d['name']} | {d['declared'] or '-'} | {d.get('installed') or 'not installed'}" for d in inv)
        + f"\n\nPick at most {max_items} dependencies where a newer release, deprecation, security fix or major "
        "capability change is most likely to matter. For each, use WebSearch/WebFetch to confirm from an official "
        "source (project docs, release notes, changelog, PyPI/npm page, security advisory). Do not guess versions.\n"
        "Reply with ONLY one JSON object:\n"
        '{"findings":[{"domain":"...","technology":"<dependency name>","latest_version":"...",'
        '"capability":"<what changed>","constraints":"<breaking changes / requirements>",'
        '"source_url":"https://...","checked_at":"YYYY-MM-DD"}],'
        '"gaps":[{"domain":"...","technology":"...","as_is":"<installed/declared>","to_be":"<target>",'
        '"description":"<why it matters for this project>","priority":"low|medium|high|critical",'
        '"evidence_urls":["<must be source_url values from findings>"]}]}'
    )
    ag = dispatch(prompt, str(ROOT), model, ["WebSearch", "WebFetch"], role="discovery",
                  timeout=AGENT_TIMEOUT_SEC, max_budget_usd=3.0)
    m = __import__("re").search(r"\{.*\}", ag.get("result") or "", __import__("re").S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        data = {}
    saved, rejected, candidates = [], [], []
    urls_ok = set()
    for f in data.get("findings") or []:
        url = (f.get("source_url") or "").strip()
        if not url.startswith(("https://", "http://")) or not f.get("technology"):
            rejected.append({"kind": "finding", "item": f, "reason": "no source_url/technology"})
            continue
        eid = save_evidence(f.get("domain") or "unknown", topic=f"dependency:{f['technology']}",
                            technology=f["technology"], capability=f.get("capability", ""), source_url=url,
                            version=f.get("latest_version", ""), confirmed_at=f.get("checked_at") or today,
                            summary=f.get("constraints", ""))
        urls_ok.add(url)
        saved.append({"evidence_id": eid, "technology": f["technology"], "version": f.get("latest_version"),
                      "source_url": url})
    now = int(time.time())
    for g in data.get("gaps") or []:
        ev = [u for u in g.get("evidence_urls") or [] if u in urls_ok]
        if not ev:
            rejected.append({"kind": "gap", "item": g, "reason": "evidence_urls not in verified findings"})
            continue
        pr = g.get("priority") if g.get("priority") in ("low", "medium", "high", "critical") else "medium"
        gid = save_gap(str(Path(project_path).resolve()), g.get("domain") or "unknown",
                       g.get("as_is", ""), g.get("to_be", ""), g.get("description", ""), pr)
        title = f"{g.get('technology')}: {g.get('as_is')} → {g.get('to_be')}"
        with sqlite3.connect(str(DB), timeout=10) as c:
            cid = c.execute("INSERT INTO tech_candidates (run_id, gap_id, title, rationale, evidence_urls, priority, "
                            "status, created_at) VALUES (?,?,?,?,?,?, 'proposed', ?)",
                            (run_id, gid, title, g.get("description", ""), json.dumps(ev), pr, now)).lastrowid
        candidates.append({"candidate_id": cid, "gap_id": gid, "title": title, "priority": pr})
    result = {"ok": bool(ag.get("ok")) and bool(saved), "run_id": run_id, "inventory_size": len(inv),
              "agent_session_id": ag.get("agent_session_id"), "invocation": ag.get("invocation"),
              "cost_usd": ag.get("cost_usd"), "num_turns": ag.get("num_turns"), "evidence": saved,
              "candidates": candidates, "rejected": rejected, "agent_result_tail": (ag.get("result") or "")[-1500:]}
    _save_json(STATE_DIR / f"discovery-{run_id}.json", result)      # 결과를 남긴 뒤에만 «완료» 로 적는다
    with sqlite3.connect(str(DB), timeout=10) as c:
        c.execute("UPDATE tech_discovery_runs SET evidence_count=?, gaps_found=?, ended_at=?, status=? WHERE run_id=?",
                  (len(saved), len(candidates), int(time.time()), "completed" if ag.get("ok") else "failed", run_id))
    return result


# ── L4 B안 (결정 30798f94 · 12-17): 내부 관측 신호 → 기존 후보 저장소 → ADR → 독립 반증 → 사람 승인 → goal ──
#   새 표·자동 승인 없음. 내부 근거(측정 묶음·판)는 rationale 에 JSON 으로 두고 evidence_urls 에 가짜 URL 을 넣지 않는다.

_SIGNAL_RX = re.compile(r"^\[signal:([0-9a-f]{16})\] ")
_ADR_TODO = "(미작성)"


def register_signals(signals: List[Dict[str, Any]], source: str) -> Dict[str, Any]:
    """탐지 결과를 proposed 후보로 올린다. 같은 묶음(출처·지표·작업·환경·판)은 상태와 무관하게 한 번만 —
    거부된 신호가 매번 되살아나지 않고, 코드 판이 바뀌면 다른 묶음이라 다시 평가된다."""
    import hashlib as _h
    _ensure_candidate_schema()
    added, known, rejected = [], [], []
    c = sqlite3.connect(str(DB), timeout=10, isolation_level=None)
    try:
        c.execute("BEGIN IMMEDIATE")                       # 확인과 등록을 한 잠금 안에서 (동시 등록 중복 방지)
        for s in signals:
            if not s.get("env") or not s.get("version_sha"):
                rejected.append({"signal": s, "reason": "환경·코드 판 미기록 — 같은 조건 비교 아님"})
                continue
            group = [source] + [s.get(k) or "" for k in ("kind", "task_type", "env", "version_sha", "previous_version")]
            key = _h.sha256(json.dumps(group, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
            row = c.execute("SELECT candidate_id, status FROM tech_candidates WHERE title LIKE ?", (f"[signal:{key}] %",)).fetchone()
            if row:
                known.append({"candidate_id": row[0], "status": row[1]})
                continue
            title = f"[signal:{key}] {s.get('kind')} · {s.get('task_type') or '-'} · 중앙값 {s.get('ratio')}배 (후보 — 원인 미확정)"
            cid = c.execute("INSERT INTO tech_candidates (title, rationale, evidence_urls, priority, status, created_at) "
                            "VALUES (?,?,'[]','medium','proposed',?)",
                            (title, json.dumps({"source": source, "signal": s}, ensure_ascii=False, sort_keys=True), int(time.time()))).lastrowid
            added.append({"candidate_id": cid, "title": title})
        c.execute("COMMIT")
    finally:
        c.close()
    return {"added": added, "known": known, "rejected": rejected}


def _adr_path(title: str) -> Optional[Path]:
    m = _SIGNAL_RX.match(title or "")
    return ROOT / "docs" / "adr" / f"signal-{m.group(1)}.md" if m else None


def adr_draft(candidate_id: int) -> Dict[str, Any]:
    """신호 후보의 ADR 틀을 만든다 (architect 틀 + 현행 유지 포함 대안 3개 · 독립 반증 칸). 이미 있으면 덮지 않는다."""
    _ensure_candidate_schema()
    c = sqlite3.connect(str(DB), timeout=10)
    try:
        row = c.execute("SELECT title, rationale FROM tech_candidates WHERE candidate_id=?", (candidate_id,)).fetchone()
    finally:
        c.close()
    p = _adr_path(row[0]) if row else None
    if p is None:
        return {"ok": False, "reason": "신호 후보가 아님" if row else "candidate not found"}
    body = (f"# ADR: {row[0]}\nDate: {datetime.now():%Y-%m-%d}\n\n## Status\nProposed\n\n## Context\n관측(원인 확정 아님): `{row[1]}`\n\n"
            f"## Alternatives\n| 대안 | 장점 | 위험·상충 |\n|---|---|---|\n| 현행 유지 | {_ADR_TODO} | {_ADR_TODO} |\n"
            f"| {_ADR_TODO} | {_ADR_TODO} | {_ADR_TODO} |\n| {_ADR_TODO} | {_ADR_TODO} | {_ADR_TODO} |\n\n"
            f"## Decision\n{_ADR_TODO}\n\n## Rationale\n{_ADR_TODO}\n\n## Consequences\n검증 계약·되돌리기: {_ADR_TODO}\n\n"
            f"## 독립 반증\n- 작성자: {_ADR_TODO}\n- 검토자: {_ADR_TODO}\n- 반례와 결과: {_ADR_TODO}\n")
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(p, "x", encoding="utf-8", newline="\n") as f:
            f.write(body)
    except FileExistsError:
        return {"ok": True, "path": str(p), "created": False}
    return {"ok": True, "path": str(p), "created": True}


def adr_problems(text: str) -> List[str]:
    """승인 전에 채워져 있어야 할 것 — 빠진 항목 목록 (빈 목록 = 통과). 내용의 옳고 그름은 사람·독립 검토 몫."""
    sec = {m.group(1).strip(): m.group(2) for m in re.finditer(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |\Z)", text)}
    out = ["미작성 칸이 남음"] if _ADR_TODO in text else []
    out += [f"{k} 절 없음·빈 칸" for k in ("Context", "Alternatives", "Decision", "Rationale", "Consequences", "독립 반증")
            if not sec.get(k, "").strip()]
    if re.search(r"(?m)(?:^|[|:]|-)[ \t]*\[[^\]\n]+\][ \t]*(?:\||$)", text):      # architect 틀의 [안내 글자] 가 칸에 그대로 (링크 [글](주소) 는 해당 없음)
        out.append("틀의 안내 글자가 그대로 남은 칸이 있음")
    rows = [[x.strip() for x in ln.strip()[1:].removesuffix("|").split("|")] for ln in sec.get("Alternatives", "").splitlines()
            if ln.strip().startswith("|")][2:]
    if any(len(r) < 3 or not all(r) for r in rows):
        out.append("대안 표에 빈 칸이 있음")
    alts = {r[0] for r in rows if r[0]}
    if len(alts) < 3 or "현행 유지" not in alts:
        out.append("대안이 «현행 유지» 를 포함해 3개 이상이어야 함")
    who = {k: (re.search(rf"(?m)^- {k}:[ \t]*(.*)$", sec.get("독립 반증", "")) or [None, ""])[1].strip() for k in ("작성자", "검토자", "반례와 결과")}
    if not all(who.values()):
        out.append("작성자·검토자·반례 기록 필요")
    elif who["작성자"].casefold() == who["검토자"].casefold():
        out.append("작성자와 검토자가 같음 — 독립 반증 아님")
    return out


def approve_candidate(candidate_id: int, approved_by: str) -> Dict[str, Any]:
    """승인된 후보만 goal 큐로 (source_ref=discovery:<id>). 이미 결정된 후보는 재처리 X.
    상태 확인 → goal 생성 → 승인 기록을 한 쓰기 잠금 안에서 한다 (12-17 재현: 동시 승인 8건 = goal 8개 · 중간 종료 = goal 만 남음)."""
    _ensure_candidate_schema()
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import supervisor as _sup
    _sup.ensure_schema()
    c = sqlite3.connect(str(DB), timeout=10, isolation_level=None)
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT title, rationale, evidence_urls, status FROM tech_candidates WHERE candidate_id=?",
                        (candidate_id,)).fetchone()
        if not row:
            return {"ok": False, "reason": "candidate not found"}
        if row[3] != "proposed":
            return {"ok": False, "reason": f"already {row[3]}"}
        evidence, adr = row[2], _adr_path(row[0])
        if adr is not None:                                # 내부 신호 후보만: 설계·독립 반증 없이 goal 이 되지 않는다 (외부 조사 후보는 종전대로)
            import hashlib as _h
            try:
                raw = adr.read_bytes()
                bad = adr_problems(raw.decode("utf-8").replace("\r\n", "\n"))
            except (OSError, UnicodeDecodeError) as e:
                raw, bad = b"", [f"ADR 을 읽을 수 없음 ({type(e).__name__})"]
            if bad:
                return {"ok": False, "reason": "ADR 미완성: " + " · ".join(bad), "adr": str(adr)}
            evidence = f"{adr.relative_to(ROOT).as_posix()} sha256:{_h.sha256(raw).hexdigest()[:16]}"
        gid = _sup.create_goal(f"[discovery] {row[0]} · {row[1][:200]} · evidence: {evidence}", max_retry=1,
                               timeout_h=72, source_ref=f"discovery:{candidate_id}", conn=c)
        c.execute("UPDATE tech_candidates SET status='approved', goal_id=?, decided_at=?, decided_by=? "
                  "WHERE candidate_id=?", (gid, int(time.time()), approved_by, candidate_id))
        c.execute("COMMIT")
    finally:
        c.close()                                          # commit 전이면 전부 되돌아감
    return {"ok": True, "candidate_id": candidate_id, "goal_id": gid}


def coverage_audit(run_id: int) -> Dict[str, Any]:
    """Coverage Gate: 조사가 상위 20 도메인 중 얼마나 포괄? 핵심 영역 누락?"""
    _ensure_schema()
    with sqlite3.connect(str(DB), timeout=10) as c:
        row = c.execute(
            "SELECT project_path, domains_scanned FROM tech_discovery_runs WHERE run_id=?",
            (run_id,)
        ).fetchone()
        if not row:
            return {"ok": False, "reason": "run 없음"}
        project_path, domains_scanned = row
        # 각 도메인별 evidence·gap 개수
        rows = c.execute(
            "SELECT d.domain_id, "
            "COALESCE((SELECT COUNT(*) FROM tech_evidence e WHERE e.domain_id=d.domain_id),0), "
            "COALESCE((SELECT COUNT(*) FROM tech_gaps g WHERE g.domain_id=d.domain_id AND g.project_path=?),0) "
            "FROM tech_domains d",
            (project_path,)
        ).fetchall()
    covered = sum(1 for r in rows if r[1] > 0)
    total = len(rows)
    coverage_pct = (covered / total * 100) if total else 0
    missing = [r[0] for r in rows if r[1] == 0]
    return {
        "ok": True,
        "run_id": run_id,
        "coverage_pct": round(coverage_pct, 1),
        "covered_domains": covered,
        "total_domains": total,
        "missing_domains": missing[:10],
        "gate_pass": coverage_pct >= 30,  # 상위 30% 이상 커버 시 pass (설정 가능)
    }


def summary_report(project_path: str = "") -> Dict[str, Any]:
    _ensure_schema()
    with sqlite3.connect(str(DB), timeout=10) as c:
        where = "WHERE project_path=?" if project_path else ""
        params = (project_path,) if project_path else ()
        runs = c.execute(
            f"SELECT run_id, project_path, status, started_at FROM tech_discovery_runs {where} "
            f"ORDER BY started_at DESC LIMIT 5", params
        ).fetchall()
        evidence_total = c.execute("SELECT COUNT(*) FROM tech_evidence").fetchone()[0]
        gaps_total = c.execute(
            "SELECT COUNT(*) FROM tech_gaps" + (" WHERE project_path=?" if project_path else ""),
            params
        ).fetchone()[0]
    return {
        "recent_runs": [{"run_id": r[0], "project": r[1][:50], "status": r[2],
                         "started": datetime.fromtimestamp(r[3]).isoformat(timespec='seconds')} for r in runs],
        "total_evidence": evidence_total,
        "total_gaps": gaps_total,
    }


# ── R375 71~72차 수직 기능 1: 제품 분류 → 적용 지표 → WBS → dry-run (기존 discovery 확장 · 제품명 하드코딩 X) ──
# 판정 근거 = 대상의 실제 manifest·진입점·파일 구성 (이름·경로로 분기하지 않음) · 쓰기 없음 (dry-run) · 사용자 override 파일 존중.
_WEB_DEPS = ("react", "vue", "svelte", "next", "nuxt", "@angular/core", "vite", "express", "fastapi", "flask", "django",
             "spring-boot-starter-web", "microsoft.aspnetcore")
_DOC_EXT = (".md", ".docx", ".pptx", ".pdf", ".txt", ".rst", ".xlsx")
_CODE_EXT_P = (".py", ".js", ".ts", ".tsx", ".jsx", ".cs", ".java", ".go", ".rs", ".vue", ".kt", ".cpp", ".c")
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "bin", "obj", ".claude", ".ai-collab", "target"}
OVERRIDE_FILE = ".claude/product-profile.json"     # 대상 고유 override (kind·indicators.exclude) — 전파가 덮지 않는 대상 소유 파일


WALK_LIMIT = 4000
READ_LIMIT = 30000


def _is_junction(path: str) -> bool:
    """Windows 폴더 연결(junction)인가 — os.walk 는 symlink 폴더에는 안 들어가지만 junction 은 일반 폴더로 보고 들어간다 (12-17 실측).
    판정 = lstat 의 재분석 태그 (클라우드 동기화 폴더 같은 다른 재분석 지점은 링크가 아님) · 다른 OS·못 읽음 = False."""
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == 0xA0000003      # IO_REPARSE_TAG_MOUNT_POINT
    except OSError:
        return False


def _walk_files(root: Path, limit: Optional[int] = None, stats: Optional[Dict[str, Any]] = None):
    """81차: 이름순 결정적 탐색 · 상한 도달·폴더 읽기 실패를 stats 에 남긴다 (종전 조용히 끊김·OS 나열 순서) · 상한은 호출 시점 WALK_LIMIT."""
    limit = WALK_LIMIT if limit is None else limit
    n = 0
    st = stats if stats is not None else {}
    st.setdefault("truncated", False)
    st.setdefault("walk_errors", 0)
    st.setdefault("links", [])

    def _err(_e):
        st["walk_errors"] += 1
    for dp, dns, fns in os.walk(root, onerror=_err):
        dns[:] = sorted(d for d in dns if d not in _SKIP_DIRS and not d.startswith("."))
        # 12-17 판정 046be70a (df8554c9): 결과만 버리지 않고 들어가기 «전» 에 끊는다 — 대상 밖 폴더를 읽지 않음 · 안 본 곳은 links 에 남김
        for d in [d for d in dns if _is_junction(os.path.join(dp, d))]:
            dns.remove(d)
            st["links"].append(Path(dp, d).relative_to(root).as_posix())
        for f in sorted(fns):
            n += 1
            if n > limit:
                st["truncated"] = True
                return
            yield Path(dp) / f


_MANIFESTS = ("package.json", "pyproject.toml", "pom.xml", "build.gradle", "go.mod", "Cargo.toml")
_WEB_CODE = re.compile(r"(?m)^\s*(?:from|import)\s+(fastapi|flask|aiohttp|django|uvicorn|starlette|http\.server|tornado)\b|"
                       r"@(?:RestController|Controller|RequestMapping|GetMapping)\b|\bapp\.(?:get|post|listen)\(|"
                       r"\[(?:ApiController|HttpGet|Route)\b|createServer\(|express\(\)")


import threading as _threading
_TL = _threading.local()                  # 합의 17·def4400d: 분류가 실제로 읽은 입력 기록 — 호출(스레드)별 (전역이면 동시 분류가 섞임)
READS_LIMIT_MAX = 2_000_000


def _read_head(f: Path, limit: int = READ_LIMIT) -> Optional[str]:
    """81차: 앞부분만 실제로 읽는다 (종전 read_text 전체 뒤 자르기) · 실패 = None. 기록 중이면 읽은 내용의 해시를 남긴다."""
    try:
        with open(f, "r", encoding="utf-8", errors="replace") as fh:
            t = fh.read(limit)
    except OSError:
        t = None
    log = getattr(_TL, "log", None)
    if log is not None:
        import hashlib
        log.append((str(f), limit, hashlib.sha256(t.encode("utf-8", "replace")).hexdigest()[:24] if t is not None else None))
    return t


def _manifest_flags(m: Path, rel: str, ev: List[str], entries: List[str]) -> tuple:
    """manifest 1개 → (web, cli, lib) · 근거는 ev·entries 에 (상대 경로 포함) · 읽기·형식 오류도 근거로 남긴다."""
    web = cli = lib = False
    t = _read_head(m, 2_000_000)
    if t is None:
        ev.append(f"{rel} 읽기 실패")
        return web, cli, lib
    low = t.lower()
    if m.name == "package.json":
        try:
            d = json.loads(t)
        except ValueError:
            d = None
        if not isinstance(d, dict):                      # 81차: 배열·null·숫자 package.json = 형식 오류 (예외 X)
            ev.append(f"{rel} 형식 오류 (객체 아님)")
            return web, cli, lib
        deps = {k.lower() for sec in ("dependencies", "devDependencies") for k in (d.get(sec) if isinstance(d.get(sec), dict) else {})}
        hit = sorted(deps & set(_WEB_DEPS))
        if hit:
            web = True
            ev.append(f"{rel} 웹 의존성: " + ", ".join(hit[:4]))
        if d.get("bin"):
            cli = True
            entries.append(rel + ":bin")
        if d.get("main") or d.get("exports"):
            lib = True
    elif m.name == "pyproject.toml":
        if "[project.scripts]" in t or "[tool.poetry.scripts]" in t:
            cli = True
            entries.append(rel + ":scripts")
        elif "[project]" in t:
            lib = True
    elif m.name.startswith("requirements") or m.name in ("pom.xml", "build.gradle") or m.suffix == ".csproj":
        hit = [w for w in ("fastapi", "flask", "django", "aiohttp", "spring-boot-starter-web", "microsoft.net.sdk.web", "aspnetcore")
               if w in low]
        if hit:
            web = True
            ev.append(f"{rel} 웹 의존성: " + ", ".join(hit))
        elif m.suffix == ".csproj" and "<outputtype>exe</outputtype>" in low:
            cli = True
            entries.append(rel + ":Exe")
        elif m.name in ("pom.xml", "build.gradle") or m.suffix == ".csproj":
            lib = True
    return web, cli, lib


def _declared_modules(pp: Path):
    """82·83차: 루트 배포 manifest 가 «이 제품의 일부» 로 선언한 하위 폴더 패턴 — package.json workspaces · pom.xml <module> ·
    settings.gradle(.kts) include · *.sln 프로젝트 경로. 반환 (패턴 목록, 문제 목록) — 패턴은 glob 그대로(접두 단순화 X · packages/*/web 은
    packages/<한 단계>/web 만) · 읽기 실패·형식 오류는 문제 목록으로 (조용히 «선언 없음» 처리 X)."""
    pats: List[str] = []
    issues: List[str] = []

    def _rd(f: Path, lim: int):
        if not f.is_file():
            return None
        t = _read_head(f, lim)
        if t is None:
            issues.append(f"{f.name} 읽기 실패")
        return t
    t = _rd(pp / "package.json", 2_000_000)
    if t is not None:
        try:
            d = json.loads(t)
        except ValueError:
            d = None
            issues.append("package.json 형식 오류 (workspaces 확인 불가)")
        if isinstance(d, dict):
            ws = d.get("workspaces")
            if isinstance(ws, dict):
                ws = ws.get("packages")
            if ws is not None and not isinstance(ws, list):
                issues.append("package.json workspaces 형식 미지원")
            elif isinstance(ws, list):
                pats += [w.strip().strip("/").removeprefix("./") for w in ws if isinstance(w, str) and w.strip().strip("/")]
    t = _rd(pp / "pom.xml", 2_000_000)
    if t:
        pats += [m.strip().strip("/") for m in re.findall(r"<module>([^<]+)</module>", t)]
    for g in ("settings.gradle", "settings.gradle.kts"):
        t = _rd(pp / g, 500_000)
        if t:
            for inc in re.findall(r"include\s*\(?\s*([^\n)]+)", t):
                pats += [x.strip(" '\":").replace(":", "/") for x in inc.split(",") if x.strip(" '\":")]
    for sln in sorted(pp.glob("*.sln")):
        t = _rd(sln, 2_000_000) or ""
        pats += [x.replace("\\", "/").rsplit("/", 1)[0] for x in re.findall(r'"([^"]+\.(?:cs|vb|fs)proj)"', t) if "/" in x.replace("\\", "/")]
    return sorted({x for x in pats if x}), issues


def _matches_declared(parent: str, pats: List[str]) -> bool:
    """폴더가 선언 패턴과 정확히 맞거나(glob · 경로 단계 수 동일) 선언 폴더 안이면 참."""
    import fnmatch
    parts = parent.split("/")
    for pat in pats:
        pp_ = pat.split("/")
        for k in range(len(pp_), len(parts) + 1):        # parent 자체 또는 parent 의 조상이 패턴과 같은 단계 수로 맞으면
            if k == len(pp_) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(parts[:k], pp_)):
                return True
    return False


def classify_product(project_path: str) -> Dict[str, Any]:
    """대상의 실제 구성으로 제품 형태 판정 — kind ∈ web·cli·library·docs·mixed·unknown · 근거(evidence)·진입점·manifest 함께.
    manifest 는 3단계 하위 폴더까지 (모노레포·백엔드/화면 분리 구성) · 코드의 서버 import·라우트 표기도 웹 근거 ·
    override(.claude/product-profile.json 의 kind)가 있으면 그것을 쓰되 관측과 다르면 conflict 로 남긴다."""
    pp = Path(project_path).resolve()
    if not pp.is_dir():
        return {"ok": False, "reason": f"폴더 없음: {pp}", "kind": "unknown"}
    ev: List[str] = []
    manifests: List[str] = []
    entries: List[str] = []
    web = cli = lib = False
    n_doc = n_code = html_pages = 0
    web_code: List[str] = []
    scripts: List[str] = []
    py_cli: List[str] = []
    walk: Dict[str, Any] = {}
    read_fail = 0
    # 81차: 하위 폴더 manifest 가 그 폴더 자체 라이선스 파일을 가지면 독립 배포 패키지(동봉 도구) — 제품 형태 판정에서 뺀다 (이름 하드코딩 X)
    files = list(_walk_files(pp, stats=walk))           # 82차: 먼저 전부 모은 뒤(상한 안) 동봉 여부를 정하고 분류 — 정렬상 앞선 코드가 먼저 집계되던 것
    declared, decl_issues = _declared_modules(pp)
    bundled: List[str] = []
    product_modules: List[str] = []
    for f in files:
        rel = str(f.relative_to(pp)).replace("\\", "/")
        parent = "/".join(rel.split("/")[:-1])
        if not parent or rel.count("/") > 3 or f.name not in _MANIFESTS or not any(f.parent.glob("LICENSE*")):
            continue
        if _matches_declared(parent, declared):
            product_modules.append(parent)             # 루트 manifest 가 선언한 하위 모듈 = 제품 (LICENSE 가 있어도)
        elif not any(parent.startswith(b + "/") for b in bundled):
            bundled.append(parent)

    def _bundled(rel: str) -> bool:
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            if sub in bundled:
                return True
        return False
    bundled_files = 0
    for f in files:
        rel = str(f.relative_to(pp)).replace("\\", "/")
        depth = rel.count("/")
        ext = f.suffix.lower()
        if _bundled(rel):                               # 83차: 동봉 도구 파일은 판정 집계 전체(코드·문서·html·스크립트·manifest)에서 제외
            bundled_files += 1
            if depth <= 3 and f.name in _MANIFESTS:
                manifests.append(rel + " (동봉 도구 · 판정 제외)")
            continue
        if depth <= 3 and (f.name in _MANIFESTS or f.name.startswith("requirements") and ext == ".txt" or ext == ".csproj"):
            manifests.append(rel)
            w, c_, l_ = _manifest_flags(f, rel, ev, entries)
            web, cli, lib = web or w, cli or c_, lib or l_
        if ext in _DOC_EXT:
            n_doc += 1
        elif ext in _CODE_EXT_P:
            n_code += 1
            if len(web_code) < 5 or len(py_cli) < 8:
                head = _read_head(f)
                if head is None:
                    read_fail += 1
                    head = ""
                if len(web_code) < 5 and _WEB_CODE.search(head):
                    web_code.append(rel)
                if ext == ".py" and "__main__" in head and ("argparse" in head or "sys.argv" in head) and len(py_cli) < 8:
                    py_cli.append(rel)
        elif ext in (".html", ".htm"):
            html_pages += 1
        elif ext in (".bat", ".ps1", ".sh", ".cmd") and depth <= 1:
            scripts.append(rel)
    web_manifest = web                                    # manifest 가 웹 의존성을 선언했나 (코드 근거와 구분)
    if web_code:
        web = True
        ev.append("서버·라우트 코드: " + ", ".join(web_code[:3]))
    if html_pages and n_code and not web:
        web = True
        ev.append(f"화면 html {html_pages}개 + 코드 (정적 화면)")
    # 웹 제품 안의 명령줄 도구(시험·증거·배포 보조)는 제품 형태가 아니다 — 웹 근거가 있으면 manifest 가 선언한 CLI 만 CLI 로 본다
    if py_cli and not web:
        cli = True
        entries += py_cli
        ev.append("명령줄 진입점: " + ", ".join(py_cli[:3]))
    elif py_cli:
        ev.append(f"웹 제품 안 명령줄 도구 {len(py_cli)}개 (형태 판정 제외)")
    if scripts and not cli:
        entries += scripts[:4]
        # 81차: 웹 근거가 코드뿐(manifest 웹 의존성 없음)이고 최상위 실행 스크립트가 여럿이면 명령줄 진입점도 제품 형태 (로컬 화면을 곁들인 CLI 도구)
        if not web or (not web_manifest and len(scripts) >= 2):
            cli = True
            ev.append("실행 스크립트: " + ", ".join(scripts[:3]) + ("" if not web else " (웹 근거가 코드뿐 · 최상위 실행 스크립트 여럿)"))
    kinds = [k for k, on in (("web", web), ("cli", cli)) if on]
    if not kinds and lib:
        kinds = ["library"]
    if kinds:
        kind = kinds[0] if len(kinds) == 1 else "mixed"
    elif n_doc and n_doc >= max(1, n_code) * 3:
        kind = "docs"
        ev.append(f"문서 {n_doc}개 · 코드 {n_code}개")
    else:
        kind = "unknown"
        ev.append(f"판정 근거 부족 (manifest {len(manifests)} · 코드 {n_code} · 문서 {n_doc})")
    scan = {"limit": WALK_LIMIT, "truncated": bool(walk.get("truncated")), "walk_errors": int(walk.get("walk_errors", 0)),
            "read_fail": read_fail, "bundled": bundled, "product_modules": product_modules, "bundled_files": bundled_files,
            "declared_issues": decl_issues, "bundled_basis": ("LICENSE 추정 (배포 관계 명시 없음)" if bundled else "")}
    scan["complete"] = not (scan["truncated"] or scan["walk_errors"] or read_fail or decl_issues)
    if decl_issues:
        ev.append("하위 모듈 선언 확인 불가: " + ", ".join(decl_issues[:3]) + " — 동봉 판정 불확실")
    if product_modules:
        ev.append("루트 manifest 가 선언한 하위 모듈(자체 LICENSE 있어도 제품): " + ", ".join(product_modules[:3]))
    if scan["truncated"] or scan["walk_errors"] or read_fail:
        ev.append(f"탐색 불완전 (상한 {WALK_LIMIT} 도달 {scan['truncated']} · 폴더 오류 {scan['walk_errors']} · 읽기 실패 {read_fail}) — 판정은 본 범위 기준")
    if bundled:
        ev.append("동봉 도구 추정(자체 LICENSE · 루트 선언 없음) 판정 제외: " + ", ".join(bundled[:3]) + f" · 파일 {bundled_files}개")
    out = {"ok": True, "path": str(pp), "kind": kind, "observed_kind": kind, "kinds": kinds, "manifests": sorted(set(manifests))[:20],
           "entrypoints": entries[:8], "files": {"code": n_code, "docs": n_doc, "html": html_pages}, "evidence": ev,
           "ai_workflow": (pp / ".claude").is_dir(), "scan": scan}
    ov = _read_override(pp)
    if ov.get("kind"):
        out["kind"] = ov["kind"]
        out["override"] = {"kind": ov["kind"], "file": OVERRIDE_FILE}
        if ov["kind"] != kind:
            out["conflict"] = f"override {ov['kind']} ≠ 관측 {kind} — override 사용 · 관측 근거 보존"
    return out


CACHE_DIR = STATE_DIR / "classify-cache"


def _classify_fingerprint(pp: Path) -> str:
    """R375 합의 17: 분류 입력 지문 — 탐색 범위(같은 _walk_files·상한) 파일의 상대 경로·크기·수정 시각 + override 내용 + 엔진 소스 해시 + 상한값.
    하나라도 바뀌면 지문이 달라져 다시 분석 (내용만 바뀌고 크기·시각이 같으면 놓칠 수 있음 → 수정 시각 ns 포함). 탐색 오류는 지문에 포함(재사용 X)."""
    import hashlib
    h = hashlib.sha256()
    try:
        h.update(Path(__file__).read_bytes())
    except OSError:
        h.update(b"engine?")
    h.update(f"{WALK_LIMIT}|{READ_LIMIT}".encode())
    st: Dict[str, Any] = {}
    for f in _walk_files(pp, stats=st):
        try:
            s = f.stat()
            h.update(f"{f.relative_to(pp).as_posix()}\0{s.st_size}\0{s.st_mtime_ns}\n".encode("utf-8", "replace"))
        except OSError:
            h.update(f"{f}\0stat-fail\n".encode("utf-8", "replace"))
    h.update(f"T{st.get('truncated')}E{st.get('walk_errors')}".encode())
    h.update(f"AI{(pp / '.claude').is_dir()}".encode())   # 00470769: 분류의 별도 입력(ai_workflow = .claude 존재) — 숨김 폴더라 탐색 밖
    for extra in (pp / OVERRIDE_FILE, *[pp / m for m in _MANIFESTS], *sorted(pp.glob("*.sln")), pp / "settings.gradle", pp / "settings.gradle.kts"):
        try:
            with open(extra, "rb") as fh:                  # 00470769: 상한 있는 읽기 (분류의 manifest 읽기 상한과 같은 2MB)
                h.update(extra.name.encode() + b"=" + fh.read(2_000_000))
        except OSError:
            h.update(extra.name.encode() + b"=-")
    return h.hexdigest()[:32]


_CACHE_KEYS = ("ok", "kind", "observed_kind", "path", "scan", "evidence", "files")


def _reads_still_same(reads, root: Optional[Path] = None) -> bool:
    """캐시 재사용 전·저장 전: 분류가 읽었던 입력을 같은 상한으로 다시 읽어 내용 해시가 모두 같은지 (크기·시각이 같은 내용 변경도 잡음).
    def4400d: 캐시가 준 경로·상한을 그대로 믿지 않음 — 항목 형식 · 경로가 프로젝트(root) 안 · 상한 1~READS_LIMIT_MAX · 아니면 False(재분석)."""
    import hashlib
    if not isinstance(reads, list):
        return False
    base = Path(root).resolve() if root else None
    for ent in reads:
        try:
            path, limit, want = ent
            if not isinstance(path, str) or not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= READS_LIMIT_MAX:
                return False
            if base is not None and not Path(path).resolve().is_relative_to(base):
                return False
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                t = fh.read(int(limit))
            got = hashlib.sha256(t.encode("utf-8", "replace")).hexdigest()[:24]
        except (OSError, ValueError, TypeError):
            return False                               # 형식 오류·읽기 실패 = 재사용 X (재분석)
        if got != want:
            return False
    return True


def classify_product_cached(project_path: str) -> Dict[str, Any]:
    """R375 합의 17: 같은 지문이면 저장된 분류 결과 재사용 (변경 시만 다시 분석) · 결과에 cache = hit|miss|off 와 지문 표시.
    저장 = 프로젝트 경로별 1개 파일(원자 교체) · 깨진 캐시·다른 경로·다른 지문 = 다시 분석 · ORCH_TECH_CACHE=0 = 끔.
    탐색이 불완전(scan.complete=False)한 결과는 저장하지 않는다 (불완전 판정을 굳히지 않음)."""
    import hashlib
    pp = Path(project_path).resolve()
    if os.environ.get("ORCH_TECH_CACHE", "1") == "0" or not pp.is_dir():
        r = classify_product(project_path)
        r["cache"] = "off"
        return r
    fp = _classify_fingerprint(pp)
    cf = CACHE_DIR / (hashlib.sha256(str(pp).lower().encode("utf-8")).hexdigest()[:24] + ".json")
    try:
        d = json.loads(cf.read_text(encoding="utf-8"))
        res = d.get("result") if isinstance(d, dict) else None
        if (isinstance(res, dict) and d.get("fp") == fp and d.get("path") == str(pp) and all(k in res for k in _CACHE_KEYS)
                and res.get("ok") is True and res.get("path") == str(pp) and isinstance(res.get("scan"), dict)
                and res["scan"].get("complete") is True and _reads_still_same(d.get("reads"), pp)
                and d.get("reads")):   # 0ba3b013: 읽은 입력 0 = 내용 대조 근거 없음 → 늘 다시 분석 (files 값이 손상돼 «코드 없음» 으로 보여도 통과 X · 빈 프로젝트 분석은 싸다) ·   # 6468f2a4: 코드·manifest 가 있는데 읽은 입력 0 = 손상     # 00470769: 필수 필드·완전 탐색·실제로 읽은 입력 내용까지 같을 때만
            res["cache"], res["fingerprint"] = "hit", fp
            return res
    except (OSError, ValueError, AttributeError):
        pass
    _TL.log = []
    try:
        r = classify_product(project_path)
        reads = [[str(Path(a).resolve()), b, c] for a, b, c in _TL.log]
    finally:
        _TL.log = None
    r["fingerprint"] = fp
    # 00470769·def4400d: 분석 도중 바뀌면 저장 X — 구조 지문 + 실제로 읽은 입력 내용 둘 다 분석 뒤 다시 확인
    stable = _classify_fingerprint(pp) == fp and _reads_still_same(reads, pp)
    if not stable:
        r["cache_note"] = "분석 중 입력 변경 — 저장 X"
    if r.get("ok") and (r.get("scan") or {}).get("complete") and stable:
        import uuid
        tmp = cf.with_name(f".{cf.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")    # 동시 저장 = 고유 임시 이름
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"fp": fp, "path": str(pp), "saved": datetime.now().isoformat(timespec="seconds"),
                                       "reads": reads, "result": r},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, cf)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
    r["cache"] = "miss"
    return r


def _read_override(pp: Path) -> Dict[str, Any]:
    f = pp / OVERRIDE_FILE
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    k = d.get("kind")
    ok_k = k if k in ("web", "cli", "library", "docs", "mixed") else None
    ind = d.get("indicators")
    raw = ind.get("exclude") if isinstance(ind, dict) else None
    ex = [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []     # 81차: 숫자·문자열 하나 = 무시 (예외 X)
    return {"kind": ok_k, "exclude": ex}


# 지표 = 기존 측정 정본 quality-baseline.py 의 M01~M07 (새 지표 생성 X) — 적용 조건만 제품 형태로 판정 · 값은 측정 전 UNKNOWN
_INDICATORS = (
    ("M01", "모델 선택·대체 성공", lambda c: c["ai_workflow"], "AI 개발 흐름(.claude) 있음", "AI 개발 흐름 없음"),
    ("M02", "AI 행동 holdout 판정", lambda c: c["ai_workflow"], "AI 개발 흐름 있음", "AI 개발 흐름 없음"),
    ("M03", "응답 시간 p95", lambda c: c["kind"] in ("web", "cli", "mixed"), "실행 진입점 있음", "실행 진입점 없는 형태"),
    ("M04", "CPU·최대 RSS", lambda c: c["kind"] in ("web", "cli", "mixed", "library"), "실행 코드 있음", "실행 코드 없음"),
    ("M05", "토큰 사용", lambda c: c["ai_workflow"], "AI 개발 흐름 있음", "AI 개발 흐름 없음"),
    ("M06", "Hook 실행 성공·부하", lambda c: c["ai_workflow"], "AI 개발 흐름 있음", "AI 개발 흐름 없음"),
    ("M07", "운영 시나리오(설치·복구·격리)", lambda c: c["kind"] != "unknown", "형태 판정됨", "형태 미확인 — 먼저 분류"),
)
# WBS = 71차 공통 개발 방법론 단계 · 형태별 적용 (CLI·문서에 웹 UI/DB/다중 사용자 강제 X)
_WBS = (
    ("W1", "제품 발견 (목적·요구·manifest·진입점·업무 기능·데이터·외부 연동·환경·위험)", ("web", "cli", "library", "docs", "mixed", "unknown")),
    ("W2", "WBS·의존성·완료 기준", ("web", "cli", "library", "docs", "mixed")),
    ("W3", "아키텍처·프레임워크 (기존 구조 보존)", ("web", "cli", "library", "mixed")),
    ("W4", "공통 기반 재사용", ("web", "cli", "library", "mixed")),
    ("W5a", "화면·라우트·메뉴·권한·CRUD·상태", ("web", "mixed")),
    ("W5b", "CLI 명령·오류·종료 코드·도움말", ("cli", "mixed")),
    ("W5c", "API·데이터 매핑", ("web", "library", "mixed")),
    ("W5d", "문서 품질 (구조·정확성·출처 연결)", ("docs",)),
    ("W6", "품질·제품화 검증 (적용 지표 실측)", ("web", "cli", "library", "docs", "mixed")),
    ("W7", "설치·배포·복구·운영", ("web", "cli", "library", "mixed")),
    ("W8", "지속 개선 (재발 경험 기록·조회)", ("web", "cli", "library", "docs", "mixed")),
)


def product_plan(project_path: str) -> Dict[str, Any]:
    """dry-run 계획 — 분류 → 적용 지표(적용/비적용 사유 · 값 UNKNOWN) → 형태별 WBS. 대상에 아무것도 쓰지 않는다 (멱등)."""
    c = classify_product_cached(project_path)            # 합의 17: 지문 같으면 분류 재사용
    if not c.get("ok"):
        return {"ok": False, "classification": c}
    ex = set(_read_override(Path(c["path"])).get("exclude", []))
    ind = []
    for mid, name, cond, yes, no in _INDICATORS:
        if c["kind"] == "unknown" and mid not in ex:
            ind.append({"id": mid, "name": name, "applies": None, "reason": "형태 미판정 — 적용 여부 판단 보류", "value": "UNKNOWN",
                        "status": "미판정"})
            continue
        if mid in ex:
            ind.append({"id": mid, "name": name, "applies": False, "reason": f"사용자 override 제외 ({OVERRIDE_FILE})", "value": "N/A"})
        elif cond(c):
            ind.append({"id": mid, "name": name, "applies": True, "reason": yes, "value": "UNKNOWN", "status": "미측정"})
        elif not (c.get("scan") or {}).get("complete", True):
            # 82차: 탐색이 불완전하면 «안 보여서 비적용» 은 확정할 수 없다 (상한 뒤 웹 진입점 등) — 미판정 + 불완전 사유
            sc = c["scan"]
            ind.append({"id": mid, "name": name, "applies": None, "value": "UNKNOWN", "status": "미판정",
                        "reason": f"{no} — 단 탐색 불완전(상한 도달 {sc['truncated']} · 폴더 오류 {sc['walk_errors']} · 읽기 실패 {sc['read_fail']})이라 확정 X"})
        else:
            ind.append({"id": mid, "name": name, "applies": False, "reason": no, "value": "N/A"})
    wbs = [{"id": wid, "step": step, "status": "UNKNOWN"} for wid, step, kinds in _WBS if c["kind"] in kinds]
    if any(i["applies"] is None for i in ind):        # 83차: 미판정이 남으면 해소 단계를 계획에 (빠뜨리지 않게)
        sc = c.get("scan") or {}
        why = [w for w, on in (("형태 미확인", c["kind"] == "unknown"), ("탐색 상한", sc.get("truncated")),
                               ("폴더 오류", sc.get("walk_errors")), ("읽기 실패", sc.get("read_fail")),
                               ("하위 모듈 선언 확인 불가", sc.get("declared_issues"))) if on]
        wbs.append({"id": "W9", "step": "미판정 해소 — " + " · ".join(why) + " 원인 확인 후 지표 재평가", "status": "UNKNOWN"})
    applied = [i for i in ind if i["applies"]]
    undecided = [i for i in ind if i["applies"] is None]
    return {"ok": True, "dry_run": True, "classification": c, "indicators": ind,
            "denominator": {"applicable": len(applied), "undecided": len(undecided), "total": len(ind), "measured": 0},
            "wbs": wbs, "writes": [], "note": "계획만 — 대상 파일 변경 없음 · 지표 값은 실측 전 UNKNOWN (점수 생성 X)"}


def main(argv):
    if len(argv) < 2:
        print("usage: tech_discovery.py {analyze|domain-list|evidence|gap|coverage|summary|ensure}")
        return 2
    cmd = argv[1]
    if cmd == "discover":
        mx = int(argv[argv.index("--max") + 1]) if "--max" in argv else 5
        print(json.dumps(run_discovery(argv[2] if len(argv) > 2 and not argv[2].startswith("--") else str(ROOT),
                                       max_items=mx), ensure_ascii=False, indent=2))
        return 0
    if cmd == "approve-candidate":
        by = argv[argv.index("--by") + 1] if "--by" in argv else "manual"
        print(json.dumps(approve_candidate(int(argv[2]), by), ensure_ascii=False, indent=2))
        return 0
    if cmd == "adr-draft":
        r = adr_draft(int(argv[2]))
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1
    if cmd == "candidates":
        _ensure_candidate_schema()
        with sqlite3.connect(str(DB), timeout=10) as c:
            rows = c.execute("SELECT candidate_id, run_id, title, priority, status, goal_id FROM tech_candidates "
                             "ORDER BY candidate_id DESC LIMIT 30").fetchall()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if cmd in ("classify", "plan"):
        if len(argv) < 3:
            print(f"usage: tech_discovery.py {cmd} <project_path>")
            return 2
        r = classify_product(argv[2]) if cmd == "classify" else product_plan(argv[2])
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    if cmd == "ensure":
        _ensure_schema()
        print("[tech_discovery] schema ensured · 20 seed domains loaded")
        return 0
    if cmd == "analyze":
        if len(argv) < 3:
            print("usage: tech_discovery.py analyze <project_path>")
            return 2
        r = analyze_project(argv[2])
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    if cmd == "trigger":
        if len(argv) < 3:
            print("usage: tech_discovery.py trigger <project_path> [--max-queries N]")
            return 2
        max_q = 5
        if "--max-queries" in argv:
            i = argv.index("--max-queries")
            if i + 1 < len(argv):
                max_q = int(argv[i + 1])
        r = trigger_discovery_prompt(argv[2], max_q)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 1 if r.get("ok") is False else 0
    if cmd == "domain-list":
        print(json.dumps(list_domains(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "evidence":
        kw = {argv[i].lstrip("-").replace("-", "_"): argv[i+1] for i in range(2, len(argv)-1, 2) if argv[i].startswith("--")}
        eid = save_evidence(**kw)
        print(json.dumps({"evidence_id": eid, "ok": eid > 0}, ensure_ascii=False))
        return 0 if eid > 0 else 1
    if cmd == "gap":
        kw = {argv[i].lstrip("-").replace("-", "_"): argv[i+1] for i in range(2, len(argv)-1, 2) if argv[i].startswith("--")}
        gid = save_gap(**kw)
        print(json.dumps({"gap_id": gid, "ok": gid > 0}, ensure_ascii=False))
        return 0 if gid > 0 else 1
    if cmd == "coverage":
        if len(argv) < 3:
            print("usage: tech_discovery.py coverage <run_id>")
            return 2
        r = coverage_audit(int(argv[2]))
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("gate_pass") else 1
    if cmd == "summary":
        pp = argv[2] if len(argv) > 2 else ""
        print(json.dumps(summary_report(pp), ensure_ascii=False, indent=2))
        return 0
    print(f"unknown cmd: {cmd}")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:
        print(f"[tech_discovery] fatal: {e}", file=sys.stderr)
        sys.exit(1)
