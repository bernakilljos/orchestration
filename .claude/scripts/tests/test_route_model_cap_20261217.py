"""route.py --check 모델별 하루 비용 상한 = 실제 기록된 지출 기준 (2026-12-17 · 사용자 승인). 실제 metrics 스키마 · 격리 DB · 실제 CLI."""
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
M = "claude-fable-5-2"


@pytest.fixture
def kit(tmp_path):
    """실제 route.py 를 빈 프로젝트에서 실행 — 운영 orca.db 미접촉."""
    s = tmp_path / ".claude" / "scripts"
    shutil.copytree(SCRIPTS / "lib", s / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(SCRIPTS / "route.py", s / "route.py")
    (tmp_path / ".claude" / "state").mkdir()
    shutil.copytree(SCRIPTS.parent / "config", tmp_path / ".claude" / "config")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCHESTRATION_ROOT": str(tmp_path)}

    def run(*a):
        return subprocess.run([sys.executable, "-X", "utf8", str(s / "route.py"), *a], env=env, cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run("--set-daily-limit", "10").returncode == 0            # Fable 상한 = 10 × 50% = $5
    db = tmp_path / ".claude" / "state" / "orca.db"
    assert db.is_file()

    def add(cost, ai="claude-agent:fix", model=M, ago=60):
        c = sqlite3.connect(db)
        c.execute("INSERT INTO metrics(task_id,ai,model_id,cost_usd,latency_ms,success,recorded_at) VALUES('t',?,?,?,1,1,?)",
                  (ai, model, cost, int(time.time()) - ago))
        c.commit()
        c.close()
    return run, add, db


def test_cap_uses_recorded_cost_of_this_model_in_last_24h(kit):
    run, add, _ = kit
    add(4.0)
    add(9.0, ago=25 * 3600)                                           # 하루 지난 지출 제외
    add(9.0, model="claude-opus-5-5")                                 # 다른 모델 제외
    add(None)                                                         # 비용 미기록 = 합계에 없음
    r = run("--check", M)
    assert r.returncode == 0 and "cap_ok=1 spent=$4.00 cap=$5.00" in r.stdout, r.stdout + r.stderr
    add(0.5, ai=M, model=None)                                        # ai 열에 모델 이름을 적은 기록도 포함
    add(0.5)                                                          # 상한과 같아지면 막힘
    r = run("--check", M)
    assert r.returncode == 1 and "cap_ok=0 spent=$5.00" in r.stdout, r.stdout + r.stderr
    assert run("--check", "claude-opus-5-5").returncode == 0          # 모델 상한이 없는 모델은 종전대로


def test_unreadable_spend_is_unknown_and_does_not_pass(kit):
    run, _, db = kit
    c = sqlite3.connect(db)
    c.execute("ALTER TABLE metrics RENAME COLUMN cost_usd TO old_cost")
    c.commit()
    c.close()
    r = run("--check", M)
    assert r.returncode == 1 and "cap_ok=0 spent=UNKNOWN" in r.stdout and "UNKNOWN" in r.stderr


def test_without_daily_limit_behaviour_is_unchanged(kit):
    run, add, db = kit
    add(999.0)
    c = sqlite3.connect(db)
    c.execute("UPDATE budget SET daily_limit_usd=NULL")
    c.commit()
    c.close()
    r = run("--check", M)
    assert r.returncode == 0 and r.stdout.strip() == "quota_ok=1 budget_ok=1"
