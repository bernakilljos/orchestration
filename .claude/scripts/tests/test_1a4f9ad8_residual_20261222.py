"""R375 1a4f9ad8 잔여 «robocopy /L 동일 크기·시각 반례 및 상위 실패 시험 확인» 보완 (12-22).

기존 시험(test_1a4f9ad8_plugins_copy_verify_20261219)은 plugins 블록을 떼어 낸 대역 하네스로 «덮어쓰기» 를 확인했다.
여기서는 실제 robocopy 명령으로 (1) /IS·/IT·/IM 이 효과가 있는 이유(없으면 건너뜀)를 역으로 증명하고
(2) 01-core.bat 의 실제 복사 줄 전부(4곳)에 세 플래그가 있는지 파싱해 같은 반례에 적용하며
(3) 실제 01-core.bat 를 실행해 robocopy rc>=8 이 rc 1 이 되고 setup.bat 의 :STEP_RESULT 집계까지 이어지는지 본다.
전부 실제 실행 (mock 없음 · 파일은 TemporaryDirectory 안).
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CORE = ROOT / "setup" / "modules" / "01-core.bat"
SETUP = ROOT / "setup" / "setup.bat"
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용")
FLAGS = ("/IS", "/IT", "/IM")


def _copy_lines():
    """01-core.bat 에서 kit 원본 → 대상 복사 robocopy 줄 (/L 대조·백업·fanout 제외)."""
    out = []
    for ln in CORE.read_text(encoding="utf-8", errors="replace").splitlines():
        s = ln.strip()
        if s.lower().startswith("robocopy") and '"%SCRIPT_DIR%' in s and "/E" in s and " /L " not in s:
            out.append(s)
    return out


def _flags_of(line):
    return re.findall(r"\s(/[A-Za-z]+(?::\S+)?)", line)


def _mkpair(tmp: Path):
    src, dst = tmp / "src", tmp / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "x.md").write_text("source-x-content", encoding="utf-8")
    (dst / "x.md").write_text("TAMPERED-content", encoding="utf-8")     # 같은 16바이트
    (dst / "only.md").write_text("target-only", encoding="utf-8")
    st = (src / "x.md").stat()
    os.utime(dst / "x.md", ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (dst / "x.md").stat().st_mtime_ns == st.st_mtime_ns
    assert (dst / "x.md").stat().st_size == st.st_size
    return src, dst


def _robocopy(src, dst, flags):
    r = subprocess.run(["robocopy", str(src), str(dst), "/E", *flags, "/NFL", "/NDL", "/NJH", "/NJS", "/NP"],
                       capture_output=True)
    return r.returncode


@windows
def test_robocopy_without_IS_skips_same_size_same_mtime_file():
    """역증명(실제): /IS 없는 기본 복사는 크기·시각이 같은 변조 파일을 «같음» 으로 건너뛴다 (결함 재현)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        src, dst = _mkpair(Path(t))
        rc = _robocopy(src, dst, [])
        assert rc < 8
        assert (dst / "x.md").read_text(encoding="utf-8") == "TAMPERED-content"


@windows
def test_robocopy_with_IS_IT_IM_overwrites_and_keeps_target_only_file():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        src, dst = _mkpair(Path(t))
        rc = _robocopy(src, dst, list(FLAGS))
        assert rc < 8
        assert (dst / "x.md").read_text(encoding="utf-8") == "source-x-content"
        assert (dst / "only.md").read_text(encoding="utf-8") == "target-only"


def test_every_kit_copy_line_has_IS_IT_IM():
    """01-core.bat 의 kit → 대상 복사 줄 전부 (.claude · .claude-plugin · plugins 1차 · 재시도) 에 /IS /IT /IM."""
    text = CORE.read_text(encoding="utf-8", errors="replace").splitlines()
    cp = [l.strip() for l in text if l.strip().lower().startswith("robocopy") and '"%SCRIPT_DIR%' in l and "/E" in l and " /L " not in l]
    assert len(cp) >= 4, cp
    for l in cp:
        fl = {f.upper() for f in _flags_of(l)}
        assert set(FLAGS) <= fl, l


@windows
@pytest.mark.parametrize("idx", range(4))
def test_each_parsed_copy_line_overwrites_and_stripped_line_does_not(idx):
    """파싱한 실제 복사 줄의 옵션을 실제 robocopy 에 적용 → 덮어씀 · 세 플래그를 뺀 옵션(결함 주입)이면 건너뜀."""
    text = CORE.read_text(encoding="utf-8", errors="replace").splitlines()
    cp = [l.strip() for l in text if l.strip().lower().startswith("robocopy") and '"%SCRIPT_DIR%' in l and "/E" in l and " /L " not in l]
    flags = [f for f in _flags_of(cp[idx]) if f.upper() in ("/E", "/IS", "/IT", "/IM")]
    assert {"/IS", "/IT", "/IM"} <= {f.upper() for f in flags}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        src, dst = _mkpair(Path(t))
        assert _robocopy(src, dst, [f for f in flags if f.upper() != "/E"]) < 8
        assert (dst / "x.md").read_text(encoding="utf-8") == "source-x-content"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        src, dst = _mkpair(Path(t))
        bad = [f for f in flags if f.upper() not in ("/E", "/IS", "/IT", "/IM")]   # 결함 주입: 세 플래그 전부 제거 (하나씩 빼면 /IM 이 변경시각(ChangeTime) 차이로 우연히 덮어써 비결정적)
        assert _robocopy(src, dst, bad) < 8
        assert (dst / "x.md").read_text(encoding="utf-8") == "TAMPERED-content"


def _step_result_body():
    src = SETUP.read_text(encoding="utf-8", errors="replace").splitlines()
    start = src.index(":STEP_RESULT")
    body = []
    for l in src[start:]:
        body.append(l)
        if l.strip().lower() == "exit /b 0" and len(body) > 3 and "FAILED_STEPS" in "\n".join(body):
            break
    return body


def _run_real_core(tmp: Path, kit: Path):
    """실제 01-core.bat 를 setup.bat 과 같은 call 방식으로 실행 → :STEP_RESULT 집계 → 최종 rc."""
    target = tmp / "target"
    target.mkdir()
    bat = tmp / "harness.bat"
    lines = ["@echo off", "setlocal EnableDelayedExpansion", 'set "LOGFILE=%s"' % (tmp / "log.txt"),
             "set ERRORS=0", 'set "FAILED_STEPS="',
             'call "%s" "%s" "%s\\"' % (CORE, target, kit), "call :STEP_RESULT 01-core",
             "echo STEPS=!FAILED_STEPS!", "set ERR=!ERRORS!", "if !ERR! GTR 1 set ERR=1",
             "endlocal & exit /b %ERR%", *_step_result_body()]
    bat.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    env = {**os.environ, "TEMP": str(tmp), "TMP": str(tmp)}
    r = subprocess.run(f'cmd /d /c call "{bat}"', capture_output=True, timeout=180, env=env)
    return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")


@windows
def test_real_core_robocopy_rc_ge8_becomes_rc1_and_setup_counts_it():
    """kit 에 .claude 가 없어 robocopy rc>=8 → 실제 01-core.bat rc 1 → :STEP_RESULT 가 01-core[FAILED rc=1] 집계 · 최종 rc 1."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        kit = tmp / "kit"
        kit.mkdir()                                                    # .claude 없음
        rc, out = _run_real_core(tmp, kit)
        assert "[FAIL] .claude copy failed" in out, out
        assert "01-core[FAILED rc=1]" in out, out
        assert rc == 1, out


@windows
def test_real_core_success_path_has_no_failure_and_overwrites_same_size_file():
    """정상 kit(.claude 1파일)로 실제 01-core.bat 실행 → rc 0 · 집계 없음 · 같은 크기·시각 변조 대상 파일이 덮어써짐 (end-to-end)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        kit = tmp / "kit"
        (kit / ".claude").mkdir(parents=True)
        (kit / ".claude" / "x.md").write_text("source-x-content", encoding="utf-8")
        tgt = tmp / "target" / ".claude"
        tgt.mkdir(parents=True)
        (tgt / "x.md").write_text("TAMPERED-content", encoding="utf-8")
        st = (kit / ".claude" / "x.md").stat()
        os.utime(tgt / "x.md", ns=(st.st_atime_ns, st.st_mtime_ns))
        # _run_real_core 가 target 을 만들므로 미리 만든 target 을 쓰도록 직접 구성
        bat = tmp / "h.bat"
        bat.write_bytes(('@echo off\r\nsetlocal EnableDelayedExpansion\r\ncall "%s" "%s" "%s\\"\r\nexit /b %%errorlevel%%\r\n'
                         % (CORE, tmp / "target", kit)).encode("utf-8"))
        env = {**os.environ, "TEMP": str(tmp), "TMP": str(tmp)}
        r = subprocess.run(f'cmd /d /c call "{bat}"', capture_output=True, timeout=180, env=env)
        out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
        assert r.returncode == 0, out
        assert (tgt / "x.md").read_text(encoding="utf-8") == "source-x-content", out


@windows
def test_mutation_without_exit_on_rc_ge8_is_not_propagated():
    """역검증(실제): .claude 복사 실패 분기의 `exit /b 1` 을 주석 처리한 사본 01-core 는 rc 0 → 상위가 실패를 못 본다 (위 시험이 잡는 결함)."""
    global CORE
    s = CORE.read_text(encoding="utf-8")
    i = s.index("if errorlevel 8 (")
    j = s.index("exit /b 1", i)
    mut = s[:j] + "rem " + s[j:]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        mp = tmp / "core_mut.bat"
        mp.write_bytes(mut.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
        kit = tmp / "kit"
        kit.mkdir()
        sub = tmp / "w"
        sub.mkdir()
        orig = CORE
        CORE = mp
        try:
            rc, out = _run_real_core(sub, kit)
        finally:
            CORE = orig
        assert rc == 0 and "01-core[FAILED" not in out, out
