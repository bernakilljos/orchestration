"""12-23 결함 검토 2회차 G1: _dispatch_append 가 잠금 없이 «a» 모드로 한 줄씩 덧붙이는 경로(hold-next·independent_next·
_note_dev_pause)가 있어 프로세스 3개 동시 기록 시 줄 유실·깨진 줄 (재현 12000줄 중 8872 · 깨진 줄 1개면 이후 dispatch-start 전부 rc 4).
수정: _dispatch_append 가 _DispatchLock(OS 파일 잠금)을 스스로 잡음 · 같은 프로세스 중첩(이미 잠금 안)은 깊이 계산으로 재진입.
임시 폴더 · 운영 dispatch-log 미사용."""
import json
import os
import subprocess
import sys
from pathlib import Path

SRC = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py").resolve()

CHILD = r"""
import importlib.util, sys
sp = importlib.util.spec_from_file_location("rl", sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
tag, n = sys.argv[2], int(sys.argv[3])
for i in range(n):
    m._dispatch_append({"event": "hold", "cid": f"R9@{tag}{i:08d}", "reason": "가" * 300})
with m._DispatchLock():                      # 중첩: 잠금 안에서 덧붙여도 멈추지 않아야 함
    m._dispatch_append({"event": "hold", "cid": f"R9@{tag}nested", "reason": "x"})
"""


def test_concurrent_append_no_loss(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCH_TEST_MODE": "1"}
    n, procs = 400, 3
    ps = [subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", CHILD, str(SRC), f"p{k}", str(n)], env=env, cwd=str(tmp_path),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE) for k in range(procs)]
    for p in ps:
        _, err = p.communicate(timeout=240)
        assert p.returncode == 0, err.decode("utf-8", "replace")[-600:]
    log = next((tmp_path / ".claude" / "state").glob("dispatch-log*.jsonl"))
    lines = log.read_text(encoding="utf-8").splitlines()
    bad = 0
    for ln in lines:
        try:
            json.loads(ln)
        except ValueError:
            bad += 1
    assert bad == 0, f"깨진 줄 {bad}"
    assert len(lines) == procs * (n + 1), f"{len(lines)} != {procs * (n + 1)} (유실)"
