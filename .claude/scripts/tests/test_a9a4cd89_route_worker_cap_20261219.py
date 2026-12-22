"""R375 a9a4cd89 P1: RouteDecision.worker_count = 실측 자원(repair_sandbox.worker_cap) — 고정 상수(codex 4 · 그 외 1) 대체.
RAM 정상 = 설정값 · RAM 80%↑ = 0(신규 제한) · 측정 불가 = 1(보수) · 근거는 reason 에 남는다."""
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

import repair_sandbox  # noqa: E402
import router  # noqa: E402

@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """12-21 R375 9243a099: route() 가 운영 orca.db 에 쓰던 누출 차단 — 임시 ROOT · 스키마는 정본 init_schema 로."""
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    import state_db
    state_db.init_schema()


def _cm(pct, total_gb=16, cpu=10.0):
    return {"phys_percent": pct, "phys_total_gb": total_gb, "cpu_percent": cpu}


@pytest.mark.parametrize("ai,key", [(router.AiChoice.CODEX, "codex"), (router.AiChoice.GEMINI, "gemini"),
                                    (router.AiChoice.CLAUDE_HAIKU_4_5, "haiku"), (router.AiChoice.CLAUDE_OPUS_4_7, "claude")])
def test_worker_count_follows_worker_cap(ai, key):
    cm = _cm(30)
    want = repair_sandbox.worker_cap(key, cm)
    got = router._worker_count(ai, cm)
    assert got["workers"] == want["workers"], (got, want)
    assert got["model"] == key


def test_codex_not_fixed_four_when_ram_normal():
    assert router._worker_count(router.AiChoice.CODEX, _cm(30))["workers"] <= 2  # 설정 codex 2 (12-11 사용자 결정)


def test_ram_high_gives_zero():
    assert router._worker_count(router.AiChoice.CODEX, _cm(92))["workers"] == 0


def test_unmeasured_is_conservative_one():
    assert router._worker_count(router.AiChoice.CODEX, {"phys_percent": None})["workers"] == 1


def test_route_uses_resources_and_records_reason(monkeypatch):
    monkeypatch.setattr(router, "_worker_count", lambda ai, cm=None: {"model": "codex", "workers": 0, "reason": "시험 RAM 92%"})
    d = router.route(router.TaskType.SIMPLE_EDIT if hasattr(router.TaskType, "SIMPLE_EDIT") else list(router.TaskType)[0],
                     1000, resources=_cm(92))
    if d.ai in (router.AiChoice.WAIT, router.AiChoice.BREAKER):
        pytest.skip("격리 DB 상태상 WAIT/BREAKER — worker_count 경로 아님")
    assert d.worker_count == 0
    assert "[worker_cap 0]" in d.reason and "시험 RAM 92%" not in d.reason   # 결과 수만 · 실측 문구 X (출력 불변 계약)


def test_worker_cap_failure_is_unknown_one(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(repair_sandbox, "worker_cap", boom)
    r = router._worker_count(router.AiChoice.CODEX, _cm(30))
    assert r["workers"] == 1 and "UNKNOWN" in r["reason"]


def test_route_reason_stable_across_measurements(monkeypatch):
    """gate22 회귀 원인 반례: 같은 입력이면 RAM·CPU 실측이 달라도 route 출력(reason)이 같아야 한다 (test_adaptive_shadow 계약)."""
    out = []
    for pct in (61.2, 63.9):
        monkeypatch.setattr(router, "_worker_count",
                            lambda ai, cm=None, _p=pct: {"model": "claude", "workers": 2, "reason": "물리 RAM %.1f%% · CPU 부하 %d%%" % (_p, _p)})
        d = router.route(router.TaskType.SIMPLE_EDIT if hasattr(router.TaskType, "SIMPLE_EDIT") else list(router.TaskType)[0], 1000)
        out.append(d.reason)
    assert out[0] == out[1] and "%" not in out[0]


# R375 a9a4cd89 잔여 (12-22): 게이트 파일별 예측(이전 실측 중앙값) vs 최신 실적 오차 — 읽기 전용
def _gate_json(d, name, file_sec, mtime):
    import json, os
    p = d / f"regression-gate.{name}.json"
    p.write_text(json.dumps({"rest_phase": {"phase_evidence": {"run_events": [{"file_sec": file_sec}]}}}), encoding="utf-8")
    os.utime(p, (mtime, mtime))
    return p


@pytest.fixture
def iv(tmp_path, monkeypatch):
    import independent_verifier as m
    monkeypatch.setattr(m, "_gate_resv_file", lambda: tmp_path / "gate-resv.json")
    return m


def test_prediction_error_unmeasured_without_history(tmp_path, iv):
    _gate_json(tmp_path, "a", {"t_a.py": 1.0}, 100)
    out = iv.gate_prediction_error()
    assert out["mape"] is None and "미측정" in out["note"]


def test_prediction_error_median_under_over_unknown(tmp_path, iv):
    _gate_json(tmp_path, "h1", {"a.py": 10.0, "b.py": 10.0, "c.py": 1.0}, 100)
    _gate_json(tmp_path, "h2", {"a.py": 12.0, "b.py": 10.0, "c.py": 1.0}, 200)
    _gate_json(tmp_path, "h3", {"a.py": 100.0, "b.py": 10.0, "c.py": "x", "d.py": float("nan")}, 300)
    _gate_json(tmp_path, "now", {"a.py": 12.0, "b.py": 40.0, "c.py": 0.2, "new.py": 5.0}, 400)
    (tmp_path / "regression-gate.bad.json").write_text("{깨짐", encoding="utf-8")
    out = iv.gate_prediction_error()
    assert out["actual_run"] == "regression-gate.now.json"
    assert out["files"] == 4 and out["covered"] == 3 and out["unknown"] == 1        # new.py = 이력 없음 (0 으로 안 채움)
    # a: 중앙값(10,12,100)=12 → 오차 0 · b: 10 vs 40 → 0.75 · c: 실제 0.2 < 0.5초 → 오차·판정 제외
    assert out["mape"] == round((0 + 0.75) / 2, 4)
    assert out["under_2x_count"] == 1 and out["under_2x"][0][0] == "b.py"
    assert out["over_2x_count"] == 1 and out["over_2x"][0][0] == "c.py"                # 예측 1.0 ≥ 2 × 실제 0.2
    assert out["pred_total_sec"] == round(12 + 10 + 1.0, 1) and out["actual_total_sec"] == round(12 + 40 + 0.2, 1)


def test_prediction_error_cli(tmp_path):
    import subprocess
    r = subprocess.run([sys.executable, "-X", "utf8", str(LIB / "independent_verifier.py"), "predict-error"],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    import json
    assert r.returncode == 0 and "mape" in json.loads(r.stdout)
