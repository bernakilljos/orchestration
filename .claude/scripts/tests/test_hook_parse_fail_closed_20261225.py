"""보안 훅 «판정 불가 = 차단» (유형 A9~A11·A13 · 2026-12-25 · 근거 .ai-collab/evidence/R375/type_a_b_inventory_20261224.md P8).

결함: block_tricks · block_korean_removal · block_dangerous_bash 가 입력 JSON 해석 실패(또는 dict 아님)면 판정 없이 통과,
scope_lock 은 /scope 가 켜져 있어도 판정 중 예외면 범위 밖 수정 통과 (fail-open).
계약: 판정 불가 = 차단(사유 표시) · 빈 입력 = 도구 호출 아님이라 종전대로 통과 · 정상 입력 판정은 그대로.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks"
for p in (HOOKS / "prompt", HOOKS / "tool"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


class C:
    def __init__(self, raw: str):
        self.raw = raw
        self.raw_bytes = raw.encode("utf-8")


import block_korean_removal  # noqa: E402 — 위 sys.path 뒤 · 12-25 aaa60d14: 이름 리터럴 없는 동적 import 금지(영향도 색인이 참조를 못 찾음)
import block_tricks  # noqa: E402
import scope_lock  # noqa: E402

# 01-01: hooks/ 에도 같은 이름의 옛 파일이 있어, 그 폴더를 먼저 넣는 시험과 한 프로세스에서 돌면 옛 파일이 잡혔다 → 경로로 읽는다
_SPEC = importlib.util.spec_from_file_location("block_dangerous_bash", HOOKS / "tool" / "block_dangerous_bash.py")
block_dangerous_bash = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(block_dangerous_bash)

_MODS = {m.__name__: m for m in (block_tricks, block_korean_removal, block_dangerous_bash, scope_lock)}


def _mod(name):
    return _MODS[name]


def _blocked(res) -> bool:
    if res is None:
        return False
    if getattr(res, "rc", None) == 2:
        return True
    out = getattr(res, "out", None) or getattr(res, "stdout", "") or ""
    try:
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"
    except Exception:  # noqa: BLE001
        return False


EDIT_HOOKS = ("block_tricks", "block_korean_removal")
ALL = EDIT_HOOKS + ("block_dangerous_bash",)
BROKEN = ('{"tool_name": "Edit", "tool_input": {', "[1, 2, 3]", '"just a string"')


@pytest.mark.parametrize("hook", ALL)
@pytest.mark.parametrize("raw", BROKEN)
def test_unparseable_input_is_blocked(hook, raw):
    assert _blocked(_mod(hook).run(C(raw)))


@pytest.mark.parametrize("hook", ALL)
def test_empty_input_still_passes(hook):
    assert _mod(hook).run(C("")) is None


@pytest.mark.parametrize("hook", EDIT_HOOKS)
def test_normal_edit_still_passes(hook):
    raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "a.py", "old_string": "x = 1", "new_string": "x = 2"}})
    assert _mod(hook).run(C(raw)) is None


def test_normal_bash_still_passes():
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": str(ROOT)})
    assert _mod("block_dangerous_bash").run(C(raw)) is None


def test_dangerous_bash_still_denied():
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "r" + "m -r" + "f /"}, "cwd": str(ROOT)})
    assert _blocked(_mod("block_dangerous_bash").run(C(raw)))


def test_scope_lock_check_error_is_blocked(monkeypatch, tmp_path):
    sl = _mod("scope_lock")
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "scope-lock.json").write_text("{", encoding="utf-8")
    monkeypatch.setattr(sl, "_ROOT", tmp_path)

    def boom(_fp):
        raise ValueError("상태 손상")
    monkeypatch.setattr(sl, "_check", boom)
    raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / "x.py")}})
    assert _blocked(sl.run(C(raw)))


def test_scope_lock_without_state_still_passes(monkeypatch, tmp_path):
    sl = _mod("scope_lock")
    monkeypatch.setattr(sl, "_ROOT", tmp_path)
    raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / "x.py")}})
    assert sl.run(C(raw)) is None


NO_TOOL = ('{"tool_input": {"command": "echo x"}}', '{"tool_name": null}', '{"tool_name": ["Bash"]}', "[" * 20000)


def _registered(tmp, raw: str) -> int:
    """settings.json 에 등록된 경로 그대로 (바깥 막 → 디스패처) · 기록은 임시 폴더로."""
    (tmp / ".claude" / "state").mkdir(parents=True)
    return subprocess.run([sys.executable, "-X", "utf8", str(HOOKS / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"],
                          input=raw.encode("utf-8"), cwd=str(tmp), capture_output=True, timeout=120, check=False,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp)}).returncode


@pytest.mark.parametrize("raw", BROKEN + NO_TOOL, ids=range(len(BROKEN + NO_TOOL)))
def test_unparseable_input_is_blocked_on_registered_path(tmp_path, raw):
    """개별 훅은 막아도 디스패처가 도구 이름을 몰라 훅을 하나도 부르지 않고 통과시켰다 (2027-01-01 재현 rc 0)."""
    assert _registered(tmp_path, raw) == 2


@pytest.mark.parametrize("raw", ["", '{"tool_name": "Bash", "tool_input": {"command": "git status"}}'], ids=["빈 입력", "정상 명령"])
def test_valid_input_still_passes_on_registered_path(tmp_path, raw):
    assert _registered(tmp_path, raw) == 0
    # 실행 기록은 훅 파일 위치가 아니라 프로젝트(CLAUDE_PROJECT_DIR)에 남는다 — 시험 입력이 키트의 운영 기록에 섞이던 것
    logs = tmp_path / ".claude" / "logs"
    assert [n for n in ("tool-dispatch.log", "hook-resource.jsonl") if not (logs / n).is_file()] == []
