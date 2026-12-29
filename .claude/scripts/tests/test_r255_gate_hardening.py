"""R255 (2026-11-14) — 커밋 게이트 보완 시험.

1) 변경 소스 자체 문법 검사 (회귀 시험 통과와 별개) · 오류 표본을 넣으면 반드시 잡고 커밋 차단
2) pytest 종료 코드 5 (시험 0건 수집) 는 통과 아님
3) 일반 push 에 붙은 cd 접두·출력 파이프 때문에 생기던 불필요한 승인 요청 제거 (강제·삭제·연결은 그대로 차단)
4) 24시간 넘은 대기 승인 요청은 expired 로 자동 변경
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

ROOT = Path(__file__).resolve().parents[3]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


iv = _load("iv_r255", ".claude/scripts/lib/independent_verifier.py")
ag = _load("ag_r255", ".claude/scripts/approval-gate.py")


# ── 3) 일반 push ─────────────────────────────────────────────
@pytest.mark.parametrize("cmd", [
    "git push origin main 2>&1 | tail -2",          # appr-b4baf8033922 실제 명령
    "git push origin main 2>&1 | tail -8",
    "git push origin main | head -n 5",
    "git push -q 2>&1",
    "git push",
])
def test_plain_push_variants_need_no_approval(cmd):
    assert ag.is_plain_push(cmd)
    assert ag.detect_risk(cmd) is None


@pytest.mark.parametrize("cmd", [
    "git push --force origin main 2>&1 | tail -2",
    "git push -f origin main | tail -2",
    "git push origin :main 2>&1",
    "git push origin +main | tail -1",
    "git push origin main; rm -rf build",
    "git push origin main | sh",
    "cd $(echo /tmp) && git push origin main",
    "cd x && git push --mirror",
    "cd /c/pjt/orchestration_v1 && git push origin main",   # 저장소·HEAD 확정 불가 → 그대로 차단 (HEAD 무결성)
    'cd "C:\\pjt\\orchestration_v1"; git push -q',
    "git push upstream main | tail -2",
    "git commit -m x && git push origin main",
])
def test_dangerous_or_chained_push_still_gated(cmd):
    assert not ag.is_plain_push(cmd)


# ── 4) 만료 ────────────────────────────────────────────────
def test_expire_stale_marks_only_old_waiting(tmp_path, monkeypatch):
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, approval_state TEXT, status TEXT, "
              "risk_category TEXT, risk_detail TEXT, created_at INTEGER)")
    now = int(time.time())
    c.executemany("INSERT INTO tasks VALUES (?,?,?,?,?,?)", [
        ("old", "waiting", "pending", "irreversible", "{}", now - 90000),
        ("new", "waiting", "pending", "irreversible", "{}", now - 60),
        ("appr", "approved", "pending", "irreversible", "{}", now - 90000),
    ])
    c.commit(); c.close()
    monkeypatch.setattr(ag, "get_db_path", lambda: db)
    assert ag.expire_stale(now) == 1
    rows = dict(sqlite3.connect(db).execute("SELECT task_id, approval_state FROM tasks").fetchall())
    assert rows == {"old": "expired", "new": "waiting", "appr": "approved"}
    assert [x["task_id"] for x in ag.list_waiting()] == ["new"]


# ── 1) 변경 소스 문법 검사 ───────────────────────────────────
def test_syntax_check_catches_injected_errors(tmp_path, monkeypatch):
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "bad.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    (tmp_path / "bad.json").write_text('{"a": 1,}', encoding="utf-8")
    (tmp_path / "tsconfig.json").write_text('{ // 주석\n "a": 1 }', encoding="utf-8")
    monkeypatch.setenv("ORCH_VBS_SYNTAX", "off")   # 12-15: .vbs 검사기 생김 → «검사 도구 없는 PC» 로 미검증 경로 유지
    (tmp_path / "x.vbs").write_text("@echo off\n", encoding="utf-8")   # R256: tsconfig·.ps1 은 이제 실제 검사 → 검사기 없는 .vbs (12-11 .bat 은 최소 검사기 생김)
    files = ["ok.py", "bad.py", "bad.json", "tsconfig.json", "x.vbs"]
    if shutil.which("bash"):
        (tmp_path / "bad.sh").write_text("if [ 1 ; then\n", encoding="utf-8")
        files.append("bad.sh")
    r = iv.staged_syntax_check(tmp_path, files)
    bad = {e["file"] for e in r["errors"]}
    assert {"bad.py", "bad.json"} <= bad and "ok.py" in r["checked"]
    assert "ok.py" not in bad
    if shutil.which("bash"):
        assert "bad.sh" in bad
    assert "tsconfig.json" in r["checked"]                               # R256: 주석·끝 쉼표 제거 후 실제 파싱
    assert any(u.startswith("x.vbs") for u in r["unchecked"])           # 못 본 것은 통과로 세지 않음


@pytest.mark.skipif(not (shutil.which("node") and shutil.which("bash")), reason="node·bash 없음")
def test_syntax_check_js_uses_existing_hook(tmp_path):
    (tmp_path / "bad.js").write_text("function (\n", encoding="utf-8")
    (tmp_path / "ok.js").write_text("const a = 1;\n", encoding="utf-8")
    r = iv.staged_syntax_check(tmp_path, ["bad.js", "ok.js"])
    assert [e["file"] for e in r["errors"]] == ["bad.js"] and r["checked"] == ["ok.js"]


# ── 게이트 연결 (실제 git 저장소) ─────────────────────────────
def _repo(tmp_path):
    g = shutil.which("git")
    if not g:
        pytest.skip("git 없음")
    d = tmp_path / "repo"
    d.mkdir()
    init_repo(d)
    (d / "base.txt").write_text("b", encoding="utf-8")
    subprocess.run([g, "add", "."], cwd=d, check=True)
    subprocess.run([g, "commit", "-qm", "base"], cwd=d, check=True)
    return d, g


def test_gate_blocks_commit_on_syntax_error_even_without_tests(tmp_path, monkeypatch):
    d, g = _repo(tmp_path)
    (d / "src.py").write_text("print(\n", encoding="utf-8")
    subprocess.run([g, "add", "src.py"], cwd=d, check=True)
    monkeypatch.setattr(iv, "impact_selection", lambda cwd, staged: {"full": False, "why": "", "tests": []})
    res = iv.regression_gate(d, timeout=60)
    assert res["status"] == "syntax_error" and res["syntax_errors"][0]["file"] == "src.py"


def test_gate_vue_only_change_is_no_longer_skip(tmp_path, monkeypatch):
    d, g = _repo(tmp_path)
    (d / "A.vue").write_text("<template><div></div></template>\n", encoding="utf-8")
    subprocess.run([g, "add", "A.vue"], cwd=d, check=True)
    monkeypatch.setattr(iv, "impact_selection", lambda cwd, staged: {"full": False, "why": "", "tests": []})
    res = iv.regression_gate(d, timeout=60)
    assert res["status"] != "skip" and res["changed_code"] == ["A.vue"]
    assert res["syntax_checked"] == ["A.vue"] or res["syntax_unchecked"]   # 검사했거나 못 본 사유를 남김


def test_gate_pytest_exit5_is_not_pass(tmp_path, monkeypatch):
    d, g = _repo(tmp_path)
    (d / "src.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run([g, "add", "src.py"], cwd=d, check=True)
    monkeypatch.setattr(iv, "impact_selection",
                        lambda cwd, staged: {"full": False, "why": "", "tests": ["tests/test_x.py"]})
    monkeypatch.setattr(iv, "_pytest_failures", lambda cwd, tests, timeout, **kwargs: (set(), "no tests ran in 0.01s", 5))
    res = iv.regression_gate(d, timeout=60)
    assert res["status"] == "blocked" and "수집되지 않음" in res["reason"]


def test_gate_uses_one_deadline_for_primary_baseline_rerun_and_perf(tmp_path, monkeypatch):
    d, g = _repo(tmp_path)
    (d / "tests").mkdir()
    (d / "tests" / "test_x.py").write_text("def test_x(): pass\n", encoding="utf-8")
    subprocess.run([g, "add", "tests/test_x.py"], cwd=d, check=True)
    subprocess.run([g, "commit", "-qm", "test"], cwd=d, check=True)
    (d / "src.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run([g, "add", "src.py"], cwd=d, check=True)
    monkeypatch.setattr(iv, "impact_selection",
                        lambda cwd, staged: {"full": False, "why": "", "tests": ["tests/test_x.py"]})
    deadlines = []

    def fake_failures(cwd, tests, timeout, nopyc=False, deadline=None):
        deadlines.append(deadline)
        return {"tests/test_x.py::test_x"}, "1 failed", 1

    def fake_perf(cwd, staged, deadline=None):
        deadlines.append(deadline)
        return {"status": "none", "items": []}

    monkeypatch.setattr(iv, "_pytest_failures", fake_failures)
    monkeypatch.setattr(iv, "perf_gate", fake_perf)
    res = iv.regression_gate(d, timeout=60)
    assert res["status"] == "preexisting"
    assert len(deadlines) == 4 and all(d is not None for d in deadlines)
    assert len(set(deadlines)) == 1


def test_perf_deadline_expiry_during_retry_is_unmeasured(tmp_path, monkeypatch):
    deadline = time.monotonic() + 0.01

    def delayed(cwd, item, deadline=None):
        time.sleep(0.02)
        return 700.0

    monkeypatch.setattr(iv, "_perf_measure", delayed)
    d = _perf_repo(tmp_path, [{"name": "slow", "cmd": _PY + ["pass"], "budget_ms": 600}],
                   baseline={"slow": {"ms": 100}})
    result = iv.perf_gate(d, ["x"], deadline=deadline)
    assert result["status"] == "perf_unmeasured"
    assert result["items"][0]["verdict"] == "unmeasured"


def test_failed_line_with_spaces_in_param_id_is_parsed():
    # 실제 사례: 매개변수 id 안 공백 때문에 실패 0건으로 집계 → 신규 회귀 판정 불가
    win = r".claude\scripts\tests\test_a.py::test_x[cd /c/x; run main-True]"
    out = "FAILED " + win + "\nFAILED tests/test_b.py::test_y - AssertionError: boom\n2 failed, 5 passed"
    assert set(iv._RX_FAILED.findall(out)) == {win, "tests/test_b.py::test_y"}


def test_failed_regex_catches_collection_error_lines():
    # 12-24 게이트 실측: «6 errors» 가 수집 오류(ERROR <파일> - ...)라 nodeid 가 없어 실패 0 → 기준선 비교 없이 blocked
    out = ("ERROR .claude\\scripts\\tests\\test_c.py - Attrib...\nERROR tests/test_d.py\n"
           "FAILED tests/test_b.py::test_y - AssertionError: boom\nERROR tests/test_e.py::test_z - RuntimeError\n"
           "1 failed, 3 errors")
    assert set(iv._RX_FAILED.findall(out)) == {".claude\\scripts\\tests\\test_c.py", "tests/test_d.py",
                                                "tests/test_b.py::test_y", "tests/test_e.py::test_z"}


def test_syntax_check_treats_invalid_escape_warning_as_error(tmp_path):
    (tmp_path / "w.py").write_text('p = "C:' + chr(92) + 'scripts"\n', encoding="utf-8")   # "\s" 잘못된 이스케이프
    r = iv.staged_syntax_check(tmp_path, ["w.py"])
    assert [e["file"] for e in r["errors"]] == ["w.py"]


# R295·R296 성능 회귀 게이트 — 바뀐 파일과 관련된 속도 항목만 재고 느려지면 차단
def _perf_repo(tmp_path, items, baseline=None):
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "perf-budget.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    if baseline is not None:
        (tmp_path / ".claude" / "state").mkdir(parents=True)
        (tmp_path / ".claude" / "state" / "perf-baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    return tmp_path


_PY = [sys.executable, "-c"]


def test_perf_gate_skips_items_not_triggered(tmp_path):
    d = _perf_repo(tmp_path, [{"name": "느린것", "cmd": _PY + ["import time;time.sleep(0.3)"], "triggers": ["src/*"], "budget_ms": 1}])
    result = iv.perf_gate(d, ["docs/a.md"])
    assert result["status"] == "not_triggered"
    assert result["execution"]["state"] == "unmeasured"
    assert result["execution"]["started_at"] and result["execution"]["finished_at"]


def test_perf_gate_blocks_over_budget_and_passes_under(tmp_path):
    d = _perf_repo(tmp_path, [{"name": "느린것", "cmd": _PY + ["import time;time.sleep(0.25)"], "triggers": ["src/*"],
                               "budget_ms": 100, "runs": 3, "warmup": 1}])
    r = iv.perf_gate(d, ["src/x.py"])
    assert r["status"] == "perf_regression" and "상한" in r["items"][0]["reason"]
    assert not (d / ".claude" / "state" / "perf-baseline.json").exists()      # 실패는 기준선으로 남기지 않음
    d2 = _perf_repo(tmp_path / "b", [{"name": "빠른것", "cmd": _PY + ["pass"], "budget_ms": 5000, "runs": 3}])
    passed = iv.perf_gate(d2, ["any"])
    assert passed["status"] == "pass"
    assert passed["execution"]["state"] == "completed"
    assert json.loads((d2 / ".claude" / "state" / "perf-baseline.json").read_text(encoding="utf-8"))["빠른것"]["ms"] > 0


def test_perf_gate_blocks_regression_against_baseline(tmp_path):
    d = _perf_repo(tmp_path, [{"name": "느려짐", "cmd": _PY + ["import time;time.sleep(0.3)"], "max_regress_pct": 30, "runs": 3}],
                   baseline={"느려짐": {"ms": 50, "at": 0}})
    r = iv.perf_gate(d, ["x"])
    assert r["status"] == "perf_regression" and "기준선" in r["items"][0]["reason"] and "ms_retry" in r["items"][0]


def test_perf_gate_failed_command_is_unmeasured_not_pass(tmp_path):
    d = _perf_repo(tmp_path, [{"name": "깨짐", "cmd": _PY + ["import sys;sys.exit(3)"], "runs": 3}])
    assert iv.perf_gate(d, ["x"])["status"] == "perf_unmeasured"


def test_perf_gate_local_items_are_read(tmp_path):
    d = _perf_repo(tmp_path, [])
    (d / ".claude" / "config" / "perf-budget.local.json").write_text(
        json.dumps({"items": [{"name": "페이지", "cmd": _PY + ["pass"], "budget_ms": 5000, "runs": 3}]}), encoding="utf-8")
    r = iv.perf_gate(d, ["x"])
    assert r["status"] == "pass" and r["items"][0]["name"] == "페이지"


def test_perf_gate_baseline_is_median_and_needs_absolute_margin(tmp_path, monkeypatch):
    """R303 일시 변동으로 정상 커밋이 막히지 않게 — 기준선 = 최근 통과 7개 중앙값 · 비율과 절대 폭(60ms) 둘 다 넘어야 차단."""
    assert iv._perf_baseline_ms({"samples": [450, 440, 300, 460, 455]}) == 450   # 빠른 1회(300)에 끌려가지 않음
    assert iv._perf_baseline_ms({"ms": 373, "at": 0}) == 373                       # 옛 형식 읽기
    assert iv._perf_baseline_ms(None) is None
    items = [{"name": "항목", "cmd": _PY + ["pass"], "runs": 3}]
    seq = iter([524.0, 100.0, 700.0, 690.0])   # 통과는 재측정 없음 · 차단 후보만 1번 더
    monkeypatch.setattr(iv, "_perf_measure", lambda cwd, it: next(seq))
    d = _perf_repo(tmp_path, items, baseline={"항목": {"samples": [443, 433, 434, 387, 470, 446, 485]}})
    assert iv.perf_gate(d, ["x"])["status"] == "pass"            # 실측 변동 범위(387~524) 안 = 통과
    d2 = _perf_repo(tmp_path / "b", items, baseline={"항목": {"ms": 60, "at": 0}})
    assert iv.perf_gate(d2, ["x"])["status"] == "pass"           # 60→100 은 67% 지만 40ms = 잡음 폭 안
    d3 = _perf_repo(tmp_path / "c", items, baseline={"항목": {"samples": [450] * 7}})
    r = iv.perf_gate(d3, ["x"])
    assert r["status"] == "perf_regression" and r["items"][0]["ms"] == 690.0   # 진짜 느려짐은 그대로 차단
    b = json.loads((d / ".claude" / "state" / "perf-baseline.json").read_text(encoding="utf-8"))["항목"]
    assert b["samples"][-1] == 524.0 and len(b["samples"]) == 7 and b["ms"] == 446.0


@pytest.mark.timing   # R824: 성능 비교(시간 측정) 시험 — 병렬 기능 시험과 분리해 직렬 격리 실행 (12-14 게이트 4회 병렬 12 부하에서만 실패)
def test_r356_perf_gate_compares_head_under_same_conditions(tmp_path):
    """R356: 기준선(11-18 391ms)이 데이터 증가로 낡아 아무것도 안 바꾼 HEAD 도 720ms 인데, 상태줄을 더 빠르게 한 커밋까지
    '회귀' 로 막던 것 → 기준선을 넘으면 같은 시점에 HEAD 판(바뀐 trigger 파일만 HEAD 내용으로 잠시 바꿔)도 재서
    HEAD 대비 허용 안이면 통과(기준선은 실측으로 갱신) · HEAD 보다 느려졌으면 그대로 차단 · 작업 파일은 원래대로 복원."""
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True)
    init_repo(tmp_path)
    (tmp_path / "src").mkdir()
    v = tmp_path / "src" / "v.txt"
    v.write_text("0.30", encoding="utf-8")
    g("add", "-A"); g("commit", "-qm", "head")
    cmd = _PY + ["import time;time.sleep(float(open('src/v.txt').read()))"]
    d = _perf_repo(tmp_path, [{"name": "항목", "cmd": cmd, "triggers": ["src/*"], "runs": 3, "warmup": 1}],
                   baseline={"항목": {"samples": [50] * 7}})
    v.write_text("0.31", encoding="utf-8")                                   # HEAD 와 같은 수준 (기준선 50ms 보다는 훨씬 느림)
    g("add", "-A")
    r = iv.perf_gate(d, ["src/v.txt"])
    it = r["items"][0]
    assert r["status"] == "pass" and it["head_ms"] >= 280 and "HEAD" in it.get("note", ""), r
    assert v.read_text(encoding="utf-8") == "0.31"                           # 작업 파일 복원
    b = json.loads((d / ".claude/state/perf-baseline.json").read_text(encoding="utf-8"))["항목"]
    assert b["samples"][-1] >= 280                                            # 기준선이 실측으로 따라감
    v.write_text("0.70", encoding="utf-8")                                    # HEAD(0.30) 보다 확실히 느림
    g("add", "-A")
    (d / ".claude/state/perf-baseline.json").write_text(json.dumps({"항목": {"samples": [50] * 7}}), encoding="utf-8")
    r = iv.perf_gate(d, ["src/v.txt"])
    it2 = r["items"][0]
    # 12-23 59a5814d: 절대값 head_ms < 500 은 python 시작 시간에 묶여 CPU 경합 때 깨졌다 (평상시 sleep 0.30 중앙 483ms ·
    #   부하 주입 3회 중 2 fail 535.9ms) → HEAD(0.30) 를 쟀는지는 같은 시점 변경(0.70) 측정과의 차이로 (기대 400ms · 시작 비용 상쇄)
    assert r["status"] == "perf_regression" and it2["ms"] - it2["head_ms"] >= 200, it2
    assert v.read_text(encoding="utf-8") == "0.70"
    assert not (d / ".claude/state/perf-head-swap").exists()                 # 임시 백업 정리


def test_perf_gate_head_compare_with_new_trigger_file(tmp_path):
    """2026-11-29: 이번 커밋이 처음 넣는 trigger 파일(HEAD 에 없음)이 있으면 HEAD 비교가 통째로 포기돼(None) 기계 부하로 튄 값이
    그대로 회귀로 막혔다 (kit R375 전파분 · hooks/tool/ 새 파일 2개) → 새 파일은 측정 동안만 치워 HEAD 상태로 비교 · 끝나면 복원."""
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True)
    init_repo(tmp_path)
    (tmp_path / "src").mkdir()
    v = tmp_path / "src" / "v.txt"
    v.write_text("0.30", encoding="utf-8")
    g("add", "-A"); g("commit", "-qm", "head")
    cmd = _PY + ["import time,os;time.sleep(float(open('src/v.txt').read()));assert True"]
    d = _perf_repo(tmp_path, [{"name": "항목", "cmd": cmd, "triggers": ["src/*"], "runs": 3, "warmup": 1}],
                   baseline={"항목": {"samples": [50] * 7}})
    v.write_text("0.31", encoding="utf-8")
    new = tmp_path / "src" / "new.py"
    new.write_text("# 새 파일", encoding="utf-8")
    g("add", "-A")
    r = iv.perf_gate(d, ["src/v.txt", "src/new.py"])
    it = r["items"][0]
    assert r["status"] == "pass" and it.get("head_ms", 0) >= 280 and "HEAD" in it.get("note", ""), r
    assert new.read_text(encoding="utf-8") == "# 새 파일" and v.read_text(encoding="utf-8") == "0.31"   # 둘 다 복원
    assert not (d / ".claude/state/perf-head-swap").exists()


def test_r357_perf_item_env_is_applied(tmp_path):
    """R357: 속도 항목의 env 가 측정 명령에 전달 (상태줄은 STATUSLINE_CACHE_SEC=0 — 같은 입력 반복 측정이 재사용 출력을 재면 124ms 로 낮게 나옴)."""
    import sys as _s
    code = "import os,sys; sys.exit(0 if os.environ.get('R357_PERF_ENV') == 'on' else 3)"
    item = {"name": "x", "cmd": [_s.executable, "-c", code], "runs": 3, "warmup": 1}
    assert iv._perf_measure(tmp_path, item) is None                                # env 없으면 실패 = 측정 실패
    assert iv._perf_measure(tmp_path, {**item, "env": {"R357_PERF_ENV": "on"}}) is not None
    cfg = json.loads((ROOT / ".claude/config/perf-budget.json").read_text(encoding="utf-8"))
    sl = next(i for i in cfg["items"] if i["name"] == "상태줄 1회")
    assert sl.get("env", {}).get("STATUSLINE_CACHE_SEC") == "0"


@pytest.mark.timing   # R824: 성능 비교(시간 측정) 시험 — 병렬 기능 시험과 분리해 직렬 격리 실행 (12-14 게이트 4회 병렬 12 부하에서만 실패)
def test_perf_gate_budget_over_also_compares_head(tmp_path):
    """2026-11-30: «상한» 초과는 HEAD 비교 없이 바로 차단돼, HEAD 판도 상한(600ms)을 넘는 흔들림 구간에서 시험 실패 0 인
    커밋이 막혔다 (도구 호출 직전 검사 작업본 582·HEAD 594~611ms) → 상한 초과도 같은 시점 HEAD 대비 허용 안이면 통과 ·
    HEAD 보다 확실히 느려졌으면 그대로 차단 · git 이 아니어서 HEAD 를 못 재면 종전대로 차단(test_perf_gate_blocks_over_budget_and_passes_under)."""
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True)
    init_repo(tmp_path)
    (tmp_path / "src").mkdir()
    v = tmp_path / "src" / "v.txt"
    v.write_text("0.30", encoding="utf-8")
    g("add", "-A"); g("commit", "-qm", "head")
    cmd = _PY + ["import time;x=open('src/v.txt').read();open('ran.log','a').write(x+' ');time.sleep(float(x))"]
    d = _perf_repo(tmp_path, [{"name": "항목", "cmd": cmd, "triggers": ["src/*"], "budget_ms": 150, "runs": 3, "warmup": 1}])
    v.write_text("0.31", encoding="utf-8")                                   # 상한 150ms 초과 · HEAD(0.30)와 같은 수준
    g("add", "-A")
    r = iv.perf_gate(d, ["src/v.txt"])
    it = r["items"][0]
    assert r["status"] == "pass" and it["head_ms"] >= 280 and "상한" in it.get("note", ""), r
    assert v.read_text(encoding="utf-8") == "0.31"
    (tmp_path / "ran.log").unlink()
    v.write_text("0.70", encoding="utf-8")                                    # HEAD 보다 확실히 느림 → 차단
    g("add", "-A")
    r = iv.perf_gate(d, ["src/v.txt"])
    assert r["status"] == "perf_regression" and "상한" in r["items"][0]["reason"] and r["items"][0]["head_ms"] is not None, r
    ran = (tmp_path / "ran.log").read_text().split()                          # 12-29: head_ms < 500 은 부하에서 548 로 튐 → 실제로 잰 판을 직접 확인
    assert set(ran) == {"0.70", "0.30"} and ran.count("0.30") >= 3, ran        # HEAD 측정은 HEAD 내용(0.30)으로 돌았다
    assert v.read_text(encoding="utf-8") == "0.70" and not (d / ".claude/state/perf-head-swap").exists()


def _perf_order(monkeypatch, tmp_path, seq, head):
    vals = iter(seq)
    monkeypatch.setattr(iv, "_perf_measure", lambda cwd, it: next(vals))
    monkeypatch.setattr(iv, "_perf_measure_head", lambda cwd, it, files: head)
    d = _perf_repo(tmp_path, [{"name": "항목", "cmd": _PY + ["pass"], "triggers": ["src/*"], "budget_ms": 600}])
    return iv.perf_gate(d, ["src/v.py"])


def test_change_slow_only_before_head_is_load_noise(tmp_path, monkeypatch):
    """2026-12-11 실측 재현: 시험 직후 변경 703ms 두 번 · 부하가 빠진 뒤 HEAD 334ms → 다시 재면 100ms = 이 변경 탓이 아님."""
    r = _perf_order(monkeypatch, tmp_path, [720.0, 703.3, 100.0], 334.4)
    assert r["status"] == "pass" and r["items"][0]["ms_after_head"] == 100.0, r


def test_change_still_slow_after_head_is_blocked(tmp_path, monkeypatch):
    """정말 느린 변경은 HEAD 뒤에 다시 재도 넘는다 = 차단."""
    r = _perf_order(monkeypatch, tmp_path, [720.0, 703.3, 690.0], 334.4)
    assert r["status"] == "perf_regression" and r["items"][0]["ms_after_head"] == 690.0, r


def test_perf_measure_head_with_deadline_no_nameerror(tmp_path, monkeypatch):
    """12-18 게이트 04ffdf87: 실제 게이트는 deadline 을 넘겨 _perf_measure_head 를 부르는데 그 함수가 모듈에 없는 `time` 을 써
    NameError → 시험 3,750 전부 통과해도 perf_unmeasured 로 정본 복사 거부. 기존 시험은 이 함수를 대역으로 바꿔 못 잡았다."""
    repo = init_repo(tmp_path / "r", commit=True)
    (repo / "README.txt").write_text("changed", encoding="utf-8")
    seen = {}
    monkeypatch.setattr(iv, "_perf_measure", lambda cwd, it, deadline=None: seen.setdefault("body", (cwd / "README.txt").read_text()) and 12.5)
    ms = iv._perf_measure_head(repo, {"name": "x"}, ["README.txt"], deadline=time.monotonic() + 60)
    assert ms == 12.5
    assert seen["body"] != "changed"                                   # HEAD 내용으로 잼
    assert (repo / "README.txt").read_text(encoding="utf-8") == "changed"   # 원래대로 복원


def test_failed_nodeid_param_escape_kept_for_rerun():
    """12-26 b19 게이트: FAILED 줄의 시험 이름 전체에서 역슬래시를 / 로 바꿔 매개변수 안 pytest 이스케이프(\\uacf5)가
    /uacf5 로 망가짐 → 표적 재시험 «시험 0건»(rc 4) → 실패 분류 불가로 게이트가 막혔다. 파일 부분만 바꿔야 한다."""
    out = "FAILED .claude\\scripts\\tests\\test_x.py::test_a[\\uacf5\\ubc31- ] - AssertionError\n"
    got = {iv._nid_slash(m) for m in iv._RX_FAILED.findall(out)}
    assert got == {".claude/scripts/tests/test_x.py::test_a[\\uacf5\\ubc31- ]"}



def test_timing_learned_list_keeps_param_escape(tmp_path, monkeypatch):
    """62차 D1: 시간 민감 시험 학습 목록(timing_sensitive_tests)이 시험 이름 전체를 / 로 바꿔 «[\\uacf5]» → «[/uacf5]» 로 학습 →
    conftest 의 timing 표시가 한글 매개변수 시험에 영영 붙지 않음 (conftest 쪽 수정이 효과 없음)."""
    import json, time
    sd = tmp_path / "state"
    sd.mkdir()
    nid = ".claude/scripts/tests/test_x.py::test_a[\\uacf5]"
    (sd / "regression-gate.t1.json").write_text(json.dumps({"tree": "t1", "at": time.time() - 10, "summary": "1 failed, 3 passed",
                                                         "full_only_failures": [nid]}), encoding="utf-8")
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(sd))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert iv.timing_sensitive_tests(tmp_path) == [nid]
