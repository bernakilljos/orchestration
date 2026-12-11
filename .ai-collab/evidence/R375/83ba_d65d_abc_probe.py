"""A(회귀) 진행 중: 같은 트리 커밋(C) 은 막히고 독립 수정(B)은 통과하는지 실제 검사기에 물음 — 커밋은 실행하지 않음."""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

K = Path("C:/pjt/orchestration_v1")
g = lambda *a: subprocess.run(["git", "-C", str(K), *a], capture_output=True, text=True, encoding="utf-8").stdout.strip()


def ask(tool, ti):
    raw = json.dumps({"session_id": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "hook_event_name": "PreToolUse", "tool_name": tool,
                      "tool_input": ti, "cwd": str(K)}, ensure_ascii=False)
    r = subprocess.run([sys.executable, "-X", "utf8", str(K / ".claude/hooks/pre-dispatch-guard.py"), "tool-dispatch.py", "pre"], input=raw,
                       cwd=str(K), env={**os.environ, "CLAUDE_PROJECT_DIR": str(K)}, capture_output=True, text=True, encoding="utf-8")
    blocked = r.returncode == 2 or '"deny"' in r.stdout or '"block"' in r.stdout
    return blocked, " ".join((r.stderr + " " + r.stdout).split())[:500]


run = K / ".claude/state/gate-isolated.running.json"
out = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
       "A": json.loads(run.read_text(encoding="utf-8")) if run.is_file() else "끝남",
       "index_tree": g("write-tree")}
doc = K / ".claude/scripts/lib/tech_discovery.py"
out["C_commit_blocked"], out["C_why"] = ask("Bash", {"command": "git " + "commit -q -F msg.txt"})
out["B_edit_blocked"], out["B_why"] = ask("Edit", {"file_path": str(doc), "old_string": "import os\n", "new_string": "import os\n"})
print(json.dumps(out, ensure_ascii=False, indent=1))
with open(Path(__file__).with_name("ab.log"), "a", encoding="utf-8") as f:
    f.write(json.dumps(out, ensure_ascii=False) + "\n")
