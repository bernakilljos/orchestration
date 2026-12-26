"""32차 W8: 대상 커밋 판정의 «시험 없음» = 게이트 결과의 no_tests 표지 우선 (사유 문구가 바뀌어도 대상 커밋이 다시 막히지 않게).
pre-commit-full-check.sh 의 판정 한 줄을 그대로 떼어 실행한다. 환경 변수 PRECOMMIT_HOOK 로 옛 판 지정 (역검증)."""
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("PRECOMMIT_HOOK") or ROOT / ".claude" / "hooks" / "pre-commit-full-check.sh")


def _judge(d):
    line = next(ln for ln in HOOK.read_text(encoding="utf-8").splitlines() if re.match(r"\s*st='no_tests' if ", ln))
    env = {"d": d, "st": d.get("status")}
    exec(line.split("#", 1)[0].strip(), {}, env)
    return env["st"]


def test_flag_wins_even_if_reason_text_changes():
    assert _judge({"status": "blocked", "no_tests": True, "reason": "No tests — 문구가 바뀐 판"}) == "no_tests"


def test_old_result_file_reason_prefix_still_works():
    assert _judge({"status": "blocked", "reason": "시험 없음 — 대상에 pytest 설정·시험 폴더가 없음"}) == "no_tests"


def test_other_blocked_stays_blocked():
    assert _judge({"status": "blocked", "reason": "스테이징 안 된 수정이 남은 코드 파일"}) == "blocked"
