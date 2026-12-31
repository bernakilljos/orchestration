"""R375 7d710b12 (12-21 실측) — 계약 시험 기록 경로 보완 (test_contract_tests_guard 의 fixture 그대로 · 그 파일 시험 수 계약 6건 유지)."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SID = "s-ct"


def _load(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture()
def proj(tmp_path):
    t = tmp_path / ".claude" / "scripts" / "tests"
    t.mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "widget_core.py").write_text("x = 1\n", encoding="utf-8")
    (t / "test_widget.py").write_text("import widget_core\n", encoding="utf-8")
    (t / "test_other.py").write_text("pass\n", encoding="utf-8")
    return tmp_path


def test_untracked_new_test_file_from_git_diff_is_not_existing_contract(proj):
    """R375 7d710b12 (12-21 실측): 다른 시험이 실제 tests 폴더에 잠깐 만든 추적 안 된 시험 파일(test_t00_runtime_<uuid>.py)이
    git diff 대조로 «고친 파일 · 자기 자신이 계약 시험» 으로 잡혀 Stop 을 막았다 → 훅 기록 없는 새 시험 파일 = 기존 계약 아님.
    추적 중인 코드 수정은 종전대로 잡고, 이 세션이 훅으로 기록한 새 시험은 종전대로 요구."""
    import subprocess
    import time as _t
    ct = _load("ct7", ".claude/scripts/lib/contract_tests.py")
    g = lambda *a: subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True)
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    g("add", "-A"); g("commit", "-qm", "init")
    ct.touch_session(proj, SID)
    _t.sleep(0.05)
    tmp_test = proj / ".claude/scripts/tests/test_t00_runtime_abc.py"
    tmp_test.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    assert ct.pending(proj, SID) == {}                                       # 남이 만든 새 시험 = 기존 계약 아님
    (proj / ".claude/scripts/widget_core.py").write_text("x = 3\n", encoding="utf-8")
    assert ct.pending(proj, SID) == {".claude/scripts/widget_core.py": [".claude/scripts/tests/test_widget.py"]}   # 추적 코드 = 종전
    ct.record_edit(proj, SID, str(tmp_test))
    assert ".claude/scripts/tests/test_t00_runtime_abc.py" in ct.pending(proj, SID)   # 이 세션이 쓴 새 시험 = 종전대로 요구


def test_cd_prefix_relative_targets_are_resolved(proj):
    """R375 7d710b12 (12-21 실측): `cd <저장소>/.claude/scripts; pytest tests/test_x.py` 의 상대 경로가 계약 시험과 연결 안 되던 것."""
    ct = _load("ct8", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    root = proj.resolve().as_posix()
    ct.record_bash(proj, SID, f"cd {root}/.claude/scripts; python -m pytest tests/test_widget.py", "== 2 passed in 1.0s ==")
    assert ct.pending(proj, SID) == {}
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    ct.record_bash(proj, SID, "cd /elsewhere/x; python -m pytest tests/test_widget.py", "== 2 passed in 1.0s ==")
    assert ct.pending(proj, SID)                                    # 저장소 밖 cd = 연결 안 함 (허위 해소 X)


def test_hook_reads_background_output_path_field(proj, tmp_path, monkeypatch):
    """R375 7d710b12 (12-21 실측 · Claude Code 2.1.348): 백그라운드 Bash 응답은 stdout 이 비고 출력 파일을 backgroundOutputPath 로만 준다.
    기록 훅이 stdout·stderr·output 만 읽어 백그라운드 시험이 결과 파일과 연결된 적이 없었다 (실행 중 인정·나중 결과 판정 둘 다 불가)."""
    import sys
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    hook = _load("ct_rec_hook", ".claude/hooks/tool/contract_tests_record.py")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    ct = _load("ct9", ".claude/scripts/lib/contract_tests.py")
    hook._MOD = ct
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    out = tmp_path / "bg9.output"
    out.write_text("", encoding="utf-8")

    class Ctx:
        payload = {"session_id": SID, "tool_name": "Bash",
                   "tool_input": {"command": "python -m pytest .claude/scripts/tests/test_widget.py"},
                   "tool_response": {"stdout": "", "stderr": "", "backgroundTaskId": "x9", "backgroundOutputPath": str(out)}}

        def field(self, *names):
            return next((self.payload.get(n) for n in names if self.payload.get(n)), "")

    hook.run(Ctx())
    p = ct.pending(proj, SID)
    assert p and ct.running(proj, SID, p)                           # 실행 중으로 연결
    out.write_text("== 3 passed in 1.0s ==\n[exited with code 0]\n", encoding="utf-8")
    assert ct.pending(proj, SID) == {}                              # 결과 파일 통과 = 해소


def test_running_isolated_gate_with_same_content_counts_as_in_flight(proj):
    """R375 7d710b12 (12-21): 격리 회귀 게이트가 도는 동안(36분) 그 게이트가 담은 «지금과 같은 내용» 의 계약 시험을 미실행으로 보고
    같은 시험 재실행을 요구하던 것 → 실행 중 인정 (통과 아님). 내용이 다르거나 결과가 이미 났거나 주인이 죽었으면 인정 안 함."""
    import os
    import subprocess
    import time as _t
    pytest.importorskip("psutil")
    ct = _load("ct9", ".claude/scripts/lib/contract_tests.py")
    g = lambda *a: subprocess.run(["git", "-C", str(proj), *a], capture_output=True, text=True).stdout.strip()
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    g("add", "-A"); g("commit", "-qm", "init")
    core = proj / ".claude/scripts/widget_core.py"
    ct.record_edit(proj, SID, str(core))
    core.write_text("x = 2\n", encoding="utf-8")
    g("add", "-A")
    tree = g("write-tree")
    st = proj / ".claude/state"
    st.mkdir(parents=True, exist_ok=True)
    run_f = st / "gate-isolated.running.json"
    started = int(_t.time()) - 1
    run_f.write_text(json.dumps({"tree": tree, "pid": os.getpid(), "started": started}), encoding="utf-8")
    p = ct.pending(proj, SID)
    want = {".claude/scripts/widget_core.py": [".claude/scripts/tests/test_widget.py"]}
    assert p == want
    assert ct.running(proj, SID, p) == want                                   # 같은 내용을 담은 게이트 진행 중
    core.write_text("x = 3\n", encoding="utf-8")                              # 게이트 뒤에 또 고침 = 다른 내용
    assert ct.running(proj, SID, ct.pending(proj, SID)) == {}
    core.write_text("x = 2\n", encoding="utf-8")
    res = st / f"regression-gate.{tree[:12]}.json"
    res.write_text("{}", encoding="utf-8")                                    # 결과가 이미 남 = 결과 판정으로
    assert ct.running(proj, SID, p) == {}
    os.utime(res, (started - 100, started - 100))                             # 이전 실행의 결과 파일 = 진행 중
    assert ct.running(proj, SID, p) == want
    run_f.write_text(json.dumps({"tree": tree, "pid": 999999, "started": started}), encoding="utf-8")
    assert ct.running(proj, SID, p) == {}                                     # 주인 없음 = 실행 중 아님


@pytest.mark.parametrize("cmd", ["python -m pytest .claude/scripts/tests/test_widget.py",
                                 'Set-Location "{root}\\.claude\\scripts"; python -m pytest tests\\test_widget.py',
                                 'Set-Location "{root}\\.claude\\scripts"\npython -m pytest tests/test_widget.py',
                                 "Set-Location -LiteralPath '{root}\\.claude\\scripts'; python -m pytest tests/test_widget.py"])
def test_powershell_run_is_recorded(proj, monkeypatch, cmd):
    """01-01: 등록 표와 훅이 Bash 만 봐서 PowerShell 도구로 통과한 시험이 Stop 에서 «미실행» 으로 다시 요구됐다."""
    import re
    monkeypatch.syspath_prepend(str(ROOT / ".claude" / "hooks" / "prompt"))
    row = re.search(r'\("contract-tests-record", "contract_tests_record", "([^"]+)"', (ROOT / ".claude/hooks/tool-dispatch.py").read_text(encoding="utf-8"))
    assert re.fullmatch(row[1], "PowerShell")
    hook = _load("ct_rec_hook_ps", ".claude/hooks/tool/contract_tests_record.py")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    ct = hook._MOD = _load("ct_ps", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    assert ct.pending(proj, SID)

    class Ctx:
        payload = {"session_id": SID, "tool_name": "PowerShell",
                   "tool_input": {"command": cmd.replace("{root}", str(proj.resolve()))},
                   "tool_response": {"stdout": "== 3 passed in 1.0s ==", "stderr": ""}}

        def field(self, *names):
            return next((self.payload.get(n) for n in names if self.payload.get(n)), "")

    hook.run(Ctx())
    assert ct.pending(proj, SID) == {}


@pytest.mark.parametrize("cd", ["cd {d}; ", "cd {d};\n", "cd {d}&&\n", "cd {d} &&\n", "cd {d}\n", "cd {d};\r\n", 'cd "{d}"\n',
                                "sl {d}; ", "Push-Location {d}\n", "Set-Location -Path {d};\r\n"])
def test_folder_change_forms_are_resolved(proj, cd):
    """01-01: 줄바꿈을 받게 하면서 «cd x;<줄바꿈>» 의 «;» 가 폴더 이름에 붙었다."""
    ct = _load("ct_cd", ".claude/scripts/lib/contract_tests.py")
    ct.record_edit(proj, SID, str(proj / ".claude/scripts/widget_core.py"))
    ct.record_bash(proj, SID, cd.replace("{d}", ".claude/scripts") + "python -m pytest tests/test_widget.py", "== 2 passed in 1.0s ==")
    assert ct.pending(proj, SID) == {}
