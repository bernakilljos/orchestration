"""Q03 W3 — 등록기(agent_registry) 역할 확장 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 3.3 · § 3.4 · § 7 W3
- 역할을 지정하지 않은 선택은 선언 파일이 있어도 없을 때와 같은 결과 (기존 Agent 선택 불변)
- 역할·전문 capability 지정 선택 · 실패 사유 · 비활성 · 로컬 활성화·넓히기 거부 · 연결 .md 권한 불변
- 가짜 dispatch 로 계약 검사 (유료 호출 없음) · render-md 왕복
대상 lib = 환경 변수 Q03_LIB_ROOT (역검증: HEAD 판 등록기에서 실패 · opt_in 필터를 뺀 변형본에서 «결과 동일» 실패).
"""
import itertools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("Q03_LIB_ROOT") or KIT / ".claude" / "scripts" / "lib")
if os.environ.get("Q03_LIB_ROOT"):
    for _m in ("agent_registry", "agent_sdk", "role_contract"):
        sys.modules.pop(_m, None)
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_registry as ar  # noqa: E402
import repair_sandbox as sb  # noqa: E402

# 이 작업 전부터 등록돼 있던 14개 (12-23 load_agents 실측)
BASE14 = ["judge", "monitor", "designer", "code-reviewer", "test-runner", "explorer", "brainstorming-partner", "coach",
          "data-scientist", "llm-architect", "ml-engineer", "pm", "python-pro", "typescript-pro"]
TOP = {"eval_types": ["computed", "fact", "measured", "visual", "test", "artifact", "interpretation"],
       "perf_compare": {"min_runs": 3, "min_gain_pct": 5, "min_gain_abs": 0}}


def _ev(req=(), judged="reviewer", forbid=()):
    return {"enforce": True, "required_types": list(req), "forbid_claims": list(forbid), "judged_by": judged}


def _role(**over):
    d = {"kind": "role", "group": "common", "source": "R375.md:1560", "activation": "active", "surface": "registry",
         "description": "성능 병목 측정", "capabilities": ["read", "execute"], "tools": ["Read", "Grep", "Glob", "Bash"],
         "specialties": ["perf.profile", "perf.compare"], "instructions": "측정 먼저 · 수정은 제안만", "eval": _ev(["test"])}
    d.update(over)
    return d


ROLES = {
    "performance": _role(),
    "reviewer": _role(implemented_by=["code-reviewer", "judge"], tools=[], instructions="", description="독립 판정",
                      specialties=["review.code"], eval=_ev(judged="performance"), selection="default"),
    "pmo": _role(implemented_by=["pm"], tools=[], instructions="", capabilities=["read", "edit", "execute"],
                 specialties=["plan.project"], eval=_ev(), selection="default"),
    "saju": _role(group="domain", activation="requires_binding", capabilities=["read"], tools=["Read"],
                  specialties=["saju.calendar"], eval=_ev(["computed"])),
    "team-lead": _role(activation="main", capabilities=["read"], tools=["Read"], specialties=[], eval=_ev()),
}


@pytest.fixture
def reg(tmp_path, monkeypatch):
    agents = tmp_path / "agents"
    agents.mkdir()
    for f in sorted((KIT / ".claude" / "agents").glob("*.md")):
        meta, _ = ar._parse_frontmatter(f.read_text(encoding="utf-8", errors="replace"))
        if meta.get("name") in BASE14:
            shutil.copy(f, agents / f.name)
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setattr(ar, "AGENTS_DIR", agents)
    monkeypatch.setattr(ar, "MANIFEST_CANDIDATES", (cfg / "agent-manifest.yaml", cfg / "agent-manifest.json"))
    monkeypatch.setattr(ar, "MANIFEST_LOCAL_CANDIDATES", (cfg / "agent-manifest.local.yaml",
                                                          cfg / "agent-manifest.local.json"), raising=False)
    return cfg


def _write(cfg, agents=None, local=None):
    (cfg / "agent-manifest.json").write_text(json.dumps(dict(TOP, agents=agents or ROLES), ensure_ascii=False),
                                             encoding="utf-8")
    if local is not None:
        (cfg / "agent-manifest.local.json").write_text(json.dumps({"agents": local}, ensure_ascii=False), encoding="utf-8")


NEEDS = [list(c) for n in range(1, 5) for c in itertools.combinations(["read", "edit", "execute", "web"], n)]


def test_roleless_selection_unchanged_with_manifest(reg):
    assert len(NEEDS) == 15
    before = ar.load_agents()
    assert sorted(a["name"] for a in before) == sorted(BASE14)
    want = {(tuple(n), s): (ar.select_agent(n, [s] if s else [], before) or {}).get("name")
            for n in NEEDS for s in ("", "조사", "설계", "성능", "검토")}
    _write(reg)
    after = ar.load_agents()
    assert ar.MANIFEST_ERRORS == []
    got = {(tuple(n), s): (ar.select_agent(n, [s] if s else [], after) or {}).get("name")
           for n in NEEDS for s in ("", "조사", "설계", "성능", "검토")}
    assert got == want


def test_role_selection_and_reasons(reg):
    _write(reg)
    ags = ar.load_agents()
    p = ar.select_agent(["read", "execute"], [], ags, role="performance")
    assert p["name"] == "performance" and p["selection"]["role"] == "performance" and p["opt_in"] is True
    r = ar.select_agent(["read"], [], ags, role="reviewer")
    assert r["name"] in ("code-reviewer", "judge")
    assert ar.select_agent(["read"], [], ags, specialties=["perf.compare"])["name"] == "performance"
    assert ar.select_agent(["read"], [], ags, specialties=["perf.nonexistent"]) is None
    assert "부족한 역량" in ar.LAST_SELECT_REASON
    assert ar.select_agent(["read"], [], ags, role="saju") is None and "연결 필요" in ar.LAST_SELECT_REASON
    assert ar.select_agent(["read"], [], ags, specialties=["saju.calendar"]) is None and "연결 필요" in ar.LAST_SELECT_REASON
    assert ar.select_agent(["read"], [], ags, role="team-lead") is None
    assert ar.select_agent(["read"], [], ags, role="nobody") is None and "역할 없음" in ar.LAST_SELECT_REASON


def test_catalog_methods(reg):
    _write(reg)
    cat = {r["name"]: r for r in ar.load_role_catalog()}
    assert cat["performance"]["method"] == "자체 선언(등록기 전용)" and cat["performance"]["selectable"]
    assert cat["reviewer"]["method"] == "연결" and cat["pmo"]["method"] == "연결"
    assert cat["saju"]["method"] == "선언만 · 비활성" and not cat["saju"]["selectable"]
    assert cat["team-lead"]["method"] == "메인" and not cat["team-lead"]["selectable"]


def test_local_activation_and_widen_rejected(reg):
    _write(reg, local={"saju": {"activation": "active", "tools": ["Read", "Write"]}})
    ags = ar.load_agents()
    s = ar.select_agent(["read"], [], ags, role="saju")
    assert s and s["name"] == "saju" and s["tools"] == ["Read"]
    assert any("넓히기 거부" in e for e in ar.MANIFEST_ERRORS)


def test_implemented_by_md_tools_unchanged(reg):
    before = {a["name"]: (a["tools"], a["capabilities"], a["model"], a["body"]) for a in ar.load_agents()}
    _write(reg)
    after = {a["name"]: a for a in ar.load_agents()}
    for n in BASE14:
        assert (after[n]["tools"], after[n]["capabilities"], after[n]["model"], after[n]["body"]) == before[n], n
    assert "reviewer" in after["code-reviewer"]["roles"] and "pmo" in after["pm"]["roles"]
    assert not after["pm"].get("opt_in") and not after["code-reviewer"].get("opt_in")   # 연결 = 종전 후보 그대로


def _dag(monkeypatch, tmp_path, result, task):
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])
    monkeypatch.setenv("DESIGN_REVIEW_ROOT", str(tmp_path / "design"))
    disp = lambda *a, **k: {"ok": True, "result": result}  # noqa: E731
    return ar.run_dag([task], str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""},
                      task_check=lambda: None)["results"][task["id"]]


GOOD = "끝\n```role-output\n" + json.dumps({"role": "performance", "claims": [
    {"id": "t1", "type": "test", "statement": "pytest", "evidence": {"cmd": "pytest", "exit_code": 0, "passed": 3, "failed": 0}}]}) + "\n```"


def test_dag_contract_violation_fails(reg, monkeypatch, tmp_path):
    _write(reg)
    r = _dag(monkeypatch, tmp_path, "블록 없는 결과", {"id": "p", "needs": ["read"], "prompt": "재라", "role": "performance"})
    assert r["status"] == "failed" and r["reason"].startswith("contract:") and r["contract"]["status"] == "violated"


def test_dag_contract_ok(reg, monkeypatch, tmp_path):
    _write(reg)
    r = _dag(monkeypatch, tmp_path, GOOD, {"id": "p", "needs": ["read"], "prompt": "재라", "role": "performance"})
    assert r["status"] == "ok" and r["contract"]["status"] == "ok" and r["role"] == "performance"


def test_dag_no_contract_not_checked(reg, monkeypatch, tmp_path):
    _write(reg)
    r = _dag(monkeypatch, tmp_path, "블록 없는 결과", {"id": "p", "needs": ["read"], "prompt": "읽어"})
    assert r["status"] == "ok" and "contract" not in r and r["agent"] in BASE14


def test_dag_role_missing_reason(reg, monkeypatch, tmp_path):
    _write(reg)
    r = _dag(monkeypatch, tmp_path, GOOD, {"id": "p", "needs": ["read"], "prompt": "x", "role": "saju"})
    assert r["status"] == "failed" and "연결 필요" in r["reason"]


def test_render_md_roundtrip_and_generated_md_attached(reg):
    roles = dict(ROLES, qa=_role(surface="subagent", description="시험 전담", specialties=["qa.regress"]))
    _write(reg, agents=roles)
    raw = ar._manifest_raw()[1]
    text = ar.render_md_text([a for a in raw if a["name"] == "qa"][0])
    meta, body = ar._parse_frontmatter(text)
    assert meta["name"] == "qa" and {t.strip() for t in meta["tools"].split(",")} == {"Read", "Grep", "Glob", "Bash"}
    assert body.strip().endswith("측정 먼저 · 수정은 제안만")
    (ar.AGENTS_DIR / "qa.md").write_text(text, encoding="utf-8")
    ags = {a["name"]: a for a in ar.load_agents()}
    assert ar.MANIFEST_ERRORS == [] and ags["qa"]["file"] == "qa.md" and ags["qa"]["opt_in"] and "qa" in ags["qa"]["contracts"]
    (ar.AGENTS_DIR / "qa.md").write_text(text + "손으로 고침\n", encoding="utf-8")
    ar.load_agents()
    assert any("이름 중복" in e for e in ar.MANIFEST_ERRORS)


def test_cli_roles_and_render(reg, tmp_path):
    # 실제 kit 선언 파일 대상 CLI (선언 파일이 없으면 roles 합계 0 · render-md 종료 코드 2)
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(LIB / "agent_registry.py"), "roles"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(KIT))
    assert r.returncode == 0 and "total" in json.loads(r.stdout)
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(LIB / "agent_registry.py"), "render-md", "no-such-role"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(KIT))
    assert r.returncode == 2
