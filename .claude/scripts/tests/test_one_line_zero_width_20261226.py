"""48차 C8: 폭 0 문자만 있는 설명이 «(설명 없음)» 대신 보이지 않는 제목으로 나오던 결함. 옛 판 지정: RL_SRC."""
import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = os.environ.get("RL_SRC") or str(ROOT / ".claude" / "scripts" / "request-ledger.py")


def _m():
    s = importlib.util.spec_from_file_location("rl_zw", SRC)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def test_zero_width_only_is_empty_title():
    m = _m()
    for v in ("\u200b\n", "\ufeff", " \u2060 \u200c\u200d "):
        assert m._one_line(v) == "(설명 없음)", repr(v)


def test_zero_width_inside_word_is_removed():
    assert _m()._one_line("제\u200b목 a") == "제목 a"


def test_normal_text_unchanged():
    assert _m()._one_line("  a\n b  ") == "a b"


import pytest  # noqa: E402


@pytest.mark.parametrize("ch", ["\u3164", "\u2800", "\u00ad", "\u180e", "\u115f"])
def test_r52_16_other_invisible_only_is_empty_title(ch):
    """52차 #16: 폭 0 문자 5종 밖의 보이지 않는 문자만 있는 설명이 빈 제목처럼 보이던 것."""
    assert _m()._one_line(ch + " " + ch) == "(설명 없음)"


def test_r52_16_visible_text_with_filler_kept():
    assert _m()._one_line("가\u3164나") == "가\u3164나"
