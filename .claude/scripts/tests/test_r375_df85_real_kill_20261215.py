"""R375 df8554c9 (2335 잔여 «강제 종료 중간 쓰기») — 전파 도중 실제 프로세스 강제 종료.

기존 test_merge_pin::test_crash_right_after_move_is_found_next_run 은 같은 프로세스 안에서 예외로 «중단» 을 흉내 냈다
(finally·예외 처리 경로가 돈다). 여기서는 자식 프로세스가 대상 파일을 옆으로 옮긴 직후(aside) 멈춰 있을 때
부모가 실제로 강제 종료(Windows TerminateProcess · POSIX SIGKILL)한다 → 정리 코드가 하나도 돌지 않은 상태에서
  ① 대상 원본 내용이 사라지지 않고(aside 에 보존) ② 반쯤 쓴 파일이 남지 않으며(.tmp 는 원래 이름을 덮지 않음)
  ③ 다음 실행이 «복구 필요» 로 발견하고 자동 삭제·자동 복구하지 않는지 확인.
운영 대상·kit 은 건드리지 않는다 (tmp 격리 · 가짜 kit)."""
import json
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/x.md"
OLD = "kit 옛 판 (대상이 되돌림)\n"

CHILD = r'''
import importlib.util, json, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("m2t", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
kit, tgt, ready, rel = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), sys.argv[5]
m.KIT = kit
m.TREES = [".claude/rules"]
m.three_way = lambda rel, db: None
m._record_apply = lambda *a, **k: None
m._retired_names = lambda: set()
m.kit_newer = lambda rel, target: False
real = Path.read_bytes
def rb(self):
    if ".kit-merge-aside" in self.name:          # 대상이 옆으로 옮겨진 직후 = 가장 위험한 순간에 멈춤
        ready.write_text("1", encoding="utf-8")
        time.sleep(120)
    return real(self)
Path.read_bytes = rb
sys.argv = ["merge-to-target.py", str(tgt), "--only", rel, "--apply"]
m.main()
'''


def _setup(tmp_path):
    spec_m = __import__("importlib.util").util.spec_from_file_location("m2t_parent", SCRIPT)
    m = __import__("importlib.util").util.module_from_spec(spec_m)
    spec_m.loader.exec_module(m)
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_text("kit 새 판\n", encoding="utf-8")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    (tgt / REL).write_text(OLD, encoding="utf-8")
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text(
        json.dumps({REL: m.md5(m.norm((tgt / REL).read_bytes()))}), encoding="utf-8")
    return m, kit, tgt


def test_real_terminate_during_aside_keeps_original_and_next_run_reports_recovery(tmp_path, monkeypatch):
    m, kit, tgt = _setup(tmp_path)
    ready = tmp_path / "ready"
    child = tmp_path / "child.py"
    child.write_text(CHILD, encoding="utf-8")
    env = {**__import__("os").environ, "KIT_MERGE_WORKTREE": "1", "PYTHONUTF8": "1"}
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(child), str(SCRIPT), str(kit), str(tgt), str(ready), REL],
                         env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        t0 = time.time()
        while not ready.exists() and p.poll() is None and time.time() - t0 < 60:
            time.sleep(0.05)
        assert ready.exists(), (p.poll(), (p.stderr.read() if p.poll() is not None else b"")[-800:])
        p.kill()                                                 # Windows = TerminateProcess · 정리 코드 실행 0
        p.wait(timeout=30)
    finally:
        if p.poll() is None:
            p.kill()
    rules = tgt / ".claude" / "rules"
    asides = list(rules.glob(".*kit-merge-aside*"))
    # ① 원본 내용 보존: 대상 자리 또는 aside 어딘가에 원래 내용이 그대로 있다
    kept = [f for f in [tgt / REL, *asides] if f.exists() and f.read_text(encoding="utf-8") == OLD]
    assert kept, [f.name for f in rules.iterdir()]
    # ② 반쯤 쓴 파일 없음: 대상 이름의 파일이 있으면 완전한 옛 판 또는 완전한 새 판뿐
    if (tgt / REL).exists():
        assert (tgt / REL).read_text(encoding="utf-8") in (OLD, "kit 새 판\n")
    # ③ 다음 실행(부모 · 같은 설정)이 복구 필요로 발견 · aside 를 지우지 않음
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, "--apply"])
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        m.main()
    if asides:
        assert "복구 필요" in buf.getvalue() and all(a.exists() for a in asides)
