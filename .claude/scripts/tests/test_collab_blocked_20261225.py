"""12-25 실측(세션 116ad088): 리뷰가 선행 의존(유료 승인·앞 Q)으로 외부 차단을 인정한 협업 항목(R798~R801·R803)이
리뷰 뒤 응답이 문서뿐이라 응답 계약상 계속 pending 으로 남고, Stop [병렬 진행] 이 매 턴 «미처리 → 읽고 실행» 으로 재안내했다.
보완: 후보와 같은 BLOCKED 취소 규칙으로 «R<n>#collab» 를 기록하면 그 요청 번호 줄만 안내에서 뺀다 (_collab_unblocked).
운영 원장은 건드리지 않는다 (경로 전부 tmp). 각 단언의 기대값은 하나."""
import importlib.util
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py")      # RL_SRC = 이전 판 역검증
LINES = ["지시 R798: 미처리 → 읽고 실행 (`.ai-collab/requests/R798.md`)",
         "리뷰 R798: 판정 changes_requested → 지적 사항 수정·시험·push·보고",
         "지시 R7981: 미처리 → 읽고 실행 (`.ai-collab/requests/R7981.md`)",
         "리뷰 R375: 판정 changes_requested → 지적 사항 수정·시험·push·보고"]
HARD = "BLOCKED: 외부/사용자 결정: 리뷰가 Q07 유료 승인 전 구현 금지를 명시 · 재평가 조건 = 사용자 승인"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_cb25", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": "low", "text": f"{k} low (주입)"})
    return m


def _end(m, cid, ev, mins_ago=1):
    at = (datetime.now(timezone.utc) - timedelta(minutes=mins_ago)).isoformat()
    row = {"at": at, "event": "end", "cid": cid, "result": "cancelled", "evidence": ev,
           "hard": sorted(m._HARD_HOLD_CATS & set(m._hold_reason_audit(ev, True).get("valid") or ()))}
    with open(m.DISPATCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def test_blocked_collab_rid_removed(rl):
    _end(rl, "R798#collab", HARD)
    assert rl._collab_unblocked(LINES) == [LINES[2], LINES[3]]


def test_no_record_keeps_all(rl):
    assert rl._collab_unblocked(LINES) == LINES


def test_soft_reason_keeps_all(rl):
    _end(rl, "R798#collab", "BLOCKED: 나중에")
    assert rl._collab_unblocked(LINES) == LINES


def test_expired_record_keeps_all(rl, monkeypatch):
    monkeypatch.setenv("ORCH_BLOCKED_CANCEL_TTL_MIN", "5")
    _end(rl, "R798#collab", HARD, mins_ago=10)
    assert rl._collab_unblocked(LINES) == LINES


def test_candidate_key_record_does_not_hide_collab(rl):
    _end(rl, "R798@aaaaaaaaaaaaaaaa", HARD)               # 후보 key 막힘 ≠ 협업 항목 막힘
    assert rl._collab_unblocked(LINES) == LINES


def test_lookup_error_keeps_all(rl, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("주입")
    monkeypatch.setattr(rl, "dispatch_recent_blocked", boom)
    assert rl._collab_unblocked(LINES) == LINES


# ── 12-28 결함 점검 D1: 협업 막힘이 90분마다 풀려 새 리뷰가 없는데도 같은 지시를 다시 안내 (stop-gate-loop.log collab-pending 37회) ──
def _doc(m, kind, rid, mins_ago):
    f = m.ROOT / ".ai-collab" / kind / f"{rid}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("원문", encoding="utf-8")
    t = (datetime.now(timezone.utc) - timedelta(minutes=mins_ago)).timestamp()
    os.utime(f, (t, t))


def test_unchanged_docs_keep_block_after_ttl(rl):
    _doc(rl, "requests", "R798", 600)
    _doc(rl, "reviews", "R798", 500)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == [LINES[2], LINES[3]]


def test_new_review_after_block_reoffers(rl):
    _doc(rl, "requests", "R798", 600)
    _doc(rl, "reviews", "R798", 100)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == LINES


def test_new_request_after_block_reoffers(rl):
    _doc(rl, "requests", "R798", 100)
    _doc(rl, "reviews", "R798", 500)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == LINES


def test_new_review_reoffers_within_ttl(rl):
    """01-02 설계 점검 106회차: 기록 뒤 90분 안에 온 새 판정도 숨기지 않는다 (종전엔 수명 안이면 문서 변경을 보지 않음)."""
    _doc(rl, "reviews", "R798", 5)
    _end(rl, "R798#collab", HARD, mins_ago=10)
    assert rl._collab_unblocked(LINES) == LINES


def test_block_reoffered_after_one_day(rl):
    _doc(rl, "requests", "R798", 5000)
    _end(rl, "R798#collab", HARD, mins_ago=25 * 60)
    assert rl._collab_unblocked(LINES) == LINES


def test_resource_claim_not_extended(rl):
    _doc(rl, "requests", "R798", 600)
    at = (datetime.now(timezone.utc) - timedelta(minutes=200)).isoformat()
    rl.DISPATCH_LOG.write_text(json.dumps({"at": at, "event": "end", "cid": "R798#collab", "result": "cancelled",
                                           "evidence": "BLOCKED: 자원(메모리) 부족", "hard": ["자원(메모리)"]}, ensure_ascii=False) + "\n",
                               encoding="utf-8")
    assert rl._collab_unblocked(LINES) == LINES


def test_candidate_key_ttl_unchanged(rl):
    _doc(rl, "requests", "R798", 600)
    _end(rl, "R798@aaaaaaaaaaaaaaaa", HARD, mins_ago=200)     # 일반 후보는 종전 90분 그대로
    assert rl.dispatch_recent_blocked() == set()


@pytest.mark.parametrize("new_kind, age_min, held", [(None, 0, True), ("requests", -1, False), ("reviews", -1, False)])
def test_collab_hold_ends_when_either_doc_changes(rl, tmp_path, monkeypatch, new_kind, age_min, held):
    """01-02 설계 점검 107회차: 리뷰 지문이 붙은 보류(«외부 차단»)는 지시서만 바뀌면 계속 숨겼다."""
    monkeypatch.setattr(rl, "LEDGER", tmp_path / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    _doc(rl, "reviews", "R798", 0)
    assert rl.cmd_hold_next("R798#collab", "외부/사용자 결정: 리뷰가 외부 차단으로 판정 · 사용자 유료 승인 필요") == 0
    assert rl._auto_read("s1")["held"]["R798#collab"].get("review_fp")       # 지문이 붙는 갈래를 실제로 지난다
    if new_kind:
        _doc(rl, new_kind, "R798", age_min)
    assert ("R798#collab" in rl._held_now(rl._auto_read("s1"))) is held


def test_accepted_hold_is_not_offered_again(rl, tmp_path, monkeypatch):
    """01-01 실측: Stop 안내가 권한 hold-next 를 «잠시 보류» 로 접수하고도 바로 다음 Stop 이 같은 지시를 다시 «읽고 실행» 으로 내밀었다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    (state / "ai-collab-pending.json").write_text(json.dumps({"ok": True, "at": datetime.now(timezone.utc).isoformat(), "lines": LINES}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", state / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: state / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    stop = {"session_id": "s1", "hook_event_name": "Stop", "background_tasks": [{"id": "g", "type": "shell", "status": "running", "command": "python gate-isolated.py"}]}
    assert LINES[0] in rl.independent_next(stop, {"requests": []})
    _doc(rl, "reviews", "R798", 0)                        # 보류 직전(같은 1초)에 저장된 문서로는 풀리지 않는다 (107회차)
    assert rl.cmd_hold_next("R798#collab", "외부/사용자 결정: 남은 항목은 사용자 유료 승인이 필요함") == 0
    said = rl.independent_next(stop, {"requests": []})
    assert (LINES[0] in said, LINES[2] in said) == (False, True)
    _doc(rl, "reviews", "R798", -1)                       # 보류 뒤 새 판정 도착 → 90분을 기다리지 않고 다시 안내 (01-02 · 106회차)
    assert LINES[0] in rl.independent_next(stop, {"requests": []})


@pytest.mark.parametrize("n, more", [(4, False), (6, True)])
def test_stop_text_counts_reviews_beyond_four(rl, tmp_path, monkeypatch, n, more):
    """01-02 실측: 미처리 6건 중 4건만 적고 남은 건수를 알리지 않아 R375 가 끝난 것처럼 안내에서 사라졌다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    lines = [f"- 리뷰 R{790 + i}: 미처리 (`.ai-collab/reviews/R{790 + i}.md`)" for i in range(n)]
    (state / "ai-collab-pending.json").write_text(json.dumps({"ok": True, "at": datetime.now(timezone.utc).isoformat(), "lines": lines}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", state / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: state / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    stop = {"session_id": "s1", "hook_event_name": "Stop", "background_tasks": [{"id": "g", "type": "shell", "status": "running", "command": "python gate-isolated.py"}]}
    said = rl.independent_next(stop, {"requests": []})
    assert ("리뷰 R793" in said, "| 외 2건 —" in said) == (True, more)


def test_review_lines_written_by_pending_lines_are_read(rl, tmp_path, monkeypatch):
    """01-02 설계 점검 100회차: 원격 확인(pending_lines)이 쓴 리뷰 줄에는 «미처리» 낱말이 없어 Stop 안내가 리뷰를 모두 놓쳤다."""
    spec = importlib.util.spec_from_file_location("acr_cb25", SCRIPT.with_name("ai-collab-report.py"))
    acr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(acr)
    path = ".ai-collab/reviews/R375.md"
    monkeypatch.setattr(acr, "PENDING_CACHE", tmp_path / ".claude" / "state" / "ai-collab-pending.json")
    for name, val in {"_run_net": lambda *a, **k: type("R", (), {"returncode": 0})(), "_remote_ref": lambda: "origin/main", "_state": dict,
                      "_remote_files": lambda: {path: "a" * 40}, "_prefetch_all": lambda *a: None, "_classify": lambda *a: "pending",
                      "_review_verdict": lambda b: "changes_requested", "_gc_save": lambda: None}.items():
        monkeypatch.setattr(acr, name, val)
    written = acr.pending_lines()
    assert rl._collab_pending_lines() == [written[0][2:]]


def test_non_r_ids_are_read_and_can_be_blocked(rl, tmp_path, monkeypatch):
    """01-02 설계 점검 101회차: 협업 ID 는 R 번호만이 아니다 (ai-collab-report._RID · L001 꼴 지시서) — 읽기·막힘 제외·막힘 유지가 같은 꼴을 쓴다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    lines = ["지시 L001: 미처리 → 읽고 실행 (`.ai-collab/requests/L001.md`)", "지시 AB12: 미처리 → 읽고 실행 (`.ai-collab/requests/AB12.md`)"]
    (state / "ai-collab-pending.json").write_text(json.dumps({"ok": True, "at": datetime.now(timezone.utc).isoformat(), "lines": ["- " + x for x in lines]}, ensure_ascii=False), encoding="utf-8")
    _doc(rl, "requests", "L001", 600)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")      # 없으면 배정을 거부한다 (GitHub CI 에는 이 값이 없다)
    assert rl.cmd_dispatch("start", "L001#collab", agent="claude", lane="read") == 0      # 안내가 시키는 기록 명령이 이 ID 를 받는다
    assert rl._CID_RX.fullmatch("L001@abcd1234")      # 지시서의 세부 항목 후보도 같은 명령으로 기록한다
    rl.DISPATCH_LOG.unlink()
    _end(rl, "L001#collab", HARD, mins_ago=200)
    read = rl._collab_pending_lines()
    assert (read, rl._collab_unblocked(read)) == (lines, lines[1:])


@pytest.mark.parametrize("new_review, offered", [(False, False), (True, True)])
def test_running_dispatch_is_not_offered_again(rl, tmp_path, monkeypatch, new_review, offered):
    """01-02 설계 점검 103·104회차: 하위 에이전트가 처리 중인 협업 항목은 다시 안내하지 않되, 배정 뒤 문서가 바뀌면(새 판정) 다시 안내한다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    _doc(rl, "reviews", "R798", 600)
    (tmp_path / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    (state / "ai-collab-pending.json").write_text(json.dumps({"ok": True, "at": datetime.now(timezone.utc).isoformat(), "lines": LINES}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", state / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: state / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")      # Stop 세션(s1)과 다른 세션의 배정도 뺀다 · 없으면 배정을 거부한다 (GitHub CI)
    assert rl.cmd_dispatch("start", "R798#collab", agent="subagent:aaaa", lane="read") == 0
    if new_review:
        _doc(rl, "reviews", "R798", -1)
    stop = {"session_id": "s1", "hook_event_name": "Stop", "background_tasks": [{"id": "g", "type": "shell", "status": "running", "command": "python gate-isolated.py"}]}
    said = rl.independent_next(stop, {"requests": []})
    assert (LINES[0] in said, LINES[2] in said) == (offered, True)


@pytest.mark.parametrize("remote_age_min, excluded, branch", [(60, True, "main"), (-1, False, "main"), (-1, False, "master"), (-1, False, "설정"), (-1, False, "상태파일")])
def test_remote_only_review_reopens_running_blocked_and_held(rl, tmp_path, monkeypatch, remote_age_min, excluded, branch):
    """01-02 설계 점검 132회차: 게이트 중에는 리뷰 병합을 미루므로 새 판정이 원격(origin/main)에만 있다 — 로컬 문서 수정 시각만 보면 «그대로» 로 읽혀 안내에서 빠졌다.
    136회차: 기본 브랜치가 main 이 아닌 저장소(origin/HEAD · 명시 설정)도 같다."""
    def git(*a, **env):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *a],
                              check=True, capture_output=True, text=True, env={**os.environ, **env}).stdout.strip()
    git("init", "-q")
    _doc(rl, "reviews", "R798", 600)
    git("add", ".ai-collab/reviews/R798.md")
    git("commit", "-q", "-m", "old")
    old = git("rev-parse", "HEAD")
    doc = tmp_path / ".ai-collab" / "reviews" / "R798.md"
    before = doc.read_bytes()
    doc.write_bytes(before + b"new verdict\n")
    at = (datetime.now(timezone.utc) - timedelta(minutes=remote_age_min)).isoformat()
    git("commit", "-q", "-am", "new", GIT_COMMITTER_DATE=at, GIT_AUTHOR_DATE=at)
    git("update-ref", f"refs/remotes/origin/{branch}", "HEAD")
    if branch == "master":
        git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
    monkeypatch.setenv("AI_COLLAB_BRANCH", branch if branch == "설정" else "")
    if branch == "상태파일":   # 환경 변수가 없으면 협업 state.json 의 branch 를 쓴다
        (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"branch": branch}), encoding="utf-8")
    git("update-ref", "HEAD", old)
    doc.write_bytes(before)
    _doc(rl, "reviews", "R798", 600)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    assert rl.cmd_dispatch("start", "R798#collab", agent="a", lane="read") == 0
    running = "R798#collab" in rl._collab_running()
    rl.DISPATCH_LOG.unlink()
    _end(rl, "R798#collab", HARD)
    blocked = "R798#collab" in rl.dispatch_recent_blocked()
    held = "R798#collab" in rl._held_now({"held": {"R798#collab": {"reason": HARD, "at": datetime.now(timezone.utc).timestamp() - 1}}}, view=False)
    assert (running, blocked, held) == (excluded,) * 3


def test_remote_review_changed_only_in_merge_commit_is_seen(rl, tmp_path):
    """01-02 설계 점검 147회차: git log --name-only 는 병합 커밋의 파일을 적지 않아, 병합하면서 처음 들어온 판정을 못 봤다."""
    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    side = git("commit-tree", "HEAD^{tree}", "-p", base, "-m", "side")
    _doc(rl, "reviews", "R798", 600)
    git("add", ".ai-collab/reviews/R798.md")
    merge = git("commit-tree", git("write-tree"), "-p", base, "-p", side, "-m", "merge")
    git("update-ref", "refs/remotes/origin/main", merge)
    assert list(rl._collab_remote_times(str(tmp_path), 0)) == ["R798"]


@pytest.mark.parametrize("path, old_kept", [("invalid", True), ("release", False)])
def test_hold_added_during_stop_is_kept(rl, tmp_path, monkeypatch, path, old_kept):
    """01-02 설계 점검 108회차: Stop 이 무효 표시·보류 해제를 저장할 때 읽은 내용으로 통째로 덮어써, 그사이 hold-next 가 넣은 보류가 사라졌다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", state / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: state / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    why = "외부/사용자 결정: 남은 항목은 사용자 유료 승인이 필요함"
    assert rl.cmd_hold_next("R700#collab", why) == 0
    real, todo = rl._held_now, [1]

    def during_stop():                       # Stop 이 파일을 읽은 뒤 · 저장하기 전에 다른 프로세스가 보류를 넣는 순간
        if todo:
            todo.clear()
            assert rl.cmd_hold_next("R900#collab", why) == 0

    def held_now(seen, *a, dropped=None, **k):
        out = real(seen, *a, dropped=dropped, **k)
        if path == "invalid" and dropped is not None:
            dropped["R700#collab"] = "주입"
            during_stop()
        return out
    monkeypatch.setattr(rl, "_held_now", held_now)
    monkeypatch.setattr(rl, "_reeligible_holds", lambda *a, **k: (during_stop(), ["R700#collab"])[1] if path == "release" else [])
    stop = {"session_id": "s1", "hook_event_name": "Stop", "background_tasks": [{"id": "g", "type": "shell", "status": "running", "command": "python gate-isolated.py"}]}
    rl.independent_next(stop, {"requests": []})
    saved = rl._auto_read("s1")["held"]
    assert (todo, "R900#collab" in saved, "R700#collab" in saved) == ([], True, old_kept)


def test_released_hold_does_not_come_back(rl, tmp_path, monkeypatch):
    """01-02 설계 점검 109회차: hold-next 가 읽은 뒤 저장하기 전에 Stop 이 보류를 해제하면, 앞서 읽은 보류까지 다시 써서 되살렸다."""
    monkeypatch.setattr(rl, "LEDGER", tmp_path / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    why = "외부/사용자 결정: 남은 항목은 사용자 유료 승인이 필요함"
    assert rl.cmd_hold_next("R700#collab", why) == 0
    assert rl.cmd_hold_next("R800#collab", why) == 0
    real = rl._review_fp

    def release_then(cid):                   # 저장 직전에 부르는 함수 자리에서 Stop 의 해제를 끼워 넣는다
        now = rl._auto_read("s1")
        rl._auto_write("s1", now, drop={"R700#collab": now["held"]["R700#collab"]["at"]})
        return real(cid)
    monkeypatch.setattr(rl, "_review_fp", release_then)
    assert rl.cmd_hold_next("R900#collab", "외부/사용자 결정: 리뷰가 외부 차단으로 판정 · 사용자 유료 승인 필요") == 0
    assert sorted(rl._auto_read("s1")["held"]) == ["R800#collab", "R900#collab"]


def test_hold_keeps_what_stop_just_wrote(rl, tmp_path, monkeypatch):
    """01-02 설계 점검 110회차: hold-next 가 읽은 뒤 저장하기 전에 Stop 이 쓴 횟수·지운 게이트 대기 표식을 예전 값으로 되돌렸다."""
    monkeypatch.setattr(rl, "LEDGER", tmp_path / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    rl._auto_write("s1", {"mark": "m0", "count": 1, "gate_wait_since": 111})
    real = rl._review_fp

    def stop_then(cid):
        rl._auto_write("s1", {"mark": "m1", "count": 2, "gate_acked": ["tree1"]})
        return real(cid)
    monkeypatch.setattr(rl, "_review_fp", stop_then)
    assert rl.cmd_hold_next("R900#collab", "외부/사용자 결정: 리뷰가 외부 차단으로 판정 · 사용자 유료 승인 필요") == 0
    saved = rl._auto_read("s1")
    assert (list(saved.pop("held")), saved.pop("hold_count"), saved) == (
        ["R900#collab"], {"R900#collab": 1}, {"mark": "m1", "count": 2, "gate_acked": ["tree1"]})


def test_hold_is_saved_while_file_is_briefly_busy(rl, tmp_path, monkeypatch):
    """01-02 설계 점검 109회차: 다른 프로세스가 상태 파일을 읽는 순간(Windows 교체 거부) 보류 접수가 바로 실패했다."""
    monkeypatch.setattr(rl, "LEDGER", tmp_path / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    real, busy = os.replace, [1, 1]

    def replace(src, dst, *a, **k):
        if busy and str(dst).endswith("auto-s1.json"):
            busy.pop()
            raise PermissionError(13, "읽는 중 (주입)")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(rl.os, "replace", replace)
    assert rl.cmd_hold_next("R900#collab", "외부/사용자 결정: 남은 항목은 사용자 유료 승인이 필요함") == 0
    assert (busy, list(rl._auto_read("s1")["held"])) == ([], ["R900#collab"])


def test_stop_text_tells_how_to_record(rl):
    assert "dispatch-start R<n>#collab" in rl.COLLAB_BLOCK_HINT
