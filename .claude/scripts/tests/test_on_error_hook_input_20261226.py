"""12-26 결함 점검 영역 2 A: PostToolUseFailure 등록(settings.json)은 on_error.sh 를 인자 없이 부른다 →
예전 판은 오류 이력이 전부 «unknown · Unknown error» 로 쌓였다. 훅 입력(stdin JSON)의 tool_name·error 를 기록해야 한다.
실제 kit 로그에 쓰지 않도록 스크립트를 임시 폴더 구조로 복사해 실행한다."""
import json
import shutil
import subprocess
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "hooks" / "on_error.sh"


def _run(tmp_path, stdin=None, args=()):
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(SRC, hooks / "on_error.sh")
    r = subprocess.run(["bash", str(hooks / "on_error.sh"), *args], input=stdin, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 0, r.stderr
    hist = tmp_path / ".claude" / "logs" / "errors" / "error_history.csv"
    return hist.read_text(encoding="utf-8").splitlines()[-1]


def test_hook_stdin_records_tool_and_error(tmp_path):
    payload = json.dumps({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
                          "error": "Exit code 2, 시험 오류"})
    last = _run(tmp_path, stdin=payload)
    assert ",Bash," in last
    assert "Exit code 2; 시험 오류" in last


def test_positional_args_still_win(tmp_path):
    last = _run(tmp_path, stdin="", args=("인자 메시지", "src.py"))
    assert last.endswith(",src.py,인자 메시지 ") or ",src.py,인자 메시지" in last
