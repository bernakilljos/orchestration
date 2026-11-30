"""R375 41차 추가 지시(속도/CPU) — propagate-rule-change 를 bash 위임에서 프로세스 안 검색으로 옮긴 것의 계약 시험.

실측 근거(2026-11-30): guide.txt·CLAUDE.md 편집 1회 post 전체 중앙값 1.1~2.1초 → 0.25~0.52초 (교대 2회·각 7표본).
격리: 프로젝트·HOME 모두 tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"


def _load():
    sys.path.insert(0, str(HOOKS / "prompt"))
    spec = importlib.util.spec_from_file_location("prc_inproc", HOOKS / "tool" / "propagate_rule_change.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    import _common
    return m, _common


@pytest.fixture
def proj(tmp_path, monkeypatch):
    p = tmp_path / "프로젝트 폴더"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "rules").mkdir(parents=True)
    (p / "setup" / "templates" / "deep").mkdir(parents=True)
    (p / "CLAUDE.md").write_text("참조: foo 규칙\n", encoding="utf-8")
    (p / "guide.txt").write_text("guide.txt 자기 이름 · foo 언급\n", encoding="utf-8")
    (p / ".claude" / "rules" / "foo.md").write_text("# foo 본문\n", encoding="utf-8")
    (p / ".claude" / "rules" / "bar.md").write_text("[[foo]] 참조\n", encoding="utf-8")
    (p / ".claude" / "rules" / "baz.md").write_text("무관\n", encoding="utf-8")
    (p / "setup" / "templates" / "deep" / "t.txt").write_text("foo 배포\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(p))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("TOOL_INPUT", raising=False)
    return p


def _ctx(common, file_path):
    raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(file_path)}})
    return common.Ctx(raw)


def test_rule_edit_windows_path_is_handled_in_process_and_excludes_self(proj):
    m, common = _load()
    r = m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md"))
    assert isinstance(r, common.Result), "bash 위임(Spawn) 없이 프로세스 안에서 판정"
    ctx = json.loads(r.out)["hookSpecificOutput"]["additionalContext"]
    assert "[foo]" in ctx and "CLAUDE.md" in ctx and "bar.md" in ctx and "setup/templates/" in ctx
    assert "foo.md" not in ctx.split("참조:", 1)[1].split("※")[0]          # 편집한 파일 자신 제외
    assert "baz.md" not in ctx
    log = (proj / ".claude" / "logs" / "propagate.log").read_text(encoding="utf-8")
    assert "matches=" in log


def test_guide_edit_does_not_list_itself(proj):
    m, common = _load()
    r = m.run(_ctx(common, proj / "guide.txt"))
    assert r is None or "  - guide.txt" not in json.loads(r.out)["hookSpecificOutput"]["additionalContext"]


def test_non_target_file_passes_without_work(proj):
    m, common = _load()
    assert m.run(_ctx(common, proj / "src.py")) is None
    assert not (proj / ".claude" / "logs" / "propagate.log").exists()


def test_no_plugins_guard(proj):
    m, common = _load()
    os.rmdir(proj / "plugins")
    assert m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md")) is None


def test_same_references_as_original_bash_script(proj):
    """원본 스크립트(보존)와 같은 위치를 찾는다 — 차이는 의도한 자기 제외뿐 (원본은 POSIX 경로일 때만 룰 글롭에 맞음)."""
    import shutil
    if not shutil.which("bash"):
        pytest.skip("bash 없음")
    m, common = _load()
    fp = (proj / ".claude" / "rules" / "foo.md").as_posix()
    new = json.loads(m.run(_ctx(common, fp)).out)["hookSpecificOutput"]["additionalContext"]
    inp = json.dumps({"tool_input": {"file_path": fp}})
    old = subprocess.run(["bash", str(HOOKS / "propagate-rule-change.sh")], input=inp, capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ}, timeout=60).stdout
    assert old.strip(), "원본 스크립트가 후보를 냈어야 함"
    for key in ("CLAUDE.md", "bar.md", "setup/templates/"):
        assert key in old and key in new
