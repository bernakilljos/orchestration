"""R375 bde0fe4e E5 «게이트 완료 1회 재개»: 격리 게이트의 게시 이벤트(gate-reuse.log · gate-published · E3)를
Stop 의 independent_next 가 세션별 event_id ACK 로 1번만 재개 안내한다. 같은 이벤트·다음 Stop = 다시 안내 X ·
게시 없이 끝남 = 1번만 «게시 없음» · 게이트를 기다리지 않은 세션 = 안내 X. 운영 원장·로그는 건드리지 않는다 (경로 전부 tmp)."""
import importlib.util
import json
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
SID = "sess-test-e5"
GATE = [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_e5", SCRIPT)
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
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    return m


def _publish(tmp_path, event_id, at=None, status="pass", tree="d02de004d4d9"):
    with open(tmp_path / ".claude" / "logs" / "gate-reuse.log", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": int(at if at is not None else time.time()), "event": "gate-published",
                            "tree": tree, "event_id": event_id, "status": status}) + "\n")


def _stop(rl, bg):
    data = {"requests": [{"id": "R1", "session_id": SID, "status": "pending", "desc": "a"},
                         {"id": "R2", "session_id": SID, "status": "pending", "desc": "b"}]}
    return rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": bg}, data=data)


def test_gate_completion_resumes_once(rl, tmp_path):
    _stop(rl, GATE)                                           # 게이트 대기 시작 기록
    assert "gate_wait_since" in json.loads((tmp_path / f"auto-{SID}.json").read_text(encoding="utf-8"))
    _publish(tmp_path, "d02de004d4d9:aaaaaaaaaaaa")
    first = _stop(rl, [])                                     # 게이트 끝 → 1회 재개
    assert "[게이트 완료 이벤트] d02de004d4d9:aaaaaaaaaaaa" in first
    second = _stop(rl, [])                                    # 같은 이벤트 = 다시 안내 X
    assert "게이트 완료 이벤트" not in second and "게시 없음" not in second
    seen = json.loads((tmp_path / f"auto-{SID}.json").read_text(encoding="utf-8"))
    assert seen.get("gate_acked") == ["d02de004d4d9:aaaaaaaaaaaa"] and "gate_wait_since" not in seen


def test_republish_same_id_not_repeated(rl, tmp_path):
    _stop(rl, GATE)
    _publish(tmp_path, "t1:same")
    assert "t1:same" in _stop(rl, [])
    _stop(rl, GATE)                                           # 다음 게이트 대기
    _publish(tmp_path, "t1:same")                            # 같은 결과 재게시 (E3: 같은 ID)
    out = _stop(rl, [])
    assert "게이트 완료 이벤트" not in out                     # 이미 ACK 한 ID → 재개 안내 X
    assert "게시 없음" in out                                  # 새 게시가 없었다는 사실은 1회 알림


def test_gate_end_without_publish_notes_once(rl, tmp_path):
    _stop(rl, GATE)
    first = _stop(rl, [])                                     # 강제 종료 등 게시 없이 끝남
    assert "[게이트 종료 · 게시 없음]" in first
    assert "게시 없음" not in _stop(rl, [])                   # 1회만


def test_session_not_waiting_gets_no_notice(rl, tmp_path):
    _publish(tmp_path, "other:event")                        # 다른 세션 게이트 게시
    out = _stop(rl, [])
    assert "게이트 완료 이벤트" not in out and "게시 없음" not in out


def test_old_events_before_wait_ignored(rl, tmp_path):
    _publish(tmp_path, "old:event", at=time.time() - 3600)  # 대기 시작 전(60초 여유 밖) 게시
    _stop(rl, GATE)
    out = _stop(rl, [])
    assert "old:event" not in out and "게시 없음" in out


def test_broken_log_lines_skipped(rl, tmp_path):
    _stop(rl, GATE)
    with open(tmp_path / ".claude" / "logs" / "gate-reuse.log", "a", encoding="utf-8") as f:
        f.write("{깨진 줄\n" + json.dumps({"event": "gate-published", "event_id": "x"}) + "\n")   # at 없음 = 무시
    _publish(tmp_path, "good:event")
    out = _stop(rl, [])
    assert "good:event" in out and "x (" not in out


# ── 12-19 검토 831f8ee8 반례: since−60 + 대상 미대조 → 대기 전 다른 트리 게시를 완료로 안내·ACK ──
def test_unrelated_earlier_other_tree_publish_is_not_completion(rl, tmp_path, monkeypatch):
    monkeypatch.setattr(rl, "_staged_tree", lambda: "aaaaaaaaaaaa")
    seen = {}
    rl._gate_resume_notice(SID, seen, True, now=1000)                 # t=1000 대기 시작 (대기 트리 aaaa…)
    _publish(tmp_path, "bbbbbbbbbbbb:x", at=970, tree="bbbbbbbbbbbb")  # t=970 다른 트리 pass
    out = rl._gate_resume_notice(SID, seen, False, now=1100)          # t=1100 이 세션 게이트는 게시 없이 끝남
    assert "게이트 완료 이벤트" not in out and "게시 없음" in out, out
    assert "bbbbbbbbbbbb:x" not in (seen.get("gate_acked") or [])


def test_same_tree_publish_within_tolerance_is_completion(rl, tmp_path, monkeypatch):
    monkeypatch.setattr(rl, "_staged_tree", lambda: "aaaaaaaaaaaa")
    seen = {}
    rl._gate_resume_notice(SID, seen, True, now=1000)
    _publish(tmp_path, "aaaaaaaaaaaa:y", at=980, tree="aaaaaaaaaaaa")  # 대기 감지가 게시보다 늦은 경우 (60초 여유 안)
    assert "aaaaaaaaaaaa:y" in rl._gate_resume_notice(SID, seen, False, now=1100)


def test_unknown_wait_tree_uses_strict_since(rl, tmp_path, monkeypatch):
    monkeypatch.setattr(rl, "_staged_tree", lambda: "")
    seen = {}
    rl._gate_resume_notice(SID, seen, True, now=1000)
    _publish(tmp_path, "cccccccccccc:z", at=970, tree="cccccccccccc")
    out = rl._gate_resume_notice(SID, seen, False, now=1100)
    assert "게이트 완료 이벤트" not in out and "게시 없음" in out, out
