"""outbox-write.sh 가 반쯤 쓴 파일을 처리 대상 이름으로 남기지 않는다 (12-26 결함 점검 #5).

Stop 비동기 묶음의 10초 한도에 2회(11.8초·12.7초) 강제 종료됐는데, 예전 판은 처리기가 찾는 *.md·*.json 이름으로
바로 써서 종료 순간의 반쪽 파일을 다음 세션이 그대로 올릴 수 있었다.
이름 바꾸기 직전 종료를 «실패하는 가짜 mv» 로 확정한다. 임시 폴더에만 쓴다. OB_HOOK 으로 옛 판을 넣어 역검증.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("OB_HOOK") or ROOT / "plugins" / "exec_session_guard" / "hooks" / "outbox-write.sh")


def _run(tmp_path, fakebin=None):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    (tmp_path / "plugins").mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SLACK_WEBHOOK_URL"}
    env["CLAUDE_PROJECT_DIR"] = str(tmp_path)
    if fakebin:
        env["PATH"] = str(fakebin) + os.pathsep + os.environ.get("PATH", "")
    r = subprocess.run([bash, str(HOOK), "PostToolUseFailure"], capture_output=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return tmp_path / ".claude" / "state"


def test_killed_before_rename_leaves_no_processable_file(tmp_path):
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "mv").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    os.chmod(fb / "mv", 0o755)
    st = _run(tmp_path, fb)
    assert list((st / "notion-outbox").glob("*.md")) == []
    assert list((st / "slack-outbox").glob("*.json")) == []


def test_normal_run_writes_final_names_only(tmp_path):
    st = _run(tmp_path)
    assert len(list((st / "notion-outbox").glob("*.md"))) == 1
    assert len(list((st / "slack-outbox").glob("*.json"))) == 1
    assert list((st / "notion-outbox").glob("*.part")) + list((st / "slack-outbox").glob("*.part")) == []


def test_stale_part_removed_fresh_kept(tmp_path):
    nd = tmp_path / ".claude" / "state" / "notion-outbox"
    nd.mkdir(parents=True)
    old, new = nd / "old.md.part", nd / "new.md.part"
    old.write_text("x", encoding="utf-8")
    new.write_text("x", encoding="utf-8")
    t = time.time() - 2 * 3600
    os.utime(old, (t, t))
    _run(tmp_path)
    assert (old.exists(), new.exists()) == (False, True)


def test_write_failure_is_not_renamed_to_processable_name(tmp_path):
    """63차 B1: 가짜 cat 이 20바이트만 쓰고 실패해도 이름을 바꿔 반쪽 파일이 처리 대상이 됐다 → 버리고 기록."""
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "cat").write_text("#!/bin/sh\nprintf '%s' '01234567890123456789'\nexit 1\n", encoding="utf-8", newline="\n")
    os.chmod(fb / "cat", 0o755)
    st = _run(tmp_path, fb)
    left = [p.name for d in ("notion-outbox", "slack-outbox") for p in (st / d).iterdir() if p.is_file()]
    assert [n for n in left if n.endswith((".md", ".json", ".part"))] == []
    assert "쓰기 실패" in (tmp_path / ".claude" / "logs" / "outbox-write.log").read_text(encoding="utf-8")


def test_rename_failure_is_logged_not_silent(tmp_path):
    """63차 B3: 이름 바꾸기 실패 = 다음 세션이 0건으로 셈 · 기록 없이 사라짐 → 로그에 남기고 .part 는 보존."""
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "mv").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    os.chmod(fb / "mv", 0o755)
    st = _run(tmp_path, fb)
    assert len(list((st / "notion-outbox").glob("*.md.part"))) == 1
    assert "이름 바꾸기 실패" in (tmp_path / ".claude" / "logs" / "outbox-write.log").read_text(encoding="utf-8")


def test_64_s2_doc_summary_killed_midwrite_leaves_no_final_file(tmp_path):
    """64차 S-2: stop-doc-summary.sh 가 요약을 처리 대상 이름으로 바로 써 Stop 한도에 끊기면 반쪽 요약이 남았다.
    가짜 head 가 쓰는 도중 잠들게 하고 훅을 강제 종료. SDS_HOOK 으로 옛 판 역검증."""
    import os, shutil, subprocess, time
    from pathlib import Path
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    root = Path(__file__).resolve().parents[3]
    hook = Path(os.environ.get("SDS_HOOK") or root / "plugins" / "doc_auto" / "hooks" / "stop-doc-summary.sh")
    (tmp_path / "plugins").mkdir()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "doc-auto-x.md").write_text("변경 1\n", encoding="utf-8")
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "head").write_text("#!/bin/sh\necho partial\nsleep 8\n", encoding="utf-8", newline="\n")
    os.chmod(fb / "head", 0o755)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(fb) + os.pathsep + os.environ.get("PATH", ""))
    pr = subprocess.Popen([bash, str(hook)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    pr.kill()
    pr.wait(timeout=30)
    time.sleep(6)   # 고아 sleep 이 끝날 때까지 (파일 잠금 해제)
    finals = [p.name for p in st.iterdir() if p.name.startswith("session-summary-") and p.name.endswith(".md")]
    assert finals == []


def _ss_run(tmp_path, cat_fails):
    import os, shutil, subprocess
    from pathlib import Path
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    root = Path(__file__).resolve().parents[3]
    src = Path(os.environ.get("SS_HOOK") or root / "plugins" / "exec_session_guard" / "hooks" / "stop-snapshot.sh")
    hooks = tmp_path / "plugins" / "exec_session_guard" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(src, hooks / "stop-snapshot.sh")
    fb = tmp_path / "fakebin"
    fb.mkdir()
    if cat_fails:   # 40바이트만 쓰고 실패 (디스크 가득 참 흉내)
        (fb / "cat").write_text("#!/bin/sh\nprintf '%s' '## Session Snapshot - partial'\nexit 1\n", encoding="utf-8", newline="\n")
        os.chmod(fb / "cat", 0o755)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(fb) + os.pathsep + os.environ.get("PATH", ""))
    r = subprocess.run([bash, str(hooks / "stop-snapshot.sh"), "Stop"], capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    cache = tmp_path / ".claude" / "context-cache"
    return cache, sorted(p.name for p in cache.iterdir()) if cache.is_dir() else []


def test_68_d2_stop_snapshot_write_failure_not_renamed_and_logged(tmp_path):
    """68차 D2: 뼈대 쓰기 결과를 보지 않고 이름을 바꿔 반쪽 뼈대가 다음 세션 복구 문서가 됐고 실패 기록도 없었다. SS_HOOK 으로 옛 판 역검증."""
    cache, names = _ss_run(tmp_path, cat_fails=True)
    assert "session-snapshot.md" not in names
    assert [n for n in names if ".part" in n] == []
    assert "쓰기 실패" in (cache / "guard.log").read_text(encoding="utf-8", errors="replace")


def test_68_d2_stop_snapshot_normal_run(tmp_path):
    cache, names = _ss_run(tmp_path, cat_fails=False)
    assert "session-snapshot.md" in names and [n for n in names if ".part" in n] == []
