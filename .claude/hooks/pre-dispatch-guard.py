#!/usr/bin/env python
"""도구 실행 전 검사 묶음(tool-dispatch.py pre) 이 스스로 깨졌을 때 «검사 없이 통과» 를 막는 바깥 막 (R375 2edc2bbd).

왜: Claude Code 는 훅의 종료 코드 2 만 차단으로 본다. 디스패처 파일에 문법 오류가 있거나 중간에 죽으면 1 로 끝나
    승인·비밀값·커밋 검사가 전부 빠진 채 명령이 실행된다 (2026-12-10 실제로 약 50초 그런 상태였다).
무엇: 같은 프로세스에서 디스패처를 그대로 실행하고 결과를 그대로 돌려준다. 디스패처가 판정(0·2) 없이 끝나면 차단한다.
    고칠 길은 남긴다 — .claude/hooks · .claude/scripts 파일의 Edit/Write 와 검사 대상이 아닌 도구는 경고만 하고 통과.
시간: 디스패처가 내부 기한(GUARD_DEADLINE_S · 기본 = 등록 timeout 60초 - 8초) 안에 판정을 못 내면 위와 같이 차단·경고하고 끝낸다
    (824576f2 · 같은 프로세스라 디스패처가 멈추면 바깥 막도 판정을 못 돌려주던 경계). 기한 감시는 별도 스레드라
    파이썬 대기(sleep·subprocess·잠금·입출력)는 끊지만, GIL 을 쥔 채 도는 C 코드(정규식 등)는 못 끊는다 → 그때와
    이 막 자체가 죽거나 python 이 안 뜨는 경우는 settings.json 등록의 "onFailure": "block" 이 차단한다 (Claude Code
    v2.1.295+ · 공식 hooks 문서 «Block the action when a hook fails» — timeout·실행 불가·0/2 외 종료를 차단으로).
한계: onFailure 가 차단하는 경우엔 고칠 길(hooks Edit 허용)도 막힌다 → 사용자가 직접 `git checkout -- .claude/hooks`.
사용: python pre-dispatch-guard.py tool-dispatch.py pre   (stdin = 훅 입력 JSON) · 이 파일은 작게 유지하고 다른 모듈을 쓰지 않는다.
"""
import io
import json
import os
import runpy
import sys
import threading

HOOKS = os.path.dirname(os.path.abspath(__file__))
GUARD_DEADLINE_S = 52.0  # 등록 timeout(60초)보다 짧게 — 호스트 timeout 전에 스스로 판정한다
MAX_COMMAND = 32767      # Windows 가 한 번에 실행할 수 있는 명령 길이 (실제 명령 2,210개 중 최대 12,685자)


def _broken(raw: bytes, why: str) -> int:
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        tool = str(d.get("tool_name") or "")
        path = str((d.get("tool_input") or {}).get("file_path") or "")
    except (ValueError, AttributeError, RecursionError):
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
    except (ValueError, AttributeError, RecursionError):
        return True


def _deadline() -> float:
    try:
        return max(0.1, float(os.environ.get("GUARD_DEADLINE_S") or GUARD_DEADLINE_S))
    except ValueError:
        return GUARD_DEADLINE_S


def _arm_deadline(raw: bytes) -> threading.Timer:
    """기한이 지나면 판정 없음과 같게 처리하고 프로세스를 바로 끝낸다 (디스패처가 아직 돌고 있어도)."""
    def fire():
        os._exit(_broken(raw, "검사가 %.0f초 안에 끝나지 않음 (시간 초과)" % _deadline()))
    t = threading.Timer(_deadline(), fire)
    t.daemon = True
    t.start()
    return t


def main() -> int:
    raw = sys.stdin.buffer.read()
    _arm_deadline(raw)
    if _too_long(raw):
        sys.stderr.buffer.write(("[차단] 명령이 너무 길어(%d자 넘음) 제한 시간 안에 검사할 수 없음 — 내용을 파일로 저장한 뒤 그 파일을 실행할 것\n" % MAX_COMMAND).encode("utf-8"))
        return 2
    if raw.strip():   # 빈 입력 = 도구 호출 아님 (종전대로 통과)
        # 해석 못 하면 디스패처가 도구 이름을 몰라 검사를 하나도 부르지 않고 0 으로 끝난다 → 개별 훅의 «판정 불가 = 차단» 계약을 여기서도 지킨다
        try:
            d = json.loads(raw.decode("utf-8", "replace"))
            name = d.get("tool_name") or d.get("toolName") if isinstance(d, dict) else None
            ok = isinstance(name, str) and bool(name.strip())
        except (ValueError, RecursionError):   # RecursionError = 아주 깊은 중첩
            ok = False
        if not ok:
            return _broken(raw, "훅 입력을 해석하지 못함 (JSON 객체가 아니거나 도구 이름 없음)")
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
