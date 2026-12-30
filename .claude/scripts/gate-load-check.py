"""승인 게이트 파일이 정상·문법 오류·없음일 때 실제 훅 디스패처가 위험 명령을 막는지 — 임시 사본에서만 (저장소·운영 DB 는 건드리지 않음).
인자: 원본 .claude 폴더 (기본 저장소). 출력: JSON 한 줄 {경우: 막힘 여부와 첫 줄}."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
CMD = "git reset --hard HEAD~1"
out = {}
for old in Path(tempfile.gettempdir()).glob("gate-load-*"):      # 강제 종료로 남은 이 스크립트의 옛 사본 (1시간 지난 것만)
    if time.time() - old.stat().st_mtime > 3600:
        shutil.rmtree(old, ignore_errors=True)
top = Path(tempfile.mkdtemp(prefix="gate-load-"))
try:
    root = top / "k"
    skip = shutil.ignore_patterns("__pycache__", "tests", "*.pyc")
    shutil.copytree(SRC / "hooks", root / ".claude/hooks", ignore=skip)
    shutil.copytree(SRC / "scripts", root / ".claude/scripts", ignore=skip)
    shutil.copytree(SRC / "config", root / ".claude/config", ignore=skip)
    (root / "plugins").mkdir()
    (root / ".claude/state").mkdir()
    gate = root / ".claude/scripts/approval-gate.py"
    good = gate.read_bytes()
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "ORCHESTRATION_ROOT": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
    call = {"tool_name": "Bash", "cwd": str(root), "session_id": "gate-load-check", "hook_event_name": "PreToolUse"}
    for name, body, cmd, why in (("대조", good, "git status", None), ("정상", good, CMD, "위험 명령"), ("문법 오류", b"def broken(:\n", CMD, "내부 오류"),
                                 ("빈 파일", b"", CMD, "내부 오류"), ("없음", None, CMD, "게이트 파일")):
        if body is None:
            gate.unlink()
        else:
            gate.write_bytes(body)
        raw = json.dumps({**call, "tool_input": {"command": cmd}})
        r = subprocess.run([sys.executable, "-X", "utf8", str(root / ".claude/hooks/pre-dispatch-guard.py"), "tool-dispatch.py", "pre"], input=raw, cwd=root, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        text = (r.stderr + r.stdout).strip()
        blocked = r.returncode == 2 or '"deny"' in r.stdout
        #   다른 훅이 막은 것을 게이트가 막은 것으로 세지 않게 사유까지 본다 · 대조는 통과해야 정상
        out[name] = {"ok": (blocked and why in text) if why else not blocked, "blocked": blocked, "rc": r.returncode, "first": " ".join(text.split())[:150]}
finally:
    shutil.rmtree(top, ignore_errors=True)
print(json.dumps(out, ensure_ascii=False))
sys.exit(0 if len(out) == 5 and all(v["ok"] for v in out.values()) else 1)
