"""plugins/exec_orch/hooks/hook-01-pre-task.sh 이식 — current-tasks.json 보장 + locked_files 충돌 + 12기법 누락 경고.

알림은 systemMessage(JSON) · 문제 없으면 출력 없음. 충돌(jq 있을 때만) 은 exit 1 (비차단).
"""
from __future__ import annotations

import json
import os
import re
import shutil

from _common import Result, read_text


def _find_root(ctx) -> str:
    cpd = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if cpd and os.path.isdir(cpd):
        return cpd
    d = os.getcwd()
    for _ in range(12):
        if os.path.isdir(os.path.join(d, ".git")) or (
                os.path.isdir(os.path.join(d, ".claude")) and os.path.isdir(os.path.join(d, "plugins"))):
            return d
        p = os.path.dirname(d)
        if p == d:
            break
        d = p
    return os.getcwd()


def run(ctx):
    out = ""
    project = _find_root(ctx)
    tasks_dir = os.path.join(project, ".claude", "tasks")
    current = os.path.join(tasks_dir, "current-tasks.json")
    os.makedirs(tasks_dir, exist_ok=True)
    if not os.path.isfile(current):
        # 52차 #13: 직접 쓰다 끊기면 반쯤 쓴 파일이 남아 잠금 확인이 계속 꺼졌다 → 임시 파일 → 이름 바꾸기
        tmp = "%s.%d.tmp" % (current, os.getpid())
        with open(tmp, "wb") as f:
            f.write(b'{"tasks":[]}\n')
        os.replace(tmp, current)
        out += "[HOOK-01] current-tasks.json 생성\n"

    task_instr = os.path.join(tasks_dir, "task-instruction.md")
    if os.path.isfile(task_instr):
        text = read_text(task_instr).lstrip("\ufeff")   # 52차 #13: BOM 붙은 파일이면 첫 줄 target 을 못 읽던 것
        lines = text.splitlines()   # 51차: CRLF 파일이면 target 끝에 \r 이 남아 잠금과 안 맞던 것
        targets = [ln[len("- target: "):] for ln in lines if ln.startswith("- target: ")]
        if targets and shutil.which("jq"):
            locked = set()
            try:
                d = json.loads(read_text(current).lstrip("\ufeff"))   # 52차 #13: BOM 이면 예외가 삼켜져 잠금 확인이 꺼지던 것
                # 51차: 파일이 목록(`[]`)이면 d.get 예외가 삼켜져 잠금 확인이 늘 꺼지던 것 → 목록도 작업 목록으로 읽음
                for t in ((d.get("tasks") if isinstance(d, dict) else d) or []):
                    if not isinstance(t, dict):
                        continue
                    for x in (t.get("locked_files") or []):
                        locked.add(str(x))
            except Exception as e:  # noqa: BLE001 — 막지 않음 · 확인 못 한 사실은 알림
                out += "[HOOK-01] current-tasks.json 읽기 실패 (%s) — 파일 잠금 확인 못 함\n" % type(e).__name__
            for tgt in targets:
                if not tgt:
                    continue
                if tgt in locked:
                    out += "[HOOK-01] [X] 파일 잠금 충돌: %s\n" % tgt
                    # 51차 #1: rc 1 평문은 디스패처가 버려 충돌 경고가 전달되지 않았다 → 같은 경고를 systemMessage 로 (막지 않는 것은 그대로)
                    return Result(0, json.dumps({"systemMessage": out.strip()}, ensure_ascii=False) + "\n", "")
        missing = ""

        def has(pat):
            return any(re.search(pat, ln) for ln in lines)

        if not has(r"^## 1\) Role|^## Role"):
            missing += " role"
        if not has(r"^## .*Negative|DO NOT:"):
            missing += " negative"
        if not has(r"^## .*Context|Project root:"):
            missing += " context"
        if not has(r"Acceptance|Few-shot|INPUT:.*OUTPUT:"):
            missing += " few-shot"
        if missing:
            out += "[HOOK-01] [WARN] task-instruction.md 12 기법 누락:%s\n" % missing
            out += "[HOOK-01]   -> plugins/exec_orch/codex/task-instruction-template.md 참고\n"
            out += "[HOOK-01]   -> skill: plugins/exec_orch/skills/prompt-techniques.md\n"
    # 12-26 결함 점검 영역2 #5: 평문은 디스패처가 JSON 과 병합하지 못해 로그에만 남았다 («12 기법 누락» 경고까지 버려짐)
    #   → 알릴 것이 있을 때만 systemMessage(JSON) · 문제 없으면 출력 없음
    if not out.strip():
        return None
    return Result(0, json.dumps({"systemMessage": out.strip()}, ensure_ascii=False) + "\n", "")
