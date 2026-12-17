"""12-17 Codex T00 병합 검토 보완: 검증 뒤 재수정(거짓 통과) · 게이트 실행 증거 인정 · 수집 제외 파일 · 스냅샷 사전 검사."""
import base64
import importlib.util
import json
import os
import subprocess
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
sys.path.insert(0, str(SCRIPTS))
import contract_tests as ct  # noqa: E402
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402

SRC, T = ".claude/scripts/widget.py", ".claude/scripts/tests/test_widget.py"


def _git(r, *a):
    return subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = init_repo(tmp_path / "r")
    (r / T).parent.mkdir(parents=True)
    (r / SRC).write_text("a = 1\n", encoding="utf-8")
    (r / T).write_text("import widget\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    ct._save(r, "s", {"since": time.time() - 60})
    return r


def _edit(r, text):
    (r / SRC).write_text(text, encoding="utf-8")
    time.sleep(0.05)


def _run_record(r, rid):
    d = r / ".claude" / "state" / "contract-tests" / "runs"
    d.mkdir(parents=True, exist_ok=True)
    now, n = datetime.now(timezone.utc).isoformat(), "tests/test_widget.py::t"
    (d / f"s-{rid}.json").write_text(json.dumps({"run_id": rid, "started_at": now, "ended_at": now, "exitstatus": 0,
                                                 "planned": [n], "files": {T: {n: "passed"}}}), encoding="utf-8")
    time.sleep(0.05)


def test_reedit_by_shell_after_verified_needs_tests_again(repo):
    _edit(repo, "a = 2\n")
    assert ct.pending(repo, "s") == {SRC: [T]}
    _run_record(repo, "r1")
    assert ct.pending(repo, "s") == {}
    os.utime(repo / SRC)                                  # 시각만 바뀜 = 새 수정 아님
    assert ct.pending(repo, "s") == {}
    _edit(repo, "a = broken\n")                           # 훅을 거치지 않은 재수정
    assert ct.pending(repo, "s") == {SRC: [T]}
    _run_record(repo, "r2")
    assert ct.pending(repo, "s") == {}


def _gate(r, outcome="passed", status="pass", missing=0):
    _git(r, "add", "-A", "--", SRC, T)
    tree = _git(r, "write-tree")
    _git(r, "reset", "-q")
    z = base64.b64encode(zlib.compress(f"tests/test_widget.py::t\t{outcome}".encode("utf-8"))).decode("ascii")
    (r / ".claude" / "state" / f"regression-gate.{tree[:12]}.json").write_text(json.dumps(
        {"tree": tree, "status": status, "node_sets": {"complete": True, "missing": missing, "executed_z": z}}), encoding="utf-8")


def test_passed_gate_of_same_content_counts(repo):
    _edit(repo, "a = 3\n")
    assert ct.pending(repo, "s") == {SRC: [T]}
    _gate(repo)
    assert ct.pending(repo, "s") == {}
    _edit(repo, "a = 4\n")                                # 게이트가 시험한 내용과 다름
    assert ct.pending(repo, "s") == {SRC: [T]}


@pytest.mark.parametrize("kw", [{"outcome": "failed"}, {"outcome": "skipped"}, {"status": "preexisting"}, {"status": "blocked"}, {"missing": 1}])
def test_gate_without_real_pass_does_not_count(repo, kw):
    _edit(repo, "a = 5\n")
    _gate(repo, **kw)
    assert ct.pending(repo, "s") == {SRC: [T]}


def test_gate_with_other_test_file_content_does_not_count(repo):
    _edit(repo, "a = 6\n")
    _gate(repo)
    (repo / T).write_text("import widget  # 바뀐 시험\n", encoding="utf-8")
    assert T in ct.pending(repo, "s")[SRC]


def test_uncollected_files_are_not_required(tmp_path):
    d = tmp_path / ".claude" / "scripts" / "tests"
    d.mkdir(parents=True)
    (d / "conftest.py").write_text('collect_ignore = ["test_e2e.py"]\n', encoding="utf-8")
    for n in ("test_e2e.py", "test_ok.py"):
        (d / n).write_text("import widget\n", encoding="utf-8")
    assert [Path(x).name for x in ct.contract_tests_for(tmp_path, SRC)] == ["test_ok.py"]


def test_uncollected_file_in_saved_list_is_skipped(repo):
    """12-17 실측: 규칙 전에 저장된 목록의 test_phase5_self_healing.py 가 게이트 통과 뒤에도 계속 «미실행» 으로 남음."""
    (repo / T).parent.joinpath("conftest.py").write_text('collect_ignore = ["test_e2e.py"]\n', encoding="utf-8")
    ct._save(repo, "s", {"edits": {SRC: {"at": time.time(), "tests": [".claude/scripts/tests/test_e2e.py"]}}})
    assert ct.pending(repo, "s") == {}


def test_snapshot_gate_skips_main_index_preflight(tmp_path, monkeypatch):
    sp = importlib.util.spec_from_file_location("gi_merge", SCRIPTS / "gate-isolated.py")
    gi = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(gi)
    called = []

    class Fake:
        @staticmethod
        def staging_preflight(_repo):
            called.append(1)
            return ["guide.txt (§6)"]
    monkeypatch.delenv("REGRESSION_GATE_NO_PREFLIGHT", raising=False)
    monkeypatch.setattr(gi, "_iv_mod", lambda: Fake)
    assert gi.run(tmp_path, snap={"tree": "", "base": ""}) == 1 and called == []      # 트리 없음으로 끝남 · 메인 인덱스 검사 안 함
    assert gi.run(tmp_path) == 1 and called == [1]


def test_legacy_history_row_without_summary_still_teaches(tmp_path, monkeypatch):
    st = tmp_path / "state"
    (tmp_path / "logs").mkdir(parents=True)
    st.mkdir()
    (tmp_path / "logs" / "regression-gate-history.jsonl").write_text(json.dumps(
        {"tree": "old", "at": 1, "passed": 10, "full_only": ["tests/test_p.py::t"]}) + "\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    monkeypatch.setattr(iv, "_test_file_changed_since", lambda *a, **k: False)
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_p.py::t"]


def test_batch_child_does_not_write_into_outer_plan(tmp_path, monkeypatch):
    outer = tmp_path / "outer.json"
    monkeypatch.setenv("ORCA_BATCH_PLANNED", str(outer))
    (tmp_path / "test_c.py").write_text("def test_c():\n    pass\n", encoding="utf-8")
    assert iv._pytest_batch(tmp_path, ["test_c.py"], 60)[2] == 0
    assert not outer.exists()
