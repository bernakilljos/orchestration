"""12-26 결함 점검 영역 2 A: PostToolUseFailure 등록(settings.json)은 on_error.sh 를 인자 없이 부른다 →
예전 판은 오류 이력이 전부 «unknown · Unknown error» 로 쌓였다. 훅 입력(stdin JSON)의 tool_name·error 를 기록해야 한다.
실제 kit 로그에 쓰지 않도록 스크립트를 임시 폴더 구조로 복사해 실행한다."""
import csv
import json
import shutil
import subprocess
from pathlib import Path
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
import pytest  # noqa: E402
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)
from tests._nopython import tools_without_python  # noqa: E402

SRC = Path(__import__("os").environ.get("ONERR_SRC") or Path(__file__).resolve().parents[2] / "hooks" / "on_error.sh")   # 79차: 옛 판 역검증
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
    r = subprocess.run([bash_exe(), str(hooks / "on_error.sh"), *args], input=stdin, capture_output=True,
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
    if bash_exe() == "bash":                          # 100차 D1: 같은 파일 나머지 3곳도 실행(bash_exe) 기준 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "tr.exe").exists() or (bash.parent / "tr").exists() else bash.parent.parent / "usr" / "bin"
    tools = tools_without_python(tools)          # Linux 는 /usr/bin 에 python3 가 같이 있음
    assert not (tools / "python.exe").exists() and not (tools / "python3").exists()
    env = dict(os.environ, PATH=str(tools))     # Git 의 기본 도구만 · python 없음
    hooks = _setup(tmp_path)
    r = subprocess.run([str(bash), str(hooks / "on_error.sh"), "메시지, 둘", "src.py"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert _rows(tmp_path)[1][1:] == ["src.py", "[python 없음 · 비밀값 가림 불가 · 원문 생략]"]


def test_python_present_but_broken_marks_omission(tmp_path):
    """12-26 설계 검증 3차 D1: python 이 PATH 에 있지만 실행이 안 되면(Windows Store 스텁 등) 기록이 «시각,,» 로 비던 것."""
    import os
    stub = tmp_path / "stub"
    stub.mkdir()
    for name in ("python", "python3", "py"):   # 4차 D3·5차 D6: PATH 의 후보 전부를 찾으므로 전부 깨진 PC (Git 기본 도구만 뒤에)
        (stub / name).write_text("#!/bin/sh\necho 'Python was not found' >&2\nexit 9009\n", encoding="utf-8", newline="\n")
        os.chmod(stub / name, 0o755)
    if bash_exe() == "bash":                          # 100차 D1: 같은 파일 나머지 3곳도 실행(bash_exe) 기준 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "tr.exe").exists() or (bash.parent / "tr").exists() else bash.parent.parent / "usr" / "bin"
    tools = tools_without_python(tools)          # Linux 는 /usr/bin 에 python3 가 같이 있음
    env = dict(os.environ, PATH=str(stub) + os.pathsep + str(tools))
    hooks = _setup(tmp_path)
    r = subprocess.run([str(bash), str(hooks / "on_error.sh"), "인자 메시지", "src.py"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert _rows(tmp_path)[1][1:] == ["src.py", "[python 없음 · 비밀값 가림 불가 · 원문 생략]"]


def test_python_broken_but_python3_works_still_records(tmp_path):
    """12-26 설계 검증 4차 D3: python 만 깨지고 python3 는 정상인 PC 는 python3 로 가려서 기록한다 (생략 표시 X)."""
    import os
    import sys
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "python").write_text("#!/bin/sh\nexit 9009\n", encoding="utf-8", newline="\n")
    real = Path(sys.executable).as_posix()
    (stub / "python3").write_text('#!/bin/sh\nexec "%s" "$@"\n' % real, encoding="utf-8", newline="\n")
    for name in ("python", "python3"):
        os.chmod(stub / name, 0o755)
    env = dict(os.environ, PATH=str(stub) + os.pathsep + os.environ.get("PATH", ""))
    hooks = _setup(tmp_path)
    r = subprocess.run([bash_exe(), str(hooks / "on_error.sh"), "인자 메시지", "src.py"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert _rows(tmp_path)[1][1:] == ["src.py", "인자 메시지"]


def test_broken_python_first_working_python_later_on_path_records(tmp_path):
    """12-26 설계 검증 5차 D6: command -v 는 PATH 첫 항목만 줘서 스텁 뒤의 정상 python 을 못 찾았다 (python3 없는 PC)."""
    import os
    import sys
    if bash_exe() == "bash":                          # 100차 D1: 같은 파일 나머지 3곳도 실행(bash_exe) 기준 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "tr.exe").exists() or (bash.parent / "tr").exists() else bash.parent.parent / "usr" / "bin"
    tools = tools_without_python(tools)          # Linux 는 /usr/bin 에 python3 가 같이 있음
    stub, good = tmp_path / "stub", tmp_path / "good"
    stub.mkdir()
    good.mkdir()
    (stub / "python").write_text("#!/bin/sh\nexit 9009\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (stub / "python", good / "python"):
        os.chmod(f, 0o755)
    env = dict(os.environ, PATH=os.pathsep.join([str(stub), str(good), str(tools)]))
    hooks = _setup(tmp_path)
    r = subprocess.run([str(bash), str(hooks / "on_error.sh"), "인자 메시지", "src.py"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert _rows(tmp_path)[1][1:] == ["src.py", "인자 메시지"]


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_slow_mask_pattern_finishes_within_hook_budget(tmp_path):
    """12-26 설계 검증 5차 D7: 가림 정규식(scheme://user:pass@)이 긴 본문에서 제곱으로 느려져 64KB 에 15초 · 1MB 는 60초+ 기록 없음."""
    import time
    t0 = time.time()
    _run(tmp_path, stdin=json.dumps({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
                                      "error": ("a" * 30 + "://c:d") * 30000}))
    assert time.time() - t0 < 10, "느린 가림 본문이 훅 시간 안에 끝나지 않음"


def test_shallow_probe_python_first_still_records(tmp_path):
    """12-26 설계 검증 11차 결함 5: `-c ""` 만 통과하고 `-X utf8` 은 실패하는 python(python2 류)이 PATH 앞에 있으면
    그것을 골라 기록이 «시각,,» 로 비었다 → 뒤의 정상 python 으로 tool·error 가 기록돼야 한다."""
    import os
    import sys
    if bash_exe() == "bash":                          # 98차 D3: 실행(bash_exe)과 같은 기준으로 건너뜀 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "cat.exe").exists() or (bash.parent / "cat").exists() else bash.parent.parent / "usr" / "bin"
    old, good = tmp_path / "old", tmp_path / "good"
    old.mkdir()
    good.mkdir()
    (old / "python").write_text('#!/bin/sh\ncase " $* " in *" -X "*) exit 2;; esac\nexit 0\n', encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (old / "python", good / "python"):
        os.chmod(f, 0o755)
    env = dict(os.environ, PATH=os.pathsep.join([str(old), str(good), str(tools)]))
    proj = tmp_path / "proj"
    proj.mkdir()
    stdin = json.dumps({"tool_name": "Bash", "error": "Exit code 1\nshallowprobe boom"})
    line = _run(proj, stdin=stdin, env=env)
    assert "Bash" in line and "shallowprobe boom" in line, line


def test_silent_exit0_python_first_still_records(tmp_path):
    """12차 F9: 아무것도 안 하고 0 으로 끝나는 python 이 PATH 앞에 있으면 탐침이 통과해 기록이 «시각,,» 로 비었다."""
    import os
    import sys
    if bash_exe() == "bash":                          # 98차 D3: 실행(bash_exe)과 같은 기준으로 건너뜀 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "cat.exe").exists() or (bash.parent / "cat").exists() else bash.parent.parent / "usr" / "bin"
    dud, good = tmp_path / "dud", tmp_path / "good"
    dud.mkdir()
    good.mkdir()
    (dud / "python").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (dud / "python", good / "python"):
        os.chmod(f, 0o755)
    env = dict(os.environ, PATH=os.pathsep.join([str(dud), str(good), str(tools)]))
    proj = tmp_path / "proj"
    proj.mkdir()
    line = _run(proj, stdin=json.dumps({"tool_name": "Bash", "error": "Exit code 1\ndudprobe boom"}), env=env)
    assert "Bash" in line and "dudprobe boom" in line, line


def test_fake_python_printing_ok_is_not_chosen(tmp_path):
    """13차 결함 5: printf ok 만 하는 가짜 python 이 앞에 있으면 탐침이 통과해 행이 «시각,ok,ok» 로 남았다."""
    import os
    import sys
    if bash_exe() == "bash":                          # 98차 D3: 실행(bash_exe)과 같은 기준으로 건너뜀 · which 는 System32 bash·None 을 줌
        pytest.skip("Git Bash 없음")
    bash = Path(bash_exe())
    tools = bash.parent if (bash.parent / "cat.exe").exists() or (bash.parent / "cat").exists() else bash.parent.parent / "usr" / "bin"
    fake, good = tmp_path / "fake", tmp_path / "good"
    fake.mkdir()
    good.mkdir()
    (fake / "python").write_text("#!/bin/sh\nprintf ok\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (fake / "python", good / "python"):
        os.chmod(f, 0o755)
    env = dict(os.environ, PATH=os.pathsep.join([str(fake), str(good), str(tools)]))
    proj = tmp_path / "proj"
    proj.mkdir()
    line = _run(proj, stdin=json.dumps({"tool_name": "Bash", "error": "Exit code 1\nfakeprobe boom"}), env=env)
    assert "Bash" in line and "fakeprobe boom" in line, line


def _bash_fail(cmd, err):
    return json.dumps({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
                       "tool_input": {"command": cmd}, "error": err})


import pytest  # noqa: E402


@pytest.mark.parametrize("cmd", ["diff a.txt b.txt && echo SAME", "diff -q a b", "cmp a b", "grep -n x f.py",
                                 "grep -c x f && echo 있음", "diff -r a b > out.txt"])
def test_diff_grep_exit1_is_not_error(tmp_path, cmd):
    """12-26 결함 점검 영역 2: diff·cmp·grep 의 «다름·없음» 종료 코드 1 이 오류 이력에 잡음으로 쌓였다 (ONERR_SRC 로 옛 판 역검증)."""
    import os
    hooks = _setup(tmp_path)
    if os.environ.get("ONERR_SRC"):
        shutil.copy(os.environ["ONERR_SRC"], hooks / "on_error.sh")
    r = subprocess.run([bash_exe(), str(hooks / "on_error.sh")], input=_bash_fail(cmd, "Exit code 1\n1c1"),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / ".claude" / "logs" / "errors" / "error_history.csv").exists()


@pytest.mark.parametrize("cmd,err", [("diff a b && echo SAME", "Exit code 2\ndiff: a: No such file"),
                                     ("diff a b && python x.py", "Exit code 1"), ("grep x f | head", "Exit code 1"),
                                     ("python x.py", "Exit code 1"), ("grep x $(ls)", "Exit code 1"),
                                     ("diff a b && echo SAME", "Exit code 12"),
                                     # 77차 R6-a·b: 프로세스 치환·변수 확장 = 다른 명령의 실패일 수 있음
                                     ("diff <(sort a) <(sort b)", "Exit code 1"), ("grep x <(python gen.py)", "Exit code 1"),
                                     ("diff a b && echo ${x:?unset}", "Exit code 1"),
                                     # 79차 R1-a: 리다이렉션 실패도 bash 가 종료 1 · 셸 오류 줄이 있으면 diff·grep 의 다름이 아님
                                     ("grep x f > /no/such/dir/out", "Exit code 1\nbash: /no/such/dir/out: No such file or directory"),
                                     ("diff a b && echo SAME >> /no/dir/f", "Exit code 1\n/usr/bin/bash: line 1: /no/dir/f: No such file or directory"),
                                     # 80차 R5-a·b: 앞 공백 · Windows 경로(공백·역슬래시) 꼴
                                     ("grep x f > /no/out", "Exit code 1\n  bash: /no/out: No such file or directory"),
                                     ("grep x f > /no/out", "Exit code 1\nC:\\Program Files\\Git\\usr\\bin\\bash.exe: /no/out: No such file or directory")])
def test_real_errors_still_recorded(tmp_path, cmd, err):
    last = _run(tmp_path, stdin=_bash_fail(cmd, err))
    assert ",Bash," in last


def _counted(tmp_path, tail=""):
    """실제 python 을 부르면서 부른 횟수를 남기는 python 을 PATH 앞에 둔다."""
    import os
    import sys
    d = tmp_path / "counted"
    d.mkdir()
    (d / "python").write_text('#!/bin/sh\necho x >> "%s"\n%s\nexec "%s" "$@"\n' % ((tmp_path / "calls").as_posix(), tail, Path(sys.executable).as_posix()), encoding="utf-8", newline="\n")
    os.chmod(d / "python", 0o755)
    return dict(os.environ, PATH=str(d) + os.pathsep + os.environ.get("PATH", ""))


def test_python_is_started_three_times_at_most(tmp_path):
    """12-29: 9번 띄워 바쁜 PC 에서 훅 제한 10초를 넘기고 이력이 빠졌다 (확인 · 추적 · 기록 각 1번)."""
    proj = tmp_path / "proj"
    proj.mkdir()
    last = _run(proj, stdin=_hook("Bash", "Exit code 2, boom"), env=_counted(tmp_path))
    assert (last.split(",", 1)[1], len((tmp_path / "calls").read_text().split())) == ("Bash,Exit code 2; boom", 3)


def test_failed_processing_never_writes_the_original(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    env = _counted(tmp_path, 'case "$*" in *redact*) exit 1;; esac')
    assert _run(proj, stdin=_hook("Bash", "실패 " + FAKE_TOKEN), env=env).split(",", 1)[1] == "unknown,[기록 처리 실패 · 원문 생략]"


def test_message_that_looks_like_a_path_is_kept(tmp_path):
    """python 인자로 넘기면 Git Bash 가 «/c/…» 를 «C:/…» 로 바꾼다."""
    assert _run(tmp_path, stdin="", args=("/c/work/x 실패", "/c/a.py")).split(",", 1)[1] == "/c/a.py,/c/work/x 실패"
