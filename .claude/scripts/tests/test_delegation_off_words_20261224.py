"""위임 끄는 말 넓히기 (12-24 임시 검토자 R1134 3번 보완 8 · «꺼줘라고 해도 안 꺼집니다»).

요구 원문: «끄기: «위임»과 끄는 말(해제·꺼·끝·종료·중지·멈춰·취소)이 같이 있으면 끈다.»
끄는 쪽은 안전한 방향 → 조사·순서·띄어쓰기와 무관하게 «위임» 과 끄는 말이 한 입력에 같이 있으면 끈다.
제외(종전 계약 유지): 부정(하지 마·말고·않·안 해·금지) · 질문(?) · 붙여 넣은 글(<) · 300자 초과.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks"))
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import user_approval as ua  # noqa: E402


@pytest.mark.parametrize("t", [
    "위임 해제", "위임 꺼줘", "위임 해제해",                      # 종전에도 꺼지던 것 (계약 유지)
    "위임을 꺼줘", "위임 모드를 꺼 줘", "꺼줘 위임", "위임은 이제 그만",
    "위임 끝", "위임 종료해", "위임 멈춰", "위임 취소", "위임 중지", "위임 off",
    "이제 위임 끝내자", "위임 모드 종료",
])
def test_turns_off(t):
    assert ua.is_delegation_off(t), t


@pytest.mark.parametrize("t", [
    "위임 해제하지 마", "위임 끄지 말고 계속", "위임 해제할까?", "위임 켜줘", "배포 끝", "끝",
    "<pasted>위임 해제</pasted>", "위임 " + "가" * 300 + " 해제",
])
def test_does_not_turn_off(t):
    assert not ua.is_delegation_off(t), t
