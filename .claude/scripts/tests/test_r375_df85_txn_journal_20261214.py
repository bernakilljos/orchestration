"""R375 df8554c9 (12-14 독립 판정 partial) — 전파 되돌리기 원장 영속화 · 외부 변경 보존 · 강제 종료 복구.

판정 원문: «_TXN은 메모리뿐이고 _txn_rollback은 실행 중 외부 변경/부모 신원 재확인 없이 unlink/replace함. 실제 강제 종료 중간 쓰기 및
외부 수정 경합 반례, 기존 안전 경로/영속 복구 계약 재사용.»

격리: 가짜 kit·대상 모두 tmp_path (기존 test_r375_parallel_propagation 픽스처 재사용) · 강제 종료 = 자식 프로세스의 os._exit
(finally·예외 처리 미실행 = 실제 종료와 같은 조건)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_propagation_20261214 import _commit, _run, _targets, _tree, kit  # noqa: E402,F401

CHILD = r'''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("m2t_kill", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
real, n, AT = m._write_atomic, {"c": 0}, int(sys.argv[3])
def dying(*a, **kw):
    n["c"] += 1
    if n["c"] == AT:
        os._exit(9)                      # 강제 종료 — finally·되돌리기 실행 안 됨
    return real(*a, **kw)
m._write_atomic = dying
sys.argv = ["merge-to-target.py", sys.argv[2], "--apply"]
sys.exit(m.main())
'''


def _no_txn(tree: dict) -> dict:
    return {k: v for k, v in tree.items() if "kit-merge-txn" not in k}


def _kill_mid_apply(m, k, t, tmp_path, monkeypatch, at=3):
    script = tmp_path / "child_kill.py"
    script.write_text(CHILD, encoding="utf-8")
    env = dict(os.environ)
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), str(at)],
                       capture_output=True, env=env, timeout=120)
    assert r.returncode == 9, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]


def _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch):
    m, k, a = kit
    b = _commit(k, {".claude/rules/r1.md": "규칙 v2\n", ".claude/hooks/h.sh": "echo v2\n", "plugins/p/x.md": "플러그인 v2\n",
                    ".claude/rules/r2.md": "새 규칙\n"}, "B")
    (t,) = _targets(tmp_path, ["python"])
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", a)
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    (t / "own.txt").write_text("대상 고유\n", encoding="utf-8")
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", b)
    return m, k, t, b


def test_kill_mid_write_leaves_journal_and_recovery_restores_exact_bytes(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _kill_mid_apply(m, k, t, tmp_path, monkeypatch, at=3)
    mid = _tree(t)
    assert _no_txn(mid) != before                                   # 일부 파일은 새 판으로 쓰인 채 죽음 (반쯤 적용)
    jroot = m._txn_root(t)
    assert jroot.is_dir() and any(jroot.iterdir())                  # 영속 저널이 남음 (종전: 메모리뿐 → 0)
    note = m._txn_recover(t)
    assert "되돌림" in note and "외부 변경" not in note
    assert not jroot.exists() or not any(jroot.iterdir())          # 완전 복구 = 저널 정리
    assert _no_txn(_tree(t)) == before                              # 실행 전 바이트와 정확히 같음


def test_next_run_recovers_then_applies_new_commit(kit, tmp_path, monkeypatch, capsys):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    _kill_mid_apply(m, k, t, tmp_path, monkeypatch, at=2)
    capsys.readouterr()
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    out = capsys.readouterr().out
    assert "되돌리기 저널 복구" in out
    assert (t / ".claude/rules/r1.md").read_text(encoding="utf-8") == "규칙 v2\n"
    assert (t / ".claude/rules/r2.md").read_text(encoding="utf-8") == "새 규칙\n"
    assert (t / "own.txt").read_text(encoding="utf-8") == "대상 고유\n"
    assert not m._txn_root(t).exists() or not any(m._txn_root(t).iterdir())


def test_external_edit_after_kill_is_preserved_not_overwritten(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _kill_mid_apply(m, k, t, tmp_path, monkeypatch, at=3)
    jdir = next(m._txn_root(t).iterdir())
    ents = m._txn_load(jdir)
    written = [Path(p) for p, prior, e in ents if e.get("post_sha")]
    assert written, "강제 종료 전에 끝난 쓰기가 있어야 함"
    victim = written[0]
    victim.write_text("사용자가 그 사이 고침\n", encoding="utf-8")   # 외부 수정 경합
    note = m._txn_recover(t)
    assert "외부 변경 보존" in note
    assert victim.read_text(encoding="utf-8") == "사용자가 그 사이 고침\n"   # 덮지 않음
    assert jdir.is_dir()                                            # 완전 복구 못 한 저널은 남김 (다음·사람 확인)
    rel_v = victim.relative_to(t).as_posix()
    after = _no_txn(_tree(t))
    assert {r: h for r, h in after.items() if r != rel_v} == {r: h for r, h in before.items() if r != rel_v}


def test_in_process_rollback_preserves_external_change_and_reports(kit, tmp_path, monkeypatch, capsys):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    real = m._write_atomic
    seen = []

    def flaky(dst, *aa, **kw):
        seen.append(Path(dst))
        if len(seen) == 3:
            seen[0].write_text("외부 수정\n", encoding="utf-8")       # 이 실행이 쓴 파일을 다른 주체가 바꿈
            raise ConnectionResetError(10054, "주입: 연결 끊김")
        return real(dst, *aa, **kw)
    monkeypatch.setattr(m, "_write_atomic", flaky)
    assert _run(m, monkeypatch, str(t), "--apply") == 2
    assert seen[0].read_text(encoding="utf-8") == "외부 수정\n"       # 종전: 실행 전 바이트로 덮어씀
    st = json.loads(m._state_path(t).read_text(encoding="utf-8"))
    assert st["last"]["status"] == "rollback_failed" and "외부 변경 보존" in st["last"]["reason"]


def test_parent_swapped_after_write_is_not_touched(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    _kill_mid_apply(m, k, t, tmp_path, monkeypatch, at=3)
    jdir = next(m._txn_root(t).iterdir())
    p0 = Path(next(p for p, prior, e in m._txn_load(jdir) if e.get("post_sha")))
    par = p0.parent
    par.rename(par.with_name(par.name + "_old"))                    # 부모 폴더 교체 (같은 이름의 다른 폴더)
    par.mkdir()
    p0.write_bytes(par.with_name(par.name + "_old").joinpath(p0.name).read_bytes())   # 내용까지 같게 위장
    note = m._txn_recover(t)
    assert "부모 폴더 교체" in note
    assert p0.read_bytes() == par.with_name(par.name + "_old").joinpath(p0.name).read_bytes()


def test_journal_write_failure_means_no_target_write(kit, tmp_path, monkeypatch):
    """저널을 못 남기면 대상도 쓰지 않는다 (영속 기록 없는 쓰기 X)."""
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)

    def boom(rec):
        raise OSError(28, "주입: 디스크 가득")
    monkeypatch.setattr(m, "_txn_journal_line", boom)
    assert _run(m, monkeypatch, str(t), "--apply") == 2
    assert _no_txn(_tree(t)) == _no_txn(before)
