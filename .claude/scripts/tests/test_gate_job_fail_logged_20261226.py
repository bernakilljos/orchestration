"""영역3 #9: gate-isolated._kill_on_close_job 이 작업 객체 연결에 실패하면 아무 기록 없이 None 만 돌려줘,
게이트를 멈췄을 때 시험 자식이 남는 이유를 알 수 없었다 → 실패 단계를 stderr 와 _RUN_INFO 에 남긴다.
환경 변수 GI_PATH 로 옛 판 지정 (역검증)."""
import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GI = os.environ.get("GI_PATH") or str(ROOT / ".claude" / "scripts" / "gate-isolated.py")
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows 작업 객체")


def _load():
    spec = importlib.util.spec_from_file_location("gi_jobfail", GI)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _dead_pid():
    return 0          # System Idle 의사 pid — OpenProcess 가 항상 실패 (ERROR_INVALID_PARAMETER)


def test_open_process_failure_is_logged(capsys):
    m = _load()
    m._RUN_INFO.clear()
    assert m._kill_on_close_job(_dead_pid()) is None
    err = capsys.readouterr().err
    assert "작업 객체 실패 (OpenProcess" in err


def test_failure_stage_recorded_in_run_info():
    m = _load()
    m._RUN_INFO.clear()
    m._kill_on_close_job(_dead_pid())
    assert str(m._RUN_INFO.get("job_error", "")).startswith("OpenProcess:")
