# -*- coding: utf-8 -*-
"""R375 결함 찾기 게이트 #5 (12-22): 워커 bat(claude/codex/gemini/haiku-auto*) 의 «if errorlevel 1» / «if not errorlevel 1» 은
«rc >= 1» 이라, 검증 스크립트·CLI 가 충돌해 음수 종료 코드(-1 · 0xC0000005=-1073741819)를 내면 성공으로 본다
→ post-impl-verify 가 죽어도 VERIFY_PASS 유지 · review-verdict 가 죽어도 승인 · 토큰 확인 CLI 가 죽어도 «토큰 복구».
Microsoft 문서 (https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/if):
  «errorlevel <number> Specifies a true condition only if the previous program ... returned an exit code equal to or greater than number.»
setup 쪽 같은 결함은 test_setup_negative_rc_20261222.py 가 다룸 — 이 시험은 그 정적 검사를 워커 bat 으로 넓힌다.
역검증: WORKER_NEG_RC_BASE=HEAD 로 돌리면 정적 검사가 실패해야 한다 (수정 전 판).
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE = os.environ.get("WORKER_NEG_RC_BASE", "").strip()
WORKERS = ["claude-auto.bat", "codex-auto.bat", "codex-auto-global.bat",
           "gemini-auto.bat", "gemini-auto-global.bat", "haiku-auto.bat"]
LOW_RISK = {"where", "findstr", "choice", "pushd", "copy", "start"}   # 0/1 만 돌려주는 검색·내부 명령


def _lines(name: str):
    rel = f".claude/scripts/{name}"
    if BASE:
        b = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE}:{rel}"], capture_output=True, check=True).stdout
    else:
        b = (ROOT / rel).read_bytes()
    return b.decode("utf-8", "replace").splitlines()


_IF_EL = re.compile(r"(?i)^\s*(\)\s*else\s+)?if\s+(not\s+)?errorlevel\s+\d")


def _prev_cmd(lines, k):
    """판정 줄 앞의 실제 명령 줄 — 빈 줄·rem 은 건너뛰고, 바로 앞이 다른 errorlevel 판정 블록(if errorlevel 2 ( … ))이면
    그 블록 전체를 건너뛰어 같은 명령의 rc 를 보는 연속 판정으로 다룬다."""
    while k >= 0:
        s = lines[k].strip()
        if not s or s.lower().startswith("rem"):
            k -= 1
            continue
        if _IF_EL.match(s):
            k -= 1
            continue
        if s == ")":
            depth, j = 0, k
            while j >= 0:
                t = lines[j].strip()
                depth += t.count(")") - t.count("(")
                if depth <= 0 and t.endswith("("):
                    break
                j -= 1
            if j >= 0 and _IF_EL.match(lines[j].strip()):
                k = j - 1
                continue
        return k
    return -1


def _bad_sites(name: str):
    lines, bad = _lines(name), []
    for n, ln in enumerate(lines):
        if not _IF_EL.match(ln.strip()):
            continue
        start = n
        if ln.strip().startswith(")"):                                 # ) else if errorlevel … = 앞 if 블록과 같은 명령의 rc
            j = n - 1
            while j >= 0 and not _IF_EL.match(lines[j].strip()):
                j -= 1
            start = max(j, 0)
        k = _prev_cmd(lines, start - 1)                                # 연속 판정 블록(if errorlevel 2 … if errorlevel 3)은 앞 명령 기준
        prev = lines[k].strip() if k >= 0 else ""
        last = re.sub(r'"[^"]*"', '""', prev).split("|")[-1].strip().split()   # 따옴표 밖 파이프면 마지막 명령의 rc
        first = last[0].lower() if last else ""
        if first == "call" and len(last) > 1:
            first = last[1].lower()
        if first not in LOW_RISK:
            bad.append(f"{name}:{n + 1}: {prev[:70]}")
    return bad


def test_worker_bats_have_no_errorlevel_ge_after_programs():
    bad = [s for w in WORKERS for s in _bad_sites(w)]
    assert not bad, "음수 종료 코드를 성공으로 보는 판정:\n" + "\n".join(bad)


def test_listed_defect_sites_are_covered():
    """결함 찾기 표에 적힌 자리(claude-auto 184·199 · codex-auto 283 · codex-auto-global 221·234 · gemini-auto 282·309·323 ·
    gemini-auto-global 167)의 명령이 정적 검사 대상(LOW_RISK 밖)인지 — 검사가 그 자리를 건너뛰면 위 시험이 공허 통과."""
    need = {"claude-auto.bat": ["call claude -p \"echo ok\"", "post-impl-verify.sh"],
            "codex-auto.bat": ["call codex exec \"echo ok\""],
            "codex-auto-global.bat": ["call codex exec \"echo ok\"", "post-impl-verify.sh"],
            "gemini-auto.bat": ["post-impl-verify.sh", "call gemini -p \"test\"", "review-verdict"],
            "gemini-auto-global.bat": ["call gemini -p \"echo ok\""]}
    for name, keys in need.items():
        text = "\n".join(_lines(name))
        for key in keys:
            assert key in text, (name, key)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows cmd 배치")
@pytest.mark.parametrize("rc", [-1, -1073741819, 1, 0])
def test_fixed_form_detects_negative_rc(tmp_path, rc):
    """고친 형(if not "!errorlevel!"=="0")은 음수·양수 실패를 모두 실패로, 0 만 성공으로 — 옛 형은 음수를 성공으로 본다."""
    bat = tmp_path / "neg.bat"
    bat.write_text("@echo off\r\nsetlocal enabledelayedexpansion\r\n"
                   f"cmd /d /c exit {rc}\r\nif errorlevel 1 (echo OLD=FAIL) else (echo OLD=PASS)\r\n"
                   f"cmd /d /c exit {rc}\r\nif not \"!errorlevel!\"==\"0\" (echo NEW=FAIL) else (echo NEW=PASS)\r\n",
                   encoding="ascii")
    out = subprocess.run(["cmd", "/d", "/c", str(bat)], capture_output=True, text=True, timeout=30,
                         creationflags=NW, stdin=subprocess.DEVNULL).stdout
    assert ("NEW=PASS" if rc == 0 else "NEW=FAIL") in out, out
    if rc < 0:
        assert "OLD=PASS" in out, out                                  # 옛 형의 결함 자체를 재현
