"""R375 8c1425cd — 학습 목록(timing_sensitive_tests) 의 git 호출 묶음.

종전: 학습된 시험마다 git log 1 + (파일이 바뀌었으면) rev-list 1 + show 1 → 한 파일 시험 3개 = 9회.
수정: 파일마다 git log 1회 + 옛 판 본문 cat-file --batch 1회 → 한 파일 = 2회 · 판정 결과는 그대로.
역검증: IV_SRC=<수정 전 판> 으로 돌리면 호출 수 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_8c14", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)

BODY = ("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n")


def _repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    f = repo / "tests" / "test_s.py"
    f.write_text(BODY, encoding="utf-8")
    g = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    when = lambda d: dict(os.environ, GIT_COMMITTER_DATE=d, GIT_AUTHOR_DATE=d)  # noqa: E731
    subprocess.run(g[:3] + ["init", "-q"], check=True)
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-qm", "a"], check=True, env=when("2026-01-01T00:00:00+00:00"))
    st = repo / ".claude" / "state"
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    st.mkdir(parents=True)
    ids = [f"tests/test_s.py::{n}" for n in ("test_a", "test_b", "test_c")]
    (st / "regression-gate.e.json").write_text(json.dumps(
        {"tree": "e", "at": 1780000000, "summary": "1 failed in 1.0s", "full_only_failures": ids}), encoding="utf-8")
    f.write_text(BODY.replace("def test_b():\n    pass", "def test_b():\n    assert 1"), encoding="utf-8")
    subprocess.run(g + ["commit", "-qam", "b"], check=True, env=when("2026-06-01T00:00:00+00:00"))
    return repo, ids


def _count_git(monkeypatch):
    """git 프로세스 수 = subprocess.run 의 git 호출만 센다 (_run_git_in 도 안에서 subprocess.run 을 쓰므로 겹쳐 세지 않음)."""
    n = {"git": 0}
    orig_run = iv.subprocess.run

    def run(a, *k, **kw):
        if isinstance(a, (list, tuple)) and a and a[0] == "git":
            n["git"] += 1
        return orig_run(a, *k, **kw)
    monkeypatch.setattr(iv.subprocess, "run", run)
    return n


def test_same_result_as_before(tmp_path, monkeypatch):
    """바뀐 test_b 만 해제 · 나머지 유지 (종전 계약 그대로)."""
    repo, ids = _repo(tmp_path, monkeypatch)
    assert iv.timing_sensitive_tests(repo) == [ids[0], ids[2]]
    assert iv.TIMING_LEARN_LAST["released_changed"] == [ids[1]]


def test_one_file_three_tests_uses_two_git_calls(tmp_path, monkeypatch):
    """한 파일 시험 3개 — 파일별 git log 1 + cat-file --batch 1 = 2회 (종전 9회)."""
    repo, ids = _repo(tmp_path, monkeypatch)
    n = _count_git(monkeypatch)
    out = iv.timing_sensitive_tests(repo)
    assert out == [ids[0], ids[2]]
    assert n["git"] <= 2, n


def test_batch_blob_missing_spec_is_none(tmp_path, monkeypatch):
    """없는 판은 None (종전 git show 실패 = None 과 같음 → 판정 불가 = 해제)."""
    repo, _ids = _repo(tmp_path, monkeypatch)
    if not hasattr(iv, "_git_blobs"):
        raise AssertionError("_git_blobs 없음 (수정 전 판)")
    got = iv._git_blobs(repo, ["0" * 40 + ":tests/test_s.py", "HEAD:tests/test_s.py", "HEAD:없는파일.py"])
    assert got["0" * 40 + ":tests/test_s.py"] is None and got["HEAD:없는파일.py"] is None
    assert "assert 1" in got["HEAD:tests/test_s.py"]
