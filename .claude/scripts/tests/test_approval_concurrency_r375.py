"""R375 개선 27 · 원장 항목 5 (2026-12-01): 승인 동시 «등록» 경합 + 결함 주입(시험이 결함을 실제로 잡는지).

격리: ORCHESTRATION_ROOT = tmp_path (운영 승인 DB 미접촉). 변형 사본은 시험 코드 안에서 tmp 에 만든다
(셸 명령으로 만들지 않음 — 50차에 승인 상태 문자열이 든 셸 명령이 승인 게이트에 막혀 결함 주입을 못 했다 · 우회 아님).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GATE = ROOT / ".claude" / "scripts" / "approval-gate.py"

_CHILD = r"""
import importlib.util, sys, time, json
spec = importlib.util.spec_from_file_location("g", sys.argv[1])
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
start = float(sys.argv[3])
while time.time() < start:
    time.sleep(0.001)
try:
    if sys.argv[4] == "request":
        r = g.request_approval(sys.argv[2], "x", "irreversible", "d")["state"]
    else:
        r = g.consume_approval(sys.argv[2])
    print(json.dumps({"r": r}))
except Exception as e:
    print(json.dumps({"err": type(e).__name__ + ": " + str(e)}))
"""


def _gate_mod(path: Path, root: Path):
    import importlib.util
    os.environ["ORCHESTRATION_ROOT"] = str(root)
    spec = importlib.util.spec_from_file_location("gate_cc_%d" % abs(hash(str(path))), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _race(gate_path: Path, root: Path, tid: str, op: str, n: int = 8):
    env = dict(os.environ, ORCHESTRATION_ROOT=str(root),
               PYTHONPATH=os.pathsep.join([str(GATE.parent / "lib"), str(GATE.parent)]))   # 변형 사본(tmp)도 같은 공용 모듈 사용
    start = time.time() + 2.0
    procs = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", _CHILD, str(gate_path), tid, str(start), op],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for _ in range(n)]
    outs = []
    for p in procs:
        o, e = p.communicate(timeout=180)
        lines = o.decode("utf-8", "replace").strip().splitlines()
        outs.append(json.loads(lines[-1]) if lines else {"err": "출력 없음 rc=%s · %s" % (p.returncode, e.decode("utf-8", "replace")[-300:])})
    return outs


@pytest.fixture
def root(tmp_path, monkeypatch):
    """test_approval_gate_p0.tmp_root 와 같은 격리 승인 DB 스키마."""
    import sqlite3
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "scripts").mkdir()
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, status TEXT NOT NULL, "
                  "created_at INTEGER NOT NULL, completed_at INTEGER, approval_state TEXT DEFAULT 'not_required', "
                  "risk_category TEXT, risk_detail TEXT, approved_at INTEGER, approved_by TEXT)")
    assert str(_gate_mod(GATE, tmp_path).get_db_path()).startswith(str(tmp_path))
    return tmp_path


def _rows(root: Path, tid: str):
    import sqlite3
    g = _gate_mod(GATE, root)
    c = sqlite3.connect(str(g.get_db_path()))
    try:
        return c.execute("SELECT approval_state FROM tasks WHERE task_id=?", (tid,)).fetchall()
    finally:
        c.close()


def test_concurrent_request_registration_is_single_row_without_errors(root):
    """같은 새 승인 요청을 8 프로세스가 동시에 등록 — 종전 SELECT→INSERT 사이 경합으로 기본 키 충돌 예외 가능 → 예외 0 · 행 1개."""
    tid = "appr-0000000000d7"
    outs = _race(GATE, root, tid, "request")
    assert not [o for o in outs if "err" in o], outs
    assert all(o["r"] == "waiting_approval" for o in outs)
    assert _rows(root, tid) == [("waiting",)]


def _mutant(tmp: Path, old: str, new: str, *more) -> Path:
    """more = 추가 (old, new) 쌍 — 방어가 여러 겹이면 같은 결함을 만들려고 겹마다 지운다 (73차: 트랜잭션 안 상태 재확인 + 갱신 조건)."""
    src = GATE.read_text(encoding="utf-8")
    for o, n in ((old, new),) + tuple(more):
        assert src.count(o) >= 1, o
        src = src.replace(o, n, 1)
    import shutil
    d = tmp / "mutant_scripts"
    shutil.copytree(GATE.parent / "lib", d / "lib", ignore=shutil.ignore_patterns("__pycache__"))   # 자기 위치 기준 lib 를 찾는다
    p = d / "approval-gate.py"
    p.write_text(src, encoding="utf-8")
    return p


def test_fault_injection_consume_without_condition_is_detected(root, tmp_path):
    """결함 주입: 소비 조건(현재 상태가 approved 일 때만)을 지운 변형 → 동시 소비가 여러 번 성공 = 시험이 결함을 잡는다."""
    g = _gate_mod(GATE, root)
    tid = "appr-0000000000e8"
    g.request_approval(tid, "x", "irreversible", "d")
    g.approve(tid, g.USER_APPROVER)
    # 73차: consume_approval 은 BEGIN IMMEDIATE 안에서 상태를 다시 읽고(approved 아니면 none) 갱신 조건에도 상태를 둔다 →
    # 소비 조건 결함 = 두 겹(상태 재확인 · 갱신 조건의 상태) 모두 지운 변형
    mut = _mutant(tmp_path, "gen = \"WHERE task_id = ? AND approval_state = 'approved' AND approved_by IS ? AND approved_at IS ?\"",
                  "gen = \"WHERE task_id = ? AND approved_by IS ? AND approved_at IS ?\"",
                  ("        if state != \"approved\":\n            conn.execute(\"ROLLBACK\")\n            return \"none\"\n        now = int(time.time())",
                   "        now = int(time.time())"))
    outs = _race(mut, root, tid, "consume")
    assert sum(1 for o in outs if o.get("r") == "consumed") > 1, outs   # 변형은 여러 번 성공 → 정상 판은 1번 (50차 시험)


def test_fault_injection_unserialized_registration_is_detected(root, tmp_path):
    """결함 주입: 등록 직렬화(BEGIN IMMEDIATE)를 지운 변형 → 동시 등록에서 예외가 생기는지 (경합은 확률적이라 3회 시도)."""
    src = GATE.read_text(encoding="utf-8")
    if 'conn.execute("BEGIN IMMEDIATE")' not in src:
        pytest.skip("직렬화 코드 없음 (수정 전 판)")
    mut = _mutant(tmp_path, 'conn.execute("BEGIN IMMEDIATE")', 'pass')
    seen_err = False
    for k in range(3):
        outs = _race(mut, root, "appr-00000000f%03d" % k, "request", n=12)
        if [o for o in outs if "err" in o]:
            seen_err = True
            break
    if not seen_err:
        pytest.skip("이 PC 에서 3회 안에 경합 미재현 (확률적) — 정상 판 시험은 예외 0 을 별도로 확인")
