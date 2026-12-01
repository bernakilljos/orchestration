"""R375 원장 [F] — 임의 요청 ID 의 새 review 가 changes_requested 이면 자동 큐 생성 · 완료 항목 중복 수행 0.

수정 전 실패: _open_queue 는 «원장 행 + 보고(PARTIAL·BLOCKED)» 가 있는 요청만 큐에 넣어, 보고한 적 없는 새 요청 ID 의
changes_requested 검토 지시는 큐·재개 주입 어디에도 나타나지 않았다 (실측: R375 54차 P0·P1 4건이 큐 0건).
격리: tmp git 저장소 (운영 state·원장 미접촉)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _repo, _run  # noqa: E402


@pytest.fixture(autouse=True)
def _ci_session_env(monkeypatch):
    if not (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID")):
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "pytest-ci-session")


def _head(r: Path) -> str:
    return subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def _review(r: Path, rid: str, verdict: str, body: str, commit: str = ""):
    d = r / ".ai-collab" / "reviews"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rid}.md").write_text(f'---\nrequest_id: "{rid}"\nverdict: "{verdict}"\nreviewed_commit: "{commit or _head(r)}"\n---\n'
                                 + body, encoding="utf-8")


BODY_1 = ("# 검토\n\n## 1차 독립 검토\n- P0 옛 지적 (이미 처리된 회차)\n\n"
          "## 2차 독립 검토 (2026-12-01)\n01 분석 …\n- P0 원장 동시 기록 손실 방지\n- P1 큐 굶주림 상한 명시\n- 참고 문장 (P 아님)\n")


def _queue_lines(r: Path):
    out = _run(r, "queue", "--no-write")
    assert out.returncode == 0, out.stderr
    return [ln for ln in out.stdout.splitlines() if "@" in ln and ln.startswith("- ")]


def test_new_request_id_changes_requested_review_is_auto_queued(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9001", "changes_requested", BODY_1)                # 원장·보고 기록 없는 새 요청 ID
    lines = _queue_lines(r)
    assert len(lines) == 2, lines                                   # 최신 절의 P 줄만 (옛 회차·일반 문장 제외)
    assert any("원장 동시 기록 손실" in ln and "(검토 P0)" in ln for ln in lines)
    assert any("굶주림 상한" in ln and "(검토 P1)" in ln for ln in lines)
    assert not any("옛 지적" in ln for ln in lines)


def test_done_items_are_never_requeued_and_repeat_is_idempotent(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9002", "changes_requested", BODY_1)
    first = _queue_lines(r)
    assert _queue_lines(r) == first                                 # 반복 실행해도 같은 목록 (중복 0)
    key = first[0].split("@", 1)[1].split()[0]
    assert _run(r, "review-item-done", "R9002", key).returncode == 2  # 근거 없으면 거부
    assert _run(r, "review-item-done", "R9002", key, "--evidence", "커밋 abc 시험 통과").returncode == 0
    again = _queue_lines(r)
    assert len(again) == 1 and key not in again[0]                  # 끝낸 항목 재수행 0
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert st["review_items_done"][key]["evidence"].startswith("커밋 abc")


def test_approved_or_invalid_verdict_or_unknown_commit_not_queued(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9003", "approved", BODY_1)
    _review(r, "R9004", "Changes_Requested", BODY_1)                # 대소문자 다름 = 판정 아님
    _review(r, "R9005", "changes_requested", BODY_1, commit="0" * 40)  # 저장소에 없는 커밋
    assert _queue_lines(r) == []


def test_ledger_items_stay_canonical_no_double_listing(tmp_path):
    r = _repo(tmp_path)
    led_p = r / ".claude" / "state" / "request-ledger.json"
    st_p = r / ".ai-collab" / "state.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R9006", "desc": "보고된 요청", "status": "verified", "verification": "PARTIAL",
                            "items": [{"i": 1, "text": "원장 항목", "state": "open", "owner": "claude"}]})
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    st = json.loads(st_p.read_text(encoding="utf-8")) if st_p.is_file() else {}
    st.setdefault("requests", {})["R9006"] = {"status": "PARTIAL"}
    st_p.parent.mkdir(parents=True, exist_ok=True)
    st_p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    _review(r, "R9006", "changes_requested", BODY_1)
    out = _run(r, "queue", "--no-write").stdout
    assert "R9006#1" in out and "R9006@" not in out                 # 원장 항목이 있으면 원장이 정본 (검토 자동 항목 중복 X)


def test_new_review_round_brings_only_new_items(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9007", "changes_requested", BODY_1)
    for ln in _queue_lines(r):
        k = ln.split("@", 1)[1].split()[0]
        _run(r, "review-item-done", "R9007", k, "--evidence", "처리")
    assert _queue_lines(r) == []
    _review(r, "R9007", "changes_requested", BODY_1 + "\n## 3차 독립 검토\n- P0 새 지적 하나\n- P1 큐 굶주림 상한 명시\n")
    lines = _queue_lines(r)
    assert len(lines) == 1 and "새 지적 하나" in lines[0]            # 같은 글(이미 끝낸 키)은 새 회차에도 재수행 X
