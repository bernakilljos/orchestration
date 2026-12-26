"""전파 대상에서 키트가 넣은 파일 수정 차단 (12-26 사용자 지시 · R1149 1차 묶음 2).

- 구분은 «키트 저장소인가 / 아닌가» 하나뿐 — 훅이 들어 있는 저장소가 키트면 아무것도 막지 않는다.
- 판정 정본 = lib/target_scope.decide (전파 기록에 경로가 있는가 · 고정 목록·대상 고유 문서·설정 예외 · 전파 기록 자체 보호).
- 프로젝트가 직접 만든 .claude 설정·규칙·스킬과 제품 코드는 통과.
- 전파 기록이 없거나 깨졌으면 막지 않고 «확인 못 함» 을 세션당 1번만 알린다 (멈추지 않음).
- 전파 도구(merge-to-target)는 Claude 도구를 거치지 않으므로 이 훅을 타지 않는다 (예외가 자동 성립).
- 필수 검사 목록(REQUIRED_PRE)에 넣지 않는다 — 이 모듈이 실패해도 수정을 막지 않는다 (검토 #11).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from _common import Result

_HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(_HERE, "..", "..", ".."))      # <repo>/.claude/hooks/tool → <repo>
_LIB = None


def _scope():
    global _LIB
    if _LIB is None:
        lib = os.path.join(REPO, ".claude", "scripts", "lib")        # 훅과 같은 저장소의 판정 모듈 (판이 늘 같음)
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import target_scope  # noqa: PLC0415
        _LIB = target_scope
    return _LIB


def _once(ctx, key: str) -> bool:
    """세션당 1번만 알림 (같은 세션 같은 key 는 다시 안 알림)."""
    sid = re.sub(r"[^0-9A-Za-z_-]", "", str(ctx.payload.get("session_id") or "nosession"))[:64]
    p = os.path.join(REPO, ".claude", "state", "target-scope-notice-%s-%s" % (key, sid))
    if os.path.exists(p):
        return False
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("1")
    except OSError:
        pass
    return True


def _note(ctx, key: str, msg: str):
    if not _once(ctx, key):
        return None
    return Result(0, json.dumps({"systemMessage": msg}, ensure_ascii=False) + "\n", "")


def _after(ti: dict, path: str) -> str:
    """쓰려는 결과 내용 — Write=content · Edit·MultiEdit=현재 파일에 바꾸기 적용 (설정 파일 판정용 · 31차 D2·D3)."""
    if isinstance(ti.get("content"), str):
        return ti["content"]
    edits = ti.get("edits") if isinstance(ti.get("edits"), list) else [ti]
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return "\n".join(str(e.get("new_string") or "") for e in edits if isinstance(e, dict)) or str(ti.get("new_source") or "")
    for e in edits:
        if not isinstance(e, dict) or not isinstance(e.get("old_string"), str):
            continue
        new = str(e.get("new_string") or "")
        text = text.replace(e["old_string"], new) if e.get("replace_all") else text.replace(e["old_string"], new, 1)
    return text


def run(ctx):
    ti = ctx.payload.get("tool_input") if isinstance(ctx.payload, dict) else None
    if not isinstance(ti, dict):
        return None
    path = ti.get("file_path") or ti.get("notebook_path") or ""
    if not isinstance(path, str) or not path:
        return None
    content = _after(ti, path)
    try:
        verdict, why = _scope().decide(REPO, path, content)
    except Exception as e:  # noqa: BLE001 — 판정 모듈을 못 부르면 막지 않고 알림 (제품 개발을 멈추지 않음)
        return _note(ctx, "error", "[전파 대상] 키트 파일 여부 확인 못 함 (%s) — 수정은 진행됨" % type(e).__name__)
    if verdict == "deny":
        return Result(2, "", (
            "[전파 대상] %s — 여기서 수정 불가 · 키트에서 고치세요: %s\n"
            "Bash·PowerShell 로 같은 파일 쓰기(우회) 금지 · 키트 문제는 신고함에 1줄 기록 후 제품 개발 계속:\n"
            '  python -X utf8 .claude/scripts/lib/target_scope.py report "<증상>" %s\n') % (why, path, path))
    if verdict == "unknown":
        return _note(ctx, "unknown", "[전파 대상] 전파 기록(kit-merge-manifest.json)이 없거나 깨져 키트 파일인지 확인 못 함 — 수정은 진행됨")
    return None
