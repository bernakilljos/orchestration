"""R375 1a4f9ad8 부분 판정 보완 (12-19): 01-core plugins 복사 사후 검증.

종전: 원본·대상 파일 «개수» 만 비교 → 같은 개수·다른 내용은 통과 · 재시도 뒤에도 부족하면 [WARN] 만 찍고 rc 0.
지금: robocopy /L(목록 · 복사 없음) 로 원본과 크기·수정 시각이 다른 파일·누락 파일을 대조 → 다르면 재시도 → 그래도 다르면 [FAIL] rc 1.
시험은 01-core 의 plugins-copy·plugins-diff 블록만 떼어 임시 폴더에서 실제 robocopy 로 실행 (복사 단계만 대역으로 실패 흉내).
한계: robocopy 비교는 크기·시각 기준 — 크기·시각까지 같은 내용 변조는 대상 아님 (해시 전수 대조는 설치 시간 부담).
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CORE = ROOT / "setup" / "modules" / "01-core.bat"
windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용 배치")


def _block(s: str, name: str) -> str:
    a, b = s.index(f"rem >>> {name}"), s.index(f"rem <<< {name}")
    return s[a:b]


def _harness(tmp: Path, copy_works: bool) -> Path:
    s = CORE.read_bytes().decode("utf-8").replace("\r\n", "\n")
    copy, diff = _block(s, "plugins-copy"), _block(s, "plugins-diff")
    stub = tmp / "fake-copy.bat"                                   # 복사 단계 대역 (잠긴 파일 등으로 복사 못 함 흉내)
    stub.write_bytes((b'@echo off\r\n' + (b'robocopy %*\r\nexit /b %errorlevel%\r\n' if copy_works else b'exit /b 0\r\n')))
    lines = []
    for ln in copy.splitlines():                                    # /L(대조) 줄은 실제 robocopy 그대로
        if ln.lstrip().lower().startswith("robocopy") and " /L " not in ln:
            ln = ln.replace("robocopy", f'call "{stub}"', 1)
        lines.append(ln)
    body = "\n".join(lines)
    bat = tmp / "core-plugins.bat"
    txt = ("@echo off\nsetlocal enabledelayedexpansion\n"
           f'set "SCRIPT_DIR={tmp / "kit"}\\"\nset "TARGET={tmp / "dst"}"\n'
           f"{body}\n)\necho DONE\nexit /b 0\n\n{diff}\n")
    bat.write_bytes(txt.replace("\n", "\r\n").encode("utf-8"))
    return bat


def _run(bat: Path, tmp: Path):
    env = {**os.environ, "TEMP": str(tmp), "TMP": str(tmp)}
    # 실제 설치와 같은 호출 방식 (setup.bat:204 `call "%MOD%\\01-core.bat"`) — `cmd /c 배치` 직접 실행은
    # 블록 안 call :라벨 뒤 exit /b 1 의 종료 코드가 0 으로 사라지는 cmd 특성이 있음 (12-19 실측: 직접 rc 0 · call rc 1)
    r = subprocess.run(f'cmd /d /c call "{bat}"', capture_output=True, timeout=120, env=env)
    out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    return r.returncode, out


def _tree(tmp: Path):
    p = tmp / "kit" / "plugins" / "a"
    p.mkdir(parents=True)
    (p / "x.md").write_text("source-x-content", encoding="utf-8")
    (p / "y.md").write_text("y", encoding="utf-8")
    d = tmp / "dst" / "plugins" / "a"
    d.mkdir(parents=True)
    return p, d


@windows
def test_same_count_different_content_fails_after_retry(tmp_path):
    """대상에 같은 이름·같은 개수지만 내용(크기)이 다른 파일 + 복사가 계속 안 됨 → 종전 통과, 지금 rc 1."""
    _, d = _tree(tmp_path)
    (d / "x.md").write_text("OLD", encoding="utf-8")
    (d / "y.md").write_text("y", encoding="utf-8")
    rc, out = _run(_harness(tmp_path, copy_works=False), tmp_path)
    assert rc == 1 and "[FAIL] plugins/" in out and "DONE" not in out, out


@windows
def test_missing_file_after_retry_fails_not_warn(tmp_path):
    """재시도 뒤에도 누락 → 종전 [WARN] 뒤 rc 0, 지금 [FAIL] rc 1."""
    _tree(tmp_path)
    rc, out = _run(_harness(tmp_path, copy_works=False), tmp_path)
    assert rc == 1 and "[FAIL] plugins/" in out, out


@windows
def test_normal_copy_matches_and_continues(tmp_path):
    _tree(tmp_path)
    rc, out = _run(_harness(tmp_path, copy_works=True), tmp_path)
    assert rc == 0 and "DONE" in out and "[WARN]" not in out and "[FAIL]" not in out, out
    assert (tmp_path / "dst" / "plugins" / "a" / "x.md").read_text(encoding="utf-8") == "source-x-content"


@windows
def test_target_only_extra_file_is_allowed(tmp_path):
    """대상에만 있는 파일(rc 비트 2)은 실패 아님 — 대상 고유 플러그인 보존."""
    _, d = _tree(tmp_path)
    (d / "mine.md").write_text("target-own", encoding="utf-8")
    rc, out = _run(_harness(tmp_path, copy_works=True), tmp_path)
    assert rc == 0 and "DONE" in out and (d / "mine.md").exists(), out


def test_count_only_check_removed():
    s = CORE.read_text(encoding="utf-8", errors="replace")
    assert "SRC_COUNT" not in s and "/L " in _block(s, "plugins-diff") and "exit /b 1" in _block(s, "plugins-copy")


# ── 12-20 R375 1a4f9ad8 잔여 «재시도 후 부족의 상위 실패 전파 미입증»: setup.bat 이 01-core rc 1 을 실패 단계로 집계하고
#    최종 종료 코드로 넘기는지 — 실제 setup.bat 의 :STEP_RESULT 본문을 그대로 뽑아 실행 (설치 전체는 실행하지 않음)
@pytest.mark.skipif(os.name != "nt", reason="Windows 배치")
@pytest.mark.parametrize("rc,kind,final", [(1, "FAILED", 1), (2, "MISSING", 1), (0, None, 0)])
def test_setup_step_result_propagates_core_failure(tmp_path, rc, kind, final):
    src = (ROOT / "setup" / "setup.bat").read_text(encoding="utf-8", errors="replace").splitlines()
    assert any('call "%MOD%\\01-core.bat"' in l for l in src)
    i = src.index(next(l for l in src if 'call "%MOD%\\01-core.bat"' in l))
    assert src[i + 1].strip() == "call :STEP_RESULT 01-core"          # 01-core 바로 뒤에서 집계
    start = src.index(":STEP_RESULT")
    body = []
    for l in src[start:]:
        body.append(l)
        if l.strip().lower() == "exit /b 0" and len(body) > 3 and "FAILED_STEPS" in "\n".join(body):
            break
    mod = tmp_path / "core_stub.bat"
    mod.write_text("@exit /b %d\r\n" % rc, encoding="ascii")
    bat = tmp_path / "harness.bat"
    bat.write_text("\r\n".join(["@echo off", "setlocal EnableDelayedExpansion", 'set "LOGFILE=%s"' % (tmp_path / "log.txt"),
                                "set ERRORS=0", 'set "FAILED_STEPS="', 'call "%s"' % mod, "call :STEP_RESULT 01-core",
                                "echo STEPS=!FAILED_STEPS!", "set ERR=!ERRORS!", "if !ERR! GTR 1 set ERR=1",
                                "endlocal & exit /b %ERR%", *body]) + "\r\n", encoding="utf-8")
    r = subprocess.run(["cmd", "/c", str(bat)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == final, r.stdout + r.stderr
    if kind:
        assert "01-core[%s rc=%d]" % (kind, rc) in r.stdout
    else:
        assert "STEPS=" in r.stdout and "01-core[" not in r.stdout


# ── 12-21 R375 1a4f9ad8 잔여 «robocopy /L 같은 크기·같은 수정 시각 반례»: 대상 파일이 원본과 크기·시각이 같고 내용만 다르면
#    robocopy 기본 비교(크기·시각)는 «같은 파일» 로 보고 복사·대조 모두 건너뛴다 → 설치 성공인데 내용은 옛것.
#    해결: 실제 복사에 /IS(같은 파일도 복사)·/IT(속성만 다른 파일도 복사) — 대상 내용을 원본으로 항상 덮어씀 (대상에만 있는 파일은 그대로)
@windows
def test_same_size_same_mtime_different_content_is_overwritten(tmp_path):
    p, d = _tree(tmp_path)
    src = p / "x.md"
    dst = d / "x.md"
    dst.write_text("TAMPERED-content", encoding="utf-8")          # 원본 "source-x-content" 와 같은 16바이트
    (d / "y.md").write_text("y", encoding="utf-8")
    assert dst.stat().st_size == src.stat().st_size
    st = src.stat()
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))                # 나노초 그대로 (float 변환 오차가 있으면 robocopy 가 «다름» 으로 봄)
    ys = (p / "y.md").stat()
    os.utime(d / "y.md", ns=(ys.st_atime_ns, ys.st_mtime_ns))
    assert dst.stat().st_mtime_ns == st.st_mtime_ns
    rc, out = _run(_harness(tmp_path, copy_works=True), tmp_path)
    assert rc == 0 and "DONE" in out, out
    assert dst.read_text(encoding="utf-8") == "source-x-content", "크기·시각 같은 변조 파일이 덮어써지지 않음"


@windows
def test_command_names_match_the_sync_table(tmp_path):
    """01-01: 설치가 붙이는 명령 이름은 동기화 정본(sync-plugins.py RENAME_MAP)과 같아야 한다 — 다르면 접두사 없는 명령이 하나씩 더 생긴다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sp_names", ROOT / ".claude/scripts/sync-plugins.py")
    sp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sp)
    want = set()
    for f in (ROOT / "plugins").glob("*/commands/*.md"):
        if f.parts[-3] == "_template":
            continue
        d = tmp_path / "plugins" / f.parts[-3] / "commands"
        d.mkdir(parents=True, exist_ok=True)
        (d / f.name).write_text("x", encoding="utf-8")
        want.add(sp.RENAME_MAP.get(f"{f.parts[-3]}/commands/{f.name}", f.name))
    s = Path(os.environ.get("CORE_SRC") or CORE).read_bytes().decode("utf-8").replace("\r\n", "\n")      # CORE_SRC = 이전 판 역검증
    loop = s[s.index('  for /d %%P in ("%TARGET%\\plugins\\*")'):s.index("  echo       plugins/*/{commands")]
    body = "\n".join(ln for ln in loop.splitlines() if not ln.lstrip().startswith("rem "))
    (tmp_path / ".claude" / "commands").mkdir(parents=True)
    bat = tmp_path / "names.bat"
    bat.write_bytes(f'@echo off\nsetlocal enabledelayedexpansion\nset "TARGET={tmp_path}"\n{body}\nexit /b 0\n'.replace("\n", "\r\n").encode("utf-8"))
    rc, out = _run(bat, tmp_path)
    got = {p.name for p in (tmp_path / ".claude" / "commands").glob("*.md")}
    assert rc == 0 and len(want) > 100 and got == want, (sorted(got ^ want), out)      # noqa: PLR2004 — 표본 하한 (명령 180개 안팎)
