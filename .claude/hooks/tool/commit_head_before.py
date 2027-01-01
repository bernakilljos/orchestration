"""PreToolUse Bash·PowerShell — `git commit` 실행 «전» HEAD 기록 (12-28 R375 7eeb42a1).

PostToolUse 연결 훅(decision_commit_link)은 명령 뒤 HEAD 만 봐서, 다른 세션이 방금 만든 커밋을 실패한 git commit 의 결과로 연결했다.
여기서 남긴 한 줄(tool_use_id · 저장소 · HEAD)과 명령 뒤 HEAD 를 비교해 «바뀐 것이 확인될 때만» 연결한다.
비차단: 기록 실패 = 줄 없음 → 연결 쪽은 «전 HEAD 모름» 으로 누락 처리 · git commit 이 아닌 명령은 글자 검사로 즉시 통과.

| 만드는 시점 | 정상 종료 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 |
| 명령 직전 1줄 추가 | 줄이 남음(1MB 넘으면 .1 로 교체) | 줄 없음 | 줄만 남거나 끊긴 줄 | tool_use_id 가 같은 줄만 · 끊긴 줄은 건너뜀 |
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from _common import load_script, tool_input, tool_name


def run(ctx):
    try:
        cmd = str(tool_input(ctx).get("command") or "") if tool_name(ctx) in ("Bash", "PowerShell") else ""
        if "commit" not in cmd or "git" not in cmd:
            return None
        spec = importlib.util.spec_from_file_location("tool_dcl_shared", str(Path(__file__).with_name("decision_commit_link.py")))
        link = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(link)
        if link.is_commit_command(cmd, tool_name(ctx) == "PowerShell"):
            ld = load_script("log-decision")
            if ld is not None:
                link.remember_before(ctx.payload, ld)
    except Exception:  # noqa: BLE001 — 기록 실패로 커밋을 막지 않는다 (연결 쪽이 누락으로 처리)
        pass
    return None
