# -*- coding: utf-8 -*-
"""kit 배치의 «chcp 65001 뒤 한글 줄에서 cmd 가 다음 줄 위치를 잘못 읽는» 결함 (2026-12-23).

증상: cmd.exe 가 코드페이지 949 콘솔에서 시작한 뒤 배치 안에서 `chcp 65001` 로 바꾸면, UTF-8 한글 줄 다음 줄의
시작 위치가 어긋나 줄 중간이 명령으로 실행된다 («'스크립트:' is not recognized»). 그 프로세스가 처음부터 65001 에서
시작했으면 생기지 않는다. `call` 로 불린 하위 배치도 같은 프로세스라 똑같이 어긋난다.

고친 꼴 (정본 = 아래 BLOCK · 대상 배치의 2~5행에 글자 그대로):
    chcp 65001 >nul
    rem [orch-cp65001-relaunch] ...
    if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%
    set "ORCH_CP65001="
 = 65001 로 바꾼 콘솔에서 자기 자신을 새 cmd 로 다시 실행 (그 cmd 는 65001 에서 시작) · 종료 코드·인자 그대로 전달 ·
   표식은 재실행된 쪽이 바로 지운다 (새 콘솔로 띄운 자식이 표식만 물려받아 재실행을 건너뛰는 일 방지 → 하위 배치도 각자 재실행).

역검증: ORCH_TEST_CHCP_OLD=<고치기 전 판 폴더 (저장소와 같은 상대 경로)> 로 돌리면 정적 검사·어긋남 검사가 실패해야 한다.
실제 설치·예약 등록 배치는 실행하지 않는다 — 대상 배치의 머리(1~5행)만 떼어 합성 배치에 붙여 tmp 에서 실행한다.
"""
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OLD = os.environ.get("ORCH_TEST_CHCP_OLD")
SRC = Path(OLD) if OLD else ROOT
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 배치 전용")

BLOCK = [
    b"chcp 65001 >nul",
    b"rem [orch-cp65001-relaunch] cmd started in cp949 misreads the next-line offset after UTF-8 lines once chcp 65001 runs -"
    b" re-run self in a cmd that starts in 65001. Keep these 4 lines identical in every bat (test_bat_cp65001_relaunch_20261223.py).",
    b'if not "%ORCH_CP65001%"=="1" setlocal & set "ORCH_CP65001=1" & "%ComSpec%" /d /c ^""%~f0" %*^" & call exit /b %%^errorlevel%%',
    b'set "ORCH_CP65001="',
]
OLD_HEAD = b"@echo off\r\nchcp 65001 >nul\r\n"
NEW_HEAD = b"@echo off\r\n" + b"\r\n".join(BLOCK) + b"\r\n"


def _is_target(raw: bytes) -> bool:
    """대상 = `chcp 65001` 을 부르고 그 뒤에 비ASCII 바이트가 있는 배치."""
    at = raw.lower().find(b"chcp 65001")
    return at >= 0 and any(c > 127 for c in raw[at:])


def _targets():
    if OLD:
        files = [p for ext in ("*.bat", "*.cmd") for p in SRC.rglob(ext)]
    else:
        r = subprocess.run(["git", "ls-files", "-z", "*.bat", "*.cmd"], cwd=ROOT, capture_output=True, creationflags=NW)
        names = [n.decode("utf-8") for n in r.stdout.split(b"\0") if n] if r.returncode == 0 else []
        files = [ROOT / n for n in names] or [p for d in (ROOT, ROOT / "setup", ROOT / "setup" / "modules", ROOT / ".claude" / "scripts")
                                              for p in d.glob("*.bat")]
    return sorted(p for p in files if p.is_file() and _is_target(p.read_bytes()))


def _head() -> bytes:
    """실제 대상 배치(install_codex.bat)의 머리 — 새 꼴이면 1~5행, 옛 꼴이면 chcp 줄까지."""
    lines = (SRC / "install_codex.bat").read_bytes().split(b"\r\n")
    return b"\r\n".join(lines[:5] if lines[1:5] == BLOCK else lines[:2]) + b"\r\n"


def _run(line: str, env=None, stdin=None):
    r = subprocess.run("cmd /d /c " + line, capture_output=True, env=env, timeout=120, creationflags=NW,
                       **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").replace("\r\n", "\n")


def _bodies(n=12):
    """한글 echo 줄 묶음 n개 (고정 씨앗) — 줄마다 L번호를 붙여 어긋남을 번호 순서로 판정한다."""
    rnd = random.Random(20261223)
    syll = "가나다라마바사아자차카타파하간격분스크립트등록완료해제확인상태로그"
    out = []
    for _ in range(n):
        rows = []
        for i in range(rnd.randint(6, 10)):
            text = "".join(rnd.choice(syll + "  :1A[") for _ in range(rnd.randint(2, 16)))
            rows.append(("echo L%02d %s" % (i, text)).encode("utf-8"))
        out.append(b"\r\n".join(rows + [b"echo END"]) + b"\r\n")
    return out


M1 = "echo L00      간격: 1분\r\necho L01      스크립트: x\r\necho END\r\n".encode("utf-8")   # 12-23 최소 재현


def _labels(body: bytes):
    return [ln[5:8].decode() for ln in body.split(b"\r\n") if ln.startswith(b"echo ")]


def _aligned(out: str, *bodies: bytes) -> bool:
    want = [x for b in bodies for x in _labels(b)]
    got = [ln[:3] for ln in out.split("\n") if re.match(r"(L\d\d|END)\b", ln)]
    return got == want and "is not recognized" not in out


def _misaligned(tmp: Path, head: bytes, start_cp=949):
    bad = []
    for i, body in enumerate([M1] + _bodies()):
        bat = tmp / ("s%02d.bat" % i)
        bat.write_bytes(head + body)
        rc, out = _run(f'chcp {start_cp} >nul & "{bat}"')
        if rc != 0 or not _aligned(out, body):
            bad.append(i)
    return bad


# ── 정적 검사 ────────────────────────────────────────────────────────────────

def test_every_target_bat_starts_with_the_relaunch_block():
    targets = _targets()
    assert len(targets) >= 40, len(targets)
    miss = []
    for p in targets:
        raw = p.read_bytes()
        lines = raw.split(b"\r\n")
        first_ko = next(i for i, ln in enumerate(lines) if any(c > 127 for c in ln))
        if lines[0].strip().lower() != b"@echo off" or lines[1:5] != BLOCK or first_ko < 5 \
                or raw.count(b"\n") != raw.count(b"\r\n"):
            miss.append(p.relative_to(SRC).as_posix())
    assert not miss, "재실행 꼴 없음 %d/%d: %s" % (len(miss), len(targets), miss)


def test_block_is_ascii_and_passes_the_bat_checker():
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    assert all(max(ln) < 128 for ln in BLOCK)
    assert iv.bat_syntax_problems(NEW_HEAD + b"echo x\r\n") == []


def test_no_target_switches_codepage_again_outside_the_block():
    """블록 밖에 최상위 `chcp 65001` 줄이 또 있으면 꼴이 둘이 된다 (echo 로 다른 파일에 쓰는 줄은 제외)."""
    if OLD:
        pytest.skip("옛 판은 블록이 없음 — 정적 검사가 판정")
    dup = [p.relative_to(SRC).as_posix() for p in _targets()
           if any(ln.strip().lower().startswith(b"chcp ") for ln in p.read_bytes().split(b"\r\n")[5:])]
    assert not dup, dup


# ── 실행 재현 (합성 배치 · 실제 대상 배치의 머리 사용) ────────────────────────────

def test_control_old_form_misaligns_when_cmd_starts_in_949(tmp_path):
    """대조: 옛 꼴은 949 시작에서 어긋난다 — 재현이 안 되는 PC(콘솔 기본값이 한 바이트 코드페이지 등)에서는 건너뛴다."""
    bad = _misaligned(tmp_path, OLD_HEAD)
    if not bad:
        pytest.skip("이 PC 에서는 옛 꼴도 어긋나지 않음 (재현 조건 아님)")
    assert 0 in bad or len(bad) >= 3, bad


@pytest.mark.parametrize("start_cp", [949, 437, 65001])
def test_kit_head_reads_every_korean_line_in_order(tmp_path, start_cp):
    bad = _misaligned(tmp_path, _head(), start_cp)
    assert not bad, "어긋난 묶음 %d/13: %s" % (len(bad), bad)


def test_kit_head_in_a_cmd_that_already_switched_to_65001(tmp_path):
    """949 에서 시작한 cmd 가 먼저 chcp 65001 을 한 뒤 실행 (대화형 창에서 두 번째 실행 · 상위 배치가 바꾼 뒤 call) —
    «지금 코드페이지가 65001 이면 재실행 생략» 방식은 여기서 어긋난다."""
    bat = tmp_path / "t.bat"
    bat.write_bytes(_head() + M1)
    rc, out = _run(f'chcp 949 >nul & chcp 65001 >nul & "{bat}" & "{bat}"')
    assert _aligned(out, M1, M1), out


@pytest.mark.parametrize("code", [0, 7, -1])
def test_exit_code_passes_through(tmp_path, code):
    bat = tmp_path / "rc.bat"
    bat.write_bytes(_head() + M1 + b"exit /b %d\r\n" % code)
    rc, out = _run(f'chcp 949 >nul & "{bat}"')
    assert rc == code & 0xFFFFFFFF, (rc, out)


def test_exit_code_of_last_command_passes_when_no_explicit_exit(tmp_path):
    bat = tmp_path / "fall.bat"
    bat.write_bytes(_head() + M1 + b'"%ComSpec%" /d /c exit 5\r\n')
    assert _run(f'chcp 949 >nul & "{bat}"')[0] == 5


def test_arguments_and_script_path_with_spaces_and_specials(tmp_path):
    d = tmp_path / "dir with (1) & space"
    d.mkdir()
    bat = d / "ar g.bat"
    bat.write_bytes(_head() + M1 + b'echo "[%~1][%~2][%~3][%~4][%~5][%~6]"\r\necho "SELF=%~f0"\r\n')
    rc, out = _run(f'chcp 949 >nul & "{bat}" "a b" c "d&e (f)" g)h "C:\\Program Files (x86)\\x y" "한글 경로"')
    assert rc == 0, out
    assert '"[a b][c][d&e (f)][g)h][C:\\Program Files (x86)\\x y][한글 경로]"' in out, out
    assert f'"SELF={bat}"' in out, out
    rc, out = _run(f'chcp 949 >nul & "{bat}"')
    assert '"[][][][][][]"' in out, out


def test_stdin_reaches_the_script(tmp_path):
    bat = tmp_path / "in.bat"
    bat.write_bytes(_head() + M1 + b"set /p X=\r\necho GOT=%X%\r\n")
    rc, out = _run(f'chcp 949 >nul & "{bat}"', stdin=b"hello\r\n")
    assert "GOT=hello" in out, out


def test_parent_call_keeps_exit_code_and_marker_does_not_leak(tmp_path):
    """상위(지연 확장 켬 · 949 시작)가 하위를 두 번 call 하고 종료 코드를 읽는다 — setup.bat → 모듈 구조."""
    child = tmp_path / "child.bat"
    child.write_bytes(_head() + b"setlocal enabledelayedexpansion\r\n" + M1 + b"exit /b 7\r\n")
    parent = tmp_path / "parent.bat"
    parent.write_bytes(_head() + b"setlocal enabledelayedexpansion\r\n" + M1
                       + f'call "{child}" "x y"\r\necho RC1=!errorlevel!\r\ncall "{child}"\r\necho RC2=!errorlevel!\r\n'.encode()
                       + b'if defined ORCH_CP65001 echo RCLEAK\r\n' + M1)
    rc, out = _run(f'chcp 949 >nul & "{parent}" & set ORCH_CP65001')
    assert _aligned(out, M1, M1, M1, M1), out
    assert "RC1=7" in out and "RC2=7" in out and "RCLEAK" not in out, out
    assert "ORCH_CP65001=" not in out, out   # 바깥 cmd 환경에 표식이 남지 않음


def test_works_when_path_has_only_system32(tmp_path):
    bat = tmp_path / "p.bat"
    bat.write_bytes(_head() + M1 + b"exit /b 3\r\n")
    env = dict(os.environ, PATH=os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"))
    r = subprocess.run([os.environ.get("ComSpec", "cmd.exe"), "/d", "/c", str(bat)], env=env, capture_output=True,
                       timeout=60, creationflags=NW, stdin=subprocess.DEVNULL)
    assert r.returncode == 3 and _aligned(r.stdout.decode("utf-8", "replace").replace("\r\n", "\n"), M1)


# ── 12-24 00:15 같은 종류 (D21): chcp 없이 주석 밖 줄에 한글이 있는 배치 — 949 콘솔에서 한글 인자·출력이 깨짐 ──
#   재현(scratchpad/argkr): chcp 없는 배치가 python 에 넘긴 "당신은 24/7 자동 개발" → '?뱀떊?\x80 24/7 ?먮룞 媛쒕컻' · chcp 65001 이면 정상
#   실사용: setup/scripts/auto-dev-wrapper.bat 가 claude 에 한글 프롬프트를 넘김(작업 스케줄러 = 949) · orca-10min-loop 등 한글 echo·title
KO_OLD = os.environ.get("ORCH_TEST_CHCP_KO_OLD")
KO_SRC = Path(KO_OLD) if KO_OLD else ROOT
_REM = re.compile(rb"\s*(@?rem\b|::)", re.I)


def _ko_outside_comments(raw: bytes) -> bool:
    return any(any(c > 127 for c in ln) and not _REM.match(ln) for ln in raw.split(b"\r\n"))


def _ko_files():
    if KO_OLD:
        return sorted(p for p in KO_SRC.rglob("*.bat") if p.is_file())
    r = subprocess.run(["git", "ls-files", "-z", "*.bat", "*.cmd"], cwd=ROOT, capture_output=True, creationflags=NW)
    return sorted(ROOT / n.decode("utf-8") for n in r.stdout.split(b"\0") if n)


def test_bat_with_korean_outside_comments_has_relaunch_block():
    bad = [str(p.relative_to(KO_SRC)) for p in _ko_files()
           if _ko_outside_comments(p.read_bytes()) and p.read_bytes().split(b"\r\n")[1:5] != BLOCK]
    assert not bad, bad


@pytest.mark.parametrize("name", ["setup/scripts/auto-dev-wrapper.bat", ".claude/scripts/orca-10min-loop.bat"])
def test_korean_argument_reaches_program_when_cmd_starts_in_949(tmp_path, name):
    """실제 배치 머리(새 꼴 = 1~5행 · 옛 꼴 = 1행) + 한글 인자를 python 에 넘기는 줄 — 949 시작 cmd 에서 글자 그대로 도착해야 한다."""
    lines = (KO_SRC / name).read_bytes().split(b"\r\n")
    head = lines[:5] if lines[1:5] == BLOCK else lines[:1]
    want = "당신은 24/7 자동 개발"
    bat = tmp_path / "ko_arg.bat"
    bat.write_bytes(b"\r\n".join([*head, b"@echo off",
                                  ('"%s" -X utf8 -c "import sys;print(ascii(sys.argv[1]))" "%s"' % (sys.executable, want)).encode("utf-8"),
                                  b""]))
    rc, out = _run(f'chcp 949 >nul & "{bat}"')
    assert ascii(want) in out, out
