"""12-26 결함 점검 영역 2 A: PostToolUseFailure 등록(settings.json)은 on_error.sh 를 인자 없이 부른다 →
예전 판은 오류 이력이 전부 «unknown · Unknown error» 로 쌓였다. 훅 입력(stdin JSON)의 tool_name·error 를 기록해야 한다.
실제 kit 로그에 쓰지 않도록 스크립트를 임시 폴더 구조로 복사해 실행한다."""
import csv
import json
import shutil
import subprocess
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "hooks" / "on_error.sh"
REDACT = Path(__file__).resolve().parents[1] / "lib" / "redact.py"
# 합성 비밀값 (실제 키 아님 · 가림 패턴 ghp_ + 20자 이상만 맞춤)
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"


def _setup(tmp_path, with_redact=True):
    hooks = tmp_path / ".claude" / "hooks"
    if not hooks.exists():
        hooks.mkdir(parents=True)
        shutil.copy(SRC, hooks / "on_error.sh")
        if with_redact:
            lib = tmp_path / ".claude" / "scripts" / "lib"
            lib.mkdir(parents=True)
            shutil.copy(REDACT, lib / "redact.py")
    return hooks


def _rows(tmp_path):
    hist = tmp_path / ".claude" / "logs" / "errors" / "error_history.csv"
    with hist.open(encoding="utf-8", newline="") as f:  # 엄격한 UTF-8 · csv 규칙으로 행을 센다
        return list(csv.reader(f))


def _run(tmp_path, stdin=None, args=(), with_redact=True, env=None):
    hooks = _setup(tmp_path, with_redact)
    r = subprocess.run(["bash", str(hooks / "on_error.sh"), *args], input=stdin, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, env=env)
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
    assert last.split(",", 1)[1] == "src.py,인자 메시지"


def _hook(tool, err):
    return json.dumps({"hook_event_name": "PostToolUseFailure", "tool_name": tool, "error": err})


def test_multiline_error_stays_one_csv_row(tmp_path):
    _run(tmp_path, stdin=_hook("Bash", "Exit code 1\nboom\r\nsecond"))
    rows = _rows(tmp_path)
    assert rows[1:] == [[rows[1][0], "Bash", "Exit code 1 boom second"]]


def test_long_korean_cut_by_characters(tmp_path):
    _run(tmp_path, stdin=_hook("Bash", "가" * 300))
    rows = _rows(tmp_path)
    assert rows[1][2] == "가" * 200


def test_secret_masked_in_csv_and_log(tmp_path):
    _run(tmp_path, stdin=_hook("Bash", "실패 " + FAKE_TOKEN + " leaked"))
    errs = tmp_path / ".claude" / "logs" / "errors"
    texts = [p.read_text(encoding="utf-8") for p in errs.iterdir()]
    assert [t for t in texts if FAKE_TOKEN in t] == []
    assert _rows(tmp_path)[1][2] == "실패 [MASKED] leaked"


def test_missing_redact_module_hides_original(tmp_path):
    _run(tmp_path, stdin=_hook("Bash", "실패 " + FAKE_TOKEN), with_redact=False)
    assert _rows(tmp_path)[1][2] == "[비밀값 가림 모듈 불러오기 실패 · 원문 생략]"


def _fake_date_env(tmp_path):
    """date 를 고정값으로 돌려주는 가짜 명령을 PATH 앞에 둔다 → 두 실행이 반드시 같은 초 이름을 쓴다."""
    import os
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "date").write_text('#!/usr/bin/env bash\necho 20991231_235959\n', encoding="utf-8", newline="\n")
    os.chmod(fb / "date", 0o755)
    env = dict(os.environ)
    env["PATH"] = str(fb) + os.pathsep + env.get("PATH", "")
    return env


def test_same_second_runs_keep_both_logs(tmp_path):
    env = _fake_date_env(tmp_path)
    _run(tmp_path, stdin=_hook("Bash", "run0"), env=env)
    _run(tmp_path, stdin=_hook("Bash", "run1"), env=env)
    logs = sorted((tmp_path / ".claude" / "logs" / "errors").glob("error_*.log"))
    assert sorted("run0" in p.read_text(encoding="utf-8") for p in logs) == [False, True]


def test_secret_on_cut_boundary_fully_masked(tmp_path):
    err = "x" * 990 + FAKE_TOKEN + " tail"     # 토큰이 1000자 경계에 걸림 → 자른 뒤 가리면 앞부분이 남는다
    _run(tmp_path, stdin=_hook("Bash", err))
    errs = tmp_path / ".claude" / "logs" / "errors"
    joined = "".join(p.read_text(encoding="utf-8") for p in errs.iterdir())
    assert FAKE_TOKEN[:8] not in joined


def test_unbalanced_quote_keeps_following_rows(tmp_path):
    _run(tmp_path, stdin=_hook("Bash", '"unterminated quote'))
    _run(tmp_path, stdin=_hook("Bash", "second"))
    _run(tmp_path, stdin=_hook("Bash", "third"))
    rows = _rows(tmp_path)
    assert [r[2] for r in rows[1:]] == ["'unterminated quote", "second", "third"]


def test_lone_surrogate_keeps_message(tmp_path):
    _run(tmp_path, stdin='{"tool_name": "Bash", "error": "bad \\ud800 char"}')
    assert _rows(tmp_path)[1][1:] == ["Bash", "bad ? char"]


def test_without_python_marks_omission(tmp_path):
    import os
    import shutil as _sh
    bash = Path(_sh.which("bash"))
    tools = bash.parent if (bash.parent / "tr.exe").exists() or (bash.parent / "tr").exists() else bash.parent.parent / "usr" / "bin"
    assert not (tools / "python.exe").exists() and not (tools / "python3").exists()
    env = dict(os.environ, PATH=str(tools))     # Git 의 기본 도구만 · python 없음
    hooks = _setup(tmp_path)
    r = subprocess.run([str(bash), str(hooks / "on_error.sh"), "메시지, 둘", "src.py"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert _rows(tmp_path)[1][1:] == ["src.py", "[python 없음 · 비밀값 가림 불가 · 원문 생략]"]
