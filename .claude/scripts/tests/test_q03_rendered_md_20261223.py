"""Q03 W5 — 선언에서 생성한 .md 8개 + architect 머리말 등록 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 3.4 · § 7 W5
- plugins/exec_orch/agents/<역할>.md 8개 = agent_registry render_md_text(선언) 출력과 바이트 같음 (손으로 고치지 않음)
- .claude/agents 배포본 = 원본과 같음 (sync 결과)
- .md 출처 Agent 23개 · 새 9개 중 쓰기 도구는 frontend·backend·document 만
대상 원본 폴더 = 환경 변수 Q03_AGENTS_SRC (역검증: 생성 파일 1개를 손으로 고친 사본에서 일치 시험이 실패해야 함).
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

SRC = Path(os.environ.get("Q03_AGENTS_SRC") or KIT / "plugins" / "exec_orch" / "agents")
DEPLOYED = KIT / ".claude" / "agents"
MANIFEST = KIT / ".claude" / "config" / "agent-manifest.yaml"
GEN8 = ["performance", "security", "qa", "dba", "devops", "frontend", "backend", "document", "uiux",      # 12-30 R793: uiux 를 직접 부를 수 있게 생성
        "technology-research"]      # 12-30 R793: 승인된 웹 역할을 직접 부를 수 있게 생성
WRITE_TOOLS = {"Edit", "Write", "MultiEdit"}


@pytest.fixture(scope="module")
def raw():
    import agent_sdk
    recs, errs = agent_sdk.load_agent_manifest(str(MANIFEST))
    assert errs == []
    return {r["name"]: r for r in recs}


@pytest.mark.parametrize("name", GEN8)
def test_generated_md_equals_render(raw, name):
    want = ar.render_md_text(raw[name])
    assert (SRC / f"{name}.md").read_bytes().decode("utf-8").replace("\r\n", "\n") == want, name


@pytest.mark.parametrize("name", GEN8 + ["agent-04-architect"])
def test_deployed_equals_source(name):
    assert (DEPLOYED / f"{name}.md").read_bytes() == (KIT / "plugins" / "exec_orch" / "agents" / f"{name}.md").read_bytes()


def test_architect_copies_identical_with_frontmatter():
    copies = sorted(KIT.glob("plugins/*/agents/agent-04-architect.md"))
    assert len(copies) == 5 and len({c.read_bytes() for c in copies}) == 1
    meta, _ = ar._parse_frontmatter(copies[0].read_text(encoding="utf-8"))
    assert meta["name"] == "architect" and meta["tools"] == "Read, Grep, Glob, Bash"


def test_md_agents_24_and_write_tools(monkeypatch):
    monkeypatch.setattr(ar, "AGENTS_DIR", DEPLOYED)
    monkeypatch.setattr(ar, "MANIFEST_CANDIDATES", (MANIFEST,))
    monkeypatch.setattr(ar, "MANIFEST_LOCAL_CANDIDATES", (), raising=False)
    ags = ar.load_agents()
    assert ar.MANIFEST_ERRORS == []
    md = [a for a in ags if a["file"].endswith(".md")]
    assert len(md) == 25
    new9 = {a["name"]: a for a in md if a["name"] in GEN8 + ["architect"]}
    assert len(new9) == 11
    assert sorted(n for n, a in new9.items() if WRITE_TOOLS & set(a["tools"])) == ["backend", "document", "frontend"]
    assert all(a.get("opt_in") and a.get("contracts") for a in new9.values())    # 역할 지정 때만 후보 · 계약 붙음
