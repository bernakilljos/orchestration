"""12-25 검토자 B12 #5 — 실제 merge-to-target 으로 backend/tests 구조의 가짜 프로젝트에 전파한 뒤
로또 코드만 고치면 대상 게이트가 로또 시험 1개만 돈다 (전파된 키트 시험·전체 회귀 없음).
같은 가짜 프로젝트로 가벼운 게이트 규칙 3·4 도 확인: 시험 없는 새 코드 = «시험 없음» 통과 · 결제 코드 시험 없음 = 차단 ·
키트에서 받은 파일만(키트 판과 같음) = 시험 생략 · 키트 파일을 대상에서 고친 경우 = 생략 안 함."""
import os
import subprocess
import time
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402

MTT = ROOT / ".claude" / "scripts" / "merge-to-target.py"


_GIT_TRANSIENT = ("index.lock", "unable to create", "permission denied", "unable to index file",
                  "unable to write", "could not lock", "being used by another process")


def _git(cwd, *a):
    """12-26 게이트 d5181fac: 전체 실행에서만 준비 단계 `git add -A` 가 rc 128 로 7건 오류(gw5 · 기록에 stderr 없음),
    단독·같은 순서 재현은 통과(repro 20261226_012100 = ENVIRONMENT) · 원인(잠금·백신 검사)은 [추정]
    → 오류 원문(stderr)을 남기고, 파일 잠금류 일시 오류만 짧게 다시 시도한다(그 밖의 실패는 첫 번에 원문과 함께 실패).
    재시도 회차·rc·stderr 는 실패 메시지에 전부 쌓아 남기고(게이트 기록 = 실패 원문), 표준 오류에도 찍는다.
    한계: 재시도 뒤 통과하면 게이트(-q · 캡처)에는 흔적이 안 남는다(-rA 로만 보임) — 게이트 기록 쪽 보완은 따로 후보."""
    cmd = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *a]
    tries = []
    for i in range(4):
        r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            return r.stdout
        err = (r.stderr or "").lower()
        tries.append("회차 %d rc=%s stderr=%s stdout=%s" % (
            i + 1, r.returncode, (r.stderr or "").strip()[-400:], (r.stdout or "").strip()[-200:]))
        if i == 3 or not any(k in err for k in _GIT_TRANSIENT):
            # stdout 도 담는다: `git commit` 의 «nothing to commit» 처럼 원인이 stdout 으로만 나오는 실패가 있다 (12-26 설계 검증)
            raise AssertionError("git %s rc=%s · 시도 %d회 · stderr: %s · stdout: %s · 회차별: %s" % (
                " ".join(a), r.returncode, i + 1, (r.stderr or "").strip()[-1500:],
                (r.stdout or "").strip()[-800:], " | ".join(tries)))
        print("[_git 재시도 %d/3] git %s %s" % (i + 1, " ".join(a), tries[-1]), file=sys.stderr)
        time.sleep(0.5 * (i + 1))


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture(scope="module")
def target(tmp_path_factory):
    t = tmp_path_factory.mktemp("lottosaju") / "proj"
    _w(t / "backend" / "lotto.py", "def pick(n):\n    return list(range(1, n + 1))\n")
    _w(t / "backend" / "saju.py", "def day(y):\n    return y % 60\n")
    _w(t / "backend" / "tests" / "test_lotto.py", "from backend.lotto import pick\n\n\ndef test_pick():\n    assert pick(3) == [1, 2, 3]\n")
    _w(t / "backend" / "tests" / "test_saju.py", "from backend.saju import day\n\n\ndef test_day():\n    assert day(60) == 0\n")
    _w(t / "backend" / "__init__.py", "")
    _git(t.parent, "init", "-q", str(t))
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "init")
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("CLAUDE_PROJECT_DIR", None)
    r = subprocess.run([sys.executable, "-X", "utf8", str(MTT), str(t), "--apply"], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert (t / ".claude" / "state" / "kit-merge-manifest.json").is_file()
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "kit merge")
    return t


@pytest.fixture
def clean(target):
    yield target
    _git(target, "reset", "-q", "--hard", "HEAD")
    _git(target, "clean", "-qfd", "backend")


def _gate(t: Path, full_every_h: str = "0") -> dict:
    """full_every_h: 대상 «전체 시험 하루 1번» 주기 (D5 · 0 = 끔 — 커밋 단위 규칙만 보는 시험은 끈다)."""
    os.environ.pop("REGRESSION_GATE_FULL", None)
    old = os.environ.get("ORCH_TARGET_FULL_EVERY_H")
    os.environ["ORCH_TARGET_FULL_EVERY_H"] = full_every_h
    try:
        return iv.regression_gate(t, timeout=600)
    finally:
        if old is None:
            os.environ.pop("ORCH_TARGET_FULL_EVERY_H", None)
        else:
            os.environ["ORCH_TARGET_FULL_EVERY_H"] = old


def test_propagated_project_is_not_kit_and_template_not_planted(target):
    assert iv._is_kit_repo(target) is False
    assert not (target / "pytest.ini").exists()           # 하위 backend/tests 가 있어 시험 틀을 심지 않음
    assert not (target / "tests").exists()


def test_lotto_change_runs_only_lotto_test(clean):
    t = clean
    _w(t / "backend" / "lotto.py", "def pick(n):\n    return [i for i in range(1, n + 1)]\n")
    _git(t, "add", "backend/lotto.py")
    res = _gate(t)
    assert res["status"] == "pass", res.get("reason")
    assert res["tests"] == ["backend/tests/test_lotto.py"]
    assert res.get("light_gate") is True


def test_new_code_without_tests_passes_as_no_tests(clean):
    t = clean
    _w(t / "backend" / "fortune.py", "def lucky():\n    return 7\n")
    _git(t, "add", "backend/fortune.py")
    res = _gate(t)
    assert res["status"] == "pass", res.get("reason")
    assert res.get("tests_none") is True


def test_payment_code_without_tests_blocked(clean):
    t = clean
    _w(t / "backend" / "payment.py", "def charge(won):\n    return won\n")
    _git(t, "add", "backend/payment.py")
    res = _gate(t)
    assert res["status"] == "blocked"
    assert res.get("sensitive_untested") == ["backend/payment.py"]


def test_kit_copy_only_same_as_kit_skips(clean):
    t = clean
    # 12-25 B12 D8: 문서(.md)는 게이트 입력이 아니라 «문서만» 분기에서 먼저 끝나 이 분기에 닿지 않는다 → 키트에서 받은 코드 파일로
    rel = ".claude/scripts/lib/paths.py"
    f = t / rel
    assert f.is_file()
    _git(t, "rm", "-q", "--cached", rel)
    _git(t, "commit", "-qm", "untrack")
    _git(t, "add", rel)
    res = _gate(t)
    _git(t, "reset", "-q", "--hard", "HEAD~1")
    assert res["status"] == "skip"
    assert res.get("kit_copy_only") is True


def test_kit_copy_edited_in_target_is_not_skipped(clean):
    t = clean
    f = t / ".claude" / "scripts" / "lib" / "paths.py"
    f.write_text(f.read_text(encoding="utf-8") + "\n# target edit\n", encoding="utf-8")
    _git(t, "add", ".claude/scripts/lib/paths.py")
    res = _gate(t)
    assert res.get("kit_copy_only") is not True


def test_daily_full_runs_when_no_recent_full_record(clean):
    """D5: 주기(24시간) 안에 전체 통과 기록이 없으면 이번 커밋이 그날의 전체 시험 (관련 시험만이 아니라 대상 시험 전부)."""
    t = clean
    _w(t / "backend" / "lotto.py", "def pick(n):\n    return [i for i in range(1, n + 1)]\n")
    _git(t, "add", "backend/lotto.py")
    res = _gate(t, full_every_h="24")
    assert res.get("target_full_due"), res
    assert res["status"] == "pass", res.get("reason")
    assert "full_deferred" not in res
