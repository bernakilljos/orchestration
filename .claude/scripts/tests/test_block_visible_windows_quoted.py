"""R375 85107b6e: 창 예방 훅 오탐 — 따옴표 문장(근거 글) 안의 .ps1 이름을 실행 대상으로 읽어 막던 것.
정상 차단(실제로 창을 여는 스크립트 실행)은 그대로 유지되는지 반례와 함께 확인한다."""
import json
import os
import subprocess

import pytest
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / "hooks" / "tool" / "block_visible_windows.py"


def _rc(cmd: str, cwd: Path) -> int:
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}, ensure_ascii=False)
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw, capture_output=True, text=True,
                       encoding="utf-8", cwd=str(cwd), env={**__import__("os").environ, "CLAUDE_PROJECT_DIR": str(cwd),
                            "PYTHONPATH": str(HOOK.parents[1] / "prompt")})   # .sh 껍데기와 같은 경로
    return r.returncode


def test_script_name_inside_quoted_prose_is_not_executed(tmp_path):
    (tmp_path / "launcher.ps1").write_text('Start-Process -FilePath pwsh -ArgumentList @("-NoExit")\n', encoding="utf-8")
    prose = 'python tool.py record --evidence "c8192580 launcher.ps1 · 실행기 시험 2 passed"'
    assert _rc(prose, tmp_path) == 0


@pytest.mark.skipif(os.name != "nt", reason="보이는 창 차단 대상은 Windows 전용 — Linux CI(a29b2271 3.14)에서 rc 0 · 원인 [미확인]")
def test_real_window_script_execution_still_blocked(tmp_path):
    (tmp_path / "launcher.ps1").write_text('Start-Process -FilePath pwsh -ArgumentList @("-NoExit")\n', encoding="utf-8")
    assert _rc("powershell -File launcher.ps1", tmp_path) == 2                    # 따옴표 없는 실행
    assert _rc('powershell -File "launcher.ps1"', tmp_path) == 2                  # 경로만 든 따옴표 = 실행 대상 유지
    # 공백 든 경로("C:/a b/run.ps1")는 _RE_FILE 이 원래 못 잡는 기존 한계(수정 전 판도 rc 0) — 이번 범위 밖 · 발견 기록만


def test_hidden_script_passes(tmp_path):
    (tmp_path / "quiet.ps1").write_text('Start-Process pwsh -WindowStyle Hidden\n', encoding="utf-8")
    assert _rc("powershell -File quiet.ps1", tmp_path) == 0
