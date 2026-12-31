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


def _reader():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rl24_reader", ROOT / ".claude/scripts/resume-last-24h.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_why_finds_common_error_lines():
    """01-01 실측: 출력 끝에 이유가 있는데 «오류 문구 없음» 이었다."""
    why = _reader()._why
    miss = "ls: cannot access 'a.json': No such file or directory"
    assert why("Exit code 2\n점검 통과\n" + miss) == miss
    assert why("Exit code 1\nx.py:1:1: E501\nFound 2 errors.") == "Found 2 errors."
    assert why("Exit code 2") == "UNKNOWN (Exit code 2 · 오류 문구 없음)"
    assert why("Exit code 3\n가\n나") == "UNKNOWN (Exit code 3 · 오류 문구 없음 · 마지막 출력: 나)"


def test_goal_is_found_before_the_tail(tmp_path, monkeypatch):
    """끝부분에 사용자 말이 없으면 앞에서 찾는다 — 예약·훅 안내와 도구 결과는 사용자 말이 아니다."""
    m = _reader()
    typed = [{"type": "user", "promptSource": "typed", "message": {"role": "user", "content": f"지시 {i}"}} for i in range(5)]
    noise = [{"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "[10분 주기 점검] 가"}},
             {"type": "user", "promptSource": "system", "message": {"role": "user", "content": "자동 문구"}}, _res("q", "출력")]
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in typed + noise * 40), encoding="utf-8")
    monkeypatch.setattr(m, "_TAIL_BYTES", 2000)
    assert m._read_transcript(str(p))["asks"] == ["지시 2", "지시 3", "지시 4"]


@pytest.mark.parametrize("tail", ["Found 0 errors.", "검사 끝: 실패 0건", "성공 2 · 건너뜀 0 · 실패 0", "12 passed, 0 failed", "errors=0 warnings=3"])
def test_why_skips_zero_count_lines(tail):
    """01-01: 정상 요약 줄이 앞의 진짜 오류를 가렸다."""
    miss = "ls: cannot access 'a.json': No such file or directory"
    assert _reader()._why(f"Exit code 1\n{miss}\n{tail}") == miss


@pytest.mark.parametrize("line", ["error 0x80070005", "Error: 0 rows updated", "설치 실패 0x80070643", "build failed: 0xC0000005", "10 failed, 0 errors"])
def test_why_keeps_real_errors_with_zero(line):
    assert _reader()._why(f"Exit code 1\n{line}\n끝") == line


def test_secret_on_the_cut_is_masked(tmp_path):
    """자른 뒤에 가리면 경계에 걸린 비밀값 앞부분이 남는다."""
    m, key = _reader(), "ghp_" + "A1b2" * 9
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps({"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "가" * 139 + " " + key}}, ensure_ascii=False), encoding="utf-8")
    assert "ghp_A1b2" not in m.section_handoff({"source": "compact", "sid": "s", "path": str(p)})


def test_asked_keeps_every_part_and_boundary_line(tmp_path, monkeypatch):
    m = _reader()
    row = {"type": "user", "promptSource": "typed", "message": {"role": "user", "content": [{"type": "text", "text": "A 는 지우지 마"}, {"type": "text", "text": "B 만 고쳐"}]}}
    assert m._asked(row) == "A 는 지우지 마 B 만 고쳐"
    assert m._asked({"isSidechain": True, "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "가"}}) == ""
    assert m._asked({**row, "type": "api-request-blob"}) == ""      # IFRS 실측: 감싼 사본의 영어 머리말이 목표 칸에 실렸다
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps(row, ensure_ascii=False) + "\n" + "{}\n" * 10, encoding="utf-8")
    monkeypatch.setattr(m, "_TAIL_BYTES", 40)         # 사용자 말 줄의 끝부분에서 잘린다
    assert m._read_transcript(str(p))["asks"] == ["A 는 지우지 마 B 만 고쳐"]


def test_no_git_is_unmeasured_not_zero(tmp_path, monkeypatch):
    """01-01 IFRS 실측: git 이 아닌 프로젝트에서 «커밋 안 된 파일 0개 · 바꾼 것 없음» 이라고 적었다."""
    m = _reader()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps({"type": "user", "promptSource": "typed", "message": {"role": "user", "content": "가"}}), encoding="utf-8")
    text = m.section_handoff({"source": "compact", "sid": "s", "path": str(p)})
    assert text.count("미측정(git 조회 안 됨)") == 2  # noqa: PLR2004 — 개수 칸과 바꾼 것 칸


def test_failed_status_is_unmeasured_even_with_head(tmp_path, monkeypatch):
    """01-01: HEAD 조회만 되고 git status 가 시간 초과면 «0개·없음» 이었다."""
    m = _reader()
    p = tmp_path / "t.jsonl"
    p.write_text("{}", encoding="utf-8")

    def fake(cmd, **_):
        if "status" in cmd:
            raise subprocess.TimeoutExpired(cmd, 5)
        return subprocess.CompletedProcess(cmd, 0, "abc123\n", "")
    monkeypatch.setattr(m.subprocess, "run", fake)
    text = m.section_handoff({"source": "compact", "sid": "s", "path": str(p)})
    assert "HEAD abc123" in text
    assert text.count("미측정(git 조회 안 됨)") == 2  # noqa: PLR2004
