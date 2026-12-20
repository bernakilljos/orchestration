"""R375 996f622c — 예약 작업 공통 숨김 실행 (사용자 12-15 1안 승인).

run-hidden.vbs: 종료 코드 전달 · 한글·공백 경로 · 인자 전달 · 대상 없음 = 9009 + 로그 1줄.
_task-run-hidden.ps1: 실제 예약 작업 왕복(등록→감싸기→중복 감싸기 X→롤백)은 이 PC 스케줄러를 바꾸므로
ORCH_TEST_SCHTASKS=1 일 때만 (회귀 게이트 기본 실행에서는 건너뜀 · 단독 실측 때 켬)."""
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
VBS = ROOT / ".claude" / "scripts" / "run-hidden.vbs"
PS1 = ROOT / "setup" / "modules" / "_task-run-hidden.ps1"

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not shutil.which("wscript"), reason="Windows wscript 전용")


def _copy_launcher(tmp_path: Path) -> Path:
    """운영 로그(.claude/logs)를 건드리지 않게 tmp/<a>/scripts/run-hidden.vbs 로 복사 (로그 = tmp/<a>/logs)."""
    d = tmp_path / "kit 한글" / "scripts"
    d.mkdir(parents=True)
    dst = d / "run-hidden.vbs"
    shutil.copy2(VBS, dst)
    return dst


def _run(vbs: Path, *args: str) -> int:
    return subprocess.run(["wscript.exe", "//B", "//NoLogo", str(vbs), *args], timeout=60).returncode


def test_exit_code_args_and_korean_space_path(tmp_path):
    vbs = _copy_launcher(tmp_path)
    work = tmp_path / "작업 폴더"
    work.mkdir()
    out = work / "out.txt"
    bat = work / "대상 스크립트.bat"
    bat.write_bytes(b'@echo off\r\necho %~1^|%~2> "%~dp0out.txt"\r\nexit /b 7\r\n')
    assert _run(vbs, str(bat), "first arg", "two") == 7
    assert out.read_text(encoding="ascii", errors="replace").strip() == "first arg|two"


def test_missing_target_returns_9009_and_logs(tmp_path):
    vbs = _copy_launcher(tmp_path)
    missing = tmp_path / "없음" / "x.bat"
    assert _run(vbs, str(missing)) == 9009
    log = vbs.parent.parent / "logs" / "run-hidden.log"
    assert "rc=9009 target missing" in log.read_text(encoding="utf-8")


def test_no_target_returns_2(tmp_path):
    assert _run(_copy_launcher(tmp_path)) == 2


@pytest.mark.skipif(os.environ.get("ORCH_TEST_SCHTASKS") != "1", reason="실제 스케줄러 변경 — 단독 실측 때만")
def test_task_wrap_idempotent_and_revert_roundtrip(tmp_path):
    name = f"OrcaTest_RunHidden_{uuid.uuid4().hex[:8]}"
    work = tmp_path / "작업 폴더"
    work.mkdir()
    bat = work / "대상.bat"
    bat.write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass"]
    q = ps + ["-Command", f"(Get-ScheduledTask -TaskName '{name}').Actions[0] | ForEach-Object {{ $_.Execute + '|' + $_.Arguments }}"]
    try:
        r = subprocess.run(["schtasks", "/create", "/tn", name, "/tr", f'"{bat}"', "/sc", "DAILY", "/st", "04:00", "/f"],
                           capture_output=True, timeout=60)
        assert r.returncode == 0, r.stderr
        for _ in range(2):                                     # 두 번 = 중복 감싸기 X
            assert subprocess.run(ps + ["-File", str(PS1), "-TaskName", name, "-Vbs", str(VBS)], timeout=60).returncode == 0
        got = subprocess.run(q, capture_output=True, text=True, timeout=60).stdout.strip()
        assert got.lower().startswith("wscript.exe|") and got.count("run-hidden.vbs") == 1 and str(bat) in got
        assert subprocess.run(ps + ["-File", str(PS1), "-TaskName", name, "-Revert"], timeout=60).returncode == 0
        got = subprocess.run(q, capture_output=True, text=True, timeout=60).stdout.strip()
        assert "wscript" not in got.lower() and str(bat) in got
    finally:
        subprocess.run(["schtasks", "/delete", "/tn", name, "/f"], capture_output=True, timeout=60)


def test_vbs_syntax_check_without_running(tmp_path):
    """12-15 게이트 be0bdc5a: .vbs = 문법 검사기 없음 → 미검증으로 거부. vbs_syntax_problem 은 실행 없이 컴파일만 확인.
    결함 주입(End If 누락) = 오류 · 정상 = "" · 부작용 0 (원래 문장이 실행됐다면 marker 파일이 생김)."""
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    marker = tmp_path / "ran.txt"
    good = tmp_path / "good.vbs"
    good.write_text("Option Explicit\r\nDim f\r\nSet f = CreateObject(\"Scripting.FileSystemObject\")\r\n"
                    f"f.CreateTextFile \"{marker}\"\r\n", encoding="ascii")
    assert iv.vbs_syntax_problem(good) == "" and not marker.exists()
    bad = tmp_path / "bad.vbs"
    bad.write_text("Option Explicit\r\nDim x\r\nIf x Then\r\n  x = 1\r\n", encoding="ascii")
    why = iv.vbs_syntax_problem(bad)
    assert "compilation error" in why or "컴파일 오류" in why, why   # 오류 문구는 Windows 표시 언어를 따른다
    assert iv.vbs_syntax_problem(VBS) == ""


def test_vbs_off_switch_and_missing_checker_never_pass(tmp_path, monkeypatch):
    """b075cb07-2: 검사 끄기(ORCH_VBS_SYNTAX=off)·검사기 없음 = 통과가 아니라 미검증 → 게이트 unverified(커밋 차단).
    문법 오류 파일도 «통과»로 바뀌지 않음 · 운영 설정 파일에 이 변수를 넣지 않음 (시험 설정 유출 0)."""
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    bad = tmp_path / "bad.vbs"
    bad.write_text("Option Explicit\r\nDim x\r\nIf x Then\r\n  x = 1\r\n", encoding="ascii")
    for val in ("off", "0", "false", "no"):
        monkeypatch.setenv("ORCH_VBS_SYNTAX", val)
        assert iv.vbs_syntax_problem(bad) is None          # None = 미검증 ("" = 통과 아님)
    monkeypatch.delenv("ORCH_VBS_SYNTAX")
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)   # 검사기 없는 PC
    assert iv.vbs_syntax_problem(bad) is None
    monkeypatch.undo()
    monkeypatch.setenv("ORCH_VBS_SYNTAX", "off")
    rel = ".claude/scripts/run-hidden.vbs"
    chk = iv.staged_syntax_check(ROOT, [rel])
    assert chk["errors"] == [] and rel not in chk["checked"] and any(rel in u for u in chk["unchecked"])
    res = {}
    iv._syntax_verdict(res, chk)
    assert res["status"] == "unverified"                    # 커밋 차단 판정
    for cfg in (ROOT / ".claude" / "settings.json", ROOT / ".claude" / "settings.local.json"):
        if cfg.exists():
            assert "ORCH_VBS_SYNTAX" not in cfg.read_text(encoding="utf-8")
