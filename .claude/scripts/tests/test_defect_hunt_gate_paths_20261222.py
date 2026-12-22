"""결함 찾기 문서(.ai-collab/evidence/R375/defect_hunt_gate_20261222.md) #1·#4·#2·#15 역검증 (12-22).

#1 git 은 비ASCII 이름을 기본(core.quotePath=true)으로 "\\355\\225…py" 처럼 따옴표·8진수로 내보낸다 →
   한글 이름 코드 파일만 스테이징하면 회귀 게이트가 확장자 판정에 실패해 skip · 커밋 훅도 게이트를 요구하지 않았다.
#4 미스테이징 목록 조회 실패(None)를 «수정 없음» 으로 읽고, `.split()` 이라 공백 든 이름을 못 맞췄다.
#2 성능 상한 초과 값이 HEAD 비교로 통과하면 그 값이 기준선 표본에 들어가 중앙값 기준선을 끌어올렸다.
#15 추적 상태 표에 perf_*·inputs_changed·incomplete_staging 이 없어 unknown 으로 기록됐다.

역검증: DH_LIB(수정 전 lib 사본 폴더)·DH_HOOK(수정 전 훅)·DH_GI(수정 전 gate-isolated.py) 를 주면 그 판으로 같은 시험을 돌린다
(수정 전 판 = fail · 지금 판 = pass)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("DH_LIB") or ROOT / ".claude" / "scripts" / "lib")
HOOK = Path(os.environ.get("DH_HOOK") or ROOT / ".claude" / "hooks" / "pre-commit-full-check.sh")
GI = Path(os.environ.get("DH_GI") or ROOT / ".claude" / "scripts" / "gate-isolated.py")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests._gitkit import init_repo  # noqa: E402


def _load(name, path):
    sp = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


iv = _load("_dh_iv", LIB / "independent_verifier.py")
BASH = shutil.which("bash")
KR = "한글모듈.py"


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True,
                          capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / "plugins").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib" / "independent_verifier.py").write_text("# placeholder\n", encoding="utf-8")
    (r / "base.py").write_text("x = 1\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "config", "core.quotePath", "true")          # 기본값 명시 (전역 설정이 off 인 PC 에서도 같은 재현)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


@pytest.fixture
def no_preflight(monkeypatch):
    monkeypatch.setenv("REGRESSION_GATE_NO_PREFLIGHT", "1")
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")


# ── #1 회귀 게이트 ──
def test_gate_sees_non_ascii_code_file(tmp_path, no_preflight):
    r = _repo(tmp_path)
    (r / KR).write_text("def f():\n    return 1\n", encoding="utf-8")
    _git(r, "add", KR)
    assert '"' in _git(r, "diff", "--cached", "--name-only")      # 전제: git 기본 출력은 따옴표·8진수
    res = iv.regression_gate(r)
    assert res["status"] != "skip", res
    assert res["changed_code"] == [KR], res


# ── #1 커밋 훅 6번 ──
def _run_hook(r):
    inp = json.dumps({"tool_input": {"command": "git commit -m x"}})
    p = subprocess.run([BASH, str(HOOK)], input=inp, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "CLAUDE_PROJECT_DIR": str(r)}, cwd=str(r), timeout=120)
    return p.returncode, p.stderr


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_commit_hook_requires_gate_for_non_ascii_code_file(tmp_path):
    r = _repo(tmp_path)
    (r / KR).write_text("def f():\n    return 1\n", encoding="utf-8")
    _git(r, "add", KR)
    rc, err = _run_hook(r)
    assert rc == 2 and "회귀 방지 게이트" in err, (rc, err)


# ── #1 gate-isolated 묶음 계획 ──
def test_bundle_plan_keeps_non_ascii_done_file(tmp_path, monkeypatch):
    gi = _load("_dh_gi", GI)

    class _RL:
        @staticmethod
        def dispatch_running(evs):
            return set()
    monkeypatch.setattr(gi, "_ledger_mod", lambda repo: _RL)
    r = _repo(tmp_path)
    (r / KR).write_text("v = 1\n", encoding="utf-8")
    _git(r, "add", KR)
    _git(r, "commit", "-qm", "kr")
    (r / KR).write_text("v = 2\n", encoding="utf-8")         # 완료 작업이 바꾼 파일 (아직 스테이징 전)
    ev = [{"event": "start", "cid": "R1@a"}, {"event": "end", "cid": "R1@a", "result": "done", "files": [KR]}]
    plan = gi.bundle_plan(r, ev)
    assert plan["items"] == {"R1@a": [KR]} and plan["files"] == [KR], plan


# ── #4 미스테이징 목록: 조회 실패 · 공백 이름 ──
def test_unstaged_list_failure_blocks(tmp_path, no_preflight, monkeypatch):
    r = _repo(tmp_path)
    (r / "kmod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    _git(r, "add", "kmod.py")
    (r / "kmod.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    orig = iv._run_git_in

    def flaky(cwd, args, timeout=10):
        a = [x for x in args if x not in ("-c", "core.quotepath=off", "core.quotePath=false", "-z")]
        if a == ["diff", "--name-only"]:
            return None                                      # 부하 중 10초 시간 초과와 같은 반환
        return orig(cwd, args, timeout=timeout)
    monkeypatch.setattr(iv, "_run_git_in", flaky)
    res = iv.regression_gate(r)
    assert res["status"] == "blocked" and "스테이징 안 된 수정" in (res.get("reason") or ""), res


def test_unstaged_space_name_detected(tmp_path, no_preflight):
    r = _repo(tmp_path)
    (r / "my mod.py").write_text("y = 1\n", encoding="utf-8")
    _git(r, "add", "my mod.py")
    (r / "my mod.py").write_text("y = 2\n", encoding="utf-8")
    res = iv.regression_gate(r)
    assert res["status"] == "blocked" and "my mod.py" in (res.get("reason") or ""), res


# ── #2 상한 초과 값은 기준선 표본에 넣지 않음 (판정 계약 = 기존 시험 test_perf_gate_budget_over_also_compares_head 그대로) ──
def test_budget_over_pass_does_not_pollute_baseline(tmp_path, monkeypatch):
    seq = iter([2413.8, 2400.0, 2410.0])
    monkeypatch.setattr(iv, "_perf_measure", lambda cwd, it, **k: next(seq))
    monkeypatch.setattr(iv, "_perf_measure_head", lambda cwd, it, files, **k: 4686.0)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "perf-budget.json").write_text(json.dumps(
        {"items": [{"name": "상태줄 1회", "cmd": [sys.executable, "-c", "pass"], "triggers": ["src/*"], "budget_ms": 900}]}),
        encoding="utf-8")
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    samples = [259.8, 293.3, 324.2, 385.6, 314.3, 715.3]
    (st / "perf-baseline.json").write_text(json.dumps({"상태줄 1회": {"samples": samples, "ms": 314.3, "at": 1}}),
                                            encoding="utf-8")
    res = iv.perf_gate(tmp_path, ["src/statusline.py"])
    assert res["status"] == "pass", res                     # 기존 계약: HEAD 대비 회귀 아님 = 통과
    b = json.loads((st / "perf-baseline.json").read_text(encoding="utf-8"))["상태줄 1회"]
    assert b["samples"] == samples, b                        # 부하 값(2400ms)이 표본에 안 들어감


# ── #15 추적 상태 표 ──
@pytest.mark.parametrize("status,want", [("perf_regression", "fail"), ("perf_unmeasured", "blocked"),
                                         ("inputs_changed", "blocked"), ("incomplete_staging", "blocked")])
def test_trace_status_map_covers_gate_states(status, want):
    assert iv._gate_trace_status(status) == want
