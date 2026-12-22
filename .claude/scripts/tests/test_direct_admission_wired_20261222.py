"""88e5e94c 1항 연결 결함 — 5bcfa6d9 공용 예약 판정(direct_test_admit)이 직접 시작한 pytest 에서 실제로 불리는지.
실제 pytest 자식 프로세스로 확인 (판정 함수만 부르는 test_shared_admission 과 별개) · 격리: tmp 예약 표·이력 (운영 파일 미접촉)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

HERE = Path(__file__).resolve()


def test_noop():
    pass


def test_noop2():
    pass


def _child(tmp_path, file_sec, wait="1"):
    d = tmp_path / "state"
    d.mkdir(exist_ok=True)
    (d / "regression-gate.aaaa.json").write_text(json.dumps({"rest_phase": {"phase_evidence": {"run_events": [
        {"test_execution_sec": 100.0, "executed_ids_packed": {"count": 10}, "file_sec": {HERE.name: file_sec}}]}}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "CLAUDE_CODE_SESSION_ID", "PYTEST_XDIST_WORKER")}
    env.update(ORCH_GATE_HISTORY_DIR=str(d), ORCH_GATE_RESV_WAIT_SEC=wait)
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"{HERE}::test_noop"],
                       cwd=str(HERE.parents[1]), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    return r, d / "gate-reservations.json"


@pytest.fixture
def gate(tmp_path):
    """살아 있는 다른 프로세스가 시간 민감 단독 단계의 게이트 예약을 가진 상태."""
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(300)"], creationflags=0x08000000 if os.name == "nt" else 0)
    d = tmp_path / "state"
    d.mkdir(exist_ok=True)
    (d / "gate-reservations.json").write_text(json.dumps({str(p.pid): {
        "pid": p.pid, "ct": psutil.Process(p.pid).create_time(), "workers": 1, "kind": "gate", "protect": True}}), encoding="utf-8")
    yield p
    p.kill()
    p.wait()


def test_heavy_direct_pytest_is_held_during_protected_gate_stage(tmp_path, gate):
    r, _ = _child(tmp_path, 1200.0)               # 이 파일 1200초 · nodeid 1/6 = 예상 200초 > 가벼움 60초
    assert r.returncode == 2, r.stdout + r.stderr
    assert "자원 몫을 얻지 못해 실행 안 함" in r.stdout + r.stderr and "단독 실행 중" in r.stdout + r.stderr
    assert "1 passed" not in r.stdout


def test_light_direct_pytest_runs_during_gate(tmp_path, gate):
    r, _ = _child(tmp_path, 8.0)                  # 예상 1.3초 = 게이트 중에도 실행
    assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout + r.stderr


def test_heavy_without_gate_reserves_then_releases(tmp_path):
    r, f = _child(tmp_path, 1200.0)
    assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout + r.stderr
    assert f.exists(), "예약을 남기지 않음 = 판정 미연결"
    assert json.loads(f.read_text(encoding="utf-8")) == {}       # 끝나면 자기 행 해제


def test_nested_pytest_inside_test_is_not_judged(tmp_path, gate):
    """시험 안 중첩 pytest(PYTEST_CURRENT_TEST 상속) = 운영 예약 판정 대상 아님 (종전 _gate_resv_enabled 계약)."""
    _child(tmp_path, 1200.0)                      # 이력 준비 (무거움) — 이 부모는 게이트 보호 단계라 보류되고 끝남
    d = tmp_path / "state"
    env = dict(os.environ, ORCH_GATE_HISTORY_DIR=str(d), ORCH_GATE_RESV_WAIT_SEC="1")
    for k in ("ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "CLAUDE_CODE_SESSION_ID", "PYTEST_XDIST_WORKER"):
        env.pop(k, None)
    assert env.get("PYTEST_CURRENT_TEST")
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"{HERE}::test_noop"],
                       cwd=str(HERE.parents[1]), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout + r.stderr
