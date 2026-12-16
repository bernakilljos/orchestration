"""R350 커밋 직전 누락 발견 → 회귀 게이트 반복 실행 근절 (격리 저장소 · 운영 저장소 변경 없음).

세션 실측(2026-11-20): plugin.json 의 core_skill 참조만 고쳤는데 커밋 훅이 marketplace.json 을 요구 → 버전을 억지로 올림 →
JSON(코드 확장자) 이 바뀌어 게이트 stale → 재실행(메모리 보류 포함 3회). 두 원인:
  ① 동반 파일 검사가 커밋 순간에만 돌아 비싼 게이트 '뒤' 에 발견됨 → 게이트가 시험 전에 같은 훅을 미리보기로 불러 한 번에 알림
  ② manifest 가 조금만 바뀌어도 marketplace 요구 → 스테이징된 manifest·marketplace 를 대조해 실제로 어긋날 때만 요구
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "pre-commit-full-check.sh"
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음 (훅 실행 불가)")


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True, capture_output=True)


def _write_json(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "hooks").mkdir(parents=True)
    shutil.copy(HOOK, r / ".claude" / "hooks" / HOOK.name)
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib" / "independent_verifier.py").write_text("# placeholder\n", encoding="utf-8")
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.0", "skills": ["s1", "s2"]})
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "1.0"}]})
    (r / "guide.txt").write_text("guide\n", encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "init")
    return r


def _missing(r):
    return iv.staging_preflight(r)


def test_manifest_edit_without_version_change_needs_no_marketplace(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.0", "skills": ["s2"]})
    (r / "guide.txt").write_text("guide\nfix\n", encoding="utf-8")
    _git(r, "add", "-A")
    assert _missing(r) == []                      # 종전: 무조건 marketplace 요구 → 억지 버전 올림


def test_version_mismatch_and_unregistered_listed_at_once(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1", "skills": ["s1"]})
    _write_json(r / "plugins" / "beta" / "plugin.json", {"name": "beta", "version": "0.1"})
    _git(r, "add", "-A")                          # guide.txt 도 안 바꿈 → 누락 2종을 한 번에
    got = _missing(r)
    assert any(m.startswith("guide.txt") for m in got), got
    mp = [m for m in got if "marketplace.json" in m]
    assert len(mp) == 1 and "alpha" in mp[0] and "1.1" in mp[0] and "beta" in mp[0] and "미등록" in mp[0], got


def test_synced_marketplace_passes(tmp_path):
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1"})
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "1.1"}]})
    (r / "guide.txt").write_text("guide\nbump\n", encoding="utf-8")
    _git(r, "add", "-A")
    assert _missing(r) == []


def test_unstaged_marketplace_fix_still_flagged(tmp_path):
    """작업 폴더에서만 고치고 stage 안 하면 여전히 누락 (스테이징 내용으로 비교)."""
    r = _repo(tmp_path)
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "2.0"})
    (r / "guide.txt").write_text("guide\nx\n", encoding="utf-8")
    _git(r, "add", "-A")
    _write_json(r / ".claude-plugin" / "marketplace.json", {"plugins": [{"name": "alpha", "version": "2.0"}]})
    assert any("marketplace.json" in m for m in _missing(r))


def test_gate_stops_before_tests_and_lists_all(tmp_path):
    r = _repo(tmp_path)
    (r / "engine").mkdir()
    (r / "engine" / "a.py").write_text("x = 2\n", encoding="utf-8")
    _write_json(r / "plugins" / "alpha" / "plugin.json", {"name": "alpha", "version": "1.1"})
    _git(r, "add", "-A")
    res = iv.regression_gate(r, timeout=60)
    assert res["status"] == "incomplete_staging", res
    assert res["tests"] == [] and len(res["missing"]) >= 2      # 시험 0건 실행 · guide + marketplace 한 번에
    stamp = json.loads((r / iv.REGRESSION_STAMP).read_text(encoding="utf-8"))
    assert stamp["status"] == "incomplete_staging"              # 커밋 훅은 이 기록을 통과로 보지 않는다



def test_cli_exit_code_incomplete_is_not_success(monkeypatch, capsys):
    """CLI 는 kit ROOT 에서 게이트를 돌리므로 하위 프로세스로 부르면 실제 저장소 전체 회귀가 뜬다 → 게이트만 대체해 종료 코드 확인."""
    monkeypatch.setattr(iv, "regression_gate", lambda *a, **k: {"status": "incomplete_staging", "missing": ["guide.txt"]})
    assert iv._cli_main(["x", "regression-gate"]) == 1           # 동반 파일 누락 = 미실행 (성공 0 아님)


def test_commit_hook_still_blocks_and_gate_check_unchanged(tmp_path):
    """미리보기 모드가 아닌 실제 커밋 훅은 그대로 차단 · 게이트 기록 검사(6번)도 그대로."""
    r = _repo(tmp_path)
    (r / "engine").mkdir()
    (r / "engine" / "a.py").write_text("x = 3\n", encoding="utf-8")
    (r / "guide.txt").write_text("guide\ny\n", encoding="utf-8")
    _git(r, "add", "-A")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r)}
    env.pop("PRECOMMIT_PREFLIGHT", None)
    p = subprocess.run([BASH, str(r / ".claude" / "hooks" / HOOK.name)], input=json.dumps({"tool_input": {"command": "git commit -m x"}}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(r))
    assert p.returncode == 2 and "회귀 방지 게이트" in p.stderr, p.stderr
    assert iv.staging_preflight(r) == []                         # 미리보기는 게이트 자신을 요구하지 않음


def _with_scan_hook(tmp_path):
    r = _repo(tmp_path)
    shutil.copy(ROOT / ".claude" / "hooks" / "secret-scan.sh", r / ".claude" / "hooks" / "secret-scan.sh")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "scan")
    return r


def test_commit_hook_filename_rule_is_seen_before_the_long_gate(tmp_path):
    r = _with_scan_hook(tmp_path)                 # 12-11: 게이트 55분 통과 뒤 커밋 순간에야 «위험 파일명» 으로 막혔다
    (r / "test_my_secret_thing.txt").write_text("x\n", encoding="utf-8")
    _git(r, "add", "-A")
    got = _missing(r)
    assert len(got) == 1 and "test_my_secret_thing.txt" in got[0], got


def test_ordinary_stage_passes_the_scan_hook(tmp_path):
    r = _with_scan_hook(tmp_path)
    (r / "plain.txt").write_text("x\n", encoding="utf-8")
    (r / "my_secret_unstaged.txt").write_text("x\n", encoding="utf-8")
    _git(r, "add", "plain.txt")
    assert _missing(r) == []                      # stage 에 없는 파일로는 막지 않는다


# ---- 12-15 Preflight 상태 4종 (READY·DEGRADED·BLOCKED·UNKNOWN) · 기존 검사 묶음 ----

def _pf(monkeypatch, tmp_path, miss=(), xdist=True, level="normal", collect=None):
    import importlib.util as _u
    import repair_sandbox as _sb
    monkeypatch.setattr(iv, "staging_preflight", lambda cwd: None if miss is None else list(miss))
    real = _u.find_spec
    monkeypatch.setattr(_u, "find_spec", lambda n, *a: (None if (n == "xdist" and not xdist) else real(n, *a)))
    if level == "error":
        monkeypatch.setattr(_sb, "memory_admission", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    else:
        monkeypatch.setattr(_sb, "memory_admission", lambda *a, **k: {"level": level})
    return iv.preflight_state(tmp_path)


@pytest.mark.parametrize("kw,want", [
    ({}, "READY"),
    ({"xdist": False}, "DEGRADED"),
    ({"level": "constrained"}, "DEGRADED"),
    ({"miss": ["setup/BUILD.md"]}, "BLOCKED"),
    ({"miss": None}, "UNKNOWN"),
    ({"level": "error"}, "UNKNOWN"),
    ({"miss": ["x"], "xdist": False, "level": "error"}, "BLOCKED"),     # BLOCKED 가 우선
])
def test_preflight_state_four_states(monkeypatch, tmp_path, kw, want):
    res = _pf(monkeypatch, tmp_path, **kw)
    assert res["state"] == want and isinstance(res["prep_ms"], int)
    assert {c["name"] for c in res["checks"]} >= {"동반파일·비밀값", "pytest", "xdist", "자원"}


def test_preflight_collect_reused_by_fingerprint(monkeypatch, tmp_path):
    """같은 코드 지문+파이썬 버전이면 수집을 다시 돌리지 않는다 (지문이 바뀌면 다시)."""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "tests").mkdir(parents=True)
    calls = []

    class R:
        returncode, stdout = 0, ""
    monkeypatch.setattr(iv.subprocess, "run", lambda *a, **k: calls.append(a) or R())
    monkeypatch.setattr(iv, "code_fingerprint", lambda cwd: "fp1")
    monkeypatch.setattr(iv, "staging_preflight", lambda cwd: [])
    assert iv.preflight_state(tmp_path, collect=True)["state"] in ("READY", "DEGRADED") and len(calls) == 1
    r2 = iv.preflight_state(tmp_path, collect=True)
    assert len(calls) == 1 and any("재사용" in c["why"] for c in r2["checks"])
    monkeypatch.setattr(iv, "code_fingerprint", lambda cwd: "fp2")
    iv.preflight_state(tmp_path, collect=True)
    assert len(calls) == 2


# ---- 12-15 회귀시험 7단계 (기존 판정을 단계별로 · 미측정 ≠ 통과) ----

def test_regression_stages_map_failures_to_stage_and_keep_unmeasured(tmp_path, monkeypatch):
    rules = {"order": ["integration", "core", "extension"], "integration": ["merge-to-target"], "core": ["approval"],
             "extension": ["plugins/"]}
    monkeypatch.setattr(iv, "_stage_rules", lambda: rules)
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")
    (t / "test_b.py").write_text("# plugins/x\n", encoding="utf-8")
    (t / "test_c.py").write_text("# merge-to-target flow\n", encoding="utf-8")
    (t / "test_d.py").write_text("# 기타\n", encoding="utf-8")
    res = {"status": "regression", "summary": "1 failed", "full": "전체", "tests": ["tests"], "tree": "ab" * 20,
           "new_failures": ["tests/test_a.py::test_x"], "perf": {}}
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, res)}
    assert [s for s in st] == ["Preflight", "Core", "Extension", "Impact", "Integration", "Performance", "Full"]
    assert st["Preflight"]["status"] == "pass"
    assert st["Core"]["status"] == "fail" and st["Core"]["new_failures"] == ["tests/test_a.py"]
    assert st["Extension"]["status"] == "pass" and st["Integration"]["status"] == "pass"
    assert st["Performance"]["status"] == "unmeasured"            # 성능 검사 없음 = 통과 아님
    assert st["Full"]["status"] == "fail" and "분류 안 된 시험 1파일" in st["Full"]["detail"]
    # 문법 오류로 시험 미실행 → Preflight fail · 나머지는 unmeasured (통과로 세지 않음)
    st2 = {s["name"]: s["status"] for s in iv.regression_stages(tmp_path, {"status": "syntax_error", "reason": "x", "tests": ["tests"]})}
    assert st2["Preflight"] == "fail" and st2["Core"] == "unmeasured" and st2["Impact"] == "unmeasured"
    # 영향 범위만 = Full skip
    st3 = {s["name"]: s["status"] for s in iv.regression_stages(tmp_path, {**res, "full": "", "status": "pass", "new_failures": []})}
    assert st3["Full"] == "skip" and st3["Core"] == "pass"


def test_targeted_first_fails_fast_and_never_runs_tests_twice(tmp_path, monkeypatch):
    """b075cb07-5: 전체 회귀 전에 영향 시험 먼저(같은 사본·같은 실행 함수) · 실패면 전체 생략 · 통과면 나머지만(--ignore · 두 번 X)."""
    import importlib.util as _u
    from pathlib import Path as _P
    lib = _P(__file__).resolve().parents[1] / "lib" / "independent_verifier.py"
    sp = _u.spec_from_file_location("iv_tf", lib)
    iv = _u.module_from_spec(sp)
    sp.loader.exec_module(iv)
    calls = []

    def fake(cwd, tests, timeout, nopyc=False):
        calls.append(list(tests))
        if tests == ["t/test_a.py"]:
            return ({"t/test_a.py::x"}, "1 failed", 1) if fake.fail else (set(), "1 passed", 0)
        return set(), "9 passed", 0
    monkeypatch.setattr(iv, "_pytest_failures", fake)
    fake.fail = True
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], [".claude/scripts/tests"], 100, res)
    assert rc == 1 and f == {"t/test_a.py::x"} and len(calls) == 1 and "생략" in res["targeted_first"]["full_run"]
    calls.clear()
    fake.fail = False
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], [".claude/scripts/tests"], 100, {})
    assert rc == 0 and len(calls) == 2 and calls[1] == [".claude/scripts/tests", "--ignore=t/test_a.py"]


def test_r824_incomplete_run_stages_never_pass(tmp_path, monkeypatch):
    """R824 db44e461 B: blocked(시간 초과·부분 실행)·inputs_changed 는 새 실패가 없어도 단계 통과 증거가 아님 → unmeasured."""
    rules = {"order": ["core"], "core": ["approval"]}
    monkeypatch.setattr(iv, "_stage_rules", lambda: rules)
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")
    base = {"summary": "3 passed", "full": "전체", "tests": ["tests"], "tree": "ab" * 20, "new_failures": [], "perf": {}}
    for st in ("blocked", "inputs_changed"):
        s = {x["name"]: x for x in iv.regression_stages(tmp_path, {**base, "status": st})}
        assert s["Core"]["status"] == "unmeasured" and "통과 증거 아님" in s["Core"]["detail"], st
        assert s["Impact"]["status"] == "unmeasured" and s["Full"]["status"] == "fail", st
    # 완료된 판정은 기존 계약 그대로 (pass·preexisting·regression 에서 새 실패 없는 단계 = pass)
    for st in ("pass", "preexisting", "regression"):
        s = {x["name"]: x["status"] for x in iv.regression_stages(tmp_path, {**base, "status": st})}
        assert s["Core"] == "pass" and s["Impact"] == "pass", st


def test_r824_execution_sets_record_e_and_empty_reuse(tmp_path, monkeypatch):
    """R824 B·C: Full 단계에 실제 실행 E(요약 결과 수 합) · 재사용 R=0(OFF) · P 는 미측정(None) · 미완료는 E 미측정."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    base = {"full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 10 passed in 1s · [나머지 전체] 20 passed, 2 skipped in 5s",
            "targeted_first": {"full_run": "나머지 실행"}}
    es = iv.regression_stages(tmp_path, {**base, "status": "pass"})[-1]["execution_sets"]
    assert es["executed_nodes"] == 32 and es["reused_nodes"] == 0 and es["planned_nodes"] is None
    assert es["reuse_mode"] == "off" and es["phases"] == ["targeted", "rest"]
    es2 = iv.regression_stages(tmp_path, {**base, "status": "blocked"})[-1]["execution_sets"]
    assert es2["executed_nodes"] is None


def test_r824_targeted_budget_exhausted_marks_full_run_skipped(tmp_path, monkeypatch):
    """R824: 영향 시험 뒤 시간 예산 소진 → full_run 에 «생략» 기록 (preexisting 차단 소비자가 알아봄)."""
    monkeypatch.setattr(iv, "_pytest_failures", lambda cwd, tests, timeout, nopyc=False: (set(), "1 passed", 0))
    res = {}
    f, s, rc = iv._targeted_then_full(tmp_path, ["t/test_a.py"], ["t"], 0, res)
    assert rc == 3 and res["targeted_first"]["full_run"].startswith("생략")


def test_r824_phase_sec_recorded_and_missing_is_none(tmp_path, monkeypatch):
    """R824 7ae0c284: 단계별 시간 — 영향·나머지 둘 다 기록되면 숫자 · 나머지 기록 없으면 None (0 으로 지어내지 않음)."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    base = {"status": "pass", "full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 3 passed in 1s · [나머지 전체] 2 passed in 1s",
            "targeted_first": {"tests": 1, "sec": 12.5, "full_run": "나머지 실행"}, "rest_phase": {"sec": 7.0, "rc": 0}}
    es = iv.regression_stages(tmp_path, base)[-1]["execution_sets"]
    assert es["phase_sec"] == {"targeted": 12.5, "rest": 7.0}
    base2 = dict(base); base2.pop("rest_phase")
    assert iv.regression_stages(tmp_path, base2)[-1]["execution_sets"]["phase_sec"]["rest"] is None


def test_r824_planned_count_from_xdist_or_summary():
    """R824 7ae0c284: 실행 1회분 P — xdist «N workers [M items]» 우선(실행 전) · 없으면 요약 결과 합(deselected 제외 · 사후) · 둘 다 없으면 None."""
    assert iv._planned_count("created: 2/2 workers\n2 workers [9 items]\n.........\n9 passed in 1.0s") == {
        "count": 9, "source": "xdist_items(실행 전)"}
    assert iv._planned_count("..\n2 passed, 1 skipped, 162 deselected in 4.1s") == {"count": 3, "source": "summary(사후)"}
    assert iv._planned_count("") is None


def test_r824_planned_nodes_and_missing(tmp_path, monkeypatch):
    """R824 7ae0c284: P = 영향+나머지 실행별 계획 합 · E 보다 크면 누락(missing) · 한 실행이라도 미측정·나머지 단계 없음 = None."""
    monkeypatch.setattr(iv, "_stage_rules", lambda: {"order": []})
    x = {"count": 3, "source": "xdist_items(실행 전)"}
    base = {"status": "pass", "full": "전체", "tests": [], "tree": "ab" * 20, "new_failures": [], "perf": {},
            "summary": "[영향 시험 먼저] 3 passed in 1s · [나머지 전체] 2 passed in 1s",
            "targeted_first": {"tests": 1, "sec": 1.0, "full_run": "나머지 실행", "planned": [x]},
            "rest_phase": {"sec": 1.0, "rc": 0, "planned": [{"count": 2, "source": "summary(사후)"}]}}
    es = iv.regression_stages(tmp_path, base)[-1]["execution_sets"]
    assert (es["planned_nodes"], es["executed_nodes"], es["missing_nodes"]) == (5, 5, 0)
    short = dict(base, rest_phase={"sec": 1.0, "rc": 0, "planned": [{"count": 4, "source": "xdist_items(실행 전)"}]})
    assert iv.regression_stages(tmp_path, short)[-1]["execution_sets"]["missing_nodes"] == 2   # 계획 7 · 실행 5 = 누락 2
    unk = dict(base, rest_phase={"sec": 1.0, "rc": 0, "planned": [{"count": 2, "source": "summary(사후)"}, None]})
    assert iv.regression_stages(tmp_path, unk)[-1]["execution_sets"]["planned_nodes"] is None
    no_rest = dict(base); no_rest.pop("rest_phase")
    es2 = iv.regression_stages(tmp_path, no_rest)[-1]["execution_sets"]
    assert es2["planned_nodes"] is None and es2["missing_nodes"] is None
