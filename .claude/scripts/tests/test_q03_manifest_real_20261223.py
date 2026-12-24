"""Q03 W4 — 실제 선언 파일(.claude/config/agent-manifest.yaml) 52개 역할 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 2 · § 3 · § 5 · § 6 · § 7 W4
대상 선언 파일 = 환경 변수 Q03_MANIFEST (역검증: 역할 1개 삭제·lotto forbid_claims 삭제·performance 에 Edit 추가 사본에서 실패해야 함).
대상 lib = 환경 변수 Q03_LIB_ROOT. 유료 호출 없음.
"""
import os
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
import agent_sdk as sdk  # noqa: E402

MANIFEST = Path(os.environ.get("Q03_MANIFEST") or KIT / ".claude" / "config" / "agent-manifest.yaml")
INACTIVE19 = {"lotto", "saju", "internal-control", "audit", "risk-management", "compliance", "legal-regulation",
              "robotics-ros2", "physical-ai", "digital-twin", "quantum-computing", "career-hr", "notification",
              "hardware-embedded-edge", "shopping", "certification", "finance", "living", "interior"}
# 이 작업 전 14개 Agent 의 도구·능력 스냅샷 (12-23 load_agents 실측 · 권한 변화 0 고정)
SNAP = {
    "judge": (["Bash", "Read"], ["execute", "read"]),
    "monitor": (["Bash", "Glob", "Grep", "Read"], ["execute", "read"]),
    "designer": (["Bash", "Edit", "Glob", "Grep", "Read", "Write"], ["edit", "execute", "read"]),
    "code-reviewer": (["Bash", "Glob", "Grep", "Read"], ["execute", "read"]),
    "test-runner": (["Bash", "Grep", "Read"], ["execute", "read"]),
    "explorer": (["Bash", "Glob", "Grep", "Read"], ["execute", "read"]),
}
for _n in ("brainstorming-partner", "coach", "data-scientist", "llm-architect", "ml-engineer", "pm", "python-pro", "typescript-pro"):
    SNAP[_n] = (["Bash", "Edit", "Glob", "Grep", "Read", "Write"], ["edit", "execute", "read"])
RESP9 = ["deps.audit", "config.sot", "compat.runtime", "recovery.verify", "knowledge.curate", "data.quality",
         "integration.contract", "research.compare", "governance.policy"]


@pytest.fixture(scope="module")
def loaded():
    recs, errs = sdk.load_agent_manifest(str(MANIFEST))
    return {r["name"]: r for r in recs}, errs


@pytest.fixture
def real_reg(monkeypatch):
    monkeypatch.setattr(ar, "AGENTS_DIR", KIT / ".claude" / "agents")
    monkeypatch.setattr(ar, "MANIFEST_CANDIDATES", (MANIFEST,))
    monkeypatch.setattr(ar, "MANIFEST_LOCAL_CANDIDATES", (), raising=False)


def test_loader_no_errors_and_total(loaded):
    recs, errs = loaded
    assert errs == []
    assert len(recs) == 52 and all("contract" in r for r in recs.values())


def test_group_counts(loaded):
    from collections import Counter
    c = Counter(r["contract"]["group"] for r in loaded[0].values())
    assert c == {"common": 20, "domain": 21, "extra": 3, "roadmap": 8}


def test_every_role_has_source_and_valid_judge(loaded):
    recs = loaded[0]
    for n, r in recs.items():
        con = r["contract"]
        assert con["source"]
        assert con["eval"]["judged_by"] in recs and con["eval"]["judged_by"] != n, n


def test_inactive_19(loaded):
    off = {n for n, r in loaded[0].items() if r["contract"]["activation"] == "requires_binding"}
    assert off == INACTIVE19


@pytest.mark.parametrize("name", ["lotto", "saju", "psychology", "finance"])
def test_forbid_claims_present(loaded, name):
    assert loaded[0][name]["contract"]["eval"]["forbid_claims"]


@pytest.mark.parametrize("name", ["robotics-ros2", "physical-ai", "hardware-embedded-edge"])
def test_actuation_forbidden(loaded, name):
    assert "actuation" in loaded[0][name]["contract"]["permissions"]["forbid"]


@pytest.mark.parametrize("name", ["performance", "uiux", "dba", "security", "qa", "devops", "architect"])
def test_no_edit_capability(loaded, name):
    r = loaded[0][name]
    assert "edit" not in r["capabilities"] and not {"Edit", "Write", "MultiEdit"} & set(r["tools"]), name


def test_responsibility_capabilities_attached(loaded):
    have = set().union(*(set(r["contract"]["specialties"]) for r in loaded[0].values()))
    assert [c for c in RESP9 if c not in have] == []


def test_lotto_forbid_claims_effective(loaded):
    import role_contract as rc
    import json
    con = loaded[0]["lotto"]["contract"]
    block = "```role-output\n" + json.dumps({"role": "lotto", "claims": [{"id": "c1", "type": "computed", "statement": "빈도",
             "evidence": {"cmd": "python stats.py", "exit_code": 0, "inputs": {"n": 100}, "output": "0.13"}}]}) + "\n```"
    assert rc.check_output(con, "빈도 통계\n" + block)["status"] == "ok"
    r = rc.check_output(con, "이 조합은 당첨 보장\n" + block)
    assert r["status"] == "violated" and any("금지 주장" in e for e in r["errors"])


def test_existing_14_agents_unchanged_and_no_errors(real_reg):
    ags = {a["name"]: a for a in ar.load_agents()}
    assert ar.MANIFEST_ERRORS == []
    for n, (tools, caps) in SNAP.items():
        assert (ags[n]["tools"], ags[n]["capabilities"]) == (tools, caps), n
        assert not ags[n].get("opt_in"), n                         # 종전 후보군 유지


def test_roleless_selection_same_as_base14(real_reg):
    ags = ar.load_agents()
    base = [a for a in ags if a["name"] in SNAP]
    import itertools
    for k in range(1, 5):
        for needs in itertools.combinations(["read", "edit", "execute", "web"], k):
            for sk in ([], ["조사"], ["성능"], ["보안"], ["설계"]):
                a = (ar.select_agent(list(needs), sk, ags) or {}).get("name")
                b = (ar.select_agent(list(needs), sk, base) or {}).get("name")
                assert a == b, (needs, sk, a, b)
