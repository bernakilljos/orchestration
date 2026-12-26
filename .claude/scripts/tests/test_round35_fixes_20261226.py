"""설계 검증 35차 #2·#7·#8·#9·#10·#11·#17 반례.
환경 변수로 옛 판 지정 (역검증): TS_PATH(target_scope) · BVW_HOOK(창 예방 훅) · PROP_MERGE_PATH(merge-to-target) · UPAP_PATH(자동 계획 훅)."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
PROMPT = ROOT / ".claude" / "hooks" / "prompt"
sys.path[:0] = [str(LIB), str(PROMPT), str(ROOT / ".claude" / "hooks")]


def _load(env, default, name):
    spec = importlib.util.spec_from_file_location(name, os.environ.get(env) or default)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ts = _load("TS_PATH", LIB / "target_scope.py", "ts_r35")


def _target(tmp: Path, man=None) -> Path:
    (tmp / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (tmp / ".claude" / "state" / "kit-merge-manifest.json").write_text(json.dumps(man or {}), encoding="utf-8")
    return tmp


# ── #2 키트 훅 등록에 if·async 를 더해 끄는 것도 거부 ──
@pytest.mark.parametrize("extra", [{"if": "Bash(zzzz *)"}, {"async": True}])
def test_hook_entry_extra_field_denied(tmp_path, extra):
    t = _target(tmp_path, {".claude/hooks/tool-dispatch.py": "x"})
    cmd = 'python "$CLAUDE_PROJECT_DIR/.claude/hooks/tool-dispatch.py" pre'
    base = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": cmd}]}]}}
    (t / ".claude" / "settings.json").write_text(json.dumps(base), encoding="utf-8")
    new = json.loads(json.dumps(base))
    new["hooks"]["PreToolUse"][0]["hooks"][0].update(extra)
    assert ts._settings_verdict(t, ".claude/settings.json", json.dumps(new))[0] == "deny"


# ── #10 표지: 낱말 경계 · «결함 찾기» ──
@pytest.mark.parametrize("prompt", ["10분마다 결함 찾기 반복 · 원장 기록", "[10분 주기 R375 협업 점검] fetch"])
def test_loop_markers_blocked(tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) != ""


@pytest.mark.parametrize("prompt", ["주문 R3750 부품 재고 점검", "toolkit 전수 점검", "kitchen 메뉴 설계검증"])
def test_loop_markers_no_substring_false_positive(tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) == ""


# ── #7 창 예방: timeout·nice·env 경로·then 뒤 셸 heredoc 본문은 계속 검사 ──
BVW = os.environ.get("BVW_HOOK") or str(ROOT / ".claude" / "hooks" / "tool" / "block_visible_windows.py")


def _bvw_rc(cmd: str, cwd: Path) -> int:
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}, ensure_ascii=False)
    r = subprocess.run([sys.executable, "-X", "utf8", BVW], input=raw, capture_output=True, text=True, encoding="utf-8",
                       cwd=str(cwd), env={**os.environ, "CLAUDE_PROJECT_DIR": str(cwd), "PYTHONPATH": str(PROMPT)})
    return r.returncode


@pytest.mark.parametrize("head", ["timeout 5 bash", "nice bash", "/usr/bin/env bash", "if true; then bash"])
def test_shell_heredoc_after_prefix_still_blocked(tmp_path, head):
    (tmp_path / "w.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    assert _bvw_rc(head + " <<'EOF'\n./w.bat\nEOF", tmp_path) == 2


# ── #8·#9 kit-merge-removed: 재추가 경로는 빠지고 --only 도 기록 ──
MERGE = os.environ.get("PROP_MERGE_PATH") or str(ROOT / ".claude" / "scripts" / "merge-to-target.py")


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load("PROP_MERGE_PATH", ROOT / ".claude" / "scripts" / "merge-to-target.py", "mtt_r35")
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    for rel, txt in {".claude/rules/common.md": "# c\n", ".claude/rules/gone.md": "# g\n", ".claude/scripts/x.py": "x\n"}.items():
        (kit / rel).parent.mkdir(parents=True, exist_ok=True)
        (kit / rel).write_text(txt, encoding="utf-8")
    tgt.mkdir()
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/rules", ".claude/scripts"])
    for name, val in (("three_way", lambda rel, db: None), ("_record_apply", lambda *a, **k: None),
                      ("_retired_names", lambda: set()), ("kit_newer", lambda rel, target: False),
                      ("_propagation_ledger", lambda *a, **k: True), ("_reabsorb_candidates", lambda *a, **k: None)):
        monkeypatch.setattr(m, name, val, raising=False)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), *extra])
        return m.main()
    return m, kit, tgt, run


def _removed(tgt):
    p = tgt / ".claude" / "state" / "kit-merge-removed.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def test_readded_rule_dropped_from_removed(env):
    m, kit, tgt, run = env
    run("--apply")
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply")
    assert ".claude/rules/gone.md" in _removed(tgt)
    (kit / ".claude/rules/gone.md").write_text("# g2\n", encoding="utf-8")
    run("--apply")
    assert ".claude/rules/gone.md" not in _removed(tgt)


def test_only_path_records_removed(env):
    m, kit, tgt, run = env
    run("--apply")
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply", "--only", ".claude/rules/gone.md")
    assert not (tgt / ".claude/rules/gone.md").exists()
    assert ".claude/rules/gone.md" in (_removed(tgt) or [])


def test_round38_kit_only_rule_stays_in_removed(env):
    """38차 D9: 키트 전용 규칙(scope: kit)은 키트에 계속 있어도 대상에는 안 깔린다 → 다음 전파에서 삭제 기록이 지워지면 안 된다."""
    m, kit, tgt, run = env
    (kit / ".claude/rules/foo-kit.md").write_text("# 공통이던 규칙\n", encoding="utf-8")
    run("--apply")                                   # 공통 규칙으로 한 번 깔림
    (kit / ".claude/rules/foo-kit.md").write_text("---\nscope: kit\n---\n# k\n", encoding="utf-8")
    run("--apply")                                   # 키트 전용으로 바뀌어 대상 사본 삭제 + 기록
    assert not (tgt / ".claude/rules/foo-kit.md").exists()
    assert ".claude/rules/foo-kit.md" in (_removed(tgt) or [])
    run("--apply")
    assert ".claude/rules/foo-kit.md" in (_removed(tgt) or [])


def test_round39_removed_written_before_manifest(env, monkeypatch):
    """39차 #10: 전파 기록(manifest)을 쓴 뒤 삭제 기록 전에 끊기면 삭제 기록이 영구히 빠졌다 → 삭제 기록이 먼저."""
    m, kit, tgt, run = env
    run("--apply")
    (kit / ".claude/rules/gone.md").unlink()

    def boom(*a, **k):
        raise KeyboardInterrupt("강제 종료 모사")
    monkeypatch.setattr(m, "_write_retired", boom)
    with pytest.raises(KeyboardInterrupt):
        run("--apply")
    assert ".claude/rules/gone.md" in (_removed(tgt) or [])


def test_round39_broken_removed_kept_and_tmp_cleaned(env, tmp_path, monkeypatch):
    """39차 #11·#12: 깨진 기록은 .broken 으로 보존 · 교체 실패 때 .tmp 를 남기지 않는다."""
    m, kit, tgt, run = env
    st = tgt / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "kit-merge-removed.json").write_text("[\".claude/rules/old.md\", 깨짐", encoding="utf-8")
    m._write_removed(tgt, {".claude/rules/a.md"})
    assert (st / "kit-merge-removed.json.broken").read_text(encoding="utf-8").startswith("[")
    assert _removed(tgt) == [".claude/rules/a.md"]

    def fail(*a, **k):
        raise OSError("교체 실패 모사")
    monkeypatch.setattr(m.os, "replace", fail)
    m._write_removed(tgt, {".claude/rules/b.md"})
    assert not (st / "kit-merge-removed.json.tmp").exists()


# ── #11·#17 자동 계획 훅 ──
upap = _load("UPAP_PATH", PROMPT / "user_prompt_auto_planner.py", "upap_r35")


def test_spawn_reclaims_future_mtime_lock(tmp_path, monkeypatch):
    root = tmp_path
    (root / ".claude" / "scripts").mkdir(parents=True)
    (root / ".claude" / "scripts" / "rag-recall.py").write_text("", encoding="utf-8")
    lock = root / ".claude" / "state" / "rag-running"
    lock.parent.mkdir(parents=True)
    lock.write_text("future", encoding="utf-8")
    t = time.time() + 10 * 365 * 86400
    os.utime(lock, (t, t))
    monkeypatch.delenv("PROMPT_DISPATCH_NO_SPAWN", raising=False)
    spawned = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: spawned.append(1))
    upap._spawn_rag(root, "q")
    assert spawned == [1]


def test_target_template_has_no_dangling_direction_rule(tmp_path):
    tpl = upap._template_for(_target(tmp_path))
    assert "[대상 확정 REQUIRED" not in tpl and "대상 확정 없이 실행 착수" not in tpl
