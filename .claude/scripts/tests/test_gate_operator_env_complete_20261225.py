"""12-25 B10 게이트 6차: 운영자가 게이트에 준 REGRESSION_GATE_NO_TARGETED_FIRST=1 이 시험 자식으로 새어
test_r824_p0_targeted_first_failure_cannot_become_preexisting 이 KeyError 로 실패 (conftest 가 지우는 목록 GATE_OPERATOR_ENV 에 없었음).
래칫: independent_verifier 가 읽는 REGRESSION_GATE_* 이름은 전부 GATE_SCOPE_ENV 또는 GATE_OPERATOR_ENV 에 있어야 한다.
IV_LIB 로 옛 판 lib 폴더를 넣어 역검증."""
import importlib.util
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("IV_LIB") or ROOT / ".claude" / "scripts" / "lib")
# 게이트가 시험 자식에게 일부러 넘기는 값 (conftest 직렬 분류 · 파일 순서 플러그인) — 지우면 게이트 동작이 바뀜
PRESERVED = {"ORCH_GATE_TIMING_TESTS", "ORCH_GATE_FILE_ORDER"}


def test_every_gate_env_read_is_cleared_for_tests():
    src = (LIB / "independent_verifier.py").read_text(encoding="utf-8")
    # 12-25 설계 검증 #8: ORCH_GATE_* · ORCH_TARGET_FULL_* 도 운영자 조정값 — 시험에 필요해 일부러 남기는 것만 PRESERVED
    names = set(re.findall(r"\b(?:REGRESSION_GATE|ORCH_GATE|ORCH_TARGET_FULL)_[A-Z_]+\b", src)) - PRESERVED
    sys.path.insert(0, str(LIB))
    try:
        spec = importlib.util.spec_from_file_location("_iv_envlist", LIB / "independent_verifier.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
    finally:
        sys.path.remove(str(LIB))
    missing = sorted(names - set(iv.GATE_SCOPE_ENV) - set(iv.GATE_OPERATOR_ENV))
    assert not missing, missing


def test_conftest_clears_no_targeted_first(monkeypatch):
    """conftest 자동 픽스처가 이미 돈 뒤이므로 바깥 값이 있어도 여기서는 없어야 한다 (실행 환경에 값을 넣고 돌릴 때 확인)."""
    assert os.environ.get("REGRESSION_GATE_NO_TARGETED_FIRST") is None
