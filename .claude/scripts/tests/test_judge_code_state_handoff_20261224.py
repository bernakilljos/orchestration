"""Judge code_state handoff 쪽 보완 (R375@fb767756 후속 · 12-24 설계 검증 결함 1).

결함: self_healing.py:500 은 반영·폐기됐을 수 있는 샌드박스 경로로 handoff → 지문 빈 값으로 칸을 넣어
absorb «지문 불명 = VERIFIED 금지» 가 정상 경로까지 UNVERIFIED 로 바꿈 (기존 계약 덮어쓰기).
보완: 경로 없음·git 저장소 아님일 때만 code_state 칸 생략 (= 옛 handoff 판정) · 저장소인데 지문 실패 = 빈 지문 칸 (VERIFIED 금지 유지).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
from lib import independent_verifier as iv  # noqa: E402


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "1")
    return r


def test_real_repo_gets_code_state(repo):
    cs = iv._judge_code_state_entry(repo)
    assert cs == {"root": str(repo), "fp": iv._judge_code_state(repo)}


def test_missing_sandbox_path_gets_no_code_state(tmp_path):
    assert iv._judge_code_state_entry(tmp_path / "discarded-sandbox") is None


def test_non_git_dir_gets_no_code_state(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    assert iv._judge_code_state_entry(d) is None


def test_fingerprint_error_in_repo_stays_fail_closed(repo, monkeypatch):
    """저장소인데 지문 조회 실패(시간 초과 등) = 빈 지문 칸 유지 → absorb VERIFIED 금지 (fb767756 보호를 약하게 하지 않음)."""
    def boom(_cwd):
        raise RuntimeError("git 시간 초과")
    monkeypatch.setattr(iv, "_judge_code_state", boom)
    assert iv._judge_code_state_entry(repo) == {"root": str(repo), "fp": ""}


def test_empty_fingerprint_in_repo_stays_fail_closed(repo, monkeypatch):
    monkeypatch.setattr(iv, "_judge_code_state", lambda _cwd: "")
    assert iv._judge_code_state_entry(repo) == {"root": str(repo), "fp": ""}
