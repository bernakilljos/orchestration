"""12-30 «키트 결함 50건» 50번 — 자동 시험 밖에 있던 scripts/test-*.py 를 실제로 돌린다 · 운영 DB 를 지우거나 비우지 않는가.

종전: test-state-db.py 가 운영 orca.db 를 지우고 test-metrics.py 가 metrics 를 비웠다. 여기서는 «운영» 자리에 표식 DB 를 두고 그대로인지 본다."""
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
ISOLATED = ["test-state-db.py", "test-metrics.py", "test-router.py", "test-watchdog.py", "test-h1-h2-h4-e2e.py"]
# 여기서 돌리지 않는 것과 이유 (새 파일이 생기면 둘 중 한 곳에 넣어야 통과)
NOT_RUN = {"test-haiku.py": "키가 있으면 유료 호출", "test-statusline-widths.py": "실행 중 화면 상태 파일을 잠시 바꿈 · 옛 줄 구성 기준",
           "test-phase1-e2e-real.py": "운영 목표 표에 등록함", "test-phase1-vertical-poc.py": "운영 목표 표에 등록함",
           "test-workflow-full-chain-e2e.py": "저장소 상태 폴더에 기록함", "test-workflow-run-e2e.py": "저장소 상태 폴더에 기록함"}


def _prod(tmp_path):
    db = tmp_path / ".claude" / "state" / "orca.db"
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE metrics (id INTEGER)")
    c.execute("INSERT INTO metrics VALUES (7)")
    c.commit()
    c.close()
    return db


@pytest.mark.parametrize("name", ISOLATED)
def test_script_passes_and_leaves_production_db_alone(tmp_path, name):
    db = _prod(tmp_path)
    before = db.read_bytes()
    r = subprocess.run([sys.executable, "-X", "utf8", str(S / name)], env={**os.environ, "ORCHESTRATION_ROOT": str(tmp_path)},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert db.read_bytes() == before and sorted(p.name for p in db.parent.iterdir()) == ["orca.db"]
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-800:]


def test_every_script_is_run_or_explained():
    have = {p.name for p in S.glob("test-*.py")}
    assert have - set(ISOLATED) - set(NOT_RUN) == set()


def test_destructive_scripts_isolate_before_opening_the_db():
    for p in S.glob("test-*.py"):
        src = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"db_path\.unlink|DELETE FROM|init_schema\(", src):
            assert "smoke_env.isolate()" in src and src.index("smoke_env.isolate()") < src.index("from state_db import"), p.name


def test_isolate_refuses_when_state_db_already_loaded():
    code = f"import sys; sys.path.insert(0, {str(S / 'lib')!r}); import state_db, smoke_env; smoke_env.isolate()"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode != 0 and "RuntimeError" in r.stderr
