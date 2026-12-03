"""R375 79차 P0 — 자동 pull 훅(session-start·user-prompt 정본 1곳): 작업 트리 잠금 · 스테이징 보호 · 자기 stash 만 --index 복원 ·
복원 실패 = 보관 유지 · 알림 원자 인계 / hook-token-log session_id 최상위 판정. 모두 격리 임시 저장소 (운영 저장소 X)."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "session-start-git-fetch.sh"
PHOOK = ROOT / ".claude" / "hooks" / "user-prompt-git-fetch.sh"
TOKEN = ROOT / ".claude" / "hooks" / "hook-token-log.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH or not shutil.which("git"), reason="bash·git 없음")


def _g(cwd, *a, check=True):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout.strip()


def _setup(tmp: Path):
    origin = tmp / "origin.git"
    _g(tmp, "init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp / "work"
    _g(tmp, "clone", "-q", str(origin), str(work))
    for r in (work,):
        _g(r, "config", "user.email", "t@t")
        _g(r, "config", "user.name", "t")
    (work / "plugins").mkdir()
    (work / ".gitignore").write_text(".claude/logs/\n.claude/state/\n", encoding="utf-8")   # kit 과 같이 실행 상태는 무시 목록
    (work / "a.txt").write_text("a1\n", encoding="utf-8")
    (work / "b.txt").write_text("b1\n", encoding="utf-8")
    _g(work, "add", ".")
    _g(work, "commit", "-qm", "c1")
    _g(work, "push", "-q", "origin", "main")
    _g(work, "remote", "set-head", "origin", "main")
    other = tmp / "other"
    _g(tmp, "clone", "-q", str(origin), str(other))
    _g(other, "config", "user.email", "o@o")
    _g(other, "config", "user.name", "o")
    (other / "c.txt").write_text("from other\n", encoding="utf-8")
    _g(other, "add", ".")
    _g(other, "commit", "-qm", "other")
    _g(other, "push", "-q", "origin", "main")
    return work, other


def _run(work: Path, hook=HOOK, wait=True, env_extra=None):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(work), **(env_extra or {}))
    before = len(_logs(work))
    r = subprocess.run([BASH, str(hook)], cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if wait:                                                     # 백그라운드 회차가 새 기록을 남기고 잠금을 풀 때까지
        gd = Path(_g(work, "rev-parse", "--absolute-git-dir"))
        for _ in range(300):
            time.sleep(0.1)
            if not (gd / "auto-pull.lock").exists() and len(_logs(work)) > before:
                break
    return r


def _logs(work: Path) -> str:
    out = ""
    for n in ("session-git-fetch.log", "user-prompt-fetch.log"):
        p = work / ".claude" / "logs" / n
        if p.exists():
            out += p.read_text(encoding="utf-8")
    return out


def _notices(work: Path) -> str:
    d = work / ".claude" / "state" / "git-fetch-notice.d"
    return "".join(p.read_text(encoding="utf-8") for p in sorted(d.glob("*.txt"))) if d.is_dir() else ""


def test_r375_79_staged_changes_block_autopull(tmp_path):
    work, _ = _setup(tmp_path)
    (work / "a.txt").write_text("a-staged\n", encoding="utf-8")
    _g(work, "add", "a.txt")
    _run(work)
    assert "SKIP_STAGED" in _logs(work)
    assert _g(work, "diff", "--cached", "--name-only") == "a.txt"          # 스테이징 그대로
    assert not (work / "c.txt").exists()                                    # pull 안 함
    assert "스테이징된 변경" in _notices(work)


def test_r375_79_unstaged_changes_restored_after_pull(tmp_path):
    work, _ = _setup(tmp_path)
    (work / "b.txt").write_text("b-local\n", encoding="utf-8")
    (work / "new.txt").write_text("untracked\n", encoding="utf-8")
    _run(work)
    assert "auto-pulled" in _logs(work) and "restore=ok" in _logs(work)
    assert (work / "c.txt").exists()                                       # 원격 반영
    assert (work / "b.txt").read_text(encoding="utf-8") == "b-local\n"    # 사용자 변경 손실 0
    assert (work / "new.txt").exists()
    assert _g(work, "stash", "list") == ""                                 # 자기 보관만 꺼냄


def test_r375_79_lock_held_by_live_process_skips(tmp_path):
    work, _ = _setup(tmp_path)
    gd = Path(_g(work, "rev-parse", "--absolute-git-dir"))
    (gd / "auto-pull.lock").mkdir()                                         # 방금 잡힌 잠금 (pid 기록 전 · 15분 안) = 살아 있음
    _run(work, wait=False)
    for _ in range(100):
        time.sleep(0.1)
        if "SKIP_LOCKED" in _logs(work):
            break
    assert "SKIP_LOCKED" in _logs(work) and not (work / "c.txt").exists()
    (gd / "auto-pull.lock" / "pid").write_text("999999", encoding="utf-8")   # 주인이 죽은 잠금 = 회수 후 진행
    (work / ".claude" / "state" / "last-git-fetch").unlink(missing_ok=True)
    _run(work)
    assert "auto-pulled" in _logs(work) and (work / "c.txt").exists() and not (gd / "auto-pull.lock").exists()


def test_r375_79_restore_conflict_keeps_stash(tmp_path):
    work, other = _setup(tmp_path)
    (other / "b.txt").write_text("b-remote\n", encoding="utf-8")            # 같은 파일을 원격도 바꿈
    _g(other, "commit", "-qam", "b remote")
    _g(other, "push", "-q", "origin", "main")
    (work / "b.txt").write_text("b-local\n", encoding="utf-8")
    _run(work)
    lg = _logs(work)
    assert "RESTORE_FAIL" in lg                                            # 같은 파일 원격 변경 = 복원 충돌
    assert "auto-pull" in _g(work, "stash", "list")                        # 보관 유지 (자동 버리기 X)
    assert "복원 실패" in _notices(work) and "자동 pull 완료" in _notices(work)   # 두 알림 모두 (서로 덮지 않음)
    assert "b-local" in _g(work, "stash", "show", "-p", "stash@{0}")       # 사용자 변경 내용 그대로 남아 있음


def test_r375_79_notice_files_consumed_atomically_and_prompt_uses_same_body(tmp_path):
    work, _ = _setup(tmp_path)
    d = work / ".claude" / "state" / "git-fetch-notice.d"
    d.mkdir(parents=True)
    (d / "1-1.txt").write_text("알림 하나\n", encoding="utf-8")
    (d / "2-2.txt").write_text("알림 둘\n", encoding="utf-8")
    (work / ".claude" / "state" / "git-fetch-notice.txt").write_text("옛 파일 알림\n", encoding="utf-8")
    stamp = work / ".claude" / "state" / "last-git-fetch-prompt"
    stamp.write_text(str(int(time.time())), encoding="utf-8")                 # 주기 안 = 소비만
    r = _run(work, hook=PHOOK, wait=False)
    assert "알림 하나" in r.stdout and "알림 둘" in r.stdout and "옛 파일 알림" in r.stdout
    assert not list(d.glob("*")) and not (work / ".claude" / "state" / "git-fetch-notice.txt").exists()


def test_r375_79_token_log_top_level_session_id(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    cases = {
        '{"session_id":"abc-1","x":1}': "abc-1",
        '{"meta":{"session_id":"nested"},"session_id":"top"}': "top",
        '{"meta":{"session_id":"nested"}}': "unknown",
        '{"session_id":"a\\"b"}': "unknown",
        '{"session_id":"ok"': "unknown",
        'garbage "session_id":"x"': "unknown",
        '{"k":"he said \\"session_id\\": \\"fake\\"","session_id":"real"}': "real",
        "": "unknown",
    }
    log = tmp_path / ".claude" / "state" / "token-usage.jsonl"
    for hook in (TOKEN, ROOT / "plugins" / "exec_session_guard" / "hooks" / "hook-token-log.sh"):
        for inp, want in cases.items():
            if log.exists():
                log.unlink()
            subprocess.run([BASH, str(hook)], input=inp, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path)),
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
            assert json.loads(log.read_text(encoding="utf-8"))["session"] == want, (hook.name, inp)
