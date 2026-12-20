"""R375 회귀 성능 P0 (12-14): 회귀 게이트 병렬 수·직렬 사유 계측.
실측: pytest-xdist 미설치로 _gate_workers 가 조용히 0(직렬) → 최근 게이트 4회 28~32분 · 결과 파일에 병렬 수 기록 없음 → 안 보였다."""
import importlib.util

import pytest
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402
import repair_sandbox as _sb_pol  # noqa: E402


@pytest.fixture(autouse=True)
def _pin_target(monkeypatch, request):
    """산식 시험은 목표값을 고정 (운영 정책 값이 바뀌어도 산식 검증이 흔들리지 않게 · 12-14 80→95 상향)."""
    tgt = getattr(request, "param", None) or 80
    base = _sb_pol._policy()
    monkeypatch.setattr(_sb_pol, "_policy", lambda: dict(base, gate_cpu_target_pct=tgt,
                                                        gate_worker_threads=1, gate_worker_memory_floor_gb=0, gate_worker_commit_floor_gb=0))   # 12-17 실험값은 test_shared_admission 이 따로 시험
    # R824 (12-14 게이트 e314d981): 일꾼당 메모리 추정이 저장소의 실제 이력(gate-worker-peak.jsonl)을 읽어
    #   이력이 쌓인 PC·게이트 환경(ORCH_GATE_HISTORY_DIR = 메인 state)에선 예상 4 → 9 로 갈렸다 → 빈 이력 폴더로 격리
    #   (이력 산식을 시험하는 경우는 각 시험이 이 값을 다시 setenv 한다)
    hist = Path(request.getfixturevalue("tmp_path")) / "_gate_hist"
    hist.mkdir(exist_ok=True)
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(hist))


def _tests(tmp_path, n):
    d = tmp_path / "t"
    d.mkdir()
    for i in range(n):
        (d / f"test_{i}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    return ["t"]


def test_serial_reason_recorded_when_xdist_missing(tmp_path, monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "xdist" else real(name, *a))
    monkeypatch.setenv("ORCH_GATE_WORKERS", "3")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30)) == 0
    assert iv._LAST_GATE_WORKERS["workers"] == 0 and "xdist" in iv._LAST_GATE_WORKERS["why"]


def test_serial_reason_recorded_for_small_batch_and_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_WORKERS", "3")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 2)) == 0
    assert "시험 파일 2" in iv._LAST_GATE_WORKERS["why"] or "xdist" in iv._LAST_GATE_WORKERS["why"]
    monkeypatch.setenv("ORCH_GATE_WORKERS", "0")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30) if not (tmp_path / "t").exists() else ["t"]) == 0
    assert "명시 ORCH_GATE_WORKERS=0" in iv._LAST_GATE_WORKERS["why"]


def test_parallel_recorded_with_empty_reason(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        import pytest
        pytest.skip("xdist 없음")
    monkeypatch.setenv("ORCH_GATE_WORKERS", "2")
    monkeypatch.setattr(iv, "_gate_workers", iv._gate_workers)
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 20.0})
    n = iv._gate_workers(tmp_path, _tests(tmp_path, 30))
    assert n == 2 and iv._LAST_GATE_WORKERS["workers"] == 2 and iv._LAST_GATE_WORKERS["why"] == ""
    assert "명시 ORCH_GATE_WORKERS=2" in iv._LAST_GATE_WORKERS["budget"]


# --- R375 6f5c90de: CPU 스레드 동적 일꾼 수 (12-14 «쓰레드도 80프로까지») ---
import types  # noqa: E402

import pytest  # noqa: E402


_REAL_AVAIL = iv._gate_avail_threads


def _fake_psutil(monkeypatch, load, affinity=12, fail=False):
    ps = types.ModuleType("psutil")
    ps.Error = Exception

    class P:
        def cpu_affinity(self):
            return list(range(affinity))
    ps.Process = P

    def cpu_percent(interval=None):
        if fail:
            raise OSError("측정 불가")
        return load
    ps.cpu_percent = cpu_percent
    monkeypatch.setitem(sys.modules, "psutil", ps)
    # 12-15 R375#4 CI 실측: _gate_cpu_budget = min(실제 PC 스레드 _gate_avail_threads, affinity) → 4스레드 CI 러너에서
    #   기대 9·11 대신 3 이 나와 Windows 필수 단계가 43회 실패 → 이 가짜 측정은 PC 스레드 수도 같은 값으로 고정
    #   측정 실패(fail) 시험은 실제 스레드 계산(cpu_count·affinity)을 검사하므로 원래 함수로 되돌린다
    monkeypatch.setattr(iv, "_gate_avail_threads", _REAL_AVAIL if fail else (lambda: affinity))


@pytest.mark.parametrize("load,affinity,expect", [(0, 12, 9), (18, 12, 7), (61, 12, 2), (79, 12, 0), (95, 12, 0), (0, 4, 3)])
def test_cpu_budget_follows_target_minus_load(monkeypatch, load, affinity, expect):
    _fake_psutil(monkeypatch, load, affinity)
    n, why = iv._gate_cpu_budget()
    assert n == expect and f"현재 부하 {load}%" in why


def test_cpu_budget_unknown_keeps_default_with_reason(monkeypatch):
    _fake_psutil(monkeypatch, 0, fail=True)
    n, why = iv._gate_cpu_budget()
    assert n == 3 and "측정 불가" in why


def test_explicit_env_overrides_dynamic_and_memory_caps(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("xdist 없음")
    import repair_sandbox as sb
    _fake_psutil(monkeypatch, 0)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 20.0})
    monkeypatch.setenv("ORCH_GATE_WORKERS", "0")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30)) == 0 and "명시" in iv._LAST_GATE_WORKERS["why"]
    monkeypatch.delenv("ORCH_GATE_WORKERS")
    _p = iv._gate_policy()
    _rt = int(_p.get("gate_dev_reserve_lanes", 1) or 0) * int(_p.get("gate_dev_reserve_threads_per_lane", 0) or 0)
    assert iv._gate_workers(tmp_path, ["t"]) == 9 - _rt                         # 무부하 · 목표 80% · 12 스레드 − 개발 몫 스레드(12-15)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 4.5})
    # 12-15 d26ffd4f: 개발 몫(1 lane × 1.0GB × 1.2) + 물리 하한 1.0GB 를 먼저 뺌 → 4.5−2.2 = 2.3 → 2 (종전 4 = 개발 몫 없음)
    assert iv._gate_workers(tmp_path, ["t"]) == 2 and "물리 여유" in iv._LAST_GATE_WORKERS["budget"]   # 메모리로 축소
    base = iv._gate_policy()
    monkeypatch.setattr(iv, "_gate_policy", lambda: dict(base, gate_dev_reserve_lanes=0))
    assert iv._gate_workers(tmp_path, ["t"]) == 3                               # 개발 몫 0 = 물리 하한 1.0 만 → 3
    monkeypatch.setattr(iv, "_gate_policy", lambda: base)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 1.5})
    assert iv._gate_workers(tmp_path, ["t"]) == 0                               # 1 < 2 → 직렬


@pytest.mark.parametrize("cpus,expect", [(1, 0), (2, 1), (4, 3), (12, 3)])
def test_54dc_unknown_default_bounded_by_available_threads(monkeypatch, cpus, expect):
    """54dc28f8 판정: 측정 실패 기본 3 은 CPU 1~2 환경에서 과다 → 사용 가능 스레드 × 80% (상한 3)."""
    _fake_psutil(monkeypatch, 0, fail=True)
    monkeypatch.setattr(iv.os, "cpu_count", lambda: cpus)
    if hasattr(iv.os, "sched_getaffinity"):
        monkeypatch.setattr(iv.os, "sched_getaffinity", lambda pid: set(range(cpus)))
    n, why = iv._gate_cpu_budget()
    assert n == expect and "측정 불가" in why and f"사용 가능 스레드 {cpus}" in why


def test_54dc_high_load_serial_labeled_distinct_from_unknown(tmp_path, monkeypatch):
    """고부하 직렬 = «CPU 고부하·스레드 부족» · 측정 불가 = «측정 불가 기본값» (메모리 admission 차단과 다른 사유로 기록)."""
    _fake_psutil(monkeypatch, 95, 12)
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    assert iv._gate_workers(tmp_path, ["t"]) == 0 and "CPU 고부하" in iv._LAST_GATE_WORKERS["why"]
    _fake_psutil(monkeypatch, 0, fail=True)
    monkeypatch.setattr(iv.os, "cpu_count", lambda: 1)
    assert iv._gate_workers(tmp_path, ["t"]) == 0 and "측정 불가 기본값" in iv._LAST_GATE_WORKERS["why"]


@pytest.mark.parametrize("load,expect", [(0, 11), (14, 9), (61, 4), (95, 0)])
def test_target_95_raises_workers(monkeypatch, load, expect):
    """12-14 사용자 «기준도 상향» — 목표 95% 에서 12 스레드: 무부하 11 · 부하 14% → 9 (80% 일 때 7)."""
    base = _sb_pol._policy()
    monkeypatch.setattr(_sb_pol, "_policy", lambda: dict(base, gate_cpu_target_pct=95))
    _fake_psutil(monkeypatch, load, 12)
    n, why = iv._gate_cpu_budget()
    assert n == expect and "목표 95%" in why


def test_operational_policy_target_is_80_after_95_trial():
    """95% 시험 뒤 80% 복귀 — 실측: 일꾼 9~10 에서 gate17·18·19 매번 시간 예산 시험 부하 의존 실패."""
    import json
    p = Path(__file__).resolve().parents[2] / "config" / "sandbox-policy.json"
    assert json.loads(p.read_text(encoding="utf-8"))["gate_cpu_target_pct"] == 80


def test_d26f_dev_reserve_caps_workers_by_commit_below_block_line(tmp_path, monkeypatch):
    """12-15 d26ffd4f (GATE-DEVELOPMENT-RESERVE): 시작 commit 이 80% 미만이어도 일꾼 수가 commit 차단선(90%) 아래 남는 여유
    − 개발 몫 안으로 제한돼야 한다. 실측: 일꾼 10 → commit 95.5% → memory_admission blocked → 회귀 중 개발 lane 0.
    종전 코드는 물리 여유만 봐서 아래 값에서 9 를 냈다 (역검증)."""
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("xdist 없음")
    import repair_sandbox as sb
    _fake_psutil(monkeypatch, 0)
    cm = {"measured": True, "percent": 70.0, "used_gb": 18.0, "limit_gb": 25.69, "free_gb": 7.69, "phys_free_gb": 12.0}
    monkeypatch.setattr(sb, "commit_memory", lambda: cm)
    tests = _tests(tmp_path, 30)
    n = iv._gate_workers(tmp_path, tests)
    # 25.69 × 0.90 = 23.12 − 18.0 − 1.2(개발 몫) = 3.92 → 일꾼당 1.0GB(이력 없음 보수값) → 3
    assert n == 3, iv._LAST_GATE_WORKERS
    assert "개발 몫" in iv._LAST_GATE_WORKERS["dev_reserve"] and "commit 차단선" in iv._LAST_GATE_WORKERS["dev_reserve"]
    # 일꾼 수만큼 commit 을 써도 차단선 아래 개발 몫이 남는다
    th = sb.admission_thresholds()
    assert cm["used_gb"] + n * 1.0 + 1.2 <= cm["limit_gb"] * th["block_pct"] / 100
    # commit 이 차단선에 붙어 있으면 직렬 (개발 몫을 먹지 않음)
    monkeypatch.setattr(sb, "commit_memory", lambda: dict(cm, used_gb=21.5, percent=79.0))
    assert iv._gate_workers(tmp_path, tests) == 0
