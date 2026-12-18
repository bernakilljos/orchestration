"""R375 dec173d3 (18b6beed 독립 판정): lib/task_state 의 claim fencing 이 실제 워커 배치(codex·gemini·haiku)에 연결되지 않았다 —
배치가 claim stdout 을 nul 로 버리고 완료·실패를 토큰 없이 불러, 같은 worker 이름으로 재claim 된 뒤에도 옛 실행이 완료를 덮었다.

이 시험은 실제 배치 파일의 claim 블록과 완료·실패 줄을 «그대로» 잘라 격리 임시 DB 로 cmd 에서 실행한다 (워커·모델 실행 없음):
  ① claim 성공 → 토큰을 받아 완료에 넘겨 completed
  ② 다른 워커가 소유 → rc 3 → 실행 안 함(LOOP 로)
  ③ 같은 worker 재claim 뒤 옛 실행의 늦은 완료·실패 = 거부 (새 claim 유지)
  ④ DB·행 없음 → 종전 흐름(토큰 없음·실행 계속)
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
BATS = {"codex": "Worker", "gemini": "Verifier", "haiku": "Validator"}

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="cmd 배치 실행은 Windows 전용")


def _proj(tmp_path, rows=()):
    proj = tmp_path / "proj"
    (proj / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir(parents=True)
    shutil.copy2(SCRIPTS / "lib" / "task_state.py", proj / ".claude" / "scripts" / "lib" / "task_state.py")
    db = proj / ".claude" / "state" / "orca.db"
    if rows is not None:
        c = sqlite3.connect(str(db))
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, ai_assigned TEXT, worker_id TEXT, "
                  "status TEXT NOT NULL, locked_at INTEGER, locked_until INTEGER, created_at INTEGER NOT NULL, "
                  "completed_at INTEGER, retry_count INTEGER DEFAULT 0)")
        for r in rows:
            c.execute("INSERT INTO tasks(task_id,task_file,status,worker_id,locked_at,created_at) VALUES (?,?,?,?,?,1)", r)
        c.commit()
        c.close()
    return proj, db


def _row(db):
    c = sqlite3.connect(str(db))
    try:
        return c.execute("SELECT status, worker_id, locked_at FROM tasks WHERE task_id='t'").fetchone()
    finally:
        c.close()


def _blocks(pre):
    """실제 배치에서 claim 블록(주석 ~ 닫는 괄호)과 completed·failed 줄을 원문 그대로."""
    text = (SCRIPTS / f"{pre}-auto.bat").read_text(encoding="utf-8")
    lines = text.splitlines()
    i = next(n for n, ln in enumerate(lines) if "18b6beed(dec173d3)" in ln)
    j = next(n for n in range(i, len(lines)) if lines[n] == ")")
    finish = {st: next(ln.strip() for ln in lines if f'update "%TASK_ID%" {st} "{pre}-%CHILD_ID%"' in ln) for st in ("completed", "failed")}
    return lines[i:j + 1], finish


def _run(proj, pre, steps, tmp_path):
    claim, finish = _blocks(pre)
    body = ["@echo off", "chcp 65001 >nul", "setlocal enabledelayedexpansion",
            f'set "PROJECT_ROOT={proj}"', 'set "TASK_ID=t"', 'set "CHILD_ID=1"', f'pushd "{proj}"']
    for st in steps:
        if st == "claim":
            body += claim + ["echo TOKEN=!CLAIM_TOKEN!"]
        elif st.startswith("set_token="):
            body.append(f'set "CLAIM_TOKEN={st.split("=", 1)[1]}"')
        else:
            body.append(finish[st])
    body += ["echo RAN", "popd", "goto END", ":LOOP", "echo SKIPPED", ":END", "endlocal"]
    script = tmp_path / f"run_{pre}_{len(list(tmp_path.glob('run_*')))}.cmd"
    script.write_text("\r\n".join(body) + "\r\n", encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
    env.pop("PYTEST_CURRENT_TEST", None)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(["cmd", "/d", "/c", str(script)], capture_output=True, env=env, timeout=120, creationflags=flags)
    out = r.stdout.decode("utf-8", "replace")
    tok = re.search(r"TOKEN=(\S*)", out)
    return out, (tok.group(1) if tok else None)


@pytest.mark.parametrize("pre", list(BATS))
def test_static_every_finish_call_passes_claim_token(pre):
    text = (SCRIPTS / f"{pre}-auto.bat").read_text(encoding="utf-8")
    calls = [ln for ln in text.splitlines() if "task_state.py" in ln and not ln.strip().lower().startswith("rem")]
    finish = [ln for ln in calls if re.search(r'" (completed|failed) "', ln)]
    claim = [ln for ln in calls if '" locked "' in ln]
    assert finish and all("!CLAIM_TOKEN!" in ln for ln in finish), finish
    assert len(claim) == 1 and ">nul" not in claim[0].split("locked", 1)[1].split("2>")[0], claim   # claim 출력을 버리지 않음


@pytest.mark.parametrize("pre", list(BATS))
def test_claim_token_flows_to_completion(pre, tmp_path):
    proj, db = _proj(tmp_path, [("t", "f", "pending", None, None)])
    out, tok = _run(proj, pre, ["claim", "completed"], tmp_path)
    assert "RAN" in out and tok and tok.isdigit(), out
    assert _row(db)[0] == "completed" and _row(db)[2] == int(tok)


@pytest.mark.parametrize("pre", list(BATS))
def test_claim_lost_does_not_run(pre, tmp_path):
    proj, db = _proj(tmp_path, [("t", "f", "locked", "other-9", 5)])
    out, _tok = _run(proj, pre, ["claim"], tmp_path)
    assert "SKIPPED" in out and "RAN" not in out, out
    assert _row(db) == ("locked", "other-9", 5)


@pytest.mark.parametrize("pre", list(BATS))
@pytest.mark.parametrize("late", ["completed", "failed"])
def test_reclaimed_same_worker_late_finish_rejected(pre, late, tmp_path):
    """옛 실행이 claim(토큰 A) → lease 만료로 pending 복귀 → 같은 이름 worker 가 재claim(토큰 B) → 옛 실행의 늦은 완료·실패 = 거부."""
    proj, db = _proj(tmp_path, [("t", "f", "pending", None, None)])
    _o, tok_a = _run(proj, pre, ["claim"], tmp_path)
    c = sqlite3.connect(str(db))
    c.execute("UPDATE tasks SET status='pending' WHERE task_id='t'")        # lease 만료 회수 모사
    c.commit()
    c.close()
    _o, tok_b = _run(proj, pre, ["claim"], tmp_path)
    assert tok_a and tok_b and int(tok_b) > int(tok_a)
    _run(proj, pre, [f"set_token={tok_a}", late], tmp_path)              # 옛 실행의 늦은 호출 (실제 배치 줄 그대로)
    assert _row(db) == ("locked", f"{pre}-1", int(tok_b))
    _run(proj, pre, [f"set_token={tok_b}", "completed"], tmp_path)       # 현재 소유 실행은 완료
    assert _row(db)[0] == "completed"


@pytest.mark.parametrize("pre", list(BATS))
def test_no_db_keeps_legacy_flow(pre, tmp_path):
    proj, db = _proj(tmp_path, rows=None)
    out, tok = _run(proj, pre, ["claim"], tmp_path)
    assert "RAN" in out and not tok and not db.exists(), out
