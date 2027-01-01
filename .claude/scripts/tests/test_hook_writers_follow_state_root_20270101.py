"""2027-01-01 사고: CLAUDE_PROJECT_DIR·ORCHESTRATION_ROOT 를 임시 폴더로 두고 프롬프트 훅을 돌렸는데 운영 orca.db 에 가짜 사용자 지시 22행·결정 10행이 남았다.
계약: 두 지정이 같은 폴더면(통째로 격리) 훅이 부르는 기록기도 그쪽 DB 에만 쓰고, 그 밖에는 자기 저장소 DB 를 쓴다."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
WRITERS = {"lib/conversation_logger.py": "DB_PATH", "log-decision.py": "DB_PATH", "log-activation.py": "DB_PATH", "recurrence-tracker.py": "DB"}
CODE = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('w',sys.argv[1]);m=importlib.util.module_from_spec(s);"
        "sys.modules['w']=m;s.loader.exec_module(m);print(getattr(m,sys.argv[2]))")


@pytest.mark.parametrize("rel", sorted(WRITERS))
@pytest.mark.parametrize("given", [("ORCHESTRATION_ROOT", "CLAUDE_PROJECT_DIR"), ("ORCHESTRATION_ROOT",), ("CLAUDE_PROJECT_DIR",), ()], ids=["both", "state-only", "project-only", "none"])
def test_writer_db_location(tmp_path, rel, given):
    both = given == ("ORCHESTRATION_ROOT", "CLAUDE_PROJECT_DIR")
    isolated = both or (rel == "recurrence-tracker.py" and "CLAUDE_PROJECT_DIR" in given)   # 이 도구는 원래 프로젝트 지정만으로도 그 폴더를 쓴다
    env = {k: v for k, v in os.environ.items() if k not in ("ORCHESTRATION_ROOT", "CLAUDE_PROJECT_DIR")}
    env.update({k: str(tmp_path) for k in given})
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", CODE, str(KIT / ".claude" / "scripts" / rel), WRITERS[rel]],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path, timeout=60, check=True)
    want = (tmp_path if isolated else KIT) / ".claude" / "state" / "orca.db"
    assert os.path.samefile(Path(r.stdout.strip().splitlines()[-1]).parents[2], want.parents[2])


def test_prompt_hook_writes_only_to_isolated_db(tmp_path):
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCHESTRATION_ROOT": str(tmp_path), "PYTHONUTF8": "1"}
    said = "격리 시험 말 7f3a91"
    subprocess.run([sys.executable, "-X", "utf8", str(KIT / ".claude" / "hooks" / "prompt-dispatch.py")], input=json.dumps({"prompt": said, "session_id": "iso-probe"}),
                   capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path, timeout=120, check=False)
    c = sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db")
    rows = c.execute("SELECT role, content FROM conversations WHERE session_id = 'iso-probe'").fetchall()
    c.close()
    assert rows == [("user", said)]
