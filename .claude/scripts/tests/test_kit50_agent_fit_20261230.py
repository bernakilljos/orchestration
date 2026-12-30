"""12-30 «키트 결함 50건» 15번 — 요청한 기술과 맞는 Agent 가 없으면 아무나 고르지 않고 사유와 함께 None."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import agent_registry as ar  # noqa: E402


def _a(name, desc, caps=("read", "edit"), **kw):
    return {"name": name, "description": desc, "capabilities": list(caps), "tools": ["Read", "Edit"], "model": "m", "body": "", **kw}


AG = [_a("aaa-ideas", "발산형 아이디어"), _a("py-dev", "python 구현"), _a("ts-dev", "typescript 구현", ("read", "edit", "execute"))]


@pytest.mark.parametrize("skill", ["java", "react", "sql", "docker", "flutter", "spring boot", "없는기술", "c#", "C++", "R"])
def test_no_match_returns_none_with_reason(skill):
    assert ar.select_agent(["read", "edit"], [skill], AG) is None
    assert "맞는 Agent 없음" in ar.LAST_SELECT_REASON and "메인이 직접" in ar.LAST_SELECT_REASON


def test_match_wins_even_with_extra_capability():
    assert ar.select_agent(["read", "edit"], ["typescript"], AG)["name"] == "ts-dev"
    assert ar.select_agent(["read", "edit"], ["python"], AG)["name"] == "py-dev"
    assert ar.select_agent(["read", "edit"], ["java", "python"], AG)["name"] == "py-dev"      # 여러 기술 중 하나라도 맞으면 후보


def test_not_for_sentence_is_not_a_match():
    ag = [_a("coach", "1:1 coaching. NOT for code review (use code-reviewer).")]
    assert ar.select_agent(["read"], ["code review"], ag) is None
    assert ar.select_agent(["read"], ["coaching"], ag)["name"] == "coach"


def test_review_matches_reviewer_but_java_is_not_javascript():
    ag = [_a("code-reviewer", "변경된 코드 PR 리뷰", ("read",)), _a("js-dev", "javascript 구현")]
    assert ar.select_agent(["read"], ["review"], ag)["name"] == "code-reviewer"      # 전체 시험이 잡은 퇴행 (12-30)
    assert ar.select_agent(["read"], ["java"], ag) is None


@pytest.mark.parametrize("skill", ["architect", "monitor", "구현"])
def test_korean_not_my_job_sentence_is_not_a_match(skill):
    ag = [_a("designer", "디자인 자산 전담. 화면 시안에 사용.\n설계(architect)·코드 구현(implementer)·서버 감시(monitor) 용도 아님."),
          _a("doc", "문서 작성. 코드 구현에는 부르지 않음")]
    assert ar.select_agent(["read"], [skill], ag) is None
    assert ar.select_agent(["read"], ["디자인"], ag)["name"] == "designer"


def test_generic_task_keeps_previous_choice():
    assert ar.select_agent(["read", "edit"], [], AG)["name"] == "aaa-ideas"


def test_capability_shortage_reason_is_kept():
    assert ar.select_agent(["web"], ["java"], AG) is None and "no agent with capabilities" in ar.LAST_SELECT_REASON


def test_opt_in_role_is_named_but_not_chosen():
    ag = AG + [_a("dba-x", "sql 검토", opt_in=True, roles=["dba"])]
    assert ar.select_agent(["read"], ["sql"], ag) is None
    assert "dba" in ar.LAST_SELECT_REASON


def test_run_dag_reports_reason_and_does_not_dispatch(tmp_path, monkeypatch):
    monkeypatch.setattr(ar, "load_agents", lambda: AG)
    monkeypatch.setattr(ar, "_upper_stop", lambda: {"stop": False, "state": "VALID", "reason": ""})
    calls = []
    r = ar.run_dag([{"id": "j", "needs": ["read"], "skills": ["java"], "prompt": "x"}], str(tmp_path),
                   dispatch=lambda *a, **k: calls.append(1) or {"ok": True, "result": "{}"})
    assert calls == [] and r["results"]["j"]["status"] == "failed" and "맞는 Agent 없음" in r["results"]["j"]["reason"]


def test_only_technology_research_has_web(monkeypatch):
    """18번: web 능력을 가진 역할은 사용자가 승인한 technology-research 하나뿐 (다른 역할로 번지지 않음).
    ① 선언 파일만 읽어 단언 — 정의 파일(.md)은 보지 않는다. 대상 선언 = 환경 변수 KIT50_MANIFEST
      (역검증: 고치기 전 선언에는 web 역할이 없어 여기서 실패해야 함 · 정의 파일이 이미 있어도 영향 없음)
    ② 실제 정의 폴더(.claude/agents)와 합쳐 읽어도 web 도구를 가진 것은 그 하나."""
    import os
    import agent_sdk
    kit = Path(__file__).resolve().parents[3]
    manifest = Path(os.environ.get("KIT50_MANIFEST") or kit / ".claude" / "config" / "agent-manifest.yaml")
    web_tools = {"WebSearch", "WebFetch"}
    recs, errs = agent_sdk.load_agent_manifest(str(manifest))
    assert errs == []
    declared = {r["name"]: r for r in recs if "web" in (r.get("capabilities") or []) or web_tools & set(r.get("tools") or [])}
    assert sorted(declared) == ["technology-research"]
    assert sorted(declared["technology-research"]["tools"]) == ["Bash", "Glob", "Grep", "Read", "WebFetch", "WebSearch"]      # 쓰기 도구 없음
    monkeypatch.setattr(ar, "AGENTS_DIR", kit / ".claude" / "agents")
    monkeypatch.setattr(ar, "MANIFEST_CANDIDATES", (manifest,))
    monkeypatch.setattr(ar, "MANIFEST_LOCAL_CANDIDATES", (), raising=False)
    assert sorted(a["name"] for a in ar.load_agents() if "web" in a["capabilities"] or web_tools & set(a["tools"])) == ["technology-research"]
