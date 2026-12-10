"""secret-scan.sh 이식 — git commit/push 직전 staged 파일 시크릿 스캔 (deny JSON).

git commit/push 로 시작하는 명령이 아니면 즉시 통과 (대부분의 Bash 호출). 해당될 때만 원본 스크립트에 위임한다.
"""
from __future__ import annotations

import json
import re

from _common import Spawn, bash_field, bash_read


# R375 c72fa645 (12-10): 명령의 첫 단어만 보던 판정은 `git add … && git commit`·`git -C <폴더> commit`·`VAR=… git commit`·
#   따옴표 든 별도 인덱스에서 검사를 통째로 건너뛰었다 → 실행 위치에 있는 git commit/push 를 모두 찾는다 (echo·grep 인자 안의 글자는 제외)
_ARG = r"(?:\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
_PUBLISH_RX = re.compile(r"(?:^|[;&|(\n{]|\b(?:then|do|else)\s)\s*(?:[A-Za-z_]\w*=" + _ARG + r"?\s+)*git(?:\.exe)?"
                         r"(?:\s+(?:-[cC]\s+" + _ARG + r"|--[\w-]+(?:=" + _ARG + r")?))*\s+(?:commit|push)(?![\w-])")


def run(ctx):
    inp = bash_read(ctx.raw)
    if "git" not in inp or ("commit" not in inp and "push" not in inp):
        return None
    try:
        cmd = str((json.loads(ctx.raw).get("tool_input") or {}).get("command") or "")
    except (ValueError, AttributeError, TypeError):
        cmd = bash_field(inp, "command")
    return Spawn(".claude/hooks/secret-scan.sh") if _PUBLISH_RX.search(cmd) else None
