"""12-25 실측: 붙여 넣은 검토자 글 안 «Stop 1회 실측(Linux): … .pyc 687번» (Claude Code Stop 훅 이름) 한 줄 때문에
원문 전체가 report_mode=stop 으로 판정돼 이 세션 열린 요청 3건이 멈춤으로 바뀌고 run_dag 이 USER_STOP 으로 섰다.
영어 stop 은 글 전체가 그 낱말뿐일 때만 멈춤 지시로 본다 (한국어 멈춤 지시는 그대로)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("rl_en_stop", ROOT / ".claude" / "scripts" / "request-ledger.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


@pytest.mark.parametrize("text", [
    "Stop 1회 실측(Linux): 12-24 .pyc 687번 → 오늘 693번. 줄지 않음",
    "- 훅 프로세스 줄이기\nStop 1회 실측: 693번",
    "Stop 훅 입력의 background_tasks 를 확인",
    "the stop hook fires twice",
])
def test_english_stop_as_noun_is_not_stop(text):
    assert rl.detect_report_mode(text) == ""


@pytest.mark.parametrize("text", ["stop", "Stop!", "  STOP. ", "멈춰", "스톱", "지금 중단해"])
def test_stop_command_still_stop(text):
    assert rl.detect_report_mode(text) == "stop"
