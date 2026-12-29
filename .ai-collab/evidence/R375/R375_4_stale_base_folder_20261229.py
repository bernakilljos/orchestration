"""R375#4 · b14ada78: 끝난 run_dag 의 기준 폴더가 남으면 compose 서비스 판정이 틀리는지 (임시 폴더 · DB·docker 실행 없음).
사용: python -X utf8 R375_4_stale_base_folder_20261229.py <lib 폴더> …  (판마다 한 줄)"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CHILD = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
import agent_registry as ar
old, now = sys.argv[2], sys.argv[3]
os.chdir(now)
cmd = {"command": "docker compose restart web"}
long = {"command": "pytest long --url jdbc:postgresql://localhost:5432/fin"}
def look():
    by = {"t0": {"id": "t0", **long}, "t1": {"id": "t1", **cmd}}
    return {"자원": ar.derive_resources(dict(cmd)), "함께 시작": ar._conflict_free(list(by), by)}
first = look()
ar.load_agents = lambda *a, **k: []
r = ar.run_dag([{"id": "x", "task": "끝난 실행", "needs": []}], old, runner=lambda *a, **k: {"status": "ok", "result": ""}) if "runner" in __import__("inspect").signature(ar.run_dag).parameters else ar.run_dag([{"id": "x", "task": "끝난 실행", "needs": []}], old)
print(json.dumps({"앞 실행 전": first, "앞 실행 뒤": look()}, ensure_ascii=False))
'''


def main():
    bad = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        for name, image in (("old", "nginx:1.27"), ("now", "postgres:16")):
            (Path(td) / name).mkdir()
            (Path(td) / name / "compose.yaml").write_text(f"services:\n  web:\n    image: {image}\n", encoding="utf-8")
        for lib in sys.argv[1:]:
            env = {**os.environ, "CLAUDE_PROJECT_DIR": td, "PYTHONIOENCODING": "utf-8"}
            env.pop("COMPOSE_FILE", None)
            p = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", CHILD, lib, str(Path(td) / "old"), str(Path(td) / "now")],
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
            bad += p.returncode != 0
            print(Path(lib).name, "|", p.stdout.strip() or p.stderr.strip()[-600:])

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
