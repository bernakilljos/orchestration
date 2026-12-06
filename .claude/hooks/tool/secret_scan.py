"""secret-scan.sh 이식 — git commit/push 직전 staged 파일 시크릿 스캔 (deny JSON).

git commit/push 로 시작하는 명령이 아니면 즉시 통과 (대부분의 Bash 호출). 해당될 때만 원본 스크립트에 위임한다.
"""
from __future__ import annotations

from _common import Spawn, bash_field, bash_read


def run(ctx):
    inp = bash_read(ctx.raw)
    if "git commit" not in inp and "git push" not in inp:
        return None
    cmd = bash_field(inp, "command")
    # R375 69차 P0: 승인 게이트가 `cd <같은 저장소> && git push` 를 일반 작업으로 통과시키므로, 앞의 cd 하나 때문에
    #   비밀 검사를 건너뛰지 않게 한다 (종전: startswith 라 cd 접두사면 검사 0)
    import re
    cmd = re.sub(r"^\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*(?:&&|;)\s*", "", cmd, count=1)
    # R375 641ed5fa: `GIT_INDEX_FILE=<경로> git commit` (보고서 전용 별도 인덱스) 도 검사 — 접두사 때문에 검사 0 이던 빈틈
    cmd = re.sub(r"^\s*GIT_INDEX_FILE=\S+\s+(?=git\s+commit)", "", cmd, count=1)
    if cmd.startswith("git commit") or cmd.startswith("git push"):
        return Spawn(".claude/hooks/secret-scan.sh")
    return None
