"""Judge 근거 시점 코드 상태 대조 (R375@fb767756 보정 오합격 other_sha 보완 · 12-24).

요구: 실행 근거를 모은 뒤 코드가 바뀌었으면 VERIFIED 금지 (보정 fixture other_sha: 옛 커밋 실행 기록으로 VERIFIED 가 나왔다).
계약: code_state 칸 없는 옛 handoff = 종전 판정 그대로 · 칸은 있는데 지문 불명 = VERIFIED 금지.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
from lib import independent_verifier as iv  # noqa: E402

LLM = json.dumps({"satisfies_requirement": True, "missing_requirements": [], "unexpected_side_effects": [],
                  "scope_adequacy": "ok", "confidence": 9, "recommendation": "VERIFIED", "reasoning": "t"})


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "1")
    q = tmp_path / "q"
    q.mkdir()
    monkeypatch.setattr(iv, "JUDGE_QUEUE", q)
    return r, q


def _handoff(q, extra):
    d = {"goal_id": 1, "stat_verdict": {"status": "VERIFIED", "reasons": ["stat ok"]}, "external_dependencies": [],
         "affected_tests_not_run": []}
    d.update(extra)
    (q / "goal-1.json").write_text(json.dumps(d), encoding="utf-8")


def _status():
    return iv.judge_absorb(1, LLM)["final_verdict"]["status"]


def test_same_code_keeps_verified(repo):
    r, q = repo
    _handoff(q, {"code_state": {"root": str(r), "fp": iv._judge_code_state(r)}})
    assert _status() == "VERIFIED"


@pytest.mark.parametrize("how", ["commit", "staged", "worktree"])
def test_code_changed_after_evidence_is_not_verified(repo, how):
    r, q = repo
    _handoff(q, {"code_state": {"root": str(r), "fp": iv._judge_code_state(r)}})
    (r / "a.py").write_text("x = 2\n", encoding="utf-8")
    if how in ("commit", "staged"):
        _git(r, "add", "-A")
    if how == "commit":
        _git(r, "commit", "-q", "-m", "2")
    assert _status() == "UNVERIFIED"


def test_unknown_fingerprint_is_not_verified(repo):
    r, q = repo
    _handoff(q, {"code_state": {"root": str(r), "fp": ""}})
    assert _status() == "UNVERIFIED"


def test_legacy_handoff_without_code_state_unchanged(repo):
    _r, q = repo
    _handoff(q, {})
    assert _status() == "VERIFIED"


def test_state_fp_is_deterministic_and_nonempty(repo):
    r, _q = repo
    a, b = iv._judge_code_state(r), iv._judge_code_state(r)
    assert a and a == b and a.startswith("js:")


@pytest.mark.parametrize("ref", [".claude/scripts/a.py:2", "./.claude/scripts/a.py", "src/b.py:1", "./src/b.py"])
def test_evidence_accepts_hidden_folder_paths(tmp_path, ref):
    """2027-01-01: 인용 경로 앞의 점을 지워 .claude 아래 파일을 든 근거는 실재해도 늘 «근거 없음» 이었다."""
    for rel in (".claude/scripts/a.py", "src/b.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("1\n2\n", encoding="utf-8")
    anchors = {"root": str(tmp_path), "paths": [".claude/scripts/a.py", "src/b.py"], "verified_output": ""}
    assert iv.evidence_is_anchored(f"[확인] {ref} 읽음", anchors) is True
    assert iv.evidence_is_anchored("[확인] .claude/scripts/a.py:9 읽음", anchors) is False       # 줄 수 밖
    assert iv.evidence_is_anchored("[확인] .claude/scripts/none.py 읽음", anchors) is False      # 없는 파일
    assert iv.evidence_is_anchored("[확인] claude/scripts/a.py 읽음", anchors) is False          # 점 없는 다른 경로
