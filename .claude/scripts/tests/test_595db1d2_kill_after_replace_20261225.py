"""R375 595db1d2 (12-25 · Opus 경로 조사 결함 1): 파일 교체(os.replace)는 끝났고 되돌리기 저널의 done 줄(_txn_done)은 아직인 순간
강제 종료 → 다음 실행(_txn_recover)이 그 파일을 실행 전 바이트로 되돌려야 한다 (외부 변경 보존으로 오분류하면 안 됨).
기존 df85 시험은 _write_atomic 호출 «직전» 종료만 본다 (test_r375_df85_txn_journal_20261214.py CHILD) — 이 구간은 빈칸이었다.
격리·픽스처: test_r375_df85_txn_journal_20261214 와 같음 (tmp_path 가짜 kit·대상 · 자식 프로세스 os._exit)."""
import os
import subprocess

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_propagation_20261214 import _tree, kit  # noqa: E402,F401
from test_r375_df85_txn_journal_20261214 import _no_txn, _setup_v1_then_pin_v2  # noqa: E402

CHILD_DONE = r'''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("m2t_kill_done", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
real, WHO = m._txn_done, sys.argv[3]
def dying(*a, **kw):
    if str(a[0]).replace("\\", "/").endswith(WHO):
        os._exit(9)                      # 교체 뒤 · done 기록 전 강제 종료
    return real(*a, **kw)
m._txn_done = dying
sys.argv = ["merge-to-target.py", sys.argv[2], "--apply"]
sys.exit(m.main())
'''


@pytest.mark.xfail(strict=True, reason="결함 재현(12-25 06:2x): 교체 뒤·done 전 종료 → _txn_restore(merge-to-target.py:1768)가 post_sha 없음을 "
                   "외부 변경으로 보고 이 실행이 쓴 새 판을 보존 («되돌림 0/1 · 외부 변경 보존 1») · 고치면 XPASS 로 실패 → 표시 제거")
def test_kill_after_replace_before_done_is_rolled_back(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    script = tmp_path / "child_kill_done.py"
    script.write_text(CHILD_DONE, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), ".claude/rules/r1.md"],
                       capture_output=True, env=dict(os.environ), timeout=120)
    assert r.returncode == 9, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]
    assert _no_txn(_tree(t)) != before                     # 첫 파일은 새 판으로 교체된 채 죽음
    note = m._txn_recover(t)
    assert "외부 변경" not in note, note                    # 이 실행이 쓴 판을 외부 변경으로 보존하면 안 됨
    assert _no_txn(_tree(t)) == before                      # 실행 전 바이트로 정확히 복구
    jroot = m._txn_root(t)
    assert not jroot.exists() or not any(jroot.iterdir())  # 완전 복구 = 저널 정리


CHILD_REPLACE = r'''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("m2t_kill_replace", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
WHO, real_rep, real_link = sys.argv[3], os.replace, os.link
def _hit(dst):
    return str(dst).replace("\\", "/").endswith(WHO)
def rep(src, dst, *a, **kw):
    if _hit(dst):
        os._exit(9)                      # 임시 파일은 다 썼고 교체 직전 강제 종료
    return real_rep(src, dst, *a, **kw)
def lnk(src, dst, *a, **kw):
    if _hit(dst):
        os._exit(9)
    return real_link(src, dst, *a, **kw)
os.replace, os.link = rep, lnk
sys.argv = ["merge-to-target.py", sys.argv[2], "--apply"]
sys.exit(m.main())
'''


def _run_child(src, k, t, tmp_path, who):
    script = tmp_path / "child.py"
    script.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), who],
                       capture_output=True, env=dict(os.environ), timeout=120)
    assert r.returncode == 9, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]


@pytest.mark.xfail(strict=True, reason="결함 1b 재현(12-25 06:3x): 기존 파일 교체(_swap_existing)는 원본을 옆 파일로 옮긴 뒤 새 판을 연결 — "
                   "그 사이 종료 → 대상 파일 없음 · 원본은 .kit-merge-aside.* 에 남음 · _txn_recover 가 «외부 변경 보존» 으로 분류해 되돌리지 않음")
def test_kill_before_replace_keeps_original(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _run_child(CHILD_REPLACE, k, t, tmp_path, ".claude/rules/r1.md")
    f = t / ".claude/rules/r1.md"
    state = (f.exists(), sorted(x.name for x in f.parent.iterdir()))
    note = m._txn_recover(t)
    assert "외부 변경" not in note, (note, state)
    assert _no_txn(_tree(t)) == before


def test_external_edit_after_kill_after_replace_is_preserved(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    _run_child(CHILD_DONE, k, t, tmp_path, ".claude/rules/r1.md")
    f = t / ".claude/rules/r1.md"
    f.write_text("사람이 고침\n", encoding="utf-8")            # 죽은 뒤 외부 수정
    note = m._txn_recover(t)
    assert "외부 변경" in note, note                           # 되돌리지 않고 보존 (거짓 되돌림 금지)
    assert f.read_text(encoding="utf-8") == "사람이 고침\n"
