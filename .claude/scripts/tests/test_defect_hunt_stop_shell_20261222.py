"""결함 찾기(12-22 훅 층) #5·#6 — Stop 셸 훅 종료 코드·증거 판정.

#5 stop-standing-gate.sh: lang-check 가 오류(rc 1)로 죽으면 Stop 을 막고(rc 2), gate 차단(rc 2)만 막아야 하는 대응이 뒤바뀌어 있었다.
   → (12-22 철회) lang-check rc 1 → Stop 차단(rc 2) 은 기존 계약(test_phase17 test_r356 «언어 검사 실패 = 2 (종전 계약)»)이라 결함 아님 · 훅은 HEAD 판 유지 · 계약 유지만 확인.
#6 stop-six-guards.sh: `ls … | head -1 >/dev/null` 은 head 의 종료 코드라 플래그가 없어도 늘 참 → RPA 증거 검사가 한 번도 안 걸렸다.
"""
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _fake_root(tmp_path, gate_rc, lang_rc):
    root = tmp_path / "proj"
    (root / "plugins").mkdir(parents=True)
    sd = root / ".claude" / "scripts"
    sd.mkdir(parents=True)
    (sd / "standing-requirements.py").write_text(textwrap.dedent(f"""
        import sys
        op = sys.argv[1]
        sys.exit({gate_rc} if op == "gate" else {lang_rc})
    """), encoding="utf-8")
    return root


def _run_standing(tmp_path, gate_rc, lang_rc, hook=None):
    root = _fake_root(tmp_path, gate_rc, lang_rc)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root))
    p = subprocess.run([BASH, str(hook or HOOKS / "stop-standing-gate.sh")], input="{}",
                       capture_output=True, text=True, env=env, timeout=60)
    return p.returncode


def test_lang_check_nonzero_keeps_existing_contract(tmp_path):
    # 12-22 #5 철회: 기존 계약 test_phase17 test_r356 «언어 검사 실패 = 2 (종전 계약)» 과 충돌 → 기존 계약 우선 (훅은 HEAD 판 유지)
    assert _run_standing(tmp_path, 0, 1) == 2


def test_lang_check_block_still_blocks(tmp_path):
    assert _run_standing(tmp_path, 0, 2) == 2


def test_gate_block_still_blocks(tmp_path):
    assert _run_standing(tmp_path, 2, 0) == 2


def test_all_pass(tmp_path):
    assert _run_standing(tmp_path, 0, 0) == 0


def _rpa_line():
    src = (HOOKS / "stop-six-guards.sh").read_text(encoding="utf-8")
    m = re.search(r"^\s*if .*rpa-verify-\*\.flag.*; then$", src, re.M)
    assert m, "rpa-verify 판정 줄 없음"
    return m.group(0).strip()


@pytest.mark.parametrize("has_flag,expect", [(False, "0"), (True, "1")])
def test_rpa_flag_detection(tmp_path, has_flag, expect):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    if has_flag:
        (st / "rpa-verify-x.flag").write_text("", encoding="utf-8")
    script = f'ROOT="{tmp_path.as_posix()}"; RPA_EVIDENCE=0\n{_rpa_line()}\n  RPA_EVIDENCE=1\nfi\necho $RPA_EVIDENCE\n'
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30).stdout.strip()
    assert out == expect
