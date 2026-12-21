"""plugins/sec_scan/hooks/pre-commit-secrets.sh 이식 — git commit/push 시 gitleaks (또는 자체 패턴) 로 시크릿 차단 (exit 2).

git commit / git push 명령이 아니면 즉시 통과. 해당될 때만 (gitleaks 외부 도구 호출) 원본 스크립트에 위임한다.
"""
from __future__ import annotations

import json

from _common import Spawn, ensure_dir, bash_cat, project_guard, project_path


def run(ctx):
    # 원본은 가드보다 먼저 로그 디렉터리를 만든다
    ensure_dir(project_path(ctx, ".claude", "logs"))
    if not project_guard(ctx):
        return None
    inp = bash_cat(ctx.raw)
    if not inp:
        return None
    # 2026-12-11: 조건 없이 위임하면 `echo` 같은 모든 Bash 호출이 프로세스를 하나씩 띄운다
    #   (실측 1,534회 중 1,534회 · 250ms, 가끔 580ms → 회귀 게이트 속도 검사가 상한 600ms 로 막힘) → 명령을 여기서 먼저 본다.
    # 2026-12-21: jq 없는 PC 분기만 원시 JSON 을 grep 으로 잘라 읽어, 커밋 앞에 따옴표가 있으면 검사를 건너뛰었다
    #   (원본 sh 는 12-12 에 고침) → jq 유무와 무관하게 JSON 으로 읽고, 못 읽으면 원본에 위임한다.
    try:
        cmd = str((json.loads(ctx.raw).get("tool_input") or {}).get("command") or "")
    except (ValueError, AttributeError, TypeError):
        return Spawn("plugins/sec_scan/hooks/pre-commit-secrets.sh")
    if "git commit" in cmd or "git push" in cmd:
        return Spawn("plugins/sec_scan/hooks/pre-commit-secrets.sh")
    return None
