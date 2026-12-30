"""R824 2단계 (12-14): 시간 민감 시험을 병렬 기능 시험에서 분리해 직렬 격리 실행.

근거: 12-14 게이트 2~4회가 신규 회귀 0인데 «전체 실행에서만 실패»(부하·시간 의존) 시험으로 차단 — 회차마다 다른 시험.
분류 = 과거 게이트 결과의 full_only_failures (기존 저장 재사용 · 파일명 하드코딩 X) + 명시 마커 @pytest.mark.timing.
분류는 실행 순서만 바꾼다: 직렬 격리에서도 실패하면 그대로 실패 (판정 기준 동일)."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
_spec = importlib.util.spec_from_file_location("iv_r824", LIB / "independent_verifier.py")
iv = importlib.util.module_from_spec(_spec)
sys.path.insert(0, str(LIB))
_spec.loader.exec_module(iv)

N_FILES = max(iv.GATE_PARALLEL_MIN_FILES, 20)


def _hist(d: Path, name: str, full_only):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"regression-gate.{name}.json").write_text(
        json.dumps({"summary": "1 failed in 1.0s", "full_only_failures": full_only}), encoding="utf-8")


def test_learned_list_comes_from_existing_gate_results(tmp_path, monkeypatch):
    st = tmp_path / "state"
    _hist(st, "aaa", ["x/tests/test_a.py::test_one", "x\\tests\\test_b.py::test_two[p1]", "no-separator"])
    _hist(st, "bbb", ["x/tests/test_a.py::test_one"])                       # 중복 1개로
    (st / "regression-gate.bad.json").write_text("{broken", encoding="utf-8")  # 깨진 결과는 건너뜀
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    assert iv.timing_sensitive_tests(tmp_path) == ["x/tests/test_a.py::test_one", "x/tests/test_b.py::test_two[p1]"]


def test_timing_learning_ignores_runs_without_completed_test_summary(tmp_path, monkeypatch):
    st = tmp_path / "state"
    st.mkdir()
    learned = "tests/test_real_run.py::test_flaky"
    rows = [
        {"tree": "incomplete", "at": 1, "status": "incomplete_staging", "summary": "staging incomplete",
         "full_only_failures": ["tests/test_incomplete.py::test_x"]},
        {"tree": "unverified", "at": 2, "status": "unverified", "summary": "result unavailable",
         "full_only_failures": ["tests/test_unverified.py::test_x"]},
        {"tree": "skip", "at": 3, "status": "skip", "summary": "20 skipped in 1.0s",
         "full_only_failures": ["tests/test_skip.py::test_x"]},
        {"tree": "executed", "at": 4, "status": "blocked", "summary": "1 failed in 2.0s",
         "full_only_failures": [learned]},
    ]
    for row in rows:
        (st / f"regression-gate.{row['tree']}.json").write_text(json.dumps(row), encoding="utf-8")
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    assert iv.timing_sensitive_tests(tmp_path) == [learned]


def test_candidates_scoped_to_selection_and_explicit_marker(tmp_path, monkeypatch):
    st = tmp_path / "state"
    _hist(st, "c", ["tests/test_in.py::test_t", "other/test_out.py::test_t"])
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_in.py").write_text("def test_t():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests" / "test_mark.py").write_text("import pytest\n@pytest.mark.timing\ndef test_m():\n    pass\n",
                                                     encoding="utf-8")
    got = iv._timing_candidates(tmp_path, ["tests"])
    assert "tests/test_in.py::test_t" in got and "tests/test_mark.py" in got
    assert not any(g.startswith("other/") for g in got)                    # 선정 범위 밖 학습 항목은 제외
    assert iv._timing_candidates(tmp_path, ["tests/test_in.py"]) == ["tests/test_in.py::test_t"]


def _project(tmp_path: Path, timing_body: str, marked: bool = False) -> Path:
    """작은 저장소: 일반 시험 N개 + 시간 민감 시험 1개 (xdist 일꾼 안에서만 실패 = 병렬 부하에서만 깨지는 시험 모사)."""
    p = tmp_path / "proj"
    t = p / "tests"
    t.mkdir(parents=True)
    (p / "pytest.ini").write_text("[pytest]\ntestpaths = tests\naddopts = --strict-markers\nmarkers =\n"
                                  "    timing: time/load-sensitive\n", encoding="utf-8")
    (t / "conftest.py").write_text(
        "import importlib.util\n"
        f"_s = importlib.util.spec_from_file_location('kitconf_r824', {str(KIT / '.claude' / 'scripts' / 'tests' / 'conftest.py')!r})\n"
        "_m = importlib.util.module_from_spec(_s)\n_s.loader.exec_module(_m)\n\n\n"
        "def pytest_collection_modifyitems(config, items):\n    _m._mark_timing(items)\n", encoding="utf-8")
    for i in range(N_FILES):
        (t / f"test_n{i:02d}.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    deco = "@pytest.mark.timing\n" if marked else ""
    (t / "test_timing.py").write_text(f"import os\nimport pytest\n\n\n{deco}def test_sensitive():\n{timing_body}",
                                      encoding="utf-8")
    return p


_XDIST_ONLY_FAIL = "    assert os.environ.get('PYTEST_XDIST_WORKER') is None, 'parallel load'\n"


@pytest.fixture
def gate_env(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("pytest-xdist 없음 — 병렬 단계가 없는 PC")
    st = tmp_path / "state"
    st.mkdir()
    for k in [k for k in os.environ if k.startswith("PYTEST_XDIST")]:
        monkeypatch.delenv(k)          # 바깥 시험이 xdist 일꾼일 때 안쪽 직렬 단계가 그 표지를 물려받지 않게
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    monkeypatch.setenv("ORCH_GATE_WORKERS", "2")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)   # 자원 admission 은 별도 시험 (여기선 2단계 흐름만)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    return st


def test_reverse_without_isolation_the_load_only_failure_reproduces(tmp_path, gate_env):
    """역검증: 학습 기록이 없으면 병렬 단계에서 돌아 실패한다 (이 시험이 실제로 차이를 만든다는 증거)."""
    p = _project(tmp_path, _XDIST_ONLY_FAIL)
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert rc == 1 and any(f.endswith("test_timing.py::test_sensitive") for f in fails), (fails, summary)
    assert "직렬 격리" not in summary


def test_learned_timing_test_runs_serial_isolated_and_passes(tmp_path, gate_env):
    p = _project(tmp_path, _XDIST_ONLY_FAIL)
    _hist(gate_env, "prev", ["tests/test_timing.py::test_sensitive"])         # 과거 게이트: 전체 실행에서만 실패
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert (fails, rc) == (set(), 0), summary
    assert "시간 민감 직렬 격리: 1 passed" in summary and f"{N_FILES} passed" in summary, summary
    assert iv._LAST_GATE_WORKERS["timing_isolated"]["candidates"] == 1


def test_real_failure_in_isolated_stage_still_fails(tmp_path, gate_env):
    """분류는 실행 순서만 바꾼다 — 직렬 격리에서도 실패하면 실패 (재시험 통과로 무효화 X)."""
    p = _project(tmp_path, "    assert False, 'real defect'\n", marked=True)
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert rc == 1 and any(f.endswith("test_timing.py::test_sensitive") for f in fails), summary
    assert "시간 민감 직렬 격리: 1 failed" in summary


def test_mass_failure_run_is_environment_breakage_not_learned(tmp_path, monkeypatch):
    """한 회차 대량 «전체에서만 실패» = 환경 붕괴 (12-11 실측 170건·12파일) → 학습 X · 상한은 정책 파일 값."""
    st = tmp_path / ".claude" / "state"
    _hist(st, "mass", [f"tests/test_m{i}.py::test_x" for i in range(11)])
    _hist(st, "small", ["tests/test_s.py::test_y"])
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_s.py::test_y"]               # 기본 상한 10
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text('{"gate_timing_learn_max_per_run": 20}',
                                                                         encoding="utf-8")
    assert len(iv.timing_sensitive_tests(tmp_path)) == 12                                   # 정책 값을 따름 (하드코딩 X)


def test_history_keeps_full_only_when_same_tree_result_is_overwritten(tmp_path, monkeypatch):
    """같은 트리 재실행이 regression-gate.<tree>.json 을 덮어도 append-only 이력에서 학습 (12-14 4회 → 5회 덮어씀 실측)."""
    st = tmp_path / ".claude" / "state"
    _hist(st, "same", [])                                                                    # 5회 통과가 덮어쓴 결과
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    iv._gate_history_append(tmp_path, {"tree": "same", "status": "blocked", "summary": "1 failed in 1.0s",
                                       "full_only_failures": ["tests/test_p.py::test_perf"]})
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_p.py::test_perf"]


# ---- R824 12-14 독립 판정 보완 (67b0f473): 단일 마감 · 격리 유효성 · 동적 재분류 · 이력 보존 위치 ----

def _hist_at(d: Path, name: str, full_only, at: float, tree: str = None):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"regression-gate.{name}.json").write_text(
        json.dumps({"tree": tree or name, "at": at, "summary": "1 failed in 1.0s", "full_only_failures": full_only}),
        encoding="utf-8")


def test_old_evidence_expires_outside_window_and_is_relearned_on_recurrence(tmp_path, monkeypatch):
    st = tmp_path / ".claude" / "state"
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text('{"gate_timing_learn_window_runs": 5}', encoding="utf-8")
    _hist_at(st, "r0", ["tests/test_old.py::test_x"], at=1000)
    for i in range(1, 6):
        _hist_at(st, f"r{i}", [], at=1000 + i)                    # 그 뒤 5회 = 창 밖으로 밀려남
    assert iv.timing_sensitive_tests(tmp_path) == []
    assert iv.TIMING_LEARN_LAST["expired"] == ["tests/test_old.py::test_x"]
    assert iv.TIMING_LEARN_LAST["class"] == "full_only_unclassified"   # 전부 시간 민감이라 가정 X
    _hist_at(st, "r6", ["tests/test_old.py::test_x"], at=1006)    # 재발 → 재학습
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_old.py::test_x"]


def test_test_file_changed_after_evidence_releases_learning(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_c.py").write_text("def test_c():\n    pass\n", encoding="utf-8")
    (repo / "tests" / "test_k.py").write_text("def test_k():\n    pass\n", encoding="utf-8")
    g = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    subprocess.run(g[:3] + ["init", "-q"], check=True)
    env = dict(os.environ, GIT_COMMITTER_DATE="2026-01-01T00:00:00+00:00", GIT_AUTHOR_DATE="2026-01-01T00:00:00+00:00")
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-qm", "a"], check=True, env=env)
    st = repo / ".claude" / "state"
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    t_ev = 1780000000                                            # 2026-05 근거 시각
    _hist_at(st, "e", ["tests/test_c.py::test_c", "tests/test_k.py::test_k"], at=t_ev)
    (repo / "tests" / "test_c.py").write_text("def test_c():\n    assert 1\n", encoding="utf-8")
    env2 = dict(os.environ, GIT_COMMITTER_DATE="2026-06-01T00:00:00+00:00", GIT_AUTHOR_DATE="2026-06-01T00:00:00+00:00")
    subprocess.run(g + ["commit", "-qam", "b"], check=True, env=env2)
    assert iv.timing_sensitive_tests(repo) == ["tests/test_k.py::test_k"]   # 근거 뒤 바뀐 test_c 는 해제 · 그대로인 test_k 유지
    assert iv.TIMING_LEARN_LAST["released_changed"] == ["tests/test_c.py::test_c"]


def test_editing_another_test_in_same_file_keeps_learning(tmp_path, monkeypatch):
    """12-17 게이트 b14d866f 재발: 같은 파일의 다른 시험만 바뀌면 손대지 않은 시험의 학습은 유지 (줄 위치가 밀려도) · 바뀐 시험만 해제."""
    import subprocess
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    f = repo / "tests" / "test_c.py"
    body = "import pytest\n\n\ndef test_keep():\n    한글 = 1\n\n\n@pytest.mark.parametrize('a', [1])\ndef test_p(a):\n    pass\n\n\nclass TestK:\n    def test_m(self):\n        pass\n\n\ndef test_edit():\n    pass\n"
    f.write_text(body, encoding="utf-8")
    g = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    subprocess.run(g[:3] + ["init", "-q"], check=True)
    when = lambda d: dict(os.environ, GIT_COMMITTER_DATE=d, GIT_AUTHOR_DATE=d)  # noqa: E731
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-qm", "a"], check=True, env=when("2026-01-01T00:00:00+00:00"))
    st = repo / ".claude" / "state"
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    ids = [f"tests/test_c.py::{n}" for n in ("TestK::test_m", "test_edit", "test_keep", "test_p[1]")]
    _hist_at(st, "e", ids, at=1780000000)
    f.write_text(("# 줄이 밀림\n" + body).replace("def test_edit():\n    pass", "def test_edit():\n    assert 1"), encoding="utf-8")
    subprocess.run(g + ["commit", "-qam", "b"], check=True, env=when("2026-06-01T00:00:00+00:00"))
    assert iv.timing_sensitive_tests(repo) == [i for i in ids if "test_edit" not in i]
    assert iv.TIMING_LEARN_LAST["released_changed"] == ["tests/test_c.py::test_edit"]


def test_history_from_isolated_worktree_lands_in_main_logs(tmp_path, monkeypatch):
    """격리 worktree(cwd) 는 끝나면 지워진다 — 이력은 메인(ORCH_GATE_HISTORY_DIR 의 상위 logs)에 (12-14 실측: 12-11 뒤 이력 0행)."""
    main_state = tmp_path / "main" / ".claude" / "state"
    main_state.mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(main_state))
    iv._gate_history_append(wt, {"tree": "t1", "at": 5, "status": "pass", "summary": "1 failed in 1.0s",
                                 "full_only_failures": ["tests/a.py::test_a"]})
    assert (tmp_path / "main" / ".claude" / "logs" / "regression-gate-history.jsonl").is_file()
    assert not (wt / ".claude" / "logs").exists()
    assert iv.timing_sensitive_tests(wt) == ["tests/a.py::test_a"]


def test_isolation_verdict_yes_no_unknown_follows_policy(tmp_path):
    q = {"others": 0, "cpu_pct": 10.0}
    assert iv._isolation_verdict(tmp_path, q, q)["valid"] == "yes"
    assert iv._isolation_verdict(tmp_path, q, {"others": 1, "cpu_pct": 10.0})["valid"] == "no"     # 다른 게이트 예약
    assert iv._isolation_verdict(tmp_path, q, {"others": 0, "cpu_pct": 70.0})["valid"] == "no"     # 기본 상한 50
    assert iv._isolation_verdict(tmp_path, {"others": None, "cpu_pct": 10.0}, q)["valid"] == "UNKNOWN"
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text('{"gate_timing_quiet_cpu_pct": 80}', encoding="utf-8")
    assert iv._isolation_verdict(tmp_path, q, {"others": 0, "cpu_pct": 70.0})["valid"] == "yes"    # 정책 값 따름


@pytest.mark.parametrize("loads, limit, left, calls, last", [
    ([10.0, 10.0], 180, 9999, 2, 10.0),                   # 처음부터 조용해도 한 번 더 본다
    ([96.5, 90.0, 40.0, 30.0], 180, 9999, 4, 30.0),       # 조용한 표본이 연속 2회일 때 시작
    ([96.5, 40.0, 90.0, 40.0, 30.0], 180, 9999, 5, 30.0),
    ([96.5], 0, 9999, 1, 96.5),                           # 정책이 없으면 종전대로 바로 시작
    ([96.5], 180, 300, 1, 96.5),                          # 남은 예산이 적으면 기다리지 않는다
    ([None], 180, 9999, 1, None),                         # 못 재면 지어내지 않고 시작
    ([96.5] * 99, 9, 9999, 4, 96.5)])                     # 끝까지 시끄러우면 정한 시간만 기다린다
def test_serial_stage_waits_until_the_cpu_is_quiet(tmp_path, monkeypatch, loads, limit, left, calls, last):
    import time
    (tmp_path / ".claude/config").mkdir(parents=True)
    (tmp_path / ".claude/config/sandbox-policy.json").write_text(json.dumps({"gate_timing_quiet_cpu_pct": 50, "gate_timing_quiet_wait_sec": limit}), encoding="utf-8")
    clock, seen, seq = [1000.0], [], iter(loads)
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    me, real_sleep = threading.get_ident(), time.sleep      # 이 시험 스레드의 sleep 만 — 앞 시험이 남긴 배경 스레드(web-control 5초 주기)까지 가로채면 기록이 섞인다
    monkeypatch.setattr(time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s) if threading.get_ident() == me else real_sleep(s))
    monkeypatch.setattr(iv, "_isolation_probe", lambda: seen.append(1) or {"others": 0, "cpu_pct": next(seq)})
    p = iv._wait_quiet(tmp_path, 1000.0 + left)
    assert (len(seen), p["cpu_pct"], p["waited_sec"]) == (calls, last, 3.0 * (calls - 1))


def test_gate_waits_before_the_serial_stage_and_the_repo_turns_it_on(tmp_path, monkeypatch):
    """기다리는 함수가 직렬 단계 바로 앞에 이어져 있고, 저장소 정책이 켜져 있다 (키가 빠지면 기본 0 = 꺼짐)."""
    order = []
    monkeypatch.setattr(iv, "_timing_candidates", lambda cwd, tests: ["tests/test_t.py::test_t"])
    monkeypatch.setattr(iv, "_wait_quiet", lambda cwd, deadline: order.append("wait") or {"others": 0, "cpu_pct": 1.0})
    monkeypatch.setattr(iv, "_isolation_probe", lambda: {"others": 0, "cpu_pct": 1.0})
    monkeypatch.setattr(iv, "_pytest_run", lambda cwd, tests, *a, **k: order.append("serial" if k.get("serial") else "parallel") or (set(), "1 passed", 0))
    iv._pytest_failures(tmp_path, ["tests"], 1000)
    assert order == ["parallel", "wait", "serial"]
    root = Path(__file__).resolve().parents[3]
    assert iv._gate_pol_int(root, "gate_timing_quiet_wait_sec", 0) > 0


def test_budget_exhausted_after_parallel_stage_skips_serial_as_error(tmp_path, monkeypatch):
    """종전 left=max(60, …) 는 예산을 다 쓴 뒤에도 60초 더 실행 — 단일 마감이면 직렬 단계 미실행 · rc 3 (통과로 숨기지 않음)."""
    import time as _t
    monkeypatch.setattr(iv, "_timing_candidates", lambda cwd, tests: ["tests/test_t.py::test_t"])
    calls = []

    def fake(cwd, tests, timeout, nopyc=False, mark="", extra_env=None, serial=False, deadline=None):
        calls.append((mark, serial))
        _t.sleep(1.2)                                            # 병렬 단계가 예산(1초)을 다 씀
        return set(), "5 passed", 0
    monkeypatch.setattr(iv, "_pytest_run", fake)
    fails, summary, rc = iv._pytest_failures(tmp_path, ["tests"], 1)
    assert calls == [("not timing", False)] and rc == 3 and "예산 소진" in summary
    assert iv._LAST_GATE_WORKERS["timing_isolated"]["isolation"]["valid"] == "UNKNOWN"


def test_pytest_run_counts_admission_wait_in_deadline(tmp_path, monkeypatch):
    import time as _t
    released = []
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: (_t.sleep(0.3), 0)[1])   # 예약 대기 중 마감 지남
    monkeypatch.setattr(iv, "_gate_release", lambda: released.append(1))
    monkeypatch.setattr(iv, "_run_with_peak", lambda *a, **k: pytest.fail("마감 뒤 실행하면 안 됨"))
    fails, summary, rc = iv._pytest_run(tmp_path, ["tests"], None, deadline=_t.monotonic() + 0.1)
    assert rc == 3 and "예산 소진" in summary and released == [1]


def test_learned_run_reports_isolation_validity(tmp_path, gate_env):
    p = _project(tmp_path, _XDIST_ONLY_FAIL)
    _hist(gate_env, "prev", ["tests/test_timing.py::test_sensitive"])
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert rc == 0 and "격리 유효성 " in summary
    assert iv._LAST_GATE_WORKERS["timing_isolated"]["isolation"]["valid"] in ("yes", "no", "UNKNOWN")


def test_gate_scope_env_not_leaked_to_test_children(tmp_path, monkeypatch):
    """게이트 9b43597a 신규 실패(test_i15) 원인: ORCH_GATE_HISTORY_DIR 이 시험 자식에 새어 시험 안 임시 게이트가 메인 logs 에 이력을 씀.
    시험 자식 env 에는 게이트 범위 변수가 없어야 한다 (게이트 프로세스 자신의 환경은 그대로)."""
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path / "main_state"))
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    seen = {}

    def fake_run(cmd, cwd, timeout, env):
        seen.update(env)
        import subprocess
        return subprocess.CompletedProcess(cmd, 0, "1 passed in 0.01s\n", "")
    monkeypatch.setattr(iv, "_run_with_peak", fake_run)
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    iv._pytest_run(tmp_path, ["tests/test_x.py"], 30)
    assert seen and not any(k in seen for k in iv.GATE_SCOPE_ENV)
    assert os.environ["ORCH_GATE_HISTORY_DIR"] == str(tmp_path / "main_state")   # 게이트 자신은 유지
    for site in (iv._strip_gate_scope({"ORCH_GATE_HISTORY_DIR": "x", "A": "1"}),):
        assert site == {"A": "1"}


def test_probe_env_inside_test(monkeypatch):
    """(하위 프로세스 탐침 전용 · R824_ENV_PROBE=1 일 때만) conftest 격리 뒤 시험 안에서 본 환경."""
    if os.environ.get("R824_ENV_PROBE") != "1":
        pytest.skip("탐침 전용")
    leaked = [k for k in (*iv.GATE_SCOPE_ENV, *iv.GATE_OPERATOR_ENV) if k in os.environ]
    assert not leaked, leaked
    assert os.environ.get("ORCH_GATE_TIMING_TESTS") == "[]"          # 보존해야 하는 값은 그대로


def test_outer_gate_and_operator_env_do_not_reach_tests():
    """바깥(게이트·운영자 셸)에 게이트 변수가 있어도 시험 안에서는 보이지 않는다 · 필요한 ORCH_GATE_TIMING_TESTS 는 보존."""
    import subprocess
    env = {**os.environ, "R824_ENV_PROBE": "1", "ORCH_GATE_TIMING_TESTS": "[]",
           **{k: "0" for k in iv.GATE_OPERATOR_ENV}, "ORCH_GATE_HISTORY_DIR": str(KIT / "nonexistent-main-state"),
           "ORCH_GATE_WORKTREE": "x", "REGRESSION_GATE_TIMEOUT_SEC": "7"}
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        f"{Path(__file__).name}::test_probe_env_inside_test"], cwd=str(Path(__file__).parent),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout[-800:]


def test_history_rows_carry_run_origin_and_test_rows_skip_real_learning(tmp_path, monkeypatch):
    """R375 리뷰 bd1da889: 오염 분류의 직접 근거 — 이력 행에 실행 출처(in_pytest·isolated·cwd_tag) 기록 ·
    시험 안에서 돈 게이트 행은 실제 게이트(시험 밖) 학습에서 빠짐 · 시험 안 읽기에서는 그대로 보임 (단위 시험 재현성)."""
    import json as _j
    monkeypatch.setattr(iv, "_test_file_changed_since", lambda *a, **k: False)
    iv._gate_history_append(tmp_path, {"tree": "t1", "status": "blocked", "at": 100, "summary": "1 failed in 1.0s",
                                       "full_only_failures": ["tests/test_q.py::test_q"]})
    row = _j.loads((tmp_path / ".claude" / "logs" / "regression-gate-history.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["run"]["in_pytest"] is True and len(row["run"]["cwd_tag"]) == 12 and str(tmp_path) not in _j.dumps(row)
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_q.py::test_q"]
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)                   # 실제 게이트(시험 밖)에서 읽기
    assert iv.timing_sensitive_tests(tmp_path) == []


def test_1215_serial_stage_reserves_one_and_passes_only_timing_files(tmp_path, monkeypatch):
    """ChatGPT 병목 ⑥: 직렬 단계가 병렬 일꾼 수(w)를 예약하고 실행만 0 으로 바꾸던 것 → 처음부터 1 예약.
    병목 ③: 직렬 단계에 전체 범위를 다시 넘겨 재수집 → 시간 민감 후보 파일만."""
    import contextlib
    reserved = []
    monkeypatch.setattr(iv, "_gate_resv_enabled", lambda: True)
    monkeypatch.setattr(iv, "_GateResvLock", contextlib.nullcontext)
    monkeypatch.setattr(iv, "_gate_workers", lambda cwd, tests: 5)
    monkeypatch.setattr(iv, "_gate_other_reserved", lambda: (0, []))
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (8, "시험"))
    monkeypatch.setattr(iv, "_gate_reserve", lambda n: reserved.append(n) or True)
    assert iv._gate_admit_core(tmp_path, ["tests"], serial=True) == 0 and reserved == [1]
    assert iv._gate_admit_and_reserve(tmp_path, ["tests"]) == 5 and reserved == [1, 5]     # 병렬 단계는 종전 그대로
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_t.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(iv, "_timing_candidates", lambda cwd, tests: ["tests/test_t.py::test_a"])
    monkeypatch.setattr(iv, "_isolation_probe", lambda: {"others": 0, "cpu_pct": 1.0})
    monkeypatch.setattr(iv, "_pytest_run", lambda cwd, tests, *a, **k: calls.append((list(tests), k.get("serial"))) or (set(), "1 passed", 0))
    iv._pytest_failures(tmp_path, ["tests"], 60)
    assert calls[0] == (["tests"], None) and calls[1] == (["tests/test_t.py"], True)


@pytest.mark.parametrize("summary,passed,sec,sec_all,phases", [
    # 12-15 실측 f49779e8: 두 단계 실행 — 종전엔 첫 단계(1661·1112.80)만 기록돼 1개월 재산정 표본이 짧게 잡혔다
    ("[영향 시험 먼저] 1661 passed, 6 skipped in 1112.80s (0:18:32) · 시간 민감 직렬 격리: 8 passed, 402 deselected in 132.90s"
     " · 격리 유효성 yes · [나머지 전체] 1329 passed, 10 skipped in 370.58s · 시간 민감 직렬 격리: 12 passed, 440 deselected in 148.29s"
     " · 격리 유효성 yes", 2990, 1483.38, 1764.57, 2),
    # 한 단계 실행은 종전 의미 그대로 (주 실행만 · 시간 민감 직렬은 sec_all 에만)
    ("2962 passed, 16 skipped in 1766.85s · 시간 민감 직렬 격리: 16 passed, 2978 deselected in 279.26s · 격리 유효성 yes",
     2962, 1766.85, 2046.11, 1),
    ("27 passed in 4.65s", 27, 4.65, 4.65, 1),
    ("[영향 시험 먼저] 1661 passed in 10.0s · [나머지 전체] [regression-gate] 실행 안 함", None, None, 10.0, 2),   # 한 단계라도 결과 없음 = 미측정
    (None, None, None, None, 1),
])
def test_1215_history_sums_targeted_and_rest_phases(tmp_path, summary, passed, sec, sec_all, phases):
    iv._gate_history_append(tmp_path, {"tree": "t", "status": "pass", "summary": summary})
    row = json.loads((tmp_path / ".claude" / "logs" / "regression-gate-history.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert (row["passed"], row["sec"], row["sec_all"], row["phases"]) == (passed, sec, sec_all, phases)


def test_ignored_files_are_not_rerun_in_serial_timing_stage(tmp_path, monkeypatch):
    """R824 6f6dab46 실측: 앞 단계에서 돈 파일(--ignore)을 시간 민감 직렬 단계가 다시 골라 nodeid 2~6건이 두 번 돌았다."""
    t = tmp_path / "tests"
    t.mkdir()
    body = "import pytest\n\n\n@pytest.mark.timing\ndef test_t():\n    pass\n"
    for n in ("test_done.py", "test_left.py", "test_learn.py", "test_learn_done.py"):
        (t / n).write_text(body if "learn" not in n else "def test_t():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(iv, "timing_sensitive_tests",
                        lambda cwd: ["tests/test_learn.py::test_t", "tests/test_learn_done.py::test_t"])
    allt = iv._timing_candidates(tmp_path, ["tests"])
    assert sorted(allt) == ["tests/test_done.py", "tests/test_learn.py::test_t", "tests/test_learn_done.py::test_t", "tests/test_left.py"]
    got = iv._timing_candidates(tmp_path, ["tests", "--ignore=tests/test_done.py", "--ignore=tests/test_learn_done.py"])
    assert sorted(got) == ["tests/test_learn.py::test_t", "tests/test_left.py"]
    assert iv._timing_candidates(tmp_path, ["tests", "--ignore=tests"]) == []
