"""12-30 «키트 결함 50건» 22번 — 대체 모델에 옛 버전을 박지 않는다. 공식 별칭(sonnet·haiku)은 CLI 가 현재 모델로 푼다.
근거: https://code.claude.com/docs/en/settings-reference (fallbackModel · «array of model aliases or IDs» · 최대 3개) 2026-12-30 확인."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import ai_registry as reg  # noqa: E402

ALIAS = {"default", "best", "opus", "sonnet", "haiku", "fable"}


@pytest.mark.parametrize("rel", [".claude/settings.json", "setup/templates/settings.template.json"])
def test_fallback_is_alias_or_current_model(rel):
    p = ROOT / rel
    if not p.is_file():
        pytest.skip("전파 대상에는 이 파일이 없음")
    chain = json.loads(p.read_text(encoding="utf-8"))["fallbackModel"]
    current = {reg.select_by_tier(t)[0] for t in ("default", "balanced", "fast_verify")}
    assert 1 <= len(chain) <= 3 and len(set(chain)) == len(chain)
    assert [m for m in chain if m not in ALIAS | current] == []
