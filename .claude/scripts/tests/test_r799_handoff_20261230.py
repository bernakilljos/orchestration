"""12-30 R799: compact·clear 뒤 6칸 인계 — 목표·상태·파일·바꾼 것·실패와 이유·다음 할 일이 전달되는가, 다른 세션 것은 섞이지 않는가."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r799_brief_delivered_20261230 import run  # noqa: E402,F401 — 같은 틀

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude/hooks/auto-save-next-actions.sh"


def _use(i, name, **given):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": name, "input": given}]}}


def _res(i, text, err=False):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": text, "is_error": err}]}}


def _log(p, extra=()):
    rows = [{"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "로그인 고쳐줘"}},
            {"type": "user", "promptSource": "system", "message": {"role": "user", "content": "자동 점검 문구"}},
            {"type": "api", "message": {"role": "system", "content": [{"type": "text", "text": "스킬 목록"}]}},
            {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "빨리 해줘", "origin": {"kind": "human"}}},
            _use("1", "Bash", description="서버 켜기", command="cat .claude/state/next-actions.md"), _res("1", "Exit code 1\nOSError: port 80 in use", True),
            _use("2", "Bash", description="자료 받기", command="x"), _res("2", "Exit code 2", True),
            _use("3", "Bash", description="묶기", command="x"), _res("3", "ValueError: bad", True), _use("4", "Bash", description="묶기", command="y"), _res("4", "ok"),
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "포트를 바꾸는 중입니다."}]}}, *extra]
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n{"쓰다 만', encoding="utf-8")
    return str(p)


def test_six_parts_are_delivered_after_compact(run, tmp_path):  # noqa: F811
    out = run({"source": "compact", "session_id": "S1", "transcript_path": _log(tmp_path / "t.jsonl")})
    six = out[out.index("이어받기 6칸"):out.index("[원장 재주입")]
    assert all(x in six for x in ("목표: «로그인 고쳐줘» / «빨리 해줘»", "지금 상태:", "포트를 바꾸는 중", "쓰는 파일", ".claude/state/next-actions.md", "바꾼 것", "다음 할 일"))
    assert "[미해결 1회] 서버 켜기 — OSError: port 80 in use → 같은 방법으로 다시 하지 않는다" in six
    assert "자료 받기 — UNKNOWN" in six and "[해결됨] 묶기 — 처음 이유: ValueError: bad" in six
    assert "자동 점검 문구" not in six and "스킬 목록" not in six and out.count("이어받기 6칸") == 1


def test_secret_and_length(run, tmp_path):  # noqa: F811
    many = [r for i in range(40) for r in (_use(f"m{i}", "Bash", description=f"일 {i} " + "가" * 300, command="x"), _res(f"m{i}", "Error: " + "나" * 900, True))]
    leak = [_use("s", "Bash", description="접속", command="x"), _res("s", "Error: password=hunt" + "er2zz9", True)]
    out = run({"source": "compact", "session_id": "S1", "transcript_path": _log(tmp_path / "t.jsonl", many + leak)})
    assert "er2zz9" not in out and "[MASKED]" in out and len(out) < 10000 and "남은 일 하나" in out


def _mark(run, sid, path, at=None):  # noqa: F811
    (run.ledger.parent / f"clear-handoff.{sid}.json").write_text(json.dumps({"sid": sid, "transcript_path": path, "at": at or time.time()}), encoding="utf-8")


def test_clear_continues_the_session_that_ended(run, tmp_path):  # noqa: F811
    _mark(run, "S1", _log(tmp_path / "t.jsonl"))
    out = run({"source": "clear", "session_id": "NEW"})
    assert "로그인 고쳐줘" in out and "R2" in out and "R3" not in out


def test_clear_does_not_guess_between_two_windows_or_old_marks(run, tmp_path):  # noqa: F811
    p = _log(tmp_path / "t.jsonl")
    _mark(run, "S1", p, time.time() - 600)
    assert "이어받기 6칸" not in run({"source": "clear", "session_id": "NEW"})
    _mark(run, "S1", p)
    _mark(run, "S2", p)
    out = run({"source": "clear", "session_id": "NEW"})
    assert "이어받기 6칸" not in out and "R2" not in out and "R3" not in out


def test_missing_record_is_told(run, tmp_path):  # noqa: F811
    assert "대화 기록을 읽지 못함" in run({"source": "compact", "session_id": "S1", "transcript_path": str(tmp_path / "없음.jsonl")})


@pytest.mark.parametrize("event,made", [({"hook_event_name": "SessionEnd", "reason": "clear"}, True), ({"hook_event_name": "SessionEnd", "reason": "other"}, False),
                                        ({"hook_event_name": "Stop", "note": "clear"}, False), ({"hook_event_name": "SessionEnd", "reason": "clear", "session_id": "../x"}, False)])
def test_end_hook_leaves_the_mark_only_on_clear(tmp_path, event, made):
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude/state").mkdir(parents=True)
    (tmp_path / ".claude/state/cleanup-pollution.stamp").write_text("", encoding="utf-8")
    bash = shutil.which("bash")
    assert bash
    r = subprocess.run([bash, HOOK.as_posix()], input=json.dumps({"session_id": "abc-1", "transcript_path": "C:/t.jsonl", **event}), text=True, capture_output=True,
                       timeout=60, env={**os.environ, "CLAUDE_PROJECT_DIR": tmp_path.as_posix()})
    marks = list((tmp_path / ".claude/state").glob("clear-handoff.*"))
    assert r.returncode == 0 and len(marks) == int(made)
    if made:
        d = json.loads(marks[0].read_text(encoding="utf-8"))
        assert (d["sid"], d["transcript_path"]) == ("abc-1", "C:/t.jsonl") and abs(time.time() - d["at"]) < 60
