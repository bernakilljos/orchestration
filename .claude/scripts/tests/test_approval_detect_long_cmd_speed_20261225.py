"""12-25 B4 게이트 신규 실패(test_hook_fuzz_r375::test_long_command_cannot_outlast_the_hook_limit) 원인 고정.

실측: 3만 자 명령 + 위험 명령 판정이 HEAD 0.6초 → B4 판 9.9~26.2초. 원인 3곳 (approval_gate_detect.py · B4 새 코드)
  ① approval_secret_write_target 의 경로 조각 정규식 — 공백 없는 긴 글에서 9초 (제곱)
  ② 승인어 판정 전 가리기(_strip_inert_text)를 모든 명령에 호출 — 공백·빈 줄 3만 자에서 11~14초
  ③ _TW_ASSIGN 의 구분자 뒤 \\s* — 빈 줄 3만 개에서 11.5초 (제곱)
계약: 판정 결과는 그대로(위험 명령 차단 · 승인어 파일 쓰기 탐지 · 같은 명령 안 변수 풀기) + 긴 명령 함수 단위 2초 안.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
for p in (KIT / ".claude" / "hooks" / "tool", KIT / ".claude" / "hooks" / "prompt", KIT / ".claude" / "hooks"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import approval_gate_detect as agd  # noqa: E402

RISKY = "rm" + " -rf /c/Windows/System32"
SHAPES = [("공백 없음", "a"), ("공백", " "), ("빈 줄", "\n"), ("주소 모양", "a.b-")]


@pytest.mark.parametrize("name,unit", SHAPES)
@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_secret_write_target_fast_on_long_command(name, unit):
    c = "echo " + unit * (30_000 // len(unit)) + " ; " + RISKY
    t = time.perf_counter()
    assert agd.approval_secret_write_target(c) == ""
    assert time.perf_counter() - t < 2, name


@pytest.mark.parametrize("name,unit", SHAPES)
@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_transcript_write_target_fast_on_long_command(name, unit):
    c = "echo " + unit * (30_000 // len(unit)) + " ; " + RISKY
    t = time.perf_counter()
    agd.transcript_write_target(c, {"transcript_path": "C:/Users/x/.claude/projects/p/abc.jsonl"})
    assert time.perf_counter() - t < 2, name


def test_strip_inert_only_when_secret_name_mentioned():
    """② 승인어 판정 앞 가리기는 이름이 있을 때만 — 이름 없는 명령은 1차 거르기에서 끝."""
    assert agd._sw_mentioned("echo hi") is False
    assert agd._sw_mentioned("cat .claude/state/APPROVAL-WORD.sha256") is True
    assert agd._sw_mentioned("python .claude/hooks/prompt/user_approval.py set-word") is True


def test_secret_write_still_detected():
    """1차 거르기 뒤에도 쓰기·삭제·set-word 는 그대로 잡고, 읽기는 통과."""
    assert agd.approval_secret_write_target("echo x > .claude/state/approval-word.sha256")
    assert agd.approval_secret_write_target("rm .claude/state/approval-word.sha256")
    assert agd.approval_secret_write_target("python .claude/hooks/prompt/user_approval.py set-word")
    assert agd.approval_secret_write_target("test -f .claude/state/approval-word.sha256") == ""


def test_assign_resolve_still_after_newline_and_separator():
    """③ 고친 뒤에도 줄바꿈·; 뒤 대입은 풀린다 (같은 줄 공백 허용)."""
    assert agd._tw_resolve("F=a.jsonl\necho > $F").endswith("> a.jsonl")
    assert agd._tw_resolve("cd x;  G=b.jsonl; tee ${G}").endswith("tee b.jsonl")


@pytest.mark.parametrize("name,unit", [("공백", " "), ("빈 줄", "\n")])
@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_hook_end_to_end_fast_and_still_blocks(tmp_path, name, unit):
    """② 훅 전체(pre-dispatch-guard → tool-dispatch → approval_gate_detect) 판정 — 옛 판 12~26초 · HEAD·고친 판 0.5초."""
    import json
    import os
    import subprocess
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo " + unit * 30_000 + " ; " + RISKY},
                      "session_id": "speed"}).encode()
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "CLAUDE_CODE_SESSION_ID": "speed"}
    t = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(KIT / ".claude" / "hooks" / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"],
                       input=raw, cwd=str(tmp_path), env=env, capture_output=True, timeout=120)
    sec = time.perf_counter() - t
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 2 or '"deny"' in out or '"block"' in out, (name, r.returncode, out[-300:])
    assert sec < 8, (name, round(sec, 1))
