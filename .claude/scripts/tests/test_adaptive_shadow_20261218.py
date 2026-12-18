"""Adaptive shadow (R375 3a432280): 기록 전용 · 실제 선택 불변 · 예외 시 기존 경로 · 분류 · 사유 기록."""
import json
import os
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
    assert a == b                                         # 실제 선택·사유 불변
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
    assert json.loads(r.stdout) == json.loads(base.stdout)   # shadow 키 없이 기존 출력 그대로
