"""Q03 W0 — 머리말 값 뒤 «공백 + #» 주석 결함(D1) 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 7 W0
결함: agent_registry._parse_frontmatter 가 `model: fable  # 설명` 의 주석까지 값으로 읽어 judge·code-reviewer 의 모델 값이
주석 문장이 됐고 run_dag 가 그 값을 dispatch 에 넘겼다.
대상 lib = 환경 변수 Q03_LIB_ROOT (역검증: HEAD 판 lib 를 풀어 넣으면 ①④ 실패해야 함).
"""
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("Q03_LIB_ROOT") or KIT / ".claude" / "scripts" / "lib")
if os.environ.get("Q03_LIB_ROOT"):
    for _m in ("agent_registry", "agent_sdk", "role_contract"):
        sys.modules.pop(_m, None)
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_registry as ar  # noqa: E402


def _fm(body: str) -> dict:
    return ar._parse_frontmatter("---\n" + body + "\n---\n본문\n")[0]


def test_trailing_comment_removed_from_value():
    assert _fm("name: j\nmodel: fable  # 2026-12-04 사용자 설명")["model"] == "fable"
    assert _fm("name: j\nmodel: sonnet\t# 탭 뒤 주석")["model"] == "sonnet"


def test_hash_inside_quotes_kept():
    assert _fm('name: j\ndescription: "a # b"')["description"] == "a # b"
    assert _fm('name: j\ndescription: "x # y"  # 바깥 주석')["description"] == "x # y"


def test_hash_without_space_kept():
    assert _fm("name: j\ndescription: C# 개발자")["description"] == "C# 개발자"


def test_multiline_description_hash_kept():
    meta = _fm("name: j\ndescription: |\n  첫 줄 a # b 보존\n  둘째 줄\ntools: Read, Bash")
    assert meta["description"] == "첫 줄 a # b 보존 둘째 줄"
    assert meta["tools"] == "Read, Bash"


def test_block_indicator_with_comment():
    meta = _fm("name: j\ndescription: |  # 블록 표시 뒤 주석\n  본문 줄")
    assert meta["description"] == "본문 줄"


def test_real_agents_models_have_no_comment(monkeypatch):
    monkeypatch.setattr(ar, "AGENTS_DIR", KIT / ".claude" / "agents")
    agents = ar.load_agents()
    assert len([a for a in agents if a.get("file", "").endswith(".md")]) >= 14
    for a in agents:
        m = a["model"]
        assert m and "#" not in m and " " not in m, (a["name"], m)
