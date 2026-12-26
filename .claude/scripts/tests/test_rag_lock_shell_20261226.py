"""34차 #5: 옛 셸 판(user-prompt-auto-planner.sh)의 RAG 잠금 — 이미 있으면 덮지 않고(noclobber) 자기 표식일 때만 지운다.
셸 판의 RAG 블록만 떼어 격리 폴더에서 실행. 환경 변수 UPAP_SH 로 옛 판 지정 (역검증)."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SH = Path(os.environ.get("UPAP_SH") or ROOT / ".claude" / "hooks" / "user-prompt-auto-planner.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash 없음")


def _block():
    s = SH.read_bytes().decode("utf-8").replace("\r\n", "\n")
    a = s.index('  RAG_CACHE="$PROJECT_ROOT/.claude/state/rag-last.json"')
    z = s.index("  fi\n", s.index("disown", a)) + 5
    return s[a:z]


def _run(root: Path, sleep: float = 0.0):
    st = root / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    rag = root / "rag.py"
    rag.write_text("import sys,time\ntime.sleep(%s)\nopen(sys.argv[0]+'.ran','w').write('1')\nprint('[]')\n" % sleep, encoding="utf-8")
    sh = root / "blk.sh"
    sh.write_text('PROJECT_ROOT="$1"\nRAG_SCRIPT="$2"\nAP_PROMPT=q\n' + _block() + "\nwait\n", encoding="utf-8", newline="\n")
    return subprocess.Popen([BASH, str(sh), root.as_posix(), rag.as_posix()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_existing_lock_not_overwritten(tmp_path):
    lock = tmp_path / ".claude" / "state" / "rag-running"
    lock.parent.mkdir(parents=True)
    lock.write_text("py-token", encoding="utf-8")
    _run(tmp_path).wait(60)
    assert lock.read_text(encoding="utf-8") == "py-token"
    assert not (tmp_path / "rag.py.ran").exists()


def test_other_owner_lock_not_removed_after_run(tmp_path):
    lock = tmp_path / ".claude" / "state" / "rag-running"
    p = _run(tmp_path, sleep=3)
    for _ in range(100):
        if lock.exists():
            break
        time.sleep(0.05)
    lock.write_text("py-new-owner", encoding="utf-8")      # 그사이 파이썬 판 워커가 회수해 새로 잡음
    p.wait(60)
    for _ in range(100):
        if (tmp_path / "rag.py.ran").exists():
            break
        time.sleep(0.1)
    time.sleep(1)
    assert lock.read_text(encoding="utf-8") == "py-new-owner"
