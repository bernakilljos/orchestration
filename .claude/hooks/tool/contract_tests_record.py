"""PostToolUse Edit|Write|Bash|PowerShell — 기존 계약 시험 미실행 감지 기록 (12-15 · 정본 .claude/scripts/lib/contract_tests.py).
코드 수정 → 그 파일을 쓰는 기존 시험 목록 · pytest 실행 → 돈 범위·결과. 판정은 Stop 의 request-ledger gate (비차단 기록만)."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

from _common import tool_input, tool_name

_MOD = None


def _lib(root: Path):
    global _MOD
    if _MOD is None:
        spec = importlib.util.spec_from_file_location("_contract_tests", root / ".claude" / "scripts" / "lib" / "contract_tests.py")
        _MOD = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_MOD)
    return _MOD


def run(ctx):
    try:
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
        sid = str(ctx.payload.get("session_id") or "")
        name, ti = tool_name(ctx), tool_input(ctx)
        _lib(root).touch_session(root, sid)          # git diff 최종 대조 기준 시각 (첫 도구 사용 때 1회)
        if name in ("Edit", "Write", "MultiEdit"):
            fp = ti.get("file_path")
            if isinstance(fp, str) and fp:
                _lib(root).record_edit(root, sid, fp)
        elif name in ("Bash", "PowerShell"):      # 01-01: PowerShell 로 통과한 시험이 «미실행» 으로 남았다
            resp = ctx.payload.get("tool_response")
            out = resp if isinstance(resp, str) else " ".join(str((resp or {}).get(k) or "") for k in ("stdout", "stderr", "output"))
            # R375 7d710b12 (12-21 실측 · Claude Code 2.1.348 transcript toolUseResult): 백그라운드 Bash 응답은 출력 파일을
            #   구조화 필드 backgroundOutputPath 로만 준다 (stdout 빈 값) → 그동안 백그라운드 시험 결과가 계약 시험에 연결된 적 없음
            bg = (resp or {}).get("backgroundOutputPath") if isinstance(resp, dict) else None
            if isinstance(bg, str) and bg:
                out += f" Output is being written to: {bg}"
            _lib(root).record_bash(root, sid, str(ti.get("command") or ""), out)
    except Exception:  # noqa: BLE001 — 기록 실패로 작업을 막지 않는다
        pass
    return None
