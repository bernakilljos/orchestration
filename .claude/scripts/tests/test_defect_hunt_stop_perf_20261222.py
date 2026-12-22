"""결함 찾기 #1 (12-22 `.ai-collab/evidence/R375/defect_hunt_hooks_20261222.md`): Stop 원장 검사의
contract_tests.running 이 (시험 × 실행 기록)마다 PC 전체 프로세스를 다시 열거 (재현 72회 · 8.14초).
계약: running() 1회 호출 안에서 프로세스 열거 ≤ 1회 · 출력 파일 판정은 실행 기록별 1회 · 판정 결과는 종전과 같다.
역검증: DEFECT_HUNT_CT_PATH=<수정 전 contract_tests.py> 로 돌리면 열거 횟수 단언이 실패한다."""
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

_DEFAULT = Path(__file__).resolve().parents[1] / "lib" / "contract_tests.py"


def _load_ct():
    path = os.environ.get("DEFECT_HUNT_CT_PATH") or str(_DEFAULT)
    spec = importlib.util.spec_from_file_location("ct_defect_hunt_perf", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SID = "s1"


def _setup(tmp_path, n_runs=6, n_tests=12, idle=1200):
    st = tmp_path / ".claude" / "state" / "contract-tests"
    st.mkdir(parents=True)
    runs = []
    for i in range(n_runs):                       # 요약 줄 없는 백그라운드 출력 (idle 초 전 갱신 = _BG_IDLE_S 초과)
        o = tmp_path / f"bg{i}.out"
        o.write_text("collecting ...\n" * 50, encoding="utf-8")
        old = time.time() - idle
        os.utime(o, (old, old))
        runs.append({"at": time.time() - idle - 100, "bg_out": str(o), "targets": [f"zzq_dir/test_x{i}.py"]})
    tests = [f"zzq_dir/test_x{i}.py" for i in range(n_tests)]
    (st / f"{SID}.json").write_text(json.dumps({"edits": {"a.py": {"at": 1}}, "runs": runs}), encoding="utf-8")
    return {"a.py": tests}


@pytest.fixture
def counted(monkeypatch):
    ct = _load_ct()
    calls = {"n": 0}

    def install(value):
        def fake():
            calls["n"] += 1
            return value
        monkeypatch.setattr(ct, "_proc_cmdlines", fake)
    return ct, calls, install


def test_running_enumerates_processes_once_when_none_alive(tmp_path, counted):
    ct, calls, install = counted
    p = _setup(tmp_path)
    install(["python -m pytest other/test_zzz.py", "node claude"])
    assert ct.running(tmp_path, SID, p) == {}                 # 판정 그대로: 끊긴 실행 = 실행 중 아님
    assert calls["n"] <= 1, f"프로세스 열거 {calls['n']}회 (시험 12 × 실행 기록 6 반복)"


def test_running_same_verdict_with_live_process_and_single_enumeration(tmp_path, counted):
    ct, calls, install = counted
    p = _setup(tmp_path)
    install(["python -m pytest zzq_dir/test_x2.py zzq_dir/test_x4.py"])   # 실행 기록 2·4 의 시험만 살아 있음
    assert ct.running(tmp_path, SID, p) == {"a.py": ["zzq_dir/test_x2.py", "zzq_dir/test_x4.py"]}
    assert calls["n"] <= 1, f"프로세스 열거 {calls['n']}회"


def test_running_unknown_process_list_keeps_in_flight_and_single_enumeration(tmp_path, counted):
    ct, calls, install = counted
    p = _setup(tmp_path)
    install(None)                                              # 목록 판정 불가 = 종전대로 실행 중으로 봄
    assert ct.running(tmp_path, SID, p) == {"a.py": [f"zzq_dir/test_x{i}.py" for i in range(6)]}
    assert calls["n"] <= 1, f"프로세스 열거 {calls['n']}회"


def test_in_flight_direct_call_unchanged(tmp_path, counted):
    """_in_flight 를 메모 없이 직접 부르는 기존 호출 계약 (test_7d710b12_bg_stale) 유지."""
    ct, calls, install = counted
    _setup(tmp_path, n_runs=1, n_tests=1)
    d = json.loads((tmp_path / ".claude/state/contract-tests" / f"{SID}.json").read_text(encoding="utf-8"))
    install(["pytest zzq_dir/test_x0.py"])
    assert ct._in_flight(d["runs"][0], time.time()) is True
    install([])
    assert ct._in_flight(d["runs"][0], time.time()) is False
