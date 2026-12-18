"""R375 996f622c — 실제 훅 호출 1회의 자식 프로세스 트리·창 소유 관측 (읽기 전용 · 가벼운 단독 실행).

정적 AST 지도(996f622c_spawn_ast_map_20261217.*)는 후보만 보인다. 이 관측기는 실제 등록 훅 진입점을
Claude Code 와 같은 방식(stdin JSON)으로 부르고, 실행 중 20ms 마다 자손 프로세스를 수집해
  · 실제로 생긴 자식 (exe · 명령줄 앞부분 · 부모 pid · 깊이)
  · 그 pid 가 소유한 최상위 창이 있는지 · 보이는지 (EnumWindows)
를 남긴다. creationflags 자체는 바깥에서 볼 수 없으므로 «창이 생겼는가» 로만 판정한다 (한계).

사용: python -X utf8 996f622c_runtime_child_trace_20261218.py <kit 루트> <결과 json>
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

import psutil

KIT = os.path.abspath(sys.argv[1])
OUT = sys.argv[2]
PY = sys.executable

CASES = [
    ("pre Bash 읽기 명령", ["pre-dispatch-guard.py", "tool-dispatch.py", "pre"],
     {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git status -s"}}),
    ("pre Bash 위험 아님 python", ["pre-dispatch-guard.py", "tool-dispatch.py", "pre"],
     {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "python -X utf8 -c \"print(1)\""}}),
    ("post Bash", ["tool-dispatch.py", "post"],
     {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "git status -s"},
      "tool_response": {"stdout": "", "stderr": "", "interrupted": False}}),
    # 커밋 전 검사(비밀값·회귀 게이트 확인) 경로 — 훅은 판정만 하고 커밋은 실행되지 않는다 (스테이징 0 이면 빈 커밋 판정)
    ("pre Bash git commit 판정", ["pre-dispatch-guard.py", "tool-dispatch.py", "pre"],
     {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git commit -m probe"}}),
]
# prompt-dispatch 는 제외: 사용자 입력 훅이라 원장에 시험용 요청을 등록할 수 있음 (운영 원장 오염 금지)


def windows_by_pid() -> dict:
    res: dict = {}
    if os.name != "nt":
        return res
    user32 = ctypes.windll.user32
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if user32.GetWindow(hwnd, 4) == 0:   # GW_OWNER 없음 = 최상위
            res.setdefault(pid.value, []).append(bool(user32.IsWindowVisible(hwnd)))
        return True
    user32.EnumWindows(proto(cb), 0)
    return res


def run_case(name, argv, payload):
    script = os.path.join(KIT, ".claude", "hooks", argv[0])
    env = dict(os.environ, CLAUDE_PROJECT_DIR=KIT, ORCH_TRACE_PROBE="1")
    payload = dict(payload, session_id="probe-996f622c", transcript_path="", cwd=KIT,
                   permission_mode="bypassPermissions")
    t0 = time.perf_counter()
    p = subprocess.Popen([PY, "-X", "utf8", script, *argv[1:]], cwd=KIT, env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    p.stdin.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    p.stdin.close()
    root = psutil.Process(p.pid)
    seen: dict = {}
    while p.poll() is None and time.perf_counter() - t0 < 30:
        try:
            kids = root.children(recursive=True)
        except psutil.Error:
            kids = []
        wins = windows_by_pid() if kids else {}
        for k in kids:
            if k.pid in seen:
                if wins.get(k.pid):
                    seen[k.pid]["windows"] = wins[k.pid]
                continue
            try:
                depth, q = 1, k
                while q.ppid() != p.pid and depth < 10:
                    q = psutil.Process(q.ppid())
                    depth += 1
                seen[k.pid] = {"exe": os.path.basename(k.exe() or ""), "cmd": " ".join(k.cmdline())[:160],
                               "ppid": k.ppid(), "depth": depth, "windows": wins.get(k.pid, [])}
            except psutil.Error:
                seen[k.pid] = {"exe": "(사라짐)", "cmd": "", "ppid": None, "depth": None, "windows": []}
        time.sleep(0.002)
    rc = p.wait(timeout=30)
    ms = round((time.perf_counter() - t0) * 1000)
    kids = list(seen.values())
    return {"case": name, "rc": rc, "wall_ms": ms, "children": len(kids),
            "visible_window_children": sum(1 for c in kids if any(c["windows"])),
            "any_window_children": sum(1 for c in kids if c["windows"]), "tree": kids}


def main():
    res = {"kit": os.path.basename(KIT), "python": sys.version.split()[0], "psutil": psutil.__version__,
           "poll_ms": 2, "limit": "creationflags 는 바깥에서 관측 불가 · 2ms 보다 짧게 사는 자식은 놓칠 수 있음",
           "cases": [run_case(*c) for c in CASES]}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    for c in res["cases"]:
        print(f"{c['case']}: rc={c['rc']} {c['wall_ms']}ms 자식 {c['children']} · 창 소유 {c['any_window_children']} · 보이는 창 {c['visible_window_children']}")


if __name__ == "__main__":
    main()
