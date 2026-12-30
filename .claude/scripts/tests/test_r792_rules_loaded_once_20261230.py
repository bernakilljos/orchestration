"""12-30 R792(결함 49번): 짧은 판이 있는 긴 규칙(-kit.md)은 관련 파일을 다룰 때만 읽는다 — 매 세션 두 판이 함께 실리던 것."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
RULES = ROOT / ".claude" / "rules"
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import target_scope  # noqa: E402

PAIRS = sorted(p for p in RULES.glob("*-kit.md") if (RULES / p.name.replace("-kit.md", ".md")).is_file())


def _head(p):
    m = re.match(r"---\n(.*?)\n---\n", p.read_text(encoding="utf-8").replace("\r\n", "\n"), re.S)
    return m[1] if m else ""


@pytest.mark.parametrize("p", PAIRS, ids=lambda p: p.stem)
def test_long_version_is_conditional_and_stays_kit_only(p):
    head = _head(p)
    globs = re.findall(r'^  - "([^"]+)"$', head, re.M)
    assert head.startswith("paths:\n") and globs and target_scope.is_kit_scope(f".claude/rules/{p.name}", p.read_bytes())
    assert any(next(ROOT.glob(g), None) for g in globs)                      # 조건이 실제 파일에 닿는다
    assert p.name in (RULES / p.name.replace("-kit.md", ".md")).read_text(encoding="utf-8")      # 짧은 판에서 찾아갈 수 있다


def test_always_loaded_rules_stay_small():
    assert len(PAIRS) >= 9
    total = sum(len(p.read_text(encoding="utf-8")) for p in RULES.glob("*.md") if not _head(p).startswith("paths:"))
    assert total < 60_000, total                                            # 고치기 전 97,005 · 고친 뒤 52,784
