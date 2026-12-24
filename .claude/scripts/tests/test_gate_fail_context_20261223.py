"""게이트 실패 맥락 기록 (12-23 · 원인 불명 간헐 실패 재발 대비).

종전 [확인]: 결과 플러그인이 실행 순서(executed_report_order)는 남겼지만 «어느 일꾼에서» 는 없어 gate119
test_quoted_mention_in_inert_argument_not_flagged(gw2 실패)의 «같은 일꾼 앞 시험이 남긴 상태» 가설을 확인할 수 없었다.
고침: 결과 행에 일꾼(w) · 실패마다 같은 일꾼에서 바로 앞에 돈 시험 목록(fail_context).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))

import independent_verifier as iv  # noqa: E402


def _xdist_available():
    try:
        import xdist  # noqa: F401
        return True
    except ImportError:
        return False


def test_fail_context_from_rows():
    rows = [{"id": "t.py::a", "when": "call", "outcome": "passed", "w": "gw0"},
            {"id": "t.py::b", "when": "call", "outcome": "passed", "w": "gw1"},
            {"id": "t.py::c", "when": "call", "outcome": "passed", "w": "gw0"},
            {"id": "t.py::d", "when": "call", "outcome": "failed", "w": "gw0"}]
    ctx = iv._fail_context([json.dumps(r) for r in rows], {"t.py::d"})
    assert ctx == {"t.py::d": {"worker": "gw0", "index": 2, "preceding": ["t.py::a", "t.py::c"]}}


def test_old_rows_without_worker_give_empty_context():
    rows = [{"id": "t.py::d", "when": "call", "outcome": "failed"}]
    assert iv._fail_context([json.dumps(rows[0])], {"t.py::d"}) == {}


@pytest.mark.skipif(not _xdist_available(), reason="pytest-xdist 없음")
def test_real_xdist_run_records_worker_and_context(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    # 같은 파일 = loadfile 로 한 일꾼 · 앞 시험이 상태를 남기고 뒤 시험이 실패 (간헐 실패 모형)
    (proj / "test_state.py").write_text(
        "STATE = []\n"
        "def test_1_leaves_state():\n    STATE.append(1)\n"
        "def test_2_ok():\n    assert True\n"
        "def test_3_sees_state():\n    assert not STATE\n", encoding="utf-8")
    (proj / "test_other.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    td = tmp_path / "rec"
    td.mkdir()
    (td / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCH_BATCH_", "PYTEST_"))}
    env.update({"ORCH_BATCH_OUTCOMES": str(td / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(td / "planned.json"),
                "ORCH_BATCH_STATUS": str(td / "session.json"), "PYTHONPATH": str(td)})
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes",
                        # 12-23 23:10 원인 증명: -c devnull 은 confcutdir 가 위로 열려 상위 폴더(TEMP)까지 수집 → 다른 게이트가 지운
                        #   형제 임시 폴더를 lstat 하다 수집 오류(경합 재현 6/6 → --confcutdir 0/6 · test_ba92800a 와 같은 형태)
                        "-n", "2", "--dist", "loadfile", "-c", os.devnull, "--confcutdir", str(proj), "--rootdir", str(proj), str(proj)],
                       cwd=str(proj), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    (proj / "inner_output.txt").write_text(r.stdout + "\n--- stderr ---\n" + r.stderr, encoding="utf-8")   # 진단 보존 (p 폴더 · rec 는 _read_node_sets 가 읽고 지움)
    assert r.returncode == 1, r.stdout[-2000:] + r.stderr[-2000:]
    # 12-23 22:40 gate126 «AssertionError: []» 진단: 기록 원문은 _read_node_sets 가 td 를 지우기 전에 읽는다
    _rows = (td / "outcomes.jsonl").read_text(encoding="utf-8")[-1500:] if (td / "outcomes.jsonl").exists() else "<outcomes.jsonl 없음>"
    ns = iv._read_node_sets(td)
    fid = [k for k in ns["failed_ids"] if k.endswith("test_3_sees_state")]
    # 12-23 22:40 gate126 «AssertionError: []» — 오후엔 게이트 밖 재현 0 이었으나 22:50 부하 중(Fable 2·시험 병행) 게이트 밖 4/5 재현 · 실패 회차는 하위 pytest 가 시험 파일을 불러오지 않음(p 에 __pycache__ 없음) · 원인 미증명 → 기록 원문·하위 출력·물려받은 변수 이름을 남김 (판정 불변)
    # 12-23 23:10 원인 확정: 실패 회차 하위 출력 = 수집 단계 TEMP 형제 orca-gate-nodes-* lstat FileNotFoundError → 위 --confcutdir 로 해결
    assert fid, (ns["failed_ids"], _rows, r.stdout[-1200:], r.stderr[-800:],
                 sorted(k for k in env if k.startswith(("ORCH_", "PYTHON", "COV"))))
    ctx = ns["fail_context"][fid[0]]
    assert ctx["worker"].startswith("gw")
    assert [p.rsplit("::", 1)[-1] for p in ctx["preceding"]] == ["test_1_leaves_state", "test_2_ok"]
