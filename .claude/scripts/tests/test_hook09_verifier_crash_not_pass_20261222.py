"""2026-12-22 R375 — hook-09-ocr-verify.sh 가 검증 도구를 `$(… || true)` 로 돌리고 FAIL/WARN 글자만 찾았다.
도구가 죽으면(ImportError 등 · 판정 글자 없음) 아무 알림 없이 통과로 끝났다 (B1 «검사 0건 = 통과 X»).
docx-visual 은 도구가 죽어도 예전 실행의 _visual/page-*.png 를 «확인 의무» 로 안내했다 (재현: 12-01 PNG 를 오늘 결과처럼).
격리: 임시 프로젝트에 훅 사본 + 가짜 검증 도구 · 실제 docx·Word 없음.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "hook-09-ocr-verify.sh"
SRC = ROOT / "plugins" / "design_ppt" / "hooks" / "hook-09-ocr-verify.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")

CRASH = 'raise ImportError("No module named win32com")\n'
OK_SILENT = "pass\n"


def _proj(tmp_path, tools):
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    shutil.copy2(HOOK, tmp_path / ".claude" / "hooks" / HOOK.name)
    for name, body in tools.items():
        (tmp_path / ".claude" / "scripts" / name).write_text(body, encoding="utf-8")
    (tmp_path / "docs" / "_visual").mkdir(parents=True)
    (tmp_path / "docs" / "a.docx").write_text("x", encoding="utf-8")
    return tmp_path


def _run(proj, cmd="python build-x-doc.py"):
    p = subprocess.run([BASH, str(proj / ".claude" / "hooks" / HOOK.name)],
                       input=json.dumps({"tool_input": {"command": cmd}}), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})   # 가짜 도구의 한글 출력 = utf-8 (콘솔 코드페이지 무관)
    return p.returncode, p.stdout


def test_plugin_source_and_generated_copy_identical():
    assert SRC.read_bytes() == HOOK.read_bytes()


def test_visual_tool_crash_reports_unmeasured_not_stale_png(tmp_path):
    proj = _proj(tmp_path, {"verify-docx-visual.py": CRASH})
    stale = proj / "docs" / "_visual" / "page-1.png"
    stale.write_text("old", encoding="utf-8")
    os.utime(stale, (1764547200, 1764547200))          # 2025-12-01 = 예전 실행 결과
    rc, out = _run(proj)
    assert rc == 0
    assert "page-1.png" not in out                      # 낡은 PNG 를 이번 결과로 안내하지 않음
    assert "docx-visual" in out and "실행 실패" in out and "rc=1" in out


def test_visual_tool_success_lists_only_new_png(tmp_path):
    body = ("import sys, pathlib\n"
            "d = pathlib.Path(sys.argv[1]).parent / '_visual'\n"
            "(d / 'page-4.png').write_text('new')\n")
    proj = _proj(tmp_path, {"verify-docx-visual.py": body})
    stale = proj / "docs" / "_visual" / "page-1.png"
    stale.write_text("old", encoding="utf-8")
    os.utime(stale, (1764547200, 1764547200))
    rc, out = _run(proj)
    assert "page-4.png" in out and "page-1.png" not in out
    assert "실행 실패" not in out


@pytest.mark.parametrize("tool,cmd,label", [
    ("verify-docx-structure.py", "python build-x-doc.py", "docx-structure"),
    ("verify-docx-pages.py", "python build-x-doc.py", "docx-pages"),
    ("verify-image-fit.py", "python build-x-diagrams.py", "fit"),
    ("verify-ppt-overflow.py", "python build-x-ppt.py", "OCR Verify"),
])
def test_other_verifier_crash_is_reported(tmp_path, tool, cmd, label):
    proj = _proj(tmp_path, {tool: CRASH})
    rc, out = _run(proj, cmd)
    assert rc == 0
    assert f"[hook-09 {label}]" in out and "실행 실패" in out


def test_verifier_normal_fail_keeps_existing_message(tmp_path):
    """대조군: 도구가 판정(FAIL)을 내고 rc 1 로 끝나면 기존 실패 안내 그대로 · 실행 실패 알림 없음."""
    proj = _proj(tmp_path, {"verify-docx-structure.py": "print('FAIL: 빈 paragraph 5')\nraise SystemExit(1)\n"})
    rc, out = _run(proj)
    assert "paragraph 구조 검증 실패" in out and "실행 실패" not in out


def test_verifier_silent_pass_is_silent(tmp_path):
    """대조군: 도구가 정상 종료(rc 0)하고 판정 글자가 없으면 지금처럼 조용히."""
    proj = _proj(tmp_path, {"verify-docx-structure.py": OK_SILENT})
    rc, out = _run(proj)
    assert out.strip() == ""
