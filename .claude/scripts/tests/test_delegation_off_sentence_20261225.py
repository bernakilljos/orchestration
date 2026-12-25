"""12-25 임시 검토자 보완 a(2차) — «위임 해제» 판정은 끄는 말에 직접 붙은 부정·질문만 본다 (다른 말의 «하지 마»·«금지»·«?» 무시).
옛 판(입력 전체에서 부정 검색)은 꺼져야 할 4건이 안 꺼져 fail · 1차(문장 단위)는 «해제해, 배포는 금지» fail · 새 판 통과."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ua_deleg_off", ROOT / ".claude" / "hooks" / "prompt" / "user_approval.py")
ua = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ua)


@pytest.mark.parametrize("text", ["위임 해제해줘. 삭제는 하지 마", "위임 해제해, 배포는 금지", "위임 해제. 지금 상태는 어때?",
                                  "위임 해제하고 삭제는 하지 마", "위임 해제", "위임을 꺼줘"])
def test_off_when_negation_is_in_other_sentence(text):
    assert ua.is_delegation_off(text) is True


@pytest.mark.parametrize("text", ["위임 해제하지 마", "위임 해제할까?", "위임 해제 금지", "위임, 해제하지 마",
                                  "위임 끄지 말고 계속", "위임 안 꺼", "위임 해제 안 해", "배포해줘", "", "<p>위임 해제</p>"])
def test_kept_when_negated_question_or_unrelated(text):
    assert ua.is_delegation_off(text) is False
