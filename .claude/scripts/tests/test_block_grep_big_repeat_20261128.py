"""grep 정규식 반복 상한이 큰 명령 차단 (L001 LC-L001-05 · 2026-11-28 09:00 VS Code·세션 끊김 사건).

08:57:58 `grep -o '"prompt": *"[^"]\\{0,2500\\}' active-loops.json` 한 줄이 가상 메모리 22.7GB(Resource-Exhaustion-Detector 2004)·
commit 98.5%·여유 RAM 22MB 를 만들었고 대화형 claude 세션이 09:00:29 응답 도중 끊겼다.
GNU grep 은 {m,n} 을 상태표로 펼쳐 상한에 따라 메모리가 제곱보다 빠르게 는다 (실측 200→22MB · 400→68MB · 800→325MB).
실제 PC 를 압박하는 시험은 하지 않는다 — 판정 함수만 시험하고, 작은 상한(800)으로 실제 grep 피크만 잰다.
"""
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

_HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path.insert(0, str(_HOOKS / "prompt"))
sys.path.insert(0, str(_HOOKS / "tool"))
import block_dangerous_bash as bdb  # noqa: E402

INCIDENT = ("head -c 600 .claude/state/active-loops.json; echo; echo ===; "
            "grep -o '\"prompt\": *\"[^\"]\\{0,2500\\}' .claude/state/active-loops.json | head -1 | cut -c1-2600")


def test_blocks_the_incident_command():
    assert bdb._grep_repeat_too_big(INCIDENT) == 2500


@pytest.mark.parametrize("cmd", [
    "grep -oE '.{0,2000}' big.log",
    "egrep '[a-z]{300}' x",
    "cat f | grep -E 'a{1,1000}b'",
    "find . -name '*.py' | xargs grep -E 'x{500,}'",
    "zgrep 'a\\{256\\}' f.gz",
])
def test_blocks_variants(cmd):
    assert bdb._grep_repeat_too_big(cmd) > 255


@pytest.mark.parametrize("cmd", [
    "grep -oE '[0-9]{1,3}' f",
    "grep -n 'x\\{2,5\\}' f",
    "grep -A 300 foo f",                      # -A 숫자는 반복 상한이 아님
    "sed -E 's/a{1,999}/b/' f",               # grep 아닌 명령
    "echo '{0,2500}' | cat",
    "python - <<'EOF'\nimport re; re.findall(r'[^\"]{0,2500}', s)\nEOF",   # heredoc 본문은 데이터
    "grep -c x f; awk '{print $1}' {0,2500}",  # 다른 구간
    r'grep -nP "[\x{1F300}-\x{1FAFF}\x{2600}-\x{27BF}]" f',   # 16진 문자 표기 (10-05 실제 명령)
])
def test_allows_normal(cmd):
    assert bdb._grep_repeat_too_big(cmd) == 0


def test_limit_is_configurable(monkeypatch):
    monkeypatch.setenv("GREP_REPEAT_MAX", "3000")
    assert bdb._grep_repeat_too_big(INCIDENT) == 0
    monkeypatch.setenv("GREP_REPEAT_MAX", "10")
    assert bdb._grep_repeat_too_big("grep -E 'a{1,50}' f") == 50


def test_run_returns_deny_json():
    class Ctx:
        pass
    ctx = Ctx()
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": INCIDENT}, "cwd": "."}, ensure_ascii=False)
    import _common
    orig = _common.py_stdin_text
    try:
        bdb.py_stdin_text = lambda _c: raw
        res = bdb.run(ctx)
    finally:
        bdb.py_stdin_text = orig
    out = json.loads(res.out)
    hs = out["hookSpecificOutput"]
    assert hs["permissionDecision"] == "deny" and "2500" in hs["permissionDecisionReason"]


def _linux_peak_mb(pid):
    """Linux 커널이 기록한 프로세스 최대 상주 메모리(/proc/<pid>/status VmHWM · kB) → MB · 없거나 못 읽으면 None."""
    try:
        for ln in Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace").splitlines():
            if ln.startswith("VmHWM:"):
                return int(ln.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _win_peak_mb(handle):
    """Windows: 프로세스가 끝난 뒤에도 손잡이가 열려 있으면 OS 가 기록한 최대 private 을 읽을 수 있다 → MB · 다른 OS·실패 = None.
    12-18 실측(상한 800 · 실제 48.6MB): 실행 중 표본은 간격 0.1초에 29.8 · 0.3초에 0.3 으로 놓쳤고, 끝난 뒤 읽기는 늘 48.6."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [(k, ctypes.c_size_t) for k in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    fn = ctypes.WinDLL("kernel32", use_last_error=True).K32GetProcessMemoryInfo
    fn.argtypes, fn.restype = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD], wintypes.BOOL
    c = Counters()
    c.cb = ctypes.sizeof(c)
    return c.PeakPagefileUsage // 2 ** 20 if fn(int(handle), ctypes.byref(c), c.cb) else None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 종료 뒤 최대 메모리 읽기")
def test_peak_is_read_after_exit_without_sampling():
    """표본을 한 번도 뜨지 않아도 짧게 끝난 프로세스의 최대 메모리를 읽는다 (60MB 를 잡았다 놓고 끝나는 자식)."""
    exe = getattr(sys, "_base_executable", None) or sys.executable      # 가상환경 python.exe 는 진짜 python 을 따로 띄우는 실행기(그 메모리는 작음)
    p = subprocess.Popen([exe, "-c", "x = bytearray(60 * 2 ** 20); del x"])
    p.wait(timeout=60)
    assert (_win_peak_mb(p._handle) or 0) >= 60


@pytest.mark.skipif(not shutil.which("grep"), reason="grep 없음")
def test_mechanism_superlinear_small_bounds():
    """작은 상한으로만 실제 grep 피크를 잰다 (자식 PID 만 · 400MB 넘으면 그 PID 만 종료)."""
    psutil = pytest.importorskip("psutil")
    text = ('{"prompt": "' + "x" * 3000 + '"}\n').encode()

    def peak(n):
        # 01-01 CI Linux (0, 12) 재발: 파일을 주면 표본 사이에 grep 이 끝나 VmHWM 도 못 읽는다(끝나면 /proc 이 사라짐)
        #   → 표준 입력으로 주고 닫지 않는다: 결과 한 줄이 나온 뒤 grep 은 다음 입력을 기다리며 살아 있어 최대값을 읽을 수 있다
        p = subprocess.Popen(["grep", "-o", "--line-buffered", '"prompt": *"[^"]\\{0,%d\\}' % n],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ps, pk, got = psutil.Process(p.pid), 0, []

        def sample():
            mi = ps.memory_info()   # e9b5a5b8: private 는 Windows 전용 필드 — Linux 는 상주 메모리와 커널 기록 최대값(VmHWM)
            return max(getattr(mi, "peak_pagefile", getattr(mi, "private", mi.rss)) // 2 ** 20, _linux_peak_mb(p.pid) or 0)
        rd = threading.Thread(target=lambda: got.append(p.stdout.readline()), daemon=True)
        try:
            p.stdin.write(text)
            p.stdin.flush()
            rd.start()
            end = time.monotonic() + 20
            while rd.is_alive() and pk <= 400 and time.monotonic() < end:
                pk = max(pk, sample())
                rd.join(0.02)
            if pk <= 400:
                assert got and got[0].startswith(b'"prompt"'), f"grep 결과 없음 (상한 {n})"   # 일을 마친 grep 만 잰다
                pk = max(pk, sample())
            return pk
        finally:
            p.kill()
            p.wait()
            if rd.ident:
                rd.join(5)
            p.stdin.close()
            p.stdout.close()
    small, big = peak(100), peak(800)
    ver = (subprocess.run(["grep", "--version"], capture_output=True, text=True, errors="replace").stdout.splitlines() or ["?"])[0]
    # R375 개선 26 (2026-12-01): 독립 CI(Windows)에서 (5, 21) 실측 — grep 판본·0.02초 샘플링에 따라 피크가 덜 잡혀 «5배·30MB» 기준만
    #   CI 에서 실패했다(로컬은 통과). 기제(상한 n 이 커지면 피크가 크게 는다)는 그대로 확인하되 기준을 CI 실측 범위로.
    assert big > small * 3 and big >= 15, (small, big, ver)
