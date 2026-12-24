"""block-korean-removal.sh/.py 이식 — Edit 가 한글 글자 수를 줄이면 차단 (exit 2)."""
from __future__ import annotations

import json
import os
import re

from _common import Result

TAG = "block-korean-removal"

KR = re.compile(r"[가-힣]")


def run(ctx):
    if os.environ.get("ALLOW_KOREAN_REMOVAL") == "1":
        return None
    raw = ctx.raw
    if not raw.strip():
        return None
    # 12-25 유형 A (판정 불가 = 차단): 입력 해석 실패·dict 아님은 무엇을 고치는지 알 수 없어 통과시키지 않는다
    try:
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return Result(2, "", "[%s] 도구 입력 해석 실패 — 판정할 수 없어 차단 (%s)" % (TAG, type(e).__name__))
    if not isinstance(data, dict):
        return Result(2, "", "[%s] 도구 입력이 객체가 아님 — 판정할 수 없어 차단" % TAG)
    if data.get("tool_name", "") != "Edit":
        return None
    ti = data.get("tool_input", {}) or {}
    old = ti.get("old_string", "") or ""
    new = ti.get("new_string", "") or ""
    old_kr = len(KR.findall(old))
    new_kr = len(KR.findall(new))
    if old_kr > 0 and new_kr < old_kr:
        err = ("[BLOCK] korean removal detected: old=%d chars -> new=%d chars\n" % (old_kr, new_kr)
               + "        Edit refused: explicit user consent required to remove korean.\n"
               + "        Bypass: set environment variable ALLOW_KOREAN_REMOVAL=1\n")
        return Result(2, "", err)
    return None
