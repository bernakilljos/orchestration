"""Yield(대기) 직전 — 실행 가능한 독립 작업이 있으면 기다리지 않고 그 일을 하게 한다 (12-10 사용자 지시).

판정 정본은 request-ledger.py independent_next 하나 (Stop 게이트와 공용). 판정 실패 = 막지 않음.
"""
from __future__ import annotations

import importlib.util
import json
import os

from _common import Result


def run(ctx):
    try:
        path = os.path.join(ctx.project_dir, ".claude", "scripts", "request-ledger.py")
        spec = importlib.util.spec_from_file_location("_ledger_wait", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        payload = json.loads(ctx.raw)
        if payload.get("agent_id"):   # 하위 에이전트의 대기 — 남은 작업은 메인 세션의 일이라 지시하지 않는다
            return None
        if "background_tasks" not in payload:      # 도구 호출 입력에는 없음 → 대화 기록의 «도는 중» 작업에서 회귀 게이트를 찾는다
            payload["background_tasks"] = mod.running_gate_tasks(str(payload.get("transcript_path") or ""))
        msg = mod.independent_next(payload)
    except Exception:  # noqa: BLE001
        return None
    return Result(2, "", msg + "\n") if msg else None
