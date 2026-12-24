"""record_call.estimate_cost 가 정본 lib/pricing.py 단가를 쓰는지 (12-23 · 자동 개선 보강 중 발견).

결함 [확인]: 자체 예비 표(opus-4-7 $15/$75 · 단위 1000배 오차 · 캐시 쓰기 0.25배 · 캐시 비용 /1e6 누락)라
입력 100만 토큰 = $0.015 (공식 $5) · 캐시 읽기 100만 토큰 = $1500 · 표에 없는 모델 = 임의 $0.001/$0.003.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import pricing  # noqa: E402
import record_call  # noqa: E402


def test_matches_pricing_sot_for_known_models():
    for m in ("claude-opus-4-7", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"):
        args = (m, 1_000_000, 200_000, 300_000, 100_000)
        assert record_call.estimate_cost(*args) == pricing.estimate_cost(*args), m


def test_official_input_rate_opus_4_7():
    assert record_call.estimate_cost("claude-opus-4-7", 1_000_000, 0) == 5.0


def test_unknown_model_is_unknown_not_guessed():
    # 단가를 모르는 모델은 추정하지 않는다 (None = UNKNOWN · 0·임의값 X)
    assert record_call.estimate_cost("subagent-explorer", 1_000_000, 0) is None
