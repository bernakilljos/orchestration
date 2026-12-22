"""R375 수용 반례 «기존 DEV-IDLE / STOP-REENTRY / R824 — 게이트 자원 장애 후 재질문» (2026-12-22).

실측: Claude Code 가 유휴 중 메모리 압박으로 격리 게이트 백그라운드 셸을 회수(task-notification status=killed ·
summary «…was stopped because the system is running low on memory») → Stop 의 _gate_resume_notice 가 원인과 무관하게
«게이트 로그 확인 후 재실행 여부 판단» 만 안내 → Claude 가 사용자에게 «다시 돌릴까요?» 를 반복해 물었다.

계약 (이 파일):
 (a) 실행 중 메모리 회수 → 메모리 재측정 normal → 같은 트리 1회 재개 대상 안내 (사용자 질문 X) · 같은 트리 다시 회수 = 상한 · 재개 안내 X
 (b) 메모리 계속 부족(blocked) → 안내 없음·대기 상태 유지(중복 안내 X) → 회복 뒤 1회
 (c) 사용자·Claude 중단·권한 차단 = 자동 재시도 대상 아님
 (d) 대기 전 오래된 알림·게이트 아닌 명령 회수·Stop 반복 = 섞이지 않음
운영 원장·로그·대화 기록은 건드리지 않는다 (경로 전부 tmp)."""
import importlib.util
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
SCRIPT = SCRIPTS / "request-ledger.py"
SID = "sess-test-gate-oom"
TREE = "aaaaaaaaaaaa"
GATE_CMD = "python -X utf8 .claude/scripts/gate-isolated.py"
GATE = [{"status": "running", "command": GATE_CMD}]
MEM_SUMMARY = 'Background command "gate 격리 전체 회귀" was stopped because the system is running low on memory'


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_gate_oom", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": []}), encoding="utf-8")
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    monkeypatch.setattr(m, "_staged_tree", lambda: TREE)
    monkeypatch.setattr(m, "_note_dev_pause", lambda blocked, now=None: "")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    return m


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def _launch(tr: Path, bg_id: str, cmd: str = GATE_CMD, at=None):
    """대화 기록에 백그라운드 명령 시작(도구 호출 + 시작 결과)을 남긴다 (Claude Code 기록 형식)."""
    at = time.time() if at is None else at
    tu = f"tu-{bg_id}"
    with open(tr, "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "timestamp": _iso(at), "message": {"content": [
            {"type": "tool_use", "id": tu, "name": "Bash", "input": {"command": cmd, "run_in_background": True}}]}}) + "\n")
        f.write(json.dumps({"type": "user", "timestamp": _iso(at), "message": {"content": [
            {"type": "tool_result", "tool_use_id": tu, "content": f"Command running in background with ID: {bg_id}."}]}}) + "\n")


def _notify(tr: Path, bg_id: str, status: str, summary: str, at=None):
    at = time.time() if at is None else at
    body = (f"<task-notification>\n<task-id>{bg_id}</task-id>\n<status>{status}</status>\n"
            f"<summary>{summary}</summary>\n</task-notification>")
    with open(tr, "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": _iso(at), "content": body},
                           ensure_ascii=False) + "\n")


def _stop(rl, bg, tr):
    data = {"requests": [{"id": "R1", "session_id": SID, "status": "pending", "desc": "a"},
                         {"id": "R2", "session_id": SID, "status": "pending", "desc": "b"}]}
    return rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": bg,
                                "transcript_path": str(tr)}, data=data)


def _seen(tmp_path):
    return json.loads((tmp_path / f"auto-{SID}.json").read_text(encoding="utf-8"))


# ── (a) 실행 중 메모리 회수 → 자원 회복 → 같은 작업 1회 재개 ──
def test_a_memory_reap_resumes_same_gate_once_without_question(rl, tmp_path):
    tr = tmp_path / "t.jsonl"
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)                                   # 대기 시작
    _notify(tr, "bg1", "killed", MEM_SUMMARY)              # 하네스 메모리 회수
    out = _stop(rl, [], tr)
    assert "메모리 부족 회수" in out and "1회 재개" in out, out
    assert "재실행 여부 판단" not in out                     # 사용자·Claude 에게 판단을 떠넘기지 않음
    assert "PASS 아님" in out                               # 결과 없음 = 미검증
    assert _seen(tmp_path)["gate_mem_resume"][TREE] == 1
    assert "메모리" not in _stop(rl, [], tr)                # 다음 Stop = 다시 안내 X (1회)


def test_a_second_reap_same_tree_hits_cap_no_more_resume(rl, tmp_path):
    tr = tmp_path / "t.jsonl"
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)
    _notify(tr, "bg1", "killed", MEM_SUMMARY)
    assert "1회 재개" in _stop(rl, [], tr)
    time.sleep(1.1)                                       # 두 번째 대기 시작이 첫 알림보다 뒤
    _launch(tr, "bg2")                                    # 같은 트리 재개 실행
    _stop(rl, GATE, tr)
    _notify(tr, "bg2", "killed", MEM_SUMMARY)              # 또 회수
    out = _stop(rl, [], tr)
    assert "상한" in out and "1회 재개 대상" not in out, out
    assert _seen(tmp_path)["gate_mem_resume"][TREE] == 1    # 상한 뒤 횟수 증가 X


# ── (b) 메모리 계속 부족 → 중복 없는 대기 → 회복 뒤 1회 ──
def test_b_persistent_shortage_waits_without_duplicate_then_resumes_once(rl, tmp_path, monkeypatch):
    tr = tmp_path / "t.jsonl"
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)
    _notify(tr, "bg1", "killed", MEM_SUMMARY)
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    for _ in range(3):                                    # Stop 반복 — 안내 없음·재개 대기 상태 유지
        assert _stop(rl, [], tr) == ""
    assert "gate_wait_since" in _seen(tmp_path)          # 재개 대상 사실 보존 (지워지지 않음)
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    first = _stop(rl, [], tr)
    assert "1회 재개" in first
    assert "메모리" not in _stop(rl, [], tr)


def test_b_unknown_memory_does_not_claim_resume_ready(rl, tmp_path, monkeypatch):
    tr = tmp_path / "t.jsonl"
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)
    _notify(tr, "bg1", "killed", MEM_SUMMARY)
    monkeypatch.setattr(rl, "_memory_state", lambda: "unknown")
    out = _stop(rl, [], tr)
    assert "메모리 부족 회수" in out and "판정 불가" in out, out
    assert "gate_mem_resume" not in _seen(tmp_path) or not _seen(tmp_path)["gate_mem_resume"].get(TREE)
    assert "gate_wait_since" in _seen(tmp_path)          # 판정 불가 = 재개 소모 X · 다음 평가에서 다시


# ── (c) 사용자·Claude 중단 / 권한 차단 = 자동 재시도 X ──
def test_c_user_or_claude_stop_is_not_auto_retry(rl, tmp_path):
    tr = tmp_path / "t.jsonl"
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)
    _notify(tr, "bg1", "killed", 'Background command "gate" was stopped by Claude')
    out = _stop(rl, [], tr)
    assert "자동 재시도 대상 아님" in out and "1회 재개" not in out, out
    assert not (_seen(tmp_path).get("gate_mem_resume") or {})


def test_c_permission_denied_is_blocked_not_spawn_retry():
    sys.path.insert(0, str(SCRIPTS / "lib"))
    import failure_circuit as fc
    p = fc.classify_permission({"hook_event_name": "PermissionDenied", "reason": "[Irreversible] force push"})
    assert p["status"] == fc.BLOCKED_PERMISSION                       # 승인 대기 계층 · 재시도 X
    assert fc.classify(stderr="Access is denied")["not_started"] is False   # 생성 재시도(NOT_STARTED) 대상 아님
    assert "permission" not in fc.NOT_STARTED


# ── (d) 섞임 반례 ──
def test_d_old_notification_before_wait_and_non_gate_reap_are_ignored(rl, tmp_path):
    tr = tmp_path / "t.jsonl"
    old = time.time() - 3600
    _launch(tr, "bgold", at=old)
    _notify(tr, "bgold", "killed", MEM_SUMMARY, at=old)            # 대기 전 다른 게이트 회수
    _launch(tr, "bgpy", cmd="python -m pytest .claude/scripts/tests -q")
    _launch(tr, "bg1")
    _stop(rl, GATE, tr)
    _notify(tr, "bgpy", "killed", MEM_SUMMARY)                    # 게이트 아닌 명령 회수
    out = _stop(rl, [], tr)
    assert "메모리 부족 회수" not in out and "[게이트 종료 · 게시 없음]" in out, out   # 종전 안내 그대로


def test_d_no_transcript_keeps_existing_contract(rl, tmp_path):
    seen = {}
    rl._gate_resume_notice(SID, seen, True, now=1000)
    out = rl._gate_resume_notice(SID, seen, False, now=1100)     # 기존 호출 형태(대화 기록 인자 없음)
    assert "[게이트 종료 · 게시 없음]" in out
