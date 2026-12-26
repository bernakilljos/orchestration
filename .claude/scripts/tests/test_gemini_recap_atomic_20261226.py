"""hook-gemini-recap.sh 가 반쪽 작업 지시서를 워커가 집는 이름(.claude/tasks/recap-*.md)으로 남기지 않는다 (64차 S-1).

SessionEnd 비동기 10초 한도에 끊기면 `cat >` 로 바로 쓰던 지시서가 반쯤 쓴 채 남아 gemini 워커가 집을 수 있었다.
가짜 gemini-a·orca-dispatch 를 PATH 앞에 둬 실제 워커 큐에는 넣지 않는다. 임시 폴더에만 쓴다. GR_HOOK 으로 옛 판 역검증.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("GR_HOOK") or ROOT / "plugins" / "exec_session_guard" / "hooks" / "hook-gemini-recap.sh")


def _run(tmp_path, cat_fails=False, fixed_date=False):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    fb = tmp_path / "fakebin"
    fb.mkdir(exist_ok=True)
    for name in ("gemini-a", "orca-dispatch"):
        (fb / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8", newline="\n")
        os.chmod(fb / name, 0o755)
    if fixed_date:   # 같은 초에 끝난 두 세션을 결정적으로 재현
        (fb / "date").write_text("#!/bin/sh\necho 20260101-000000\n", encoding="utf-8", newline="\n")
        os.chmod(fb / "date", 0o755)
    if cat_fails:
        (fb / "cat").write_text("#!/bin/sh\nprintf '%s' '---\nrole: gem'\nexit 1\n", encoding="utf-8", newline="\n")
        os.chmod(fb / "cat", 0o755)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(fb) + os.pathsep + os.environ.get("PATH", ""))
    r = subprocess.run([bash, str(HOOK)], input=b'{"session_id": "s1"}', capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    tasks = tmp_path / ".claude" / "tasks"
    return sorted(p.name for p in tasks.iterdir()) if tasks.is_dir() else []


def test_write_failure_leaves_no_task_file(tmp_path):
    left = _run(tmp_path, cat_fails=True)
    assert [n for n in left if n.startswith("recap-")] == []


def test_normal_run_leaves_final_task_only(tmp_path):
    left = _run(tmp_path)
    assert len([n for n in left if n.startswith("recap-") and n.endswith(".md")]) == 1
    assert [n for n in left if n.endswith(".part")] == []


def test_66_same_second_sessions_both_kept(tmp_path):
    """66차: 이름이 초 단위라 같은 초 두 세션 중 한쪽 지시서가 말없이 사라졌다."""
    _run(tmp_path, fixed_date=True)
    left = _run(tmp_path, fixed_date=True)
    assert len([n for n in left if n.startswith("recap-") and n.endswith(".md")]) == 2


def test_66_stale_part_removed_fresh_kept(tmp_path):
    import time
    tasks = tmp_path / ".claude" / "tasks"
    tasks.mkdir(parents=True)
    old, new = tasks / "recap-old.md.part", tasks / "recap-new.md.part"
    old.write_text("x", encoding="utf-8")
    new.write_text("x", encoding="utf-8")
    t = time.time() - 2 * 3600
    os.utime(old, (t, t))
    left = _run(tmp_path)
    assert "recap-old.md.part" not in left
    assert "recap-new.md.part" in left


def test_67_stale_part_removed_even_on_quota_early_exit(tmp_path):
    """67차 L3: quota 표식·gemini 없음 조기 종료가 정리 줄보다 앞이라 그 경우엔 오래된 .part 가 영영 남았다."""
    import time
    tasks = tmp_path / ".claude" / "tasks"
    tasks.mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir()
    (tmp_path / ".claude" / "state" / "gemini-quota-exceeded").write_text("x", encoding="utf-8")
    old = tasks / "recap-old.md.part"
    old.write_text("x", encoding="utf-8")
    t = time.time() - 2 * 3600
    os.utime(old, (t, t))
    left = _run(tmp_path)
    assert "recap-old.md.part" not in left
    assert [n for n in left if n.endswith(".md")] == []   # quota 면 지시서는 만들지 않음
