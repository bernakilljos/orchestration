"""R375 ce4fcf09 (12-22 gate113 실측) — 게이트 예산 이중 차감 · 비교 재시험 미실행 오분류. 격리: tmp 예약 표·tmp 저장소 (운영 파일 미접촉).

B. 직접 시작한 pytest(kind=pytest) 예약이 개발 몫(gate_dev_reserve_*) 안인데도 게이트가 «다른 예약» 으로 한 번 더 빼서
   gate113 이 20:09~20:28 «다른 게이트 예약 1 + 내 몫 1 > 예산 1» 로 대기 → 총 시간 예산 소진.
   (게이트가 먼저 시작했으면 같은 pytest 는 direct_test_admit 가 개발 몫 안에서 허용한다 — 도착 순서만으로 결과가 달랐다)
A. 그 결과 기준선·표적 재시험이 실행되지 않았는데(rc=3 · 실패 목록 없음) 빈 실패 집합을 «표적 통과» 로 읽어
   결정적 실패를 «순서·부하 의존» 으로 기록하고 시간 민감 학습 근거(full_only_failures)에까지 넣었다."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
LIB = SCRIPTS / "lib"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(LIB))
from tests._gitkit import init_repo  # noqa: E402

POL = {"direct_test_light_sec": 60, "gate_dev_reserve_lanes": 1, "gate_dev_reserve_threads_per_lane": 2}
NOWIN = 0x08000000 if os.name == "nt" else 0


@pytest.fixture
def iv(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("_iv_ce4f", LIB / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    d = tmp_path / "state"
    d.mkdir()
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(d))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "0")          # 대기 = 곧바로 «실행 안 함»(None) 으로 관측
    monkeypatch.delenv("ORCH_GATE_WORKERS", raising=False)
    monkeypatch.setattr(m, "_gate_policy", lambda: dict(POL))
    monkeypatch.setattr("time.sleep", lambda s: None)
    return m


@pytest.fixture
def other():
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"], creationflags=NOWIN)
    yield p
    p.kill()
    p.wait()


def _book(m, p, workers, kind):
    f = m._gate_resv_file()
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d[str(p.pid)] = {"pid": p.pid, "ct": psutil.Process(p.pid).create_time(), "workers": workers, "kind": kind, "protect": False}
    f.write_text(json.dumps(d), encoding="utf-8")


def _serial(m, monkeypatch, budget=1):
    """_gate_workers 가 «CPU 예산 < 2 → 직렬» 로 돌려준 상황 (gate113 로그와 같은 경로)."""
    monkeypatch.setattr(m, "_gate_workers", lambda c, t: m._gw(0, "CPU 예산 1 < 2 [CPU 고부하·스레드 부족]"))
    monkeypatch.setattr(m, "_gate_cpu_budget", lambda: (budget, "시험"))


# ── B. 예약 이중 차감 ──

def test_serial_gate_does_not_wait_for_pytest_inside_dev_share(iv, tmp_path, monkeypatch, other):
    """gate113 재현: 개발 몫(2 스레드) 안의 직접 pytest 1개 · CPU 예산 1 → 종전 «1 + 1 > 1 대기» · 수정 후 직렬 실행."""
    _book(iv, other, 1, "pytest")
    _serial(iv, monkeypatch)
    assert iv._gate_admit_core(tmp_path, ["tests"]) == 0, iv._LAST_GATE_WORKERS.get("why")
    assert iv._gate_resv_load()[str(os.getpid())]["workers"] == 1          # 내 직렬 몫은 그대로 예약


@pytest.mark.parametrize("workers,kind,serial", [
    (3, "pytest", False),      # 개발 몫(2)을 넘는 1개는 그대로 센다 → 1 + 1 > 1
    (1, "gate", False),        # 다른 게이트 예약은 그대로
    (1, "pytest", True),       # 시간 민감 직렬 단계는 종전대로 단독 (보수 유지)
])
def test_serial_gate_still_waits_outside_dev_share(iv, tmp_path, monkeypatch, other, workers, kind, serial):
    _book(iv, other, workers, kind)
    _serial(iv, monkeypatch)
    assert iv._gate_admit_core(tmp_path, ["tests"], serial=serial) is None
    assert "대기" in str(iv._LAST_GATE_WORKERS.get("why"))
    assert str(os.getpid()) not in iv._gate_resv_load()                    # 미예약 실행 없음


def test_policy_without_dev_share_keeps_previous_behaviour(iv, tmp_path, monkeypatch, other):
    monkeypatch.setattr(iv, "_gate_policy", lambda: {**POL, "gate_dev_reserve_threads_per_lane": 0})
    _book(iv, other, 1, "pytest")
    _serial(iv, monkeypatch)
    assert iv._gate_admit_core(tmp_path, ["tests"]) is None


def _parallel(m, monkeypatch, tmp_path):
    import repair_sandbox as sb
    monkeypatch.setattr(m, "_gate_cpu_budget", lambda: (11, "시험"))
    monkeypatch.setattr(m, "_gate_worker_peak_history", lambda: (512.0, "이력"))
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 10.0, "phys_free_gb": 100.0, "used_gb": 1.0, "limit_gb": 200.0})
    monkeypatch.setattr(m, "GATE_PARALLEL_MIN_FILES", 1)
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")


def test_parallel_budget_subtracts_dev_share_once(iv, tmp_path, monkeypatch, other):
    """예산 11 − 개발 몫 2 = 9 · 그 몫 안의 pytest 2 를 또 빼면 7 (종전) → 9."""
    _parallel(iv, monkeypatch, tmp_path)
    _book(iv, other, 2, "pytest")
    assert iv._gate_workers(tmp_path, ["tests"]) == 9
    assert "다시 빼지 않음" in iv._LAST_GATE_WORKERS["budget"]
    _book(iv, other, 5, "pytest")                                          # 몫 초과분 3 은 뺀다
    assert iv._gate_workers(tmp_path, ["tests"]) == 6
    _book(iv, other, 2, "gate")                                            # 다른 게이트는 전부 뺀다
    assert iv._gate_workers(tmp_path, ["tests"]) == 7


def test_parallel_unknown_reservations_stay_conservative(iv, tmp_path, monkeypatch, other):
    _parallel(iv, monkeypatch, tmp_path)
    _book(iv, other, 2, "pytest")
    monkeypatch.setattr(iv, "_live_reservations", lambda: None)            # 종류 조회 불가 = UNKNOWN → 덜어 주지 않음
    assert iv._gate_workers(tmp_path, ["tests"]) == 7


def test_explicit_workers_has_no_dev_share_so_nothing_is_given_back(iv, tmp_path, monkeypatch, other):
    _parallel(iv, monkeypatch, tmp_path)
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: 16)
    monkeypatch.setenv("ORCH_GATE_WORKERS", "6")
    _book(iv, other, 2, "pytest")
    assert iv._gate_workers(tmp_path, ["tests"]) == 4                      # 명시 경로는 개발 몫을 빼지 않았으므로 그대로 6 − 2


def test_dead_and_reused_rows_are_not_counted(iv, other):
    """운영 예약 표 실측(12-22): 25행 중 죽은 PID 22 · PID 재사용 1 — 살아 있는(pid + 생성 시각) 행만 센다."""
    rows = {str(900000 + i): {"pid": 900000 + i, "ct": 1.0, "workers": 9, "kind": "gate"} for i in range(22)}
    rows[str(other.pid)] = {"pid": other.pid, "ct": psutil.Process(other.pid).create_time() - 100, "workers": 4, "kind": "gate"}
    iv._gate_resv_file().write_text(json.dumps(rows), encoding="utf-8")
    assert iv._gate_other_reserved() == (0, "") and iv._live_reservations() == []


# ── A. 비교 재시험 미실행 오분류 ──

def _git(r, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True,
                          capture_output=True, text=True)


PASS_BODY = "def test_a():\n    assert True\n"
FAIL_BODY = "def test_a():\n    assert False, 'deterministic'\n"


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / "src").mkdir(parents=True)
    (r / "tests").mkdir()
    (r / "src" / "mod.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (r / "tests" / "test_mod.py").write_text(PASS_BODY, encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


@pytest.fixture
def giv():
    import independent_verifier as m
    return m


def test_unrun_comparison_is_not_recorded_as_order_dependent(tmp_path, monkeypatch, giv):
    """기준선·재시험이 «총 시간 예산 소진» 으로 실행되지 않음(rc=3) → 종전: «표적 재시험 통과 — 순서·부하 의존» + 학습 근거 기록."""
    r = _repo(tmp_path)
    (r / "tests" / "test_mod.py").write_text(FAIL_BODY, encoding="utf-8")   # 결정적 실패 (HEAD 는 통과)
    _git(r, "add", "-A")
    real = giv._pytest_failures

    def fake(cwd, tests, timeout, *a, **k):
        if giv._GATE_RUN_ROLE in ("baseline", "comparison_rerun"):
            return set(), "[regression-gate] 실행 안 함 — 총 시간 예산 소진 (예약 대기 포함)", 3
        return real(cwd, tests, timeout, *a, **k)
    monkeypatch.setattr(giv, "_pytest_failures", fake)
    res = giv.regression_gate(r)
    assert res["status"] == "blocked" and res["failures"], res
    assert "순서·부하 의존" not in res["reason"] and "비교 근거 불완전" in res["reason"] and "rc=3" in res["reason"], res["reason"]
    assert res["full_only_failures"] == [] and res["full_only_unverified"] == res["failures"]
    assert not any("test_mod" in t for t in giv.timing_sensitive_tests(r))   # 실행 안 된 비교는 시간 민감 학습 근거가 아님


def test_valid_rerun_still_classifies_order_dependent(tmp_path, giv):
    """기존 계약(test_item6): 재시험이 실제로 돌아 통과한 전체 전용 실패는 종전대로 «순서·부하 의존»."""
    r = _repo(tmp_path)
    (r / "tests" / "test_mod.py").write_text(
        "import os\n\ndef test_a():\n    os.environ['CE4F_ORDER_FLAG'] = '1'\n\n"
        "def test_b():\n    assert os.environ.get('CE4F_ORDER_FLAG') != '1'\n", encoding="utf-8")
    _git(r, "add", "-A")
    os.environ.pop("CE4F_ORDER_FLAG", None)
    res = giv.regression_gate(r)
    assert res["status"] == "blocked" and res["full_only_failures"] and "순서·부하 의존" in res["reason"], res
    assert "full_only_unverified" not in res


def test_rerun_runs_in_the_gate_tree_not_the_main_working_tree(tmp_path, giv):
    """격리 게이트와 같은 배치: 게이트 폴더(인덱스 = 게이트 트리)는 실패하는 판 · 메인 작업 트리는 통과하는 판 →
    표적 재시험이 게이트 폴더에서 돌아 실패를 다시 잡는다 (메인 작업 트리 판으로 통과 처리 X)."""
    r = _repo(tmp_path)
    wt = tmp_path / "gate-wt"
    _git(r, "worktree", "add", "--detach", str(wt), "HEAD")
    (wt / "tests" / "test_mod.py").write_text(FAIL_BODY, encoding="utf-8")
    _git(wt, "add", "-A")
    assert (r / "tests" / "test_mod.py").read_text(encoding="utf-8") == PASS_BODY
    res = giv.regression_gate(wt)
    assert res["status"] == "regression" and res["rerun_failures"] and res["new_failures"], res


# ── C. 대기 표시가 지워지던 결함 (12-22 c5b529f1 독립 검토 발견 · gate115 실측) ──
#   _gate_workers 가 «다른 세션 예약이 예산을 다 씀 — 대기» 경로에서 _LAST_GATE_WORKERS["wait_for_others"]=True 를 세운 직후
#   _gw() 가 표를 clear() → 대기 표시 소실 → _gate_admit_and_reserve 가 기다리지 않고 직렬로 실행 (gate115 로그 «대기» 문구 + 실제 실행)

def test_budget_exhausted_by_other_gate_keeps_wait_flag(iv, tmp_path, monkeypatch, other):
    _parallel(iv, monkeypatch, tmp_path)
    _book(iv, other, 9, "gate")                                            # 예산 11 − 개발 몫 2 = 9 를 다른 게이트가 전부
    assert iv._gate_workers(tmp_path, ["tests"]) == 0
    assert "예산을 다 씀" in iv._LAST_GATE_WORKERS.get("why", "")
    assert iv._LAST_GATE_WORKERS.get("wait_for_others") is True


def test_budget_exhausted_by_other_gate_does_not_run(iv, tmp_path, monkeypatch, other):
    """대기 시간 0 = 기다리다 포기 → 실행 안 함(None) · 종전 = 표시 소실로 직렬 실행 허가."""
    _parallel(iv, monkeypatch, tmp_path)
    _book(iv, other, 9, "gate")
    assert iv._gate_admit_core(tmp_path, ["tests"]) is None


def test_partial_budget_left_still_runs_serial(iv, tmp_path, monkeypatch, other):
    """대조군: 남은 예산 1 = «일꾼 부족 → 직렬 1» 은 대기 아님 (표시 없음 · 실행)."""
    _parallel(iv, monkeypatch, tmp_path)
    _book(iv, other, 8, "gate")
    assert iv._gate_workers(tmp_path, ["tests"]) == 0
    assert not iv._LAST_GATE_WORKERS.get("wait_for_others")
