"""12-22 xdist 감사 (.ai-collab/evidence/R375/xdist_options_audit_20261222.md) 입증 문제 3건 보완 시험.
3-A 일꾼 충돌: 게이트 xdist 실행에 재시작 상한 · 결과 플러그인이 when="???" 충돌 보고를 crashed 로 기록 · 게이트가 충돌 사유를 남김
3-B xdist 실행의 collection_sec (컨트롤러는 수집하지 않음 → 마지막 일꾼 수집 완료 시각 기준)
3-C 직접 실행 예약 일꾼 수 = 실제 일꾼 목록(tx) 길이 (--maxprocesses 는 tx 만 줄임)
충돌·수집은 tmp_path 안 작은 시험 묶음 + 자식 pytest · 예약은 tmp 예약 표·이력 (운영 파일 미접촉)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402

pytest.importorskip("xdist")


def test_noop():
    pass


def _project(tmp_path, crash: bool):
    p = tmp_path / "proj"
    p.mkdir()
    (p / "test_a.py").write_text(
        "import os\n"
        "def test_a1(): pass\n"
        + ("def test_a2_crash():\n    os._exit(3)\n" if crash else "def test_a2(): pass\n")
        + "def test_a3_after(): pass\n", encoding="utf-8")
    (p / "test_b.py").write_text("def test_b1(): pass\ndef test_b2(): pass\n", encoding="utf-8")
    (p / "test_c.py").write_text("def test_c1(): pass\n", encoding="utf-8")
    return p


def _gate_run(monkeypatch, proj, workers=2, timeout=240):
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: workers)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "_gate_file_order", lambda: None)
    monkeypatch.setattr(iv, "_gate_worker_peak_record", lambda *a, **k: None)
    seen = {}
    real = iv._run_with_peak

    def spy(cmd, *a, **k):
        seen["cmd"] = list(cmd)
        return real(cmd, *a, **k)

    monkeypatch.setattr(iv, "_run_with_peak", spy)
    failed, summary, rc = iv._pytest_run(proj, ["test_a.py", "test_b.py", "test_c.py"], timeout)
    return failed, summary, rc, seen["cmd"], iv._GATE_RUN_EVENTS[-1]


def test_gate_worker_crash_bounded_and_recorded(tmp_path, monkeypatch):
    """결정적 충돌 1건: 재시작 상한 1 → 일꾼 충돌 2회 안에 멈춤 · 충돌 시험이 crashed(=error) 로 기록 · 사유가 게이트 기록·요약에 남음."""
    failed, summary, rc, cmd, ev = _gate_run(monkeypatch, _project(tmp_path, crash=True))
    assert "--max-worker-restart=1" in cmd, cmd
    crash_id = "test_a.py::test_a2_crash"
    wc = ev.get("worker_crash") or {}
    assert wc.get("reason") == "maximum crashed workers reached: 1", wc
    assert wc.get("nodes_down") == 2 and wc.get("max_worker_restart") == 1, wc
    assert crash_id in wc.get("crashed_ids", []), wc
    assert ev["outcomes"].get(crash_id) == "error", ev["outcomes"]   # 충돌 = 실패로 셈 (종전: 결과 없음 → 누락으로만 보임)
    assert crash_id in ev["failed_ids"] and ev["record_errors"] == 0
    assert ev["state"] == "failed" and rc != 0
    assert "일꾼 충돌: maximum crashed workers reached: 1" in summary


def test_gate_restart_cap_reads_policy(tmp_path, monkeypatch):
    """상한은 하드코딩이 아니라 정책 gate_max_worker_restart (sandbox-policy.json · 없으면 1) 를 따른다."""
    proj = _project(tmp_path, crash=False)
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "config" / "sandbox-policy.json").write_text(json.dumps({"gate_max_worker_restart": 3}), encoding="utf-8")
    failed, summary, rc, cmd, ev = _gate_run(monkeypatch, proj)
    assert "--max-worker-restart=3" in cmd, cmd
    assert rc == 0 and not failed and (ev.get("worker_crash") or {}).get("reason") is None


def test_xdist_run_records_collection_sec(tmp_path, monkeypatch):
    """xdist 실행도 collection_sec 를 남긴다 (종전 늘 null = 미측정) · 시작 ≤ 수집 완료 ≤ 세션 끝."""
    failed, summary, rc, cmd, ev = _gate_run(monkeypatch, _project(tmp_path, crash=False))
    assert rc == 0 and "-n" in cmd
    assert isinstance(ev["collection_sec"], (int, float)), ev["collection_sec"]
    assert 0 <= ev["collection_sec"] <= ev["session_sec"]
    assert (ev.get("worker_crash") or {}).get("nodes_down") == 0


def test_serial_run_collection_sec_unchanged(tmp_path, monkeypatch):
    """직렬 경로(일꾼 0)는 기존 동작 그대로: collection_sec 기록 · 상한 인자 없음."""
    failed, summary, rc, cmd, ev = _gate_run(monkeypatch, _project(tmp_path, crash=False), workers=0)
    assert rc == 0 and "-n" not in cmd and not any(a.startswith("--max-worker-restart") for a in cmd)
    assert isinstance(ev["collection_sec"], (int, float)) and ev["collection_sec"] >= 0


@pytest.fixture
def protected_gate(tmp_path):
    """살아 있는 다른 프로세스가 시간 민감 단독 단계의 게이트 예약을 가진 상태 (직접 실행은 보류 · 사유에 일꾼 수가 찍힘)."""
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(300)"], creationflags=0x08000000 if os.name == "nt" else 0)
    d = tmp_path / "state"
    d.mkdir(exist_ok=True)
    (d / "gate-reservations.json").write_text(json.dumps({str(p.pid): {
        "pid": p.pid, "ct": psutil.Process(p.pid).create_time(), "workers": 1, "kind": "gate", "protect": True}}), encoding="utf-8")
    (d / "regression-gate.aaaa.json").write_text(json.dumps({"rest_phase": {"phase_evidence": {"run_events": [
        {"test_execution_sec": 100.0, "executed_ids_packed": {"count": 10}, "file_sec": {HERE.name: 1200.0}}]}}}), encoding="utf-8")
    yield d
    p.kill()
    p.wait()


@pytest.mark.parametrize("xargs,expect", [(["-n", "auto", "--maxprocesses", "2"], 2), (["-n", "3"], 3), ([], 1)])
def test_direct_admission_counts_actual_workers(protected_gate, xargs, expect):
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "CLAUDE_CODE_SESSION_ID", "PYTEST_XDIST_WORKER")}
    env.update(ORCH_GATE_HISTORY_DIR=str(protected_gate), ORCH_GATE_RESV_WAIT_SEC="1")
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", *xargs, f"{HERE}::test_noop"],
                       cwd=str(HERE.parents[1]), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    out = r.stdout + r.stderr
    assert r.returncode == 2 and "단독 실행 중" in out, out
    assert f"일꾼 {expect} (" in out, out
