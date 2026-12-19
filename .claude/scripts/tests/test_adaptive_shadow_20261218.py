"""Adaptive shadow (R375 3a432280): 기록 전용 · 실제 선택 불변 · 예외 시 기존 경로 · 분류 · 사유 기록."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
import adaptive_shadow as sh  # noqa: E402


@pytest.fixture
def kit(tmp_path):
    s = tmp_path / ".claude" / "scripts"
    shutil.copytree(SCRIPTS / "lib", s / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(SCRIPTS / "route.py", s / "route.py")
    shutil.copy2(SCRIPTS / "approval-gate.py", s / "approval-gate.py")
    (tmp_path / ".claude" / "state").mkdir()
    shutil.copytree(SCRIPTS.parent / "config", tmp_path / ".claude" / "config")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCHESTRATION_ROOT": str(tmp_path)}

    def run(*a):
        return subprocess.run([sys.executable, "-X", "utf8", str(s / "route.py"), *a], env=env, cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8", timeout=90)
    return run, tmp_path


def _sel(d):
    """실행 순간 자원 측정값(worker_cap · RAM/CPU)은 두 실행 사이에 달라질 수 있어 비교에서 뺀다 (gate26 부하 실측)."""
    d = dict(d)
    d.pop("worker_count", None)
    d["reason"] = re.sub(r" \[worker_cap \d+\]", "", d.get("reason", ""))
    return d


def test_classification_readonly_reversible_unknown_risky():
    assert sh.decide("현재 상태 조회해줘")["class"] == "read_only"
    assert sh.decide("git status show")["shadow_kind"] == "cli"
    assert sh.decide("dry-run 으로 미리보기")["class"] == "reversible"
    assert sh.decide("아키텍처 설계 판단해줘")["class"] == "unknown"
    assert sh.decide("그냥 뭔가 해줘")["class"] == "unknown"
    r = sh.decide("rm -rf /var/data 지워")
    assert r["class"] == "risky" and r["shadow_kind"] == "model"


def test_reasons_recorded_and_never_adopted():
    d = sh.decide("상태 조회", actual={"ai": "x"})
    assert d["reasons"] and d["adopted"] is False and d["executed_by"] == "existing_route"
    assert d["actual_selection"] == {"ai": "x"}


def test_exception_returns_none(monkeypatch):
    monkeypatch.setattr(sh, "_load_config", lambda p=None: (_ for _ in ()).throw(RuntimeError("boom")))
    assert sh.decide("상태 조회") is None
    assert sh.record(None) is False


def test_risk_loader_failure_is_unknown_not_candidate(monkeypatch):
    monkeypatch.setattr(sh, "_detect_risk", lambda m: (None, "UNKNOWN: x"))
    assert sh.decide("상태 조회")["class"] == "unknown"


def test_route_output_unchanged_by_shadow(kit):
    run, root = kit
    base = run("--task-type", "simple", "--estimated-tokens", "100")
    with_sh = run("--task-type", "simple", "--estimated-tokens", "100", "--shadow-message", "상태 조회해줘")
    assert base.returncode == 0 and with_sh.returncode == 0
    a, b = json.loads(base.stdout), json.loads(with_sh.stdout)
    shadow = b.pop("shadow")
    assert _sel(a) == _sel(b)                             # 실제 선택·사유 불변 (자원 측정값 제외)
    assert shadow["class"] == "read_only" and shadow["recorded"] is True
    assert shadow["actual_selection"]["ai"] == a["ai"]
    line = (root / ".claude" / "state" / "adaptive-shadow.jsonl").read_text(encoding="utf-8").strip()
    assert json.loads(line)["adopted"] is False


def test_route_falls_back_when_shadow_breaks(kit):
    run, root = kit
    (root / ".claude" / "config" / "adaptive-shadow.json").write_text("{broken", encoding="utf-8")
    base = run("--task-type", "simple", "--estimated-tokens", "100")
    r = run("--task-type", "simple", "--estimated-tokens", "100", "--shadow-message", "상태 조회")
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert "shadow" not in out
    assert _sel(out) == _sel(json.loads(base.stdout))   # shadow 키 없이 기존 출력 그대로 (자원 측정값 제외)


def _run_hook(tmp_path, monkeypatch, prompt, env=None):
    """훅 run() 을 그대로 돌린다 (분류만 가짜 · shadow 는 실제 모듈 · 기록은 임시 root)."""
    hooks = Path(__file__).resolve().parents[2] / "hooks" / "prompt"
    monkeypatch.syspath_prepend(str(hooks))
    sys.modules.pop("user_prompt_auto_planner", None)
    import user_prompt_auto_planner as up

    class _Cls:
        @staticmethod
        def classify(_m):
            return {"ai": "codex", "task_type": "impl", "reason": "근거", "matched_pattern": None}

    monkeypatch.setattr(up, "load_script", lambda name: _Cls if name == "classify-task" else None)
    monkeypatch.setenv("AUTO_GOAL_REGISTER", "0")
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    real_lib = Path(__file__).resolve().parents[1] / "lib"

    class _Ctx:
        root = tmp_path
        payload = {"prompt": prompt}

        def mark(self, _n):
            pass

    monkeypatch.syspath_prepend(str(real_lib))
    return up.run(_Ctx())


def test_3a432280_real_hook_records_shadow_without_changing_selection(tmp_path, monkeypatch):
    """12-19 3a432280 독립 판정 «classify-task/auto-dispatch 경로 미연결» — 실제 훅 분류 직후 shadow 1줄 기록 ·
    실제 선택(ai=codex)은 그대로 · adopted False · 원문 프롬프트(비밀 문자열 포함)는 기록하지 않음."""
    out = _run_hook(tmp_path, monkeypatch, "상태 보여줘 secret=zz9secret 이 파일 구현해줘")
    log = tmp_path / ".claude" / "state" / "adaptive-shadow.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, lines
    rec = json.loads(lines[0])
    assert rec["adopted"] is False and rec["mode"] == "shadow"
    assert rec["actual_selection"]["ai"] == "codex" and rec["actual_selection"]["task_type"] == "impl"
    assert "zz9secret" not in lines[0] and "구현해줘" not in lines[0]
    assert out is None or "codex" in json.dumps(out, ensure_ascii=False)   # 안내(선택) 문구는 기존 그대로


def test_3a432280_hook_shadow_can_be_turned_off(tmp_path, monkeypatch):
    _run_hook(tmp_path, monkeypatch, "상태 보여줘 구현해줘", env={"ORCH_ADAPTIVE_SHADOW": "0"})
    assert not (tmp_path / ".claude" / "state" / "adaptive-shadow.jsonl").exists()
