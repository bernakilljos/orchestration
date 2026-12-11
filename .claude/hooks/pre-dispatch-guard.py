#!/usr/bin/env python
"""도구 실행 전 검사 묶음(tool-dispatch.py pre) 이 스스로 깨졌을 때 «검사 없이 통과» 를 막는 바깥 막 (R375 2edc2bbd).

왜: Claude Code 는 훅의 종료 코드 2 만 차단으로 본다. 디스패처 파일에 문법 오류가 있거나 중간에 죽으면 1 로 끝나
    승인·비밀값·커밋 검사가 전부 빠진 채 명령이 실행된다 (2026-12-10 실제로 약 50초 그런 상태였다).
무엇: 같은 프로세스에서 디스패처를 그대로 실행하고 결과를 그대로 돌려준다. 디스패처가 판정(0·2) 없이 끝나면 차단한다.
    고칠 길은 남긴다 — .claude/hooks · .claude/scripts 파일의 Edit/Write 와 검사 대상이 아닌 도구는 경고만 하고 통과.
한계: python 자체가 실행되지 않으면 이 막도 돌지 않는다.
사용: python pre-dispatch-guard.py tool-dispatch.py pre   (stdin = 훅 입력 JSON) · 이 파일은 작게 유지하고 다른 모듈을 쓰지 않는다.
"""
import io
import json
import os
import runpy
import sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
MAX_COMMAND = 32767      # Windows 가 한 번에 실행할 수 있는 명령 길이 (실제 명령 2,210개 중 최대 12,685자)


def _broken(raw: bytes, why: str) -> int:
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        tool = str(d.get("tool_name") or "")
        path = str((d.get("tool_input") or {}).get("file_path") or "")
    except (ValueError, AttributeError):
        tool, path = "", ""
    base = os.path.normcase(os.path.dirname(HOOKS))
    target = os.path.normcase(os.path.abspath(path)) if path else ""
    repair = tool in ("Edit", "Write") and any(target.startswith(os.path.join(base, d) + os.sep) for d in ("hooks", "scripts"))
    free = tool in ("Agent", "Yield")
    msg = "[%s] 도구 실행 전 검사 묶음이 고장나 판정을 내지 못함: %s\n" % ("경고" if repair or free else "차단", why[:300])
    if not (repair or free):
        msg += ("검사 없이 실행하지 않음 · 고치는 방법: .claude/hooks 의 해당 파일을 Edit 로 수정 (그 수정은 막지 않음) "
                "또는 사용자가 직접 `git checkout -- .claude/hooks`\n")
    sys.stderr.buffer.write(msg.encode("utf-8"))
    sys.stderr.buffer.flush()
    return 0 if repair or free else 2


def _too_long(raw: bytes) -> bool:
    """검사 시간은 명령 길이를 따라 늘고, 정규식이 도는 동안은 파이썬 시간 제한이 듣지 않는다 → 훅 제한(60초)을 넘기면 검사 없이 실행된다 (02e1b556 퍼징)."""
    if len(raw) <= MAX_COMMAND:
        return False
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        return len(str((d.get("tool_input") or {}).get("command") or "")) > MAX_COMMAND
    except (ValueError, AttributeError):
        return True


def main() -> int:
    raw = sys.stdin.buffer.read()
    if _too_long(raw):
        sys.stderr.buffer.write(("[차단] 명령이 너무 길어(%d자 넘음) 제한 시간 안에 검사할 수 없음 — 내용을 파일로 저장한 뒤 그 파일을 실행할 것\n" % MAX_COMMAND).encode("utf-8"))
        return 2
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace")
    name = sys.argv[1]
    script = os.path.join(HOOKS, name)
    sys.argv = [script, *sys.argv[2:]]
    try:
        runpy.run_path(script, run_name="__main__")
        code = None
    except SystemExit as e:
        code = e.code
    except BaseException as e:  # noqa: BLE001 — 어떤 고장이든 «판정 없음» 으로 다룬다
        return _broken(raw, "%s: %s" % (type(e).__name__, e))
    if code in (0, 2):
        return code
    return _broken(raw, "종료 코드 %r" % (code,))


if __name__ == "__main__":
    sys.exit(main())
