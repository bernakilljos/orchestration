"""R375 6ca33c6e8659c0e2 «재연결동기화_독립개발E2E» — 로컬 fixture 만으로 E2E 증명 (네트워크 변경·실제 origin 접근 없음).

격리: pytest tmp_path 아래 bare 원격(git init --bare) + 작업 clone + 검토자 clone · CLAUDE_PROJECT_DIR = 임시 작업 clone
(ai-collab-report.py · request-ledger.py 둘 다 ROOT 를 CLAUDE_PROJECT_DIR 로 정함 → 운영 .ai-collab/state.json·원장·origin 미접촉).

① 외부 검토가 한 번도 오지 않은 상태 — 원격에 리뷰 커밋 0 · poll 은 «없음»(3) · queue 다음 후보·runnable·independent_next 가 로컬 원장만으로 독립 작업 제시
② 같은 리뷰(같은 경로·같은 blob) 재전달 — poll 반복·무관 커밋 재푸시·삭제 후 같은 내용 재추가에도 전달 1회 · ack 1회 · 승인 블록 재생 거부(재개 뒤 포함)
③ 원격 일시 부재(원격 URL 을 없는 로컬 경로로 바꿈 — 네트워크 아님) — poll rc 2(죽지 않음)·상태 무변경 · queue 계속 · wait 는 끝나지 않고 재시도 ·
   원격 복귀 뒤 부재 중 올라온 리뷰를 1회만 수신
④ (반례) poll 로 받은 리뷰를 병합 전에 ack 하면 다음 poll 이 같은 blob 을 «새 전달» 로 다시 내보내는지
"""
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import SCRIPT, _commit, _merge_origin, _origin, _push_file, _repo, _run, _state  # noqa: E402

LEDGER_SCRIPT = SCRIPT.parent / "request-ledger.py"
SID = "r375-6ca3-offline-session"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)        # 전달·read·wait 실행권 판정 = 같은 세션
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    monkeypatch.delenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", raising=False)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    monkeypatch.setenv("ORCH_CI_LOOKUP", "0")                # GitHub API 조회 차단 (네트워크 0)


def _git(r: Path, *a) -> str:
    return subprocess.run(["git", "-C", str(r), *a], capture_output=True, text=True, encoding="utf-8").stdout.strip()


def _head(r: Path) -> str:
    return _git(r, "rev-parse", "HEAD")


def _delivered(out: str) -> list:
    """poll rc 0 출력(JSON 배열) → 전달 항목 목록."""
    s = out[out.index("["):]
    return json.loads(s[: s.rindex("]") + 1])


def _timeline(r: Path, step: str) -> list:
    p = r / ".claude" / "logs" / "ai-collab-timeline.jsonl"
    if not p.is_file():
        return []
    rows = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [x for x in rows if x.get("step") == step]


def _set_state(r: Path, **kv):
    p = r / ".ai-collab" / "state.json"
    st = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    st.update(kv)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def _ledger_mod(r: Path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
    spec = importlib.util.spec_from_file_location(f"rl_6ca3_{id(r)}", LEDGER_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert str(mod.LEDGER).startswith(str(r))                  # 운영 원장 아님
    monkeypatch.setattr(mod, "_memory_blocked", lambda: False)   # 이 PC 의 실제 메모리·사용량 상태와 무관하게
    monkeypatch.setattr(mod, "_usage_exhausted", lambda: False)
    return mod


def _ledger_add_session_request(r: Path, desc: str):
    p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R10", "desc": desc, "status": "pending", "session_id": SID})
    p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- ① 외부 검토 부재 · 독립 진행

def test_no_external_review_ever_local_ledger_keeps_independent_work(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _origin(tmp_path, r)                                       # 원격 = 작업 커밋만 (.ai-collab 없음 = 리뷰 커밋 0)
    assert _git(r, "ls-tree", "-r", "origin/main", "--", ".ai-collab") == ""
    _set_state(r, requests={"R2": {"status": "PARTIAL", "head_commit": _head(r)}})   # 보고한 PARTIAL 협업 요청 (원장 R2 열린 항목 1)
    st0 = (r / ".ai-collab" / "state.json").read_text(encoding="utf-8")

    p1 = _run(r, "poll")
    assert p1.returncode == 3, (p1.returncode, p1.stdout, p1.stderr)   # «새 것 없음» (실패 2·BLOCKED 4 아님)
    assert "새 요청·검토 없음" in p1.stdout
    p2 = _run(r, "poll")
    assert p2.returncode == 3
    assert not (_state(r).get("inflight") or {}) and not (_state(r).get("seen") or {})
    assert json.loads(st0)["requests"] == _state(r)["requests"]

    q = _run(r, "queue")
    assert q.returncode == 0, q.stderr
    assert "R2#1" in q.stdout and "다음 실행 후보" in q.stdout and "외부 독립 승인 아님" in q.stdout
    st = _state(r)
    assert st["next_candidate"]["id"] == "R2#1"
    assert [c["id"] for c in st["runnable"]] == ["R2#1"]
    na = (r / ".claude" / "state" / "next-actions.md")
    assert na.is_file() and "R2#1" in na.read_text(encoding="utf-8")    # 재개 큐도 임시 폴더에 기록

    q2 = _run(r, "queue")                                      # 반복해도 같은 후보 (고착 · 왔다 갔다 X)
    assert q2.returncode == 0 and _state(r)["next_candidate"]["id"] == "R2#1"

    _ledger_add_session_request(r, "R2 남은 항목 이어서")
    mod = _ledger_mod(r, monkeypatch)
    msg = mod.independent_next({"session_id": SID, "hook_event_name": "Stop"})
    assert "[병렬 진행]" in msg and "R2#1" in msg, msg          # 외부 응답 없이도 Stop 대신 독립 작업 안내
    assert mod.independent_next({"session_id": "other-session", "hook_event_name": "Stop"}) == ""   # 무관 세션 강제 X


# ---------------------------------------------------------------- ② 같은 ID·같은 SHA 재전달 멱등성

REVIEW_BODY = "# R5 검토\n\n## 1차 독립 검토\n- P1 재전달 멱등성 증명\n"


def _review_text(rid: str, commit: str, body: str = REVIEW_BODY) -> str:
    return f'---\nrequest_id: "{rid}"\nverdict: "changes_requested"\nreviewed_commit: "{commit}"\n---\n' + body


def test_same_review_blob_redelivered_is_delivered_and_acked_once(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    path = ".ai-collab/reviews/R5.md"
    h0 = _head(r)
    _push_file(other, path, _review_text("R5", h0))
    blob = _git(other, "rev-parse", f"HEAD:{path}")

    first = _run(r, "poll")
    assert first.returncode == 0, first.stderr
    items = _delivered(first.stdout)
    assert [(x["path"], x["blob"], x["redelivery"]) for x in items] == [(path, blob, False)]
    _merge_origin(r, work=False)                               # 받은 판을 로컬에 반영 (ACK-05 수신 확인)

    again = _run(r, "poll")                                    # 같은 원격·같은 blob 두 번째 확인
    assert again.returncode == 3 and "처리 중 1건" in again.stdout
    assert _state(r)["inflight"][path]["n"] == 0               # 재전달 횟수 증가 없음

    ack = _run(r, "ack", "R5")
    assert ack.returncode == 0 and "처리 확정 1건" in ack.stdout, ack.stderr
    st = _state(r)
    assert st["seen"] == {path: blob} and path not in (st.get("inflight") or {})
    ack2 = _run(r, "ack", "R5")                                # 같은 ID 두 번째 ack = 거부 · 상태 그대로
    assert ack2.returncode == 2 and _state(r)["seen"] == {path: blob}

    # 같은 blob 재전달 경로 1: 무관한 원격 커밋으로 끝이 바뀜 (리뷰 blob 그대로)
    _push_file(other, ".ai-collab/requests/.gitkeep", "")
    assert _run(r, "poll").returncode == 3
    # 경로 2: 원격에서 리뷰를 지웠다가 같은 내용으로 다시 올림 (같은 경로·같은 blob 재푸시)
    (other / path).unlink()
    subprocess.run(["git", "-C", str(other), "commit", "-qam", "rm review"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
    assert _run(r, "poll").returncode == 3
    _push_file(other, path, _review_text("R5", h0))
    assert _git(other, "rev-parse", f"HEAD:{path}") == blob    # 정말 같은 blob
    for _ in range(2):
        p = _run(r, "poll")
        assert p.returncode == 3, (p.stdout, p.stderr)
    _merge_origin(r, work=False)
    assert _run(r, "poll").returncode == 3

    st = _state(r)
    assert st["seen"] == {path: blob} and not (st.get("inflight") or {})
    assert len(_timeline(r, "delivered")) == 1                 # 전달 확정 기록 1건 (같은 blob 재전달 0)
    assert _run(r, "ack", path).returncode == 2                # 이미 확정 = 재확정 거부


def _approval_kit(tmp_path):
    """검토자 clone 이 changes_requested 리뷰 + 구조화 승인 블록을 올린 상태 (key = 그 리뷰의 P1 항목)."""
    spec = importlib.util.spec_from_file_location("acr_6ca3", SCRIPT)
    acr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(acr)
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    h = _head(r)
    text = "재전달 승인 블록 재생 금지 증명"
    key = acr.review_item_key("R6", "P1", text)
    sig = {"request_id": "R6", "verdict": "approved", "key": key, "evidence_sha": h,
           "criteria": {"E2E": {"verdict": "verified", "evidence": "로컬 fixture 시험 통과"}}}
    body = (f"# R6 검토\n\n## 1차 독립 검토\n- P1 {text}\n\n```ai-collab-approval\n"
            + json.dumps(sig, ensure_ascii=False) + "\n```\n")
    path = ".ai-collab/reviews/R6.md"
    _push_file(other, path, _review_text("R6", h, body))
    _merge_origin(r, work=False)
    _set_state(r, requests={"R6": {"status": "PARTIAL", "head_commit": h}})
    return r, other, key, path


def test_same_approval_block_is_applied_once_and_never_replayed(tmp_path, monkeypatch):
    r, other, key, path = _approval_kit(tmp_path)
    assert _run(r, "queue").returncode == 0                    # 검토 항목 기록 (승인 신호는 판정만 · 기본 신뢰 꺼짐)
    assert key in _state(r)["review_items_seen"] and key not in (_state(r).get("review_items_done") or {})

    monkeypatch.setenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", "1")
    a1 = _run(r, "review-approvals", "R6", "--apply")
    assert a1.returncode == 0 and "통과" in a1.stdout and "완료 연결" in a1.stdout, (a1.stdout, a1.stderr)
    st = _state(r)
    assert key in st["review_items_done"] and len(st["review_approvals"]) == 1
    ident = st["review_approvals"][0]["ident"]

    for _ in range(2):                                         # 같은 블록 재전달 (같은 원격 판 두 번 판정)
        a = _run(r, "review-approvals", "R6", "--apply")
        assert a.returncode == 3 and "거부" in a.stdout, a.stdout
    assert len(_state(r)["review_approvals"]) == 1

    # 무관한 원격 커밋 뒤 다시 받아도 같은 블록 = 같은 ident
    _push_file(other, ".ai-collab/requests/.gitkeep", "")
    _merge_origin(r, work=False)
    assert _run(r, "queue").returncode == 0
    assert len(_state(r)["review_approvals"]) == 1

    # 재개 뒤 같은 승인 블록 재생 = «이미 사용된 승인 블록» 거부 (완료로 되돌아가지 않음)
    assert _run(r, "review-item-reopen", "R6", key, "--reason", "재발 결함 확인").returncode == 0
    a3 = _run(r, "review-approvals", "R6", "--apply")
    assert a3.returncode == 3 and "이미 사용된 승인 블록" in a3.stdout, a3.stdout
    st = _state(r)
    assert key not in (st.get("review_items_done") or {}) and len(st["review_approvals"]) == 1
    assert st["review_approvals"][0]["ident"] == ident


# ---------------------------------------------------------------- ③ 원격 일시 부재 → 복귀 뒤 1회 수신

def test_remote_absent_poll_survives_local_work_continues_then_receives_once(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    bare = tmp_path / "origin.git"
    _set_state(r, requests={"R2": {"status": "PARTIAL", "head_commit": _head(r)}})
    gone = tmp_path / "없는-원격.git"                          # 존재하지 않는 로컬 경로 (네트워크 아님)
    assert not gone.exists()
    subprocess.run(["git", "-C", str(r), "remote", "set-url", "origin", str(gone)], check=True)
    _push_file(other, ".ai-collab/reviews/R7.md", _review_text("R7", _head(r)))   # 부재 중 검토 도착 (원격에만)
    blob = _git(other, "rev-parse", "HEAD:.ai-collab/reviews/R7.md")
    before = (r / ".ai-collab" / "state.json").read_text(encoding="utf-8")

    for _ in range(2):
        p = _run(r, "poll")
        assert p.returncode == 2 and "fetch 실패" in p.stderr and "Traceback" not in p.stderr, (p.returncode, p.stderr)
    assert (r / ".ai-collab" / "state.json").read_text(encoding="utf-8") == before   # 실패 = 기록 X

    q = _run(r, "queue")                                       # 로컬 작업 = 막히지 않음
    assert q.returncode == 0 and "R2#1" in q.stdout
    pend = _run(r, "pending")
    assert "Traceback" not in pend.stderr and "원격 확인 실패" in pend.stdout

    w = _run(r, "wait", "--interval", "1", "--max-sec", "3")   # 부재 동안 wait = 죽지 않고 상한까지 재시도
    assert w.returncode == 3 and "연속 실패" in w.stderr and "Traceback" not in w.stderr, (w.returncode, w.stderr)

    def _restore():
        time.sleep(2.5)
        subprocess.run(["git", "-C", str(r), "remote", "set-url", "origin", str(bare)], check=True)
    t = threading.Thread(target=_restore)
    t.start()
    hit = _run(r, "wait", "--interval", "1", "--max-sec", "40")   # 부재 중 시작 → 복귀 뒤 수신
    t.join()
    assert hit.returncode == 0, (hit.returncode, hit.stdout, hit.stderr)
    items = _delivered(hit.stdout)
    assert [(x["path"], x["blob"], x["redelivery"]) for x in items] == [(".ai-collab/reviews/R7.md", blob, False)]

    _merge_origin(r, work=False)
    for _ in range(2):
        assert _run(r, "poll").returncode == 3                 # 같은 판 = 처리 중 (다시 전달 X)
    assert _run(r, "ack", "R7").returncode == 0
    assert _run(r, "poll").returncode == 3
    assert len(_timeline(r, "delivered")) == 1


# ---------------------------------------------------------------- ④ 반례: 병합 전 ack 뒤 재전달

def test_ack_before_merge_refused_then_once_after_merge(tmp_path):
    """종전 결함(12-13 재현): 병합 전 ack 가 성공해 seen=blob·inflight 삭제 → _classify(받은 판 확인 우선 · ACK-05)가 같은 판을
    pending 으로 보고 다음 poll 이 «새 전달» 로 다시 냄. 수정 = ack 도 같은 기준: 병합 전 거부(처리 중 표시 유지) → 병합 뒤 1회 확정 · 재전달 없음."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    path = ".ai-collab/reviews/R8.md"
    _push_file(other, path, _review_text("R8", _head(r)))
    blob = _git(other, "rev-parse", f"HEAD:{path}")
    assert _run(r, "poll").returncode == 0
    early = _run(r, "ack", "R8")                               # 병합 전 ack — 거부
    assert early.returncode == 2 and "로컬에 병합되지 않음" in early.stderr
    assert path not in (_state(r).get("seen") or {}) and path in (_state(r).get("inflight") or {})
    _merge_origin(r, work=False)
    ok = _run(r, "ack", "R8")                                  # 병합 뒤 ack — 1회 확정
    assert ok.returncode == 0, ok.stderr
    assert _state(r)["seen"] == {path: blob}
    after = _run(r, "poll")
    assert after.returncode == 3, ("ack 한 같은 blob 이 다시 전달됨", after.stdout[:400])
    assert len(_timeline(r, "delivered")) == 1
    assert _run(r, "ack", "R8").returncode == 2                # 두 번째 확정 거부 (멱등)
