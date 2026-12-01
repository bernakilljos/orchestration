"""사용자 승인 확정 — 실제 사용자 프롬프트에서만 approval-gate 승인·거부를 기록한다 (2026-11-08 P0-2).

UserPromptSubmit 은 사용자가 입력했을 때만 발생하므로 Agent 가 만든 텍스트로는 실행되지 않는다.
프롬프트 전체가 '/approve <id>' 또는 '/reject <id> [사유]' 한 줄일 때만 인정한다
(붙여 넣은 문서·보고 안에 섞인 같은 문구는 전체 일치가 안 되므로 무시).
명령줄 approve/reject 는 approval-gate.py 에서 비활성, 도구 호출로 부르는 것은 approval_gate_detect 가 차단한다.
"""
from __future__ import annotations

import importlib.util
import os
import re

_CMD = re.compile(r"/(approve|reject)[ \t]+((?:appr|push)-[A-Za-z0-9_.-]{1,64})(?:[ \t]+([^\r\n]{0,200}))?")


def _gate(ctx):
    path = os.path.join(ctx.project_dir, ".claude", "scripts", "approval-gate.py")
    spec = importlib.util.spec_from_file_location("_approval_gate_user", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 2026-12-01 사용자 지시 «앞으로 approve 중요하지만 지시하면» — 사용자가 직접 «지워» 라고 지시하면 그것을 승인으로 기록.
#   보수 조건(전부): 사용자 프롬프트 한 줄·80자 이하·'<' 없음(붙여 넣은 문서·알림 제외) · 삭제 의도 낱말 · 부정 표현 없음 ·
#   대기 승인 요청이 정확히 1건 · 그 요청이 data_loss · 30분 안에 생김. 기록 주체는 이 훅(사용자 프롬프트)뿐 — Claude 자기 승인 아님.
_DELETE_INTENT = re.compile(r"(지워|지우|삭제|없애|rm\b|delete)", re.I)
_NEGATION = re.compile(r"(지우지\s*마|삭제하지\s*마|없애지\s*마|하지\s*마|말고|금지|안\s*돼|안\s*된|보류|취소|멈춰|no\b|don'?t)", re.I)
_NL_MAX_LEN = 80
_NL_MAX_AGE = 1800


def natural_approval_target(prompt: str, waiting: list) -> str | None:
    """자연어 삭제 지시를 승인으로 볼 대상 task_id (조건 미충족이면 None) — 판정만 (부작용 없음)."""
    p = (prompt or "").strip()
    if not p or "\n" in p or "<" in p or len(p) > _NL_MAX_LEN or p.startswith("/"):
        return None
    if not _DELETE_INTENT.search(p) or _NEGATION.search(p):
        return None
    if len(waiting) != 1:
        return None
    w = waiting[0]
    if w.get("category") != "data_loss" or not (0 <= int(w.get("age_sec") or 0) <= _NL_MAX_AGE):
        return None
    return w.get("task_id") or None


def run(ctx):
    if not ctx.has_plugins():
        return None
    prompt = (ctx.field("user_prompt", "prompt") or "").strip()
    m = _CMD.fullmatch(prompt)
    if not m:
        if not _DELETE_INTENT.search(prompt):
            return None
        gate = _gate(ctx)
        try:
            tid = natural_approval_target(prompt, gate.list_waiting())
        except Exception:  # noqa: BLE001 — 목록 조회 실패 = 승인 기록 안 함 (fail closed)
            return None
        if not tid:
            return None
        res = gate.approve(tid, gate.USER_APPROVER)
        if res.get("error"):
            return f"[사용자 승인] {tid} 처리 안 됨 — {res['error']}"
        return (f"[사용자 승인] {tid} 승인 기록됨 (사용자 직접 삭제 지시 «{prompt[:40]}» · 대기 요청 1건). 같은 명령·같은 폴더에서 "
                f"{gate.APPROVAL_TTL_SEC // 60}분 안 1회 실행 가능. Claude 는 approval-gate approve 를 다시 실행하지 않는다.")
    action, task_id, reason = m.group(1), m.group(2), (m.group(3) or "").strip()
    if action == "approve" and reason:
        return None   # /approve 뒤 추가 문구 = 사람 확인 문장 아님 → 인정 X
    gate = _gate(ctx)
    if action == "approve":
        res = gate.approve(task_id, gate.USER_APPROVER)
    else:
        res = gate.reject(task_id, gate.USER_APPROVER, reason)
    if res.get("error"):
        return f"[사용자 승인] {task_id} 처리 안 됨 — {res['error']}"
    if action == "approve":
        return (f"[사용자 승인] {task_id} 승인 기록됨 (사용자 프롬프트). 같은 명령·같은 폴더에서 {gate.APPROVAL_TTL_SEC // 60}분 안 1회 실행 가능. "
                "Claude 는 approval-gate approve 를 다시 실행하지 않는다.")
    return f"[사용자 승인] {task_id} 거부 기록됨 (사유: {reason or '-'})."
