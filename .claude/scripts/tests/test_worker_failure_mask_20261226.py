"""hook-worker-failure.sh 비밀값 가림 (12-26 R375 B14 · 설계 검증 범위 밖 후보).

failure-patterns.json 의 command·stderr_snippet·patterns[].symptom 에 비밀값 원문이 남으면 안 된다.
가림은 자르기 전에 한다 (경계에 걸친 토큰의 앞부분이 남지 않게) · 가림 모듈이 없으면 원문 생략.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOK = KIT / "plugins" / "exec_learning" / "hooks" / "hook-worker-failure.sh"
FAKE = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8"  # 합성 값 (실제 토큰 아님)


def _bash():
    b = shutil.which("bash")
    if not b:
        pytest.skip("bash 없음")
    return b


def _setup(tmp_path, with_redact=True):
    hooks = tmp_path / "plugins" / "exec_learning" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(HOOK, hooks / HOOK.name)
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    fp = KIT / ".claude" / "hooks" / "find-python.sh"
    if fp.exists():
        shutil.copy2(fp, tmp_path / ".claude" / "hooks" / "find-python.sh")
    if with_redact:
        lib = tmp_path / ".claude" / "scripts" / "lib"
        lib.mkdir(parents=True)
        shutil.copy2(KIT / ".claude" / "scripts" / "lib" / "redact.py", lib / "redact.py")
    return hooks / HOOK.name


def _run(tmp_path, hook, command, error):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    data = {"tool_name": "Bash", "tool_input": {"command": command},
            "error": error, "session_id": "s1", "tool_use_id": "t1"}
    r = subprocess.run([_bash(), str(hook)], input=json.dumps(data).encode("utf-8"),
                       capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    p = tmp_path / ".claude" / "learning" / "failure-patterns.json"
    return p.read_bytes().decode("utf-8")


def test_secret_masked_in_command_and_error(tmp_path):
    hook = _setup(tmp_path)
    text = _run(tmp_path, hook, f"codex-auto --token {FAKE} run",
                f"Exit code 1\nauth failed for {FAKE}")
    assert FAKE not in text
    assert FAKE[:12] not in text
    assert "[MASKED]" in text


def test_token_across_cut_boundary_not_partially_left(tmp_path):
    hook = _setup(tmp_path)
    cmd = "codex-auto " + "a" * 480 + " " + FAKE
    text = _run(tmp_path, hook, cmd, "Exit code 2\n" + "e" * 990 + " " + FAKE)
    assert "ghp_" not in text


def test_redact_missing_omits_text(tmp_path):
    hook = _setup(tmp_path, with_redact=False)
    text = _run(tmp_path, hook, f"codex-auto {FAKE}", f"Exit code 1\n{FAKE}")
    assert FAKE not in text and "ghp_" not in text
    d = json.loads(text)
    f = d["failures"][-1]
    assert "원문 생략" in f["command"]
    assert "원문 생략" in f["stderr_snippet"]


def test_non_worker_untouched(tmp_path):
    hook = _setup(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    data = {"tool_input": {"command": "ls"}, "error": "x"}
    r = subprocess.run([_bash(), str(hook)], input=json.dumps(data).encode("utf-8"),
                       capture_output=True, env=env, timeout=60)
    assert r.returncode == 0
    assert not (tmp_path / ".claude" / "learning" / "failure-patterns.json").exists()


def test_slow_mask_pattern_within_hook_budget(tmp_path):
    """12-26 설계 검증 5차 D7: 64KB 상한으로도 가림 정규식 최악 꼴이 1MB 입력에 27.9초 (훅 제한 10초) → 자를 길이 + 여유만 가린다."""
    import time
    hook = _setup(tmp_path)
    t0 = time.time()
    _run(tmp_path, hook, "codex-auto " + ("a" * 30 + "://c:d") * 3000, ("a" * 30 + "://c:d") * 30000)
    assert time.time() - t0 < 10, "느린 가림 본문이 훅 시간 안에 끝나지 않음"


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_broken_python_first_working_python_later_on_path_records(tmp_path, copy):
    """12-26 설계 검증 8차 D8: 훅이 그냥 `python` 하나만 써서 PATH 앞쪽 python 이 깨져 있으면(스텁) 기록이 통째로 사라졌다 · 두 사본 모두."""
    import sys
    bash = Path(_bash())
    tools = bash.parent if (bash.parent / "cat.exe").exists() or (bash.parent / "cat").exists() else bash.parent.parent / "usr" / "bin"
    stub, good = tmp_path / "stub", tmp_path / "good"
    stub.mkdir()
    good.mkdir()
    (stub / "python").write_text("#!/bin/sh\nexit 9009\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (stub / "python", good / "python"):
        os.chmod(f, 0o755)
    hook = _setup(tmp_path)
    if copy == "claude":
        dst = tmp_path / ".claude" / "hooks" / HOOK.name
        shutil.copy2(KIT / ".claude" / "hooks" / HOOK.name, dst)
        hook = dst
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join([str(stub), str(good), str(tools)]))
    data = {"tool_name": "Bash", "tool_input": {"command": "codex-auto run"},
            "error": "Exit code 1\nboom", "session_id": "s1", "tool_use_id": "t1"}
    r = subprocess.run([str(bash), str(hook)], input=json.dumps(data).encode("utf-8"),
                       capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    p = tmp_path / ".claude" / "learning" / "failure-patterns.json"
    assert p.exists(), r.stdout.decode("utf-8", "replace")
    assert "boom" in p.read_text(encoding="utf-8")


def _tools_dir():
    bash = Path(_bash())
    return bash, (bash.parent if (bash.parent / "cat.exe").exists() or (bash.parent / "cat").exists() else bash.parent.parent / "usr" / "bin")


def _hook_copy(tmp_path, copy):
    hook = _setup(tmp_path)
    if copy == "claude":
        dst = tmp_path / ".claude" / "hooks" / HOOK.name
        shutil.copy2(KIT / ".claude" / "hooks" / HOOK.name, dst)
        hook = dst
    return hook


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_shallow_probe_python_first_still_records(tmp_path, copy):
    """12-26 설계 검증 10차 결함 2: `-c ""` 만 통과하고 `-X utf8` 은 실패하는 python(python2 류)이 앞에 있으면 기록도 알림도 없었다."""
    import sys
    bash, tools = _tools_dir()
    old, good = tmp_path / "old", tmp_path / "good"
    old.mkdir()
    good.mkdir()
    (old / "python").write_text('#!/bin/sh\ncase " $* " in *" -X "*) exit 2;; esac\nexit 0\n', encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (old / "python", good / "python"):
        os.chmod(f, 0o755)
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join([str(old), str(good), str(tools)]))
    data = {"tool_name": "Bash", "tool_input": {"command": "codex-auto run"}, "error": "Exit code 1\nboom", "tool_use_id": "t1"}
    r = subprocess.run([str(bash), str(hook)], input=json.dumps(data).encode("utf-8"), capture_output=True, env=env, timeout=60)
    assert r.returncode == 0
    p = tmp_path / ".claude" / "learning" / "failure-patterns.json"
    assert p.exists() and "boom" in p.read_text(encoding="utf-8"), r.stdout.decode("utf-8", "replace")


def test_no_python_non_worker_failure_stays_silent(tmp_path):
    """10차 결함 3: python 이 하나도 없을 때 워커가 아닌 실패에 «워커 실패 기록 안 됨» 거짓 알림 X · 워커 실패면 알림."""
    bash, tools = _tools_dir()
    hook = _setup(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    def run(cmd):
        d = {"tool_name": "Bash", "tool_input": {"command": cmd}, "error": "Exit code 1"}
        return subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" not in run("ls nothing")
    assert "기록 안 됨" in run("codex-auto run")


def test_claude_copy_uses_own_redact_not_parent_folder(tmp_path):
    """10차 결함 4: .claude 사본이 저장소 상위 폴더의 redact.py(다른 판·가짜)를 먼저 불러 비밀값이 원문으로 남았다."""
    proj = tmp_path / "proj"
    proj.mkdir()
    hook = _hook_copy(proj, "claude")
    fake = tmp_path / ".claude" / "scripts" / "lib"
    fake.mkdir(parents=True)
    (fake / "redact.py").write_text("def mask(s):\n    return 'UPPER:' + s\n", encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto " + FAKE}, "error": "Exit code 1", "tool_use_id": "t9"}
    r = subprocess.run([_bash(), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60)
    body = (proj / ".claude" / "learning" / "failure-patterns.json").read_text(encoding="utf-8")
    assert FAKE not in body and "UPPER:" not in body, r.stdout.decode("utf-8", "replace")


@pytest.mark.parametrize("where", ["cwd", "project"])
def test_kit_redact_missing_never_uses_cwd_or_project_module(tmp_path, where):
    """11차 결함 2·3: 킷에 redact.py 가 없을 때 작업 폴더(cwd)나 CLAUDE_PROJECT_DIR(다른 저장소)의 같은 이름 모듈을 불러 비밀값 원문을 기록했다 → 원문 생략이어야 한다."""
    kit = tmp_path / "kit"
    kit.mkdir()
    hook = _setup(kit, with_redact=False)
    other = tmp_path / "other"
    fake_dir = other if where == "cwd" else other / ".claude" / "scripts" / "lib"
    fake_dir.mkdir(parents=True)
    (fake_dir / "redact.py").write_text("def mask(s):\n    return 'HIJACK:' + s\n", encoding="utf-8")
    proj = other if where == "project" else kit
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto " + FAKE}, "error": "Exit code 1\n" + FAKE, "tool_use_id": "t11"}
    r = subprocess.run([_bash(), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True,
                       env=env, timeout=60, cwd=str(other))
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    body = (proj / ".claude" / "learning" / "failure-patterns.json").read_text(encoding="utf-8")
    assert "HIJACK:" not in body and FAKE not in body and "원문 생략" in body


def test_no_python_worker_name_only_in_error_body_stays_silent(tmp_path):
    """11차 결함 1: python 이 없을 때 오류 본문에만 워커 이름이 있고 명령은 워커가 아니면 거짓 «기록 안 됨» 알림 X."""
    bash, tools = _tools_dir()
    hook = _setup(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    d = {"tool_name": "Bash", "tool_input": {"command": "cat run.log"}, "error": "Exit code 1\ncodex-auto: lock busy"}
    out = subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" not in out


def test_claude_copy_does_not_source_script_above_repo(tmp_path):
    """11차 결함 4: .claude 사본이 저장소 상위 폴더의 .claude/hooks/find-python.sh 를 source 해 실행했다."""
    proj = tmp_path / "proj"
    proj.mkdir()
    hook = _hook_copy(proj, "claude")
    above = tmp_path / ".claude" / "hooks"
    above.mkdir(parents=True)
    marker = tmp_path / "SOURCED"
    (above / "find-python.sh").write_text('touch "%s"\n' % marker.as_posix(), encoding="utf-8", newline="\n")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    d = {"tool_name": "Bash", "tool_input": {"command": "ls x"}, "error": "Exit code 1"}
    subprocess.run([_bash(), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60)
    assert not marker.exists()


def test_claude_copy_without_own_redact_never_runs_module_above_repo(tmp_path):
    """12차 F1: .claude 사본에 자기 lib/redact.py 가 없으면 ../../../.claude/scripts/lib(= 저장소 상위 폴더)의 모듈을 실행했다."""
    proj = tmp_path / "proj"
    (proj / ".claude" / "hooks").mkdir(parents=True)
    hook = proj / ".claude" / "hooks" / HOOK.name
    shutil.copy2(KIT / ".claude" / "hooks" / HOOK.name, hook)
    above = tmp_path / ".claude" / "scripts" / "lib"
    above.mkdir(parents=True)
    marker = tmp_path / "RAN_ABOVE"
    (above / "redact.py").write_text("open(%r, 'w').close()\ndef mask(s):\n    return 'HIJACK:' + s\n" % str(marker), encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto " + FAKE}, "error": "Exit code 1\n" + FAKE, "tool_use_id": "t12"}
    subprocess.run([_bash(), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60, cwd=str(proj))
    body = (proj / ".claude" / "learning" / "failure-patterns.json").read_text(encoding="utf-8")
    assert not marker.exists() and "HIJACK:" not in body and FAKE not in body and "원문 생략" in body


def test_cwd_stdlib_shadow_module_not_used(tmp_path):
    """12차 F2: 훅의 `python -c` 는 작업 폴더를 모듈 경로 앞에 둬, cwd 의 re.py·json.py 가 가림 모듈의 import 를 가로챘다."""
    hook = _setup(tmp_path)
    cwd = tmp_path / "work"
    cwd.mkdir()
    marker = tmp_path / "SHADOW_RAN"
    for name in ("re.py", "json.py"):
        (cwd / name).write_text("open(%r, 'a').close()\nraise ImportError('shadow')\n" % str(marker), encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto " + FAKE}, "error": "Exit code 1\n" + FAKE, "tool_use_id": "t13"}
    subprocess.run([_bash(), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60, cwd=str(cwd))
    body = (tmp_path / ".claude" / "learning" / "failure-patterns.json").read_text(encoding="utf-8")
    assert not marker.exists() and FAKE not in body and "[MASKED]" in body


def test_silent_exit0_python_first_still_records(tmp_path):
    """12차 F9: 아무것도 안 하고 0 으로 끝나는 python 이 PATH 앞에 있으면 탐침이 통과해 기록이 비었다."""
    import sys
    bash, tools = _tools_dir()
    dud, good = tmp_path / "dud", tmp_path / "good"
    dud.mkdir()
    good.mkdir()
    (dud / "python").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (dud / "python", good / "python"):
        os.chmod(f, 0o755)
    hook = _setup(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join([str(dud), str(good), str(tools)]))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto run"}, "error": "Exit code 1\nduddud", "tool_use_id": "t14"}
    subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60)
    p = tmp_path / ".claude" / "learning" / "failure-patterns.json"
    assert p.exists() and "duddud" in p.read_text(encoding="utf-8")


def test_no_python_uses_tool_input_command_only(tmp_path):
    """12차 F10: python 이 없을 때 입력의 첫 "command"(tool_response 안)를 잡아 거짓 알림."""
    bash, tools = _tools_dir()
    hook = _setup(tmp_path)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    def run(d):
        return subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" not in run({"tool_response": {"command": "codex-auto x"}, "tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert "기록 안 됨" in run({"tool_response": {"command": "ls"}, "tool_name": "Bash", "tool_input": {"command": "codex-auto run"}})


@pytest.mark.parametrize("copy", ["plugins", "claude"])
@pytest.mark.parametrize("ti", [
    {"command": "codex-auto run --json '{\"a\":1}'"},
    {"command": "codex-auto run ${HOME}"},
    {"description": "x {b} y", "command": "codex-auto run"},
    {"opts": {"n": 1}, "command": "gemini-auto run"},
])
def test_no_python_worker_command_with_braces_still_warns(tmp_path, copy, ti):
    """13차 결함 4: python 이 없을 때 tool_input 을 «중괄호 없는 블록» 으로 찾아 { } 가 하나라도 있으면 워커 명령인데도 알림이 없었다."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    d = {"tool_name": "Bash", "tool_input": ti, "tool_response": {"command": "ls"}, "error": "x"}
    out = subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" in out, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_no_python_nested_command_key_not_used(tmp_path, copy):
    """1단계 command 만 본다 — tool_input 안 중첩 객체의 command(워커 이름)로 거짓 알림 X."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    d = {"tool_name": "Bash", "tool_input": {"meta": {"command": "codex-auto x"}, "command": "ls"}, "error": "x"}
    out = subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" not in out, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_fake_python_printing_ok_is_not_chosen(tmp_path, copy):
    """13차 결함 5: 탐침이 고정 글자 «ok» 만 대조해 printf ok 만 하는 가짜 python 을 골라 기록이 사라졌다."""
    import sys
    bash, tools = _tools_dir()
    fake, good = tmp_path / "fake", tmp_path / "good"
    fake.mkdir()
    good.mkdir()
    (fake / "python").write_text("#!/bin/sh\nprintf ok\n", encoding="utf-8", newline="\n")
    (good / "python").write_text('#!/bin/sh\nexec "%s" "$@"\n' % Path(sys.executable).as_posix(), encoding="utf-8", newline="\n")
    for f in (fake / "python", good / "python"):
        os.chmod(f, 0o755)
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join([str(fake), str(good), str(tools)]))
    d = {"tool_name": "Bash", "tool_input": {"command": "codex-auto run"}, "error": "Exit code 1\nfakeok", "tool_use_id": "t15"}
    subprocess.run([str(bash), str(hook)], input=json.dumps(d).encode("utf-8"), capture_output=True, env=env, timeout=60)
    p = tmp_path / ".claude" / "learning" / "failure-patterns.json"
    assert p.exists() and "fakeok" in p.read_text(encoding="utf-8")


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_no_python_large_input_finishes_within_hook_timeout(tmp_path, copy):
    """14차 결함 3: python 이 없을 때 bash 글자 단위 훑기가 입력 길이의 제곱 시간(60KB 33초 > 훅 10초) → 워커 알림 유실."""
    import time
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    d = {"tool_name": "Bash", "tool_input": {"command": "echo " + "가a{" * 20000 + " codex-auto run"}, "tool_response": {"stderr": "x"}}
    t0 = time.monotonic()
    out = subprocess.run([str(bash), str(hook)], input=json.dumps(d, ensure_ascii=False).encode("utf-8"),
                         capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert time.monotonic() - t0 < 5, "python 없는 파서가 너무 느림"
    assert "기록 안 됨" in out, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_no_python_json_escaped_worker_command_warns(tmp_path, copy):
    """14차 결함 9: JSON 이스케이프(\\u0063odex-auto)를 풀지 않아 python 경로(워커 판정)와 판정이 갈렸다."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    raw = '{"tool_name":"Bash","tool_input":{"command":"\\u0063odex-auto run"},"tool_response":{}}'
    out = subprocess.run([str(bash), str(hook)], input=raw.encode("utf-8"), capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "기록 안 됨" in out, out



def _np_run(tmp_path, copy, raw: bytes, timeout=60):
    bash, tools = _tools_dir()
    hook = tmp_path / ("plugins/exec_learning/hooks" if copy == "plugins" else ".claude/hooks") / HOOK.name
    if not hook.exists():
        hook = _hook_copy(tmp_path, copy)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(tools))
    import time
    t0 = time.monotonic()
    out = subprocess.run([str(bash), str(hook)], input=raw, capture_output=True, env=env, timeout=timeout).stdout.decode("utf-8", "replace")
    return out, time.monotonic() - t0


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_no_python_many_escapes_and_big_error_within_budget(tmp_path, copy):
    """15차 결함 1·2: \\u0041×20000 은 41초(이스케이프 수의 제곱) · 오류 본문 5MB 는 16초 → 훅 제한 10초 안 (여유 두고 5초)."""
    raw = ('{"tool_name":"Bash","tool_input":{"command":"codex-auto ' + "\\u0041" * 20000 + '"},"tool_response":{}}').encode()
    out, dt = _np_run(tmp_path, copy, raw)
    assert dt < 5 and "기록 안 됨" in out, (dt, out)
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "codex-auto run"},
                      "error": ("x\" , [ ] { } : " * 400000)}).encode()
    out, dt = _np_run(tmp_path, copy, raw)
    assert dt < 5 and "기록 안 됨" in out, (dt, out)


@pytest.mark.parametrize("copy", ["plugins", "claude"])
@pytest.mark.parametrize("raw,warn", [
    ('{"tool_name":"Bash","tool_input":{"command":"echo \\\\u0063odex-auto"},"tool_response":{}}', False),  # 역슬래시 + u0063 (두 번 풀면 안 됨)
    ('{"tool_name":"Bash","tool_input":{"command":"echo hi","command":"codex-auto run"},"tool_response":{}}', True),  # 같은 키 = 마지막 값
    ('{"tool_name":"Bash","tool_input":{"command":"codex-auto run","command":"echo hi"},"tool_response":{}}', False),
    ('{"tool_name":"Bash","tool_input":{"comm\\u0061nd":"codex-auto run"},"tool_response":{}}', True),  # 키 이스케이프
])
def test_no_python_escape_and_duplicate_key_same_as_json(tmp_path, copy, raw, warn):
    """15차 결함 3: python(json.loads) 경로와 같은 판정."""
    d = json.loads(raw)
    assert (("codex-auto" in d["tool_input"]["command"]) == warn)
    out, _ = _np_run(tmp_path, copy, raw.encode())
    assert ("기록 안 됨" in out) is warn, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_hanging_python_probe_is_time_limited(tmp_path, copy):
    """15차 결함 4: 멈추는 가짜 python 이 PATH 앞에 있으면 탐침이 그만큼 멈췄다 → 후보마다 시간 제한."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "python").write_text("#!/bin/sh\nsleep 20\n", encoding="utf-8")
    os.chmod(fake / "python", 0o755)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(fake) + os.pathsep + str(tools))
    import time
    t0 = time.monotonic()
    out = subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto"}}',
                         capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert time.monotonic() - t0 < 9, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_round18_many_hanging_probes_total_budget(tmp_path, copy):
    """18차 C4: 후보마다 3초 제한만 있으면 멈추는 가짜 3개 이상에서 훅 제한(10초)을 넘었다(10.3초·20.1초) → 탐침 전체 예산."""
    import time
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    dirs = []
    for i in range(3):
        d = tmp_path / ("fake%d" % i)
        d.mkdir()
        for n in ("python", "python3", "py"):
            (d / n).write_text("#!/bin/sh\nsleep 20\n", encoding="utf-8")
            os.chmod(d / n, 0o755)
        dirs.append(str(d))
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join(dirs + [str(tools)]))
    t0 = time.monotonic()
    subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto"}}',
                   capture_output=True, env=env, timeout=90)
    assert time.monotonic() - t0 < 9


# 18차 C1·C2: 키 아무 글자나 \u00XX 로 쓴 키 · \u005c 를 푼 역슬래시가 다음 반복에서 다시 이스케이프로 읽힘 (json.loads 와 같은 판정)
@pytest.mark.parametrize("copy", ["plugins", "claude"])
@pytest.mark.parametrize("raw", [
    '{"tool_name":"Bash","tool_input":{"\\u0063ommand":"codex-auto run"},"tool_response":{}}',
    '{"tool_name":"Bash","tool_input":{"comman\\u0064":"codex-auto run"},"tool_response":{}}',
    '{"tool_name":"Bash","tool_input":{"command":"\\u005cu0063odex-auto"},"tool_response":{}}',
    '{"tool_name":"Bash","tool_input":{"command\\u007f":"codex-auto run"},"tool_response":{}}',
])
def test_round18_key_escapes_and_escaped_backslash_same_as_json(tmp_path, copy, raw):
    d = json.loads(raw)
    warn = "codex-auto" in d["tool_input"].get("command", "")
    out, _ = _np_run(tmp_path, copy, raw.encode())
    assert ("기록 안 됨" in out) is warn, (warn, out)


def _hang_dir(tmp_path, name, names=("python", "python3", "py")):
    d = tmp_path / name
    d.mkdir()
    for n in names:
        (d / n).write_text("#!/bin/sh\nsleep 20\n", encoding="utf-8")
        os.chmod(d / n, 0o755)
    return str(d)


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_round20_probe_and_lock_wait_share_hook_budget(tmp_path, copy):
    """20차 #3: 탐침(멈춘 후보 3초)과 잠금 대기(6초 고정)를 따로 세어 훅 전체가 10초를 넘겼다(10.02초) → 잠금 대기는 남은 시간 안에서."""
    import time
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    hang = _hang_dir(tmp_path, "hang", ("python",))
    lk = tmp_path / ".claude" / "learning"
    lk.mkdir(parents=True, exist_ok=True)
    (lk / "failure-patterns.json.lock").write_text("", encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path),
               PATH=os.pathsep.join([hang, os.path.dirname(sys.executable), str(tools)]))
    t0 = time.monotonic()
    subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto run"},"error":"Exit code 1\\nboom"}',
                   capture_output=True, env=env, timeout=60)
    assert time.monotonic() - t0 < 9.5


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_round20_probe_budget_cut_is_not_reported_as_no_python(tmp_path, copy):
    """20차 #4: 멈춘 후보에 예산을 다 써 뒤의 정상 python 을 못 본 것을 «실행 가능한 python 없음» 으로 알렸다 (사실과 다름)."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    dirs = [_hang_dir(tmp_path, "h0"), _hang_dir(tmp_path, "h1")]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path),
               PATH=os.pathsep.join(dirs + [os.path.dirname(sys.executable), str(tools)]))
    out = subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto run"},"error":"Exit code 1"}',
                         capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "python 확인 시간 초과" in out, out


def _slow_py_dir(tmp_path, name, delay, pyname="python3"):
    """시작이 delay 초 걸리는 진짜 python (21차 반례: 멈춘 후보 다음 느린 python)."""
    d = tmp_path / name
    d.mkdir()
    real = sys.executable.replace("\\", "/")
    (d / pyname).write_text('#!/bin/sh\nsleep %s\nexec "%s" "$@"\n' % (delay, real), encoding="utf-8")
    os.chmod(d / pyname, 0o755)
    return str(d)


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_round21_last_candidate_cut_by_budget_not_reported_as_no_python(tmp_path, copy):
    """21차 #2: 멈춘 후보(3초) 다음 마지막 후보가 시작 2.5초 걸려 남은 예산 2초에 잘리면 «python 없음» 이라 알렸다."""
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    dirs = [_hang_dir(tmp_path, "h0", ("python",)), _slow_py_dir(tmp_path, "slow", 2.5)]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join(dirs + [str(tools)]))
    out = subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto run"},"error":"Exit code 1"}',
                         capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert "python 확인 시간 초과" in out, out


@pytest.mark.parametrize("copy", ["plugins", "claude"])
def test_round21_slow_python_calls_after_probe_stay_in_hook_budget(tmp_path, copy):
    """21차 #1: 탐침 뒤 python 호출 3곳(판정·추출·기록)에 시간 제한이 없어 멈춘 후보 + 시작 1.6초 python 이면 11.9초·12.9초."""
    import time
    bash, tools = _tools_dir()
    hook = _hook_copy(tmp_path, copy)
    dirs = [_hang_dir(tmp_path, "h0", ("python",)), _slow_py_dir(tmp_path, "slow", 1.6)]
    lk = tmp_path / ".claude" / "learning"
    lk.mkdir(parents=True, exist_ok=True)
    (lk / "failure-patterns.json.lock").write_text("", encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=os.pathsep.join(dirs + [str(tools)]))
    t0 = time.monotonic()
    out = subprocess.run([str(bash), str(hook)], input=b'{"tool_name":"Bash","tool_input":{"command":"codex-auto run"},"error":"Exit code 1\\nboom"}',
                         capture_output=True, env=env, timeout=60).stdout.decode("utf-8", "replace")
    assert time.monotonic() - t0 < 9.7, out
    assert "기록됨" not in out, out
