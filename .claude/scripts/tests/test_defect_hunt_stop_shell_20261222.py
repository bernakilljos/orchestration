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


def _run_supervisor(tmp_path, body, limit="2"):
    root = tmp_path / "proj"
    (root / "plugins").mkdir(parents=True)
    (root / ".claude" / "logs").mkdir(parents=True)
    lib = root / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    (lib / "supervisor.py").write_text(body, encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), SIX_GUARDS_SUPERVISOR_TIMEOUT_S=limit)
    p = subprocess.run([BASH, str(HOOKS / "stop-six-guards.sh"), "--supervisor"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=20)
    log = root / ".claude" / "logs" / "six-guards.log"
    return p.returncode, log.read_text(encoding="utf-8") if log.exists() else ""


def test_supervisor_branch_ends_when_child_hangs(tmp_path):
    """01-02 실측: 12-30 12:33 에 뜬 백그라운드 advance-all 이 멈춰 훅 bash 2개가 이틀 반 넘게 남아 있었다 (시간 상한 없음)."""
    rc, log = _run_supervisor(tmp_path, "import time\ntime.sleep(40)\n")
    assert rc == 0 and log == ""


def test_supervisor_branch_still_logs_transition(tmp_path):
    rc, log = _run_supervisor(tmp_path, "print('{\"RUNNING\": 1}')\n", limit="30")
    assert rc == 0 and '"RUNNING": 1' in log


def test_supervisor_branch_logs_failure(tmp_path):
    """2027-01-02 R795(961a1ddb): 일부 goal 이 실패해 종료 코드가 1 이면 그 원인과, 그래도 진행한 goal 의 전환을 둘 다 남긴다."""
    rc, log = _run_supervisor(tmp_path, "import sys\nprint('{\"PENDING\": 1}', flush=True)\nprint('goal #7 denied', file=sys.stderr)\nsys.exit(1)\n", limit="30")
    assert (rc, "rc=1 · goal #7 denied" in log, '"PENDING": 1' in log) == (0, True, True)


def test_supervisor_branch_logs_sandbox_skip(tmp_path):
    """설계 181회차: sandbox 를 못 만들어 건너뛴 목표는 종료 코드 0 이고 상태 전환도 없어 로그에 아무것도 남지 않았다."""
    rc, log = _run_supervisor(tmp_path, "import sys\nsys.stdout.reconfigure(encoding='utf-8')\nsys.stderr.reconfigure(encoding='utf-8')\n"
                              "print('{}', flush=True)\nprint('[supervisor] sandbox 사용 불가로 작업을 건너뜀 (대기로 둠): #7 메모리 부족', file=sys.stderr)\n", limit="30")
    assert (rc, "#7 메모리 부족" in log) == (0, True)


@pytest.mark.parametrize("pad", [0, 1, 2])
@pytest.mark.parametrize("head,code", [("[supervisor] sandbox 사용 불가: ", 0), ("[supervisor] goal 1건 진행 실패: ", 1)])
def test_supervisor_branch_cuts_long_korean_by_character(tmp_path, head, code, pad):
    """설계 182회차: 긴 사유를 바이트로 잘라 한글이 깨진 채 로그에 적혔다."""
    text = head + "x" * pad + "가" * 700
    _rc, log = _run_supervisor(tmp_path, f"import sys\nsys.stderr.reconfigure(encoding='utf-8')\nprint({text!r}, file=sys.stderr)\nsys.exit({code})\n", limit="30")
    assert log.rstrip("\n").endswith(text[:600])


def test_supervisor_limit_does_not_cut_normal_work(tmp_path):
    """기본 상한은 작업 1개의 정상 최대(실행 180초 + 검증 120초)보다 길다 · 잘못된 값이면 기본값으로 실행한다."""
    src = (HOOKS / "stop-six-guards.sh").read_text(encoding="utf-8")
    assert int(re.search(r"SIX_GUARDS_SUPERVISOR_TIMEOUT_S:-(\d+)", src).group(1)) >= 10 * (180 + 120)
    rc, log = _run_supervisor(tmp_path, "print('{\"RUNNING\": 1}')\n", limit="abc")
    assert rc == 0 and '"RUNNING": 1' in log
