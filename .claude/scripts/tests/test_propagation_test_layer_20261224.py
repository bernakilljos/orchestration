"""2026-12-24 — 전파 시 시험 층 분리: 키트 시험(.claude/scripts/tests · plugins/*/tests · .claude/scripts/pytest.ini) 은 대상으로 가지 않고,
이미 복사된 옛 kit 사본은 정리되며(대상이 고친 것은 보존), 대상 회귀 게이트의 시험 범위는 .claude/·plugins/ 를 제외한다.
격리: kit·대상 모두 tmp_path (비Git 배포 = KIT_MERGE_WORKTREE). 역검증: PROP_MERGE_PATH · PROP_IV_PATH 로 옛 판을 불러 같은 시험을 돌린다."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

_S = Path(__file__).resolve().parents[1]
_MERGE = Path(os.environ.get("PROP_MERGE_PATH") or _S / "merge-to-target.py")
_IV = Path(os.environ.get("PROP_IV_PATH") or _S / "lib" / "independent_verifier.py")
_REAL_KIT = _S.parents[1]


def _load(path, name):
    if str(_IV.parent) not in sys.path:
        sys.path.insert(0, str(_IV.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


KIT_FILES = {
    ".claude/settings.json": json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": 'python "$CLAUDE_PROJECT_DIR/.claude/hooks/pre-dispatch-guard.py" a pre'}]}]}}),
    ".claude/hooks/pre-dispatch-guard.py": "import sys\nsys.stdin.read()\n",
    ".claude/scripts/statusline_context.py": "import sys\nsys.stdin.read()\nprint('status')\n",
    ".claude/scripts/tool.py": "print('tool')\n",
    ".claude/scripts/pytest.ini": "[pytest]\ntestpaths = tests\n",
    ".claude/scripts/tests/conftest.py": "collect_ignore = []\n",
    ".claude/scripts/tests/test_kit_a.py": "def test_a():\n    assert True\n",
    "plugins/p/tests/test_p.py": "def test_p():\n    assert True\n",
    "plugins/p/skills/s.md": "skill\n",
    "setup/templates/target-tests/pytest.ini": "[pytest]\ntestpaths = tests\n",
    "setup/templates/target-tests/tests/test_example.py": "def test_example():\n    assert True\n",
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load(_MERGE, "merge_to_target_layer")
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    for rel, txt in KIT_FILES.items():
        (kit / rel).parent.mkdir(parents=True, exist_ok=True)
        (kit / rel).write_text(txt, encoding="utf-8")
    tgt.mkdir()
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/hooks", ".claude/scripts", "plugins"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)
    monkeypatch.setattr(m, "_propagation_ledger", lambda *a, **k: True)
    monkeypatch.setattr(m, "_reabsorb_candidates", lambda *a, **k: None)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), *extra])
        return m.main()
    return m, kit, tgt, run


def _files(root: Path):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                  and "backups" not in p.parts and "state" not in p.parts)


def test_new_empty_target_gets_no_kit_tests_and_gate_collects_zero(env):
    """(a) 새 빈 대상: 키트 시험 0개 전파 · 대상 게이트 시험 범위에 키트 시험 0개."""
    m, kit, tgt, run = env
    run("--apply")
    got = _files(tgt)
    assert ".claude/scripts/tool.py" in got                       # 일반 스크립트는 전파됨
    assert not [f for f in got if _is_kit_test(f)], got
    iv = _load(_IV, "iv_layer")
    dirs = iv._configured_test_dirs(tgt, got)
    assert not [d for d in dirs if d.startswith((".claude", "plugins"))], dirs
    # 시험 틀(대상 tests/) 만 범위에 들어간다
    assert dirs == ["tests"], dirs


def _is_kit_test(f):
    return f.startswith(".claude/scripts/tests/") or f == ".claude/scripts/pytest.ini" or (f.startswith("plugins/") and "/tests/" in f)


def test_gate_scope_of_target_without_config_is_empty_even_with_kit_copies(env):
    """(a 보강) 대상에 pytest 설정이 없고 옛 키트 시험 사본이 있어도 키트 시험은 범위에 안 든다 — 대상 자신의 시험만(기존 계약) ·
    대상 시험이 하나도 없으면 빈 목록 = «시험 없음»."""
    m, kit, tgt, run = env
    iv = _load(_IV, "iv_layer2")
    copies = [".claude/scripts/tests/test_kit_a.py", ".claude/scripts/pytest.ini", "plugins/p/tests/test_p.py"]
    assert iv._configured_test_dirs(tgt, copies + ["src/test_own.py"]) == ["src"]
    assert iv._configured_test_dirs(tgt, copies) == []


def test_other_pytest_config_is_respected(env):
    """대상의 pyproject [tool.pytest.ini_options] testpaths 는 그대로 쓴다."""
    m, kit, tgt, run = env
    (tgt / "spec").mkdir()
    (tgt / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["spec"]\n', encoding="utf-8")
    iv = _load(_IV, "iv_layer3")
    assert iv._configured_test_dirs(tgt, ["spec/test_x.py", ".claude/scripts/tests/test_kit_a.py"]) == ["spec"]


def test_stale_kit_test_copies_removed_and_custom_kept(env, capsys):
    """(b) 옛 kit 사본(= 이 도구가 쓴 판) 은 정리 · 대상이 고친 시험은 보존 · --dry 에서는 목록만."""
    m, kit, tgt, run = env
    for rel in (".claude/scripts/tests/test_kit_a.py", ".claude/scripts/pytest.ini", "plugins/p/tests/test_p.py",
                ".claude/scripts/tests/conftest.py"):
        (tgt / rel).parent.mkdir(parents=True, exist_ok=True)
        (tgt / rel).write_bytes((kit / rel).read_bytes())
    custom = ".claude/scripts/tests/test_kit_b.py"
    (kit / custom).write_text("def test_b():\n    assert True\n", encoding="utf-8")
    (tgt / custom).write_text("def test_b():\n    assert 2 == 2   # 대상이 고침\n", encoding="utf-8")
    man = {r: m.md5(m.norm((tgt / r).read_bytes())) for r in (".claude/scripts/tests/test_kit_a.py", ".claude/scripts/pytest.ini",
                                                              "plugins/p/tests/test_p.py", ".claude/scripts/tests/conftest.py")}
    (tgt / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text(json.dumps(man), encoding="utf-8")
    run()                                                      # 미리보기
    out = capsys.readouterr().out
    assert (tgt / ".claude/scripts/tests/test_kit_a.py").exists() and "삭제 예정" in out
    run("--apply")
    out = capsys.readouterr().out
    for rel in man:
        assert not (tgt / rel).exists(), rel
    assert (tgt / custom).read_text(encoding="utf-8").endswith("# 대상이 고침\n")
    assert "보존" in out and custom in out
    bk = list((tgt / ".claude" / "backups").glob("kit-merge-*/.claude/scripts/tests/test_kit_a.py"))
    assert bk, "삭제 전 백업이 있어야 함"


def test_smoke_runs_fast_and_is_recorded(env):
    """(c) 스모크 10초 이내 · 대상 .claude/state/propagation-smoke.jsonl 한 줄 append."""
    m, kit, tgt, run = env
    run("--apply")
    rows = [json.loads(x) for x in (tgt / ".claude/state/propagation-smoke.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1 and rows[0]["sec"] < 10
    assert set(rows[0]["checks"]) == {"statusline", "pretooluse", "wiring"}
    assert rows[0]["ok"] is True, rows[0]
    run("--apply")
    assert len((tgt / ".claude/state/propagation-smoke.jsonl").read_text(encoding="utf-8").splitlines()) <= 2


def test_smoke_detects_missing_hook_file(env):
    """배선 검사: settings 가 가리키는 훅 파일이 대상에 없으면 실패로 기록."""
    m, kit, tgt, run = env
    run("--apply")
    (tgt / ".claude/hooks/pre-dispatch-guard.py").unlink()
    res = m._target_smoke(tgt, False)
    assert res["checks"]["wiring"]["ok"] is False and res["ok"] is False


def test_template_copied_only_when_no_config_and_never_overwrites(env):
    """(d) 대상에 pytest 설정이 있으면(또는 tests/ 가 있으면) 템플릿을 넣지 않고 기존 파일을 덮지 않는다."""
    m, kit, tgt, run = env
    (tgt / "pytest.ini").write_text("[pytest]\ntestpaths = mine\n", encoding="utf-8")
    run("--apply")
    assert (tgt / "pytest.ini").read_text(encoding="utf-8") == "[pytest]\ntestpaths = mine\n"
    assert not (tgt / "tests").exists()
    tgt2 = tgt.parent / "tgt2"
    (tgt2 / "tests").mkdir(parents=True)
    (tgt2 / "tests" / "test_mine.py").write_text("x = 1\n", encoding="utf-8")
    m._target_test_template(tgt2, True, [], writer=None)
    assert not (tgt2 / "pytest.ini").exists() and not (tgt2 / "tests" / "test_example.py").exists()


def test_kit_repo_scope_unchanged():
    """(e) 키트 저장소 자체의 시험 범위는 그대로 (.claude/scripts 의 testpaths = tests)."""
    iv = _load(_IV, "iv_layer_kit")
    dirs = iv._configured_test_dirs(_REAL_KIT, [".claude/scripts/pytest.ini", ".claude/scripts/tests/test_x.py"])
    assert dirs == [".claude/scripts/tests"], dirs


def test_is_kit_test_rel_paths():
    m = _load(_MERGE, "merge_to_target_rel")
    f = m._is_kit_test_rel
    assert f(".claude/scripts/tests/test_a.py") and f(".claude/scripts/tests/conftest.py") and f(".claude/scripts/pytest.ini")
    assert f("plugins/x/tests/test_a.py") and f("plugins/x/y/tests/z.py")
    assert not f(".claude/scripts/tool.py") and not f("plugins/x/skills/s.md") and not f(".claude/scripts/lib/tests_helper.py")
