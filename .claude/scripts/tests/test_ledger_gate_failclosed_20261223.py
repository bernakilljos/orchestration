"""12-23 결함 검토 2회차 G2: Stop 게이트 판정 중 예외(예: state.json 항목 하나가 dict 아님)면 request-ledger gate 가 rc 0(통과)
→ tool-dispatch «판정 없음 = 1회 차단» 안전장치(rc ∉ {0,2})가 발동하지 않아 미완료 요청이 있어도 Stop 통과.
수정: gate 의 예외·저장 거부 = rc 4(판정 없음) → 훅이 1회 차단 · 같은 Stop 연쇄의 재실패는 훅이 경고와 함께 통과(무한 차단 방지 유지).
임시 폴더 · 운영 원장 미사용."""
import json
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py").resolve()


def _run(root: Path):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "ORCH_TEST_MODE": "1"}
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    stdin = json.dumps({"session_id": "S3", "hook_event_name": "Stop", "stop_hook_active": False})
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(SRC), "gate"], input=stdin, env=env, cwd=str(root),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _root(tmp_path, state):
    r = tmp_path / "r"
    (r / ".claude" / "state").mkdir(parents=True)
    (r / ".ai-collab").mkdir(parents=True)
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(
        {"session_id": "S3", "requests": [{"id": "R1", "desc": "R9 작업", "status": "pending",
                                           "ts": "2026-12-23T10:00:00", "session_id": "S3"}]}), encoding="utf-8")
    (r / ".ai-collab" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return r


def test_gate_exception_is_not_pass(tmp_path):
    r = _root(tmp_path, {"runnable": [{"id": "R9@abcdef0123456789"}], "review_items_seen": {"abcdef0123456789": "x"}})
    p = _run(r)
    assert p.returncode not in (0, 2), (p.returncode, p.stderr[-400:])   # 판정 없음 → 훅이 1회 차단
    assert p.returncode == 4


def test_gate_normal_state_unchanged(tmp_path):
    r = _root(tmp_path, {"runnable": [{"id": "R9@abcdef0123456789"}]})
    p = _run(r)
    assert p.returncode == 2, (p.returncode, p.stderr[-400:])            # 미완료 요청이 있는 정상 판정 = 차단


def test_shell_gate_without_a_usable_ledger_script_is_no_verdict(tmp_path):
    """판정 스크립트가 0바이트면 통과(0)로 끝나던 것 → 판정 없음(4). 스크립트가 없으면 종전처럼 매번 차단(2) — «Stop 차단 완화 금지»."""
    import shutil
    bash = shutil.which("bash")
    if not bash:
        import pytest
        pytest.skip("bash 없음")
    hook = SRC.parents[1] / "hooks" / "stop-request-ledger-gate.sh"
    (tmp_path / "plugins").mkdir()
    s = tmp_path / ".claude" / "scripts"
    s.mkdir(parents=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": tmp_path.as_posix()}

    def rc():
        return subprocess.run([bash, hook.as_posix()], input="{}", env=env, cwd=str(tmp_path), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60).returncode
    assert rc() == 2
    (s / "request-ledger.py").write_text("", encoding="utf-8")
    assert rc() == 4
    (s / "request-ledger.py").write_text("import sys; sys.exit(2)", encoding="utf-8")
    assert rc() == 2
