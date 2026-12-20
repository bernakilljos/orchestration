"""R796(Q06 Durable Execution) 공백 2: ai-collab-report 원장(state.json) 저장 중 실제 프로세스 강제 종료 복구.

기준선(Q06_durable_baseline_20261214 · 5계층)은 잠금 보유자 kill 만 있고 `_save_state` 의 교체 직전·임시 파일 쓰기 중
강제 종료 시험이 없었다. 실제 자식 프로세스를 os._exit 로 죽여(정리 코드·finally 실행 X) 아래를 확인한다.
  1) 교체(os.replace) 직전 죽음 → 원장 원본 그대로 · 다음 프로세스가 잠금을 바로 얻고 저장 성공 · 남은 임시 파일 덮어 정리
  2) 임시 파일 절반 쓰고 죽음 → 원장 원본 그대로(깨진 JSON 노출 X) · 다음 저장이 정상
  3) 잠금 안(@_locked)에서 죽음 → OS 잠금이 풀려 다음 프로세스가 기한 안에 잠금 획득 (끊긴 잠금 회수)
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ai-collab-report.py"

_PRE = (
    "import importlib.util, os, sys, json\n"
    "spec = importlib.util.spec_from_file_location('acr', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
)


def _env(root: Path) -> dict:
    return dict(os.environ, CLAUDE_PROJECT_DIR=str(root), AI_COLLAB_LOCK_WAIT="20")


def _seed(root: Path) -> tuple[Path, str]:
    st = root / ".ai-collab" / "state.json"
    st.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"repository": "x/y", "requests": {"R1": {"status": "PARTIAL", "head_commit": "a" * 40}}},
                      ensure_ascii=False, indent=2) + "\n"
    st.write_text(body, encoding="utf-8")
    return st, body


def _run(root: Path, code: str, timeout: int = 60):
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _PRE + code, str(SCRIPT)], env=_env(root),
                          capture_output=True, text=True, timeout=timeout)


def _save_after(root: Path, rid: str):
    """새 프로세스에서 잠금(@_locked) 안 읽기→수정→저장 — 실제 명령과 같은 경로."""
    code = (
        "@m._locked\n"
        "def bump():\n"
        "    st = m._state(); st['requests'][sys.argv[2]] = {'status': 'PARTIAL'}; m._save_state(st); return 0\n"
        "sys.exit(bump())\n"
    )
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _PRE + code, str(SCRIPT), rid], env=_env(root),
                          capture_output=True, text=True, timeout=60)


def test_killed_before_replace_keeps_original_and_next_save_succeeds(tmp_path):
    st, body = _seed(tmp_path)
    r = _run(tmp_path, (
        "real = os.replace\n"
        "def die(a, b):\n"
        "    if str(b) == str(m.STATE):\n"
        "        os._exit(9)\n"
        "    return real(a, b)\n"
        "m.os.replace = die\n"
        "@m._locked\n"
        "def go():\n"
        "    s = m._state(); s['requests']['R2'] = {'status': 'PARTIAL'}; m._save_state(s)\n"
        "go()\n"
    ))
    assert r.returncode == 9, r.stderr                              # 실제 강제 종료
    assert st.read_text(encoding="utf-8") == body                   # 원장 원본 그대로 (반쪽 반영 X)
    assert st.with_suffix(".tmp").exists()                          # 죽은 프로세스의 임시 파일이 남음
    t0 = time.monotonic()
    r2 = _save_after(tmp_path, "R3")
    assert r2.returncode == 0, r2.stderr
    assert time.monotonic() - t0 < 15                               # OS 잠금이 풀려 기한 전에 획득
    d = json.loads(st.read_text(encoding="utf-8"))
    assert set(d["requests"]) == {"R1", "R3"}                       # 죽은 저장(R2)은 없음 · 새 저장 반영 · 기존 보존
    assert d["requests"]["R1"]["head_commit"] == "a" * 40
    assert not st.with_suffix(".tmp").exists()                      # 남은 임시 파일은 다음 저장이 덮어 교체


def test_killed_mid_tmp_write_never_exposes_broken_json(tmp_path):
    st, body = _seed(tmp_path)
    r = _run(tmp_path, (
        "Path = type(m.STATE)\n"
        "def half(self, data, encoding=None, **kw):\n"
        "    with open(self, 'w', encoding=encoding) as f:\n"
        "        f.write(data[: len(data) // 2]); f.flush(); os.fsync(f.fileno())\n"
        "    os._exit(7)\n"
        "Path.write_text = half\n"
        "@m._locked\n"
        "def go():\n"
        "    s = m._state(); s['requests']['R2'] = {'status': 'PARTIAL', 'big': 'x' * 5000}; m._save_state(s)\n"
        "go()\n"
    ))
    assert r.returncode == 7, r.stderr
    tmp = st.with_suffix(".tmp")
    assert tmp.exists()
    try:
        json.loads(tmp.read_text(encoding="utf-8"))
        broken = False
    except ValueError:
        broken = True
    assert broken                                                   # 임시 파일은 실제로 반쪽
    assert st.read_text(encoding="utf-8") == body                   # 정본은 깨지지 않음
    r2 = _save_after(tmp_path, "R4")
    assert r2.returncode == 0, r2.stderr
    d = json.loads(st.read_text(encoding="utf-8"))
    assert set(d["requests"]) == {"R1", "R4"}


def test_repeated_kill_then_recover_no_loss_of_committed_entries(tmp_path):
    """죽음과 정상 저장을 번갈아 3회 — 정상 저장분은 모두 남고 죽은 저장분은 하나도 섞이지 않는다."""
    st, _ = _seed(tmp_path)
    for i in range(3):
        r = _run(tmp_path, (
            "real = os.replace\n"
            "m.os.replace = lambda a, b: os._exit(5) if str(b) == str(m.STATE) else real(a, b)\n"
            "@m._locked\n"
            "def go():\n"
            f"    s = m._state(); s['requests']['DEAD{i}'] = {{}}; m._save_state(s)\n"
            "go()\n"
        ))
        assert r.returncode == 5, r.stderr
        assert _save_after(tmp_path, f"OK{i}").returncode == 0
    d = json.loads(st.read_text(encoding="utf-8"))
    assert set(d["requests"]) == {"R1", "OK0", "OK1", "OK2"}
