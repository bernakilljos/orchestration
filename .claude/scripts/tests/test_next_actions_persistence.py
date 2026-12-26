"""next-actions.md 작업 기억 영속성 회귀 (2026-11-09).

결함: 자동 갱신이 파일을 통째로 다시 써서 수동 작업 지시가 사라지고, supervisor 출력이 cp949 로 섞여
재개 주입이 조용히 실패했다. 운영 파일·orca.db 는 건드리지 않는다 (모두 tmp_path).
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".claude" / "scripts" / "auto-save-next-actions.py"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  R346 후속 8: ["bash",…] 는 Windows 에서 System32 WSL 실행기가 먼저 잡힘
BASH = bash_exe()   # 종전: Program Files 고정 경로 (하드코딩) · BASH_EXE 우선은 정본이 유지


def _load(tmp_path):
    spec = importlib.util.spec_from_file_location(f"_na_{tmp_path.name}", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.OUT = tmp_path / ".claude" / "state" / "next-actions.md"
    m.DB = tmp_path / ".claude" / "state" / "orca.db"
    m.OUT.parent.mkdir(parents=True, exist_ok=True)
    return m


def _utf8(p: Path) -> str:
    return p.read_bytes().decode("utf-8")   # UTF-8 아니면 여기서 실패


def test_manual_survives_auto_updates(tmp_path):
    m = _load(tmp_path)
    m.OUT.write_text("# 내 작업 지시\n1. 회귀 게이트 확인 후 커밋\n2. push 승인\n", encoding="utf-8")
    m.cmd_goals(json.dumps([{"goal_id": 1, "description": "한글 목표"}], ensure_ascii=False))
    m.set_block("answer", "## 다음 세션\n- 보고서 작성")
    m.cmd_goals(json.dumps([{"goal_id": 2, "description": "두번째"}], ensure_ascii=False))
    m.set_block("answer", None)            # «완료» 처리 — 자동 블록만 비움
    m.cmd_goals("[]")                      # goal 0건
    t = _utf8(m.OUT)
    assert "회귀 게이트 확인 후 커밋" in t and "push 승인" in t
    assert "한글 목표" not in t and "보고서 작성" not in t


def test_legacy_mixed_encoding_file_recovered(tmp_path):
    m = _load(tmp_path)
    legacy = ("# 수동 메모\n- 반드시 이어서 push\n\n"
              "# 이어서 할 일 — 자동 재기록 (old)\n\n옛 목표\n\n---\n\n").encode("utf-8")
    legacy += "깨진 설명".encode("cp949")      # 종전 stop 훅이 섞어 넣은 cp949 바이트
    m.OUT.write_bytes(legacy)
    m.cmd_goals(json.dumps([{"goal_id": 3, "description": "새 목표"}], ensure_ascii=False))
    t = _utf8(m.OUT)
    assert "반드시 이어서 push" in t and "새 목표" in t and "옛 목표" not in t


def test_resume_text_manual_kept_even_when_old(tmp_path):
    m = _load(tmp_path)
    m.OUT.write_text("일주일 전 확정한 지시: 기존 소스 재사용\n", encoding="utf-8")
    m.set_block("answer", "## 다음 세션\n- 오래된 자동 항목")
    old = time.time() - 7 * 86400
    os.utime(m.OUT, (old, old))
    r = m.resume_text(24 * 3600)
    assert "기존 소스 재사용" in r and "오래된 자동 항목" not in r
    os.utime(m.OUT, None)
    assert "오래된 자동 항목" in m.resume_text(24 * 3600)


def test_external_write_during_update_is_merged(tmp_path):
    m = _load(tmp_path)
    m.OUT.write_text("원래 지시\n", encoding="utf-8")
    calls = {"n": 0}

    def mutate(manual, blocks):
        calls["n"] += 1
        if calls["n"] == 1:   # 잠금을 무시한 외부 편집이 끼어듦
            m.OUT.write_text("원래 지시\n다른 세션이 추가한 지시\n", encoding="utf-8")
        blocks["answer"] = "## 다음 세션\n- 자동"
        return manual, blocks
    assert m.update(mutate)
    t = _utf8(m.OUT)
    assert "다른 세션이 추가한 지시" in t and "- 자동" in t and calls["n"] >= 2


def test_concurrent_sessions_no_lost_update(tmp_path):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    procs = [subprocess.Popen([sys.executable, "-X", "utf8", str(SCRIPT), "manual-add", f"세션{i} 지시"], env=env)
             for i in range(8)]
    procs.append(subprocess.Popen([sys.executable, "-X", "utf8", str(SCRIPT), "goals"], env=env, stdin=subprocess.PIPE))
    procs[-1].communicate(json.dumps([{"goal_id": 9, "description": "동시 목표"}], ensure_ascii=False).encode("utf-8"))
    for p in procs:
        p.wait(timeout=60)
    t = _utf8(tmp_path / ".claude" / "state" / "next-actions.md")
    assert all(f"세션{i} 지시" in t for i in range(8)) and "동시 목표" in t
    assert _lock_free(tmp_path / ".claude" / "state" / "next-actions.md.lock")           # 잠금 풀림 (파일은 남는 OS 잠금)


def test_stop_hook_end_to_end_keeps_manual_and_utf8(tmp_path):
    (tmp_path / "plugins").mkdir()
    lib = tmp_path / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    (tmp_path / ".claude" / "hooks").mkdir()
    (tmp_path / ".claude" / "state").mkdir()
    (lib / "supervisor.py").write_text(
        "import json\nprint(json.dumps([{'goal_id':1,'description':'한글 목표 설명'}], ensure_ascii=False))\n",
        encoding="utf-8")
    (tmp_path / ".claude" / "scripts" / "auto-save-next-actions.py").write_bytes(SCRIPT.read_bytes())
    (lib / "proc_lock.py").write_bytes((ROOT / ".claude" / "scripts" / "lib" / "proc_lock.py").read_bytes())   # OS 잠금 정본 (00470769 후속)
    hook = tmp_path / ".claude" / "hooks" / "stop-active-goals-resume.sh"
    hook.write_bytes((ROOT / ".claude" / "hooks" / "stop-active-goals-resume.sh").read_bytes())
    na = tmp_path / ".claude" / "state" / "next-actions.md"
    na.write_text("# 수동 지시\n1. 회귀 게이트 확인 후 커밋\n\n# 이어서 할 일 — 자동 재기록 (old)\n\nold\n\n---\n\n",
                  encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    for _ in range(2):
        subprocess.run([BASH, str(hook)], env=env, timeout=60, check=False)
    t = _utf8(na)
    assert "회귀 게이트 확인 후 커밋" in t and "한글 목표 설명" in t
    assert t.count("<!-- AUTO:goals BEGIN -->") == 1 and "\n\n\n\n" not in t


def test_state_not_propagated_to_targets():
    src = (ROOT / ".claude" / "scripts" / "merge-to-target.py").read_text(encoding="utf-8")
    assert '"state"' in src.split("SKIP_PARTS", 1)[1].split("\n", 1)[0]


# ---------- 2026-11-12 (R245): 재부팅 뒤 자동 재개 — 굵은 줄 제목 후속 항목 저장 + 재개 지시 ----------
_R244_ANSWER = (
    "IFRS 세션 회신을 정리했습니다.\n\n"
    "**남은 후속 항목 (아직 고치지 않음)**\n"
    "1. `drift-detect.py baseline` 으로 기준을 다시 저장\n"
    "2. periodic-snapshot 훅 7.9초 타임아웃\n"
    "3. bash_commands.log 미기록\n\n"
    "1~3번도 이어서 처리할지 말씀해 주세요.\n"
)


def test_bold_followup_heading_is_saved_and_resumed(tmp_path):
    """11-11 실제 응답 형식 — '#' 제목이 아니라 굵은 줄이라 저장되지 않아 재부팅 뒤 목록에서 빠졌다."""
    m = _load(tmp_path)
    sec = m._extract_sections(_R244_ANSWER)
    assert sec and "drift-detect.py baseline" in sec and "bash_commands.log" in sec
    m.set_block("answer", sec)
    r = m.resume_text(3600)
    assert "periodic-snapshot" in r
    assert "사용자 확인 없이 바로 이어서 실행" in r          # 재개 지시
    assert "중복 실행하지 않는다" in r                      # 이미 끝난 일 재실행 방지
    assert "push" in r                                      # 승인 경계는 그대로 남김


def test_bold_unrelated_heading_not_saved(tmp_path):
    m = _load(tmp_path)
    assert m._extract_sections("**확인됨:** 6줄 정렬\n- 내용\n\n**결론**\n끝\n") is None


def test_resume_hook_end_to_end_injects_followups(tmp_path):
    """실제 SessionStart 경로 (resume-last-24h.py --json) 가 저장된 후속 항목과 재개 지시를 주입하는지."""
    import shutil
    proj = tmp_path / "proj"
    sd = proj / ".claude" / "scripts"
    sd.mkdir(parents=True)
    for name in ("resume-last-24h.py", "auto-save-next-actions.py"):
        shutil.copy(ROOT / ".claude" / "scripts" / name, sd / name)
    if (ROOT / ".claude" / "scripts" / "lib").is_dir():
        shutil.copytree(ROOT / ".claude" / "scripts" / "lib", sd / "lib",
                        ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    (proj / ".claude" / "state").mkdir(parents=True)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), PYTHONIOENCODING="utf-8")
    spec = importlib.util.spec_from_file_location("_na_e2e", sd / "auto-save-next-actions.py")
    na = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(na)
    na.OUT = proj / ".claude" / "state" / "next-actions.md"
    na.set_block("answer", na._extract_sections(_R244_ANSWER))
    p = subprocess.run([sys.executable, "-X", "utf8", str(sd / "resume-last-24h.py"), "--json"], cwd=proj, env=env,
                       capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[-500:]
    out = json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
    assert "drift-detect.py baseline" in out and "사용자 확인 없이 바로 이어서 실행" in out
    assert "확인 질문 없이 이것부터 바로 시작" in out


def test_r364_blocked_goals_not_resumed_and_block_stable(tmp_path):
    """R364: BLOCKED goal 은 재개 지시 없이 건수 1줄 · 같은 목록이면 파일을 다시 쓰지 않음 (mtime 고정 → 24h 조건 유효)."""
    m = _load(tmp_path)
    goals = [{"goal_id": 1, "status": "RUNNING", "description": "진행 목표"},
             {"goal_id": 2, "status": "BLOCKED", "description": "외부 대기 목표"},
             {"goal_id": 3, "status": "blocked", "description": "외부 대기 2"}]
    m.cmd_goals(json.dumps(goals, ensure_ascii=False))
    t = _utf8(m.OUT)
    assert "진행 목표" in t and "외부 대기 목표" not in t and "BLOCKED goal 2 건" in t
    before = m.OUT.stat().st_mtime_ns
    old = before - 10**12
    os.utime(m.OUT, ns=(old, old))
    m.cmd_goals(json.dumps(goals, ensure_ascii=False))      # 같은 목록 → 내용 동일 → 다시 쓰지 않음
    assert m.OUT.stat().st_mtime_ns == old
    m.cmd_goals(json.dumps(goals[1:], ensure_ascii=False))  # BLOCKED 만 → 재개 지시 문구 없음
    t = _utf8(m.OUT)
    assert "확인 질문 없이 이어서 진행" not in t and "BLOCKED goal 2 건" in t


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r371f_dead_holder_lock_reclaimed_immediately(tmp_path):
    """R371 후속 (2026-11-26 실측): 주인이 죽은 잠금도 30초를 다 기다렸고, Stop 경로는 10초에 끊어 유실됐다 →
    잠금에 적힌 pid 가 죽었으면 즉시 회수 (격리 측정: 9개 동시 쓰기 유실 9→0 · 대기 29.6초→0.24초 이하)."""
    m = _load(tmp_path)
    m.OUT.write_text("수동 지시 유지\n", encoding="utf-8")
    lib = str(ROOT / ".claude" / "scripts" / "lib")
    subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,sys.argv[1]);import proc_lock;"
                    "assert proc_lock.try_lock(sys.argv[2]) is not None", lib, str(m._lock_path())], check=True)   # 잠근 채 죽은 주인
    m.LOCK_WAIT_SEC = 3.0
    t0 = time.perf_counter()
    assert m.set_block("collab", "새 줄") is True
    assert time.perf_counter() - t0 < 2.0
    assert "새 줄" in _utf8(m.OUT) and "수동 지시 유지" in _utf8(m.OUT)


def test_r371f_live_holder_lock_is_respected(tmp_path):
    """주인이 살아 있는 잠금은 회수하지 않는다 (대기 초과 = 건너뜀 · 기존 내용 유지)."""
    m = _load(tmp_path)
    m.OUT.write_text("수동 지시 유지\n", encoding="utf-8")
    fd = _hold(m._lock_path())                                    # 살아 있는 다른 주인
    m.LOCK_WAIT_SEC = 0.5
    try:
        assert m.set_block("collab", "새 줄") is False
        assert _utf8(m.OUT).replace("\r\n", "\n") == "수동 지시 유지\n"
    finally:
        _unhold(fd)


def _plib():
    import importlib.util as _u
    spec = _u.spec_from_file_location("_t_proc_lock", ROOT / ".claude" / "scripts" / "lib" / "proc_lock.py")
    mod = _u.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _hold(path):
    """살아 있는 다른 주인 = 실제 OS 잠금을 쥔다 (00470769 후속: 잠금이 OS 잠금으로 바뀜 · pid 를 적어 흉내 X)."""
    fd = _plib().try_lock(path)
    assert fd is not None
    return fd


def _unhold(fd):
    _plib().release(fd)


def _lock_free(path) -> bool:
    fd = _plib().try_lock(path)
    if fd is None:
        return False
    _plib().release(fd)
    return True


def test_r375_73_release_keeps_foreign_lock_and_no_steal(tmp_path, monkeypatch):
    """73차 CI·00470769 후속: 해제는 내가 쥔 잠금만 푼다 · 회수(steal) 경로 자체가 없다 (OS 잠금) — 남의 잠금은 그대로."""
    m = _load_module(tmp_path, monkeypatch)
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    fd = _hold(m._lock_path())
    try:
        m._release()                                                # 내 잠금 없음 = 아무것도 안 함
        assert not _lock_free(m._lock_path())                       # 남의 잠금 유지
        assert not hasattr(m, "_steal") and not hasattr(m, "_holder_dead")
    finally:
        _unhold(fd)
    assert m._acquire() is True and not _lock_free(m._lock_path())
    m._release()
    assert _lock_free(m._lock_path())


def test_r375_update_failure_is_reported_and_keeps_existing_content(tmp_path):
    """270dad02 검토: 잠금·교체 실패 주입 → 호출자(manual-add·answer)가 실패 종료 코드를 받고 · 기존 내용 보존 ·
    미저장 기록 남음 · 실패 원인이 사라지면 다음 실행에서 정상 기록 (재개)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    na = st / "next-actions.md"
    na.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    lock = st / "next-actions.md.lock"
    fd = _hold(lock)                                                                # 살아 있는 프로세스(이 시험)가 쥔 OS 잠금
    code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('m',sys.argv[1]);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);m.LOCK_WAIT_SEC=0.3;sys.argv=['x']+sys.argv[2:];sys.exit(m.main(sys.argv))")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(SCRIPT), "manual-add", "새 지시"], env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 1, r.stderr
    assert "새 지시" not in _utf8(na) and "기존 지시" in _utf8(na)                  # 기존 내용 보존
    log = tmp_path / ".claude" / "logs" / "next-actions-unsaved.log"
    assert log.is_file() and "잠금 대기 초과" in log.read_text(encoding="utf-8")
    _unhold(fd)                                                                     # 원인 해소 → 재개
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "manual-add", "새 지시"], env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0 and "새 지시" in _utf8(na) and "기존 지시" in _utf8(na)


def _load_module(tmp_path, monkeypatch):
    import importlib.util as _ilu
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = _ilu.spec_from_file_location("_na_mod_%d" % id(tmp_path), SCRIPT)
    m = _ilu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_r375_stop_paths_and_replace_failure_are_consumed_by_next_session(tmp_path, monkeypatch):
    """b9c3a8a9 검토: Stop 호출자(goals)의 잠금 실패 · os.replace 실패 주입 → 종료 코드/False · 기존 내용 보존 · 미저장 기록 ·
    다음 세션 resume_text 가 경고를 자동으로 붙임 · 다음 저장 성공 뒤 경고 사라짐 (로그만·수동 재입력으로 완료 처리 X)."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    assert m.OUT == st / "next-actions.md", m.OUT
    m.OUT.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    old = os.path.getmtime(m.OUT) - 120
    os.utime(m.OUT, (old, old))
    # goals (Stop 경로) — 잠금 실패
    fd = _hold(m._lock_path())
    monkeypatch.setattr(m, "LOCK_WAIT_SEC", 0.2)
    assert m.cmd_goals(json.dumps([{"goal_id": 1, "description": "목표"}], ensure_ascii=False)) == 1
    _unhold(fd)
    # os.replace 실패 주입 (Windows 공유 위반 모사)
    real = m.os.replace

    def deny(a, b):
        if str(b) == str(m.OUT):
            raise PermissionError("공유 위반 모사")
        return real(a, b)
    monkeypatch.setattr(m.os, "replace", deny)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    # f59fda98 검토 이후: 교체만 거부되면 잠금 쥔 채 제자리 덮어쓰기로 저장된다 → 미저장 경로는 제자리 쓰기까지 막아 확인
    import builtins

    def deny_open(path, mode="r", *a, **k):
        if str(path) == str(m.OUT) and any(c in mode for c in "wa+"):
            raise PermissionError("제자리 쓰기 거부 모사")
        return builtins.open(path, mode, *a, **k)
    monkeypatch.setattr(m, "open", deny_open, raising=False)
    assert m.set_block("goals", "새 목표 블록") is False
    monkeypatch.delattr(m, "open", raising=False)
    monkeypatch.setattr(m.os, "replace", real)
    assert "기존 지시" in _utf8(m.OUT) and "새 목표 블록" not in _utf8(m.OUT)          # 기존 내용 보존
    assert not list(st.glob("next-actions.md.tmp.*"))                                   # 임시 파일 정리
    log = (tmp_path / ".claude" / "logs" / "next-actions-unsaved.log").read_text(encoding="utf-8")
    assert "잠금 대기 초과" in log and "교체 거부" in log
    txt = m.resume_text(3600)
    assert "저장 실패 2건" in txt and "기존 지시" in txt                                 # 다음 세션 자동 소비
    assert m.set_block("goals", "새 목표 블록") is True                                   # 원인 해소 후 정상 저장
    assert "저장 실패" not in m.resume_text(3600)                                         # 경고 사라짐


def test_r375_unsaved_warning_edge_cases(tmp_path, monkeypatch):
    """8aef8f89 검토: ① 같은 초 안 성공 직후 실패도 경고 (정밀 시각) ② next-actions.md 가 없는 최초 저장 실패도 경고 ·
    resume-last-24h 의 «빈 이력 + 파일 없음» 조기 반환 경로에서도 전달 ③ 다른 블록(answer) 성공이 goals 실패를 숨기지 않음 ·
    같은 블록 성공 뒤에만 소멸."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    lock = m._lock_path()
    monkeypatch.setattr(m, "LOCK_WAIT_SEC", 0.1)
    # ② 최초 저장 실패 (파일 없음)
    fd = _hold(lock)
    assert m.set_block("goals", "G1") is False
    _unhold(fd)
    assert not m.OUT.exists()
    t = m.resume_text(3600)
    assert "저장 실패 1건" in t and "[goals]" in t
    # ③ 다른 블록 성공은 goals 실패를 가리지 않음
    assert m.set_block("answer", "A1") is True
    assert "저장 실패 1건" in m.resume_text(3600)
    # ① 같은 초: goals 성공 직후 goals 실패
    assert m.set_block("goals", "G2") is True
    assert "저장 실패" not in m.resume_text(3600)
    fd = _hold(lock)
    assert m.set_block("goals", "G3") is False
    _unhold(fd)
    assert "저장 실패 1건" in m.resume_text(3600)
    assert m.set_block("goals", "G4") is True
    assert "저장 실패" not in m.resume_text(3600)


def test_r375_resume_entry_path_surfaces_first_save_failure(tmp_path):
    """8aef8f89 검토: 실제 resume 진입 경로 — 이력 없음 + next-actions.md 없음 + 미저장 기록만 있음 → 세션 시작 주입에 경고가 나와야 함."""
    import shutil
    sd = tmp_path / ".claude" / "scripts"
    sd.mkdir(parents=True)
    for n in ("resume-last-24h.py", "auto-save-next-actions.py"):
        shutil.copy(ROOT / ".claude" / "scripts" / n, sd / n)
    (tmp_path / ".claude" / "state").mkdir()
    lg = tmp_path / ".claude" / "logs"
    lg.mkdir()
    (lg / "next-actions-unsaved.log").write_text(
        "[2026-12-05T01:00:00] ts=%.6f block=goals pid=1 cmd=goals 미저장: 잠금 대기 초과\n" % time.time(), encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(sd / "resume-last-24h.py")], env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    assert "저장 실패 1건" in r.stdout, (r.stdout[-800:], r.stderr[-800:])


def test_r375_unsaved_warning_meta_corruption_and_fixed_clock(tmp_path, monkeypatch):
    """f49df0aa 검토: 메타 손상(값 문자열·null·목록 · JSON 깨짐) · 메타 교체 실패 → 경고 보존(전체 누락 X) ·
    같은 시각(시계 고정)·시계 역행에서 실패가 성공보다 뒤면 경고 · 같은 블록의 이후 성공 = 더 새로운 완전한 상태라 경고 소멸(의도)."""
    m = _load_module(tmp_path, monkeypatch)
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    lock = m._lock_path()
    monkeypatch.setattr(m, "LOCK_WAIT_SEC", 0.1)

    def fail(block):
        fd = _hold(lock)
        assert m.set_block(block, "X") is False
        _unhold(fd)
    fail("goals")
    meta = m._saved_meta_path()
    for bad in ('{"goals": "abc"}', '{"goals": null}', '{"goals": [1]}', "{깨짐",
                '{"goals": NaN}', '{"goals": Infinity}', '{"goals": "Infinity"}', '{"goals": "nan"}',
                '{"goals": true}'):   # cb70a05a 검토: 변환은 되지만 비교가 경고를 숨기던 값
        meta.write_text(bad, encoding="utf-8")
        assert "저장 실패 1건" in m.resume_text(3600), bad
    # 메타 교체 실패 → 성공 시각이 안 남으면 경고 유지 (숨김 X)
    meta.unlink()
    real = m.os.replace
    monkeypatch.setattr(m.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("meta 교체 실패")) if str(b) == str(meta) else real(a, b))
    assert m.set_block("goals", "G") is True
    assert "저장 실패 1건" in m.resume_text(3600)
    monkeypatch.setattr(m.os, "replace", real)
    # 시계 고정: 같은 시각 성공 → 그 뒤 같은 시각 실패는 «뒤가 아님» 이므로 성공 시각보다 큰 경우만 경고 — 정밀 시각 0.001 차이로 구분
    m._unsaved_log().unlink()                           # 시계 고정 구간은 새 기록부터 (앞 구간은 실제 시각으로 남음)
    clock = [1000.0]
    monkeypatch.setattr(m.time, "time", lambda: clock[0])
    assert m.set_block("goals", "G1") is True
    assert "저장 실패" not in m.resume_text(3600)
    clock[0] = 1000.001
    fail("goals")
    assert "저장 실패 1건" in m.resume_text(3600)
    clock[0] = 999.0                                    # 시계 역행 뒤 성공 → 실패(1000.001)보다 앞 = 경고 유지
    assert m.set_block("goals", "G2") is True
    assert "저장 실패 1건" in m.resume_text(3600)


def test_r375_read_sharing_violation_retried_or_aborts_without_loss(tmp_path, monkeypatch):
    """R375 f59fda98 검토(필수 Windows CI 실패): 잠금 안 읽기가 PermissionError(공유 위반)이면 종전 read_robust 가 «빈 파일» 로 보고
    그 위에 써 다른 세션 지시가 사라졌다 → 짧게 재시도 · 끝내 못 읽으면 갱신 중단(False)·기존 내용 그대로·미저장 기록."""
    m = _load_module(tmp_path, monkeypatch)
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("기존 지시 A\n", encoding="utf-8")
    real = type(m.OUT).read_bytes
    left = {"n": 3}

    def flaky(self):
        if self == m.OUT and left["n"] > 0:
            left["n"] -= 1
            raise PermissionError(13, "공유 위반 주입")
        return real(self)
    monkeypatch.setattr(type(m.OUT), "read_bytes", flaky)
    assert m.update(lambda mn, b: ((mn + "\n" if mn else "") + "새 지시 B", b), "manual") is True
    t = real(m.OUT).decode("utf-8")
    assert "기존 지시 A" in t and "새 지시 B" in t                        # 재시도 후 보존 (빈 내용으로 덮지 않음)
    left["n"] = 10 ** 6                                                    # 계속 거부
    monkeypatch.setattr(m, "time", type("T", (), {"sleep": staticmethod(lambda s: None), "time": staticmethod(__import__("time").time),
                                                  "monotonic": staticmethod(__import__("time").monotonic),
                                                  "strftime": staticmethod(__import__("time").strftime)}))
    before = real(m.OUT)
    assert m.update(lambda mn, b: (mn + "\n새 지시 C", b), "manual") is False
    assert real(m.OUT) == before                                           # 기존 그대로
    log = (tmp_path / ".claude" / "logs" / "next-actions-unsaved.log").read_text(encoding="utf-8")
    assert "읽기 실패" in log


@pytest.mark.skipif(os.name != "nt", reason="Windows 공유 위반 재현")
def test_r375_concurrent_sessions_with_live_reader_keep_all(tmp_path):
    """8 세션 + goals 동시 쓰기 중 다른 프로세스가 파일을 계속 열어 읽음(Windows 는 열린 파일 교체·읽기 충돌) → 지시 전부 보존·잠금 정리."""
    import threading
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    out = st / "next-actions.md"
    out.write_text("시작\n", encoding="utf-8")
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            try:
                with open(out, "rb") as f:
                    f.read()
                    __import__("time").sleep(0.002)
            except OSError:
                pass
    th = threading.Thread(target=reader, daemon=True)
    th.start()
    try:
        for _ in range(2):                                                 # 반복
            procs = [subprocess.Popen([sys.executable, "-X", "utf8", str(SCRIPT), "manual-add", f"r{_}세션{i} 지시"], env=env)
                     for i in range(8)]
            for p in procs:
                p.wait(timeout=120)
            assert all(p.returncode in (0, 1) for p in procs), [p.returncode for p in procs]   # 1 = 실패 명시(보류 보존)
    finally:
        stop.set()
        th.join(5)
    t = _utf8(out) + "".join(_utf8(x) for x in st.glob("next-actions.md.pending.*"))   # 정본 + 보류 파일 = 유실 0
    assert all(f"r{k}세션{i} 지시" in t for k in range(2) for i in range(8)), t
    assert _lock_free(st / "next-actions.md.lock")


def test_r375_replace_denied_keeps_new_content_in_pending_file(tmp_path, monkeypatch):
    """0e15bbec 검토: 제자리 덮어쓰기(원자성 없음) 제거 → 교체가 끝내 거부되면 정본은 기존 그대로 · 새 완전한 내용은 보류 파일로
    원자 보존(지시 유실 0) · 실패 명시(False·미저장 기록에 보류 파일 이름) · 임시 파일 정리 · 부분 내용 노출 없음."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    before = m.OUT.read_bytes()
    real = m.os.replace
    monkeypatch.setattr(m.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("공유 위반")) if str(b) == str(m.OUT) else real(a, b))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    assert m.set_block("goals", "새 목표 블록") is False
    assert m.OUT.read_bytes() == before                                            # 정본 = 기존 그대로 (부분 내용 없음)
    pend = list(st.glob("next-actions.md.pending.*"))
    assert len(pend) == 1 and "새 목표 블록" in _utf8(pend[0]) and "기존 지시" in _utf8(pend[0])   # 완전한 새 내용 보존
    assert not list(st.glob("next-actions.md.tmp.*"))
    log = (tmp_path / ".claude" / "logs" / "next-actions-unsaved.log").read_text(encoding="utf-8")
    assert pend[0].name in log


def test_r375_pending_unique_ids_idempotent_recovery_and_conflict(tmp_path, monkeypatch):
    """abd6da1a 검토: ① 같은 초·같은 pid 두 번 실패 → 보류 파일 2개(고유 ID) ② 교체 가능해진 뒤 다른 블록 갱신 = 보류 먼저 반영(기준 해시 일치)
    후 새 변경 · 지시 누락·중복 0 · 보류 삭제 ③ 이후 정본이 바뀐 보류 = 충돌 → 반영 안 함·보존·resume 경고 ④ 보류 쓰기 실패 = 새 내용 임시 파일 남김."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    real = m.os.replace
    deny = {"on": True}
    monkeypatch.setattr(m.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("공유 위반")) if deny["on"] and str(b) == str(m.OUT) else real(a, b))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    real_sf = m.time.strftime                                                          # 같은 초 고정 (재귀 방지 · 원래 함수 보관)
    monkeypatch.setattr(m.time, "strftime", lambda f, *a: "20261205T000000" if f == "%Y%m%dT%H%M%S" else real_sf(f, *a))
    assert m.update(lambda mn, b: (mn + "\n지시 A", b), "manual") is False
    assert m.update(lambda mn, b: (mn + "\n지시 B", b), "manual") is False
    pend = [p for p in m.pending_files() if not p.name.endswith(".w")]
    assert len(pend) == 2 and len({p.name for p in pend}) == 2                       # ① 고유 이름
    assert "보류 저장 2건" in m.resume_text(3600)
    deny["on"] = False
    assert m.set_block("goals", "목표 G") is True                                      # ② 보류 1건 반영 후 새 변경
    t = _utf8(m.OUT)
    assert t.count("지시 A") + t.count("지시 B") == 1 and "목표 G" in t and t.count("기존 지시") == 1
    left = [p for p in m.pending_files() if not p.name.endswith(".w")]
    assert len(left) == 1                                                             # ③ 둘째는 기준이 달라져 충돌 → 보존
    assert "보류 저장 1건" in m.resume_text(3600)
    assert m.set_block("goals", "목표 H") is True
    assert len([p for p in m.pending_files() if not p.name.endswith(".w")]) == 1        # 충돌은 계속 보존 (임의 반영 X)
    # ④ 보류 쓰기 실패
    deny["on"] = True
    monkeypatch.setattr(m, "_write_pending", lambda *a: (_ for _ in ()).throw(OSError("디스크")))
    assert m.update(lambda mn, b: (mn + "\n지시 C", b), "manual") is False
    kept = list(st.glob("next-actions.md.unsaved.*"))
    assert len(kept) == 1 and "지시 C" in _utf8(kept[0])


def test_r375_lock_timeout_manual_add_intent_kept_and_applied_once(tmp_path, monkeypatch):
    """게이트 부하 실측(16 동시 manual-add 중 1건 유실): 잠금 대기 초과·동시 변경 반복 실패에도 덧붙일 줄을 의도 보류 파일로 보존 →
    다음 갱신이 잠금 아래 1회만 반영 (재반영·중복 X) · 의도 파일 삭제."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    monkeypatch.setattr(m, "_acquire", lambda: False)
    assert m.main(["x", "manual-add", "잃으면 안 되는 지시"]) == 1
    pend = [p for p in m.pending_files() if not p.name.endswith(".w")]
    assert len(pend) == 1 and "잃으면 안 되는 지시" in pend[0].read_text(encoding="utf-8")
    assert "잃으면 안 되는 지시" not in m.OUT.read_text(encoding="utf-8")                # 정본은 그대로
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert m.main(["x", "manual-add", "다음 지시"]) == 0
    t = m.OUT.read_text(encoding="utf-8")
    assert t.count("잃으면 안 되는 지시") == 1 and "다음 지시" in t and not m.pending_files()
    # 00470769: 같은 문구 «재요청»(새 의도 ID) = 또 덧붙임 · 같은 의도 «재생»(이미 적용한 ID) = 건너뜀
    m._write_intent({"manual_add": "다음 지시"}, "manual")
    assert m.main(["x", "manual-add", "셋째"]) == 0
    assert m.OUT.read_text(encoding="utf-8").count("다음 지시") == 2 and not m.pending_files()
    eid = m._INTENT_MARK.findall(m.OUT.read_text(encoding="utf-8"))[-1]                 # def4400d: 적용 ID = 정본 안 표식
    pf = m.OUT.with_name(m.OUT.name + ".pending.20990101T000000.1." + eid)
    pf.write_text(m.json.dumps({"id": eid, "label": "manual", "at": 0, "manual_add": "다음 지시"}), encoding="utf-8")
    assert m.main(["x", "manual-add", "넷째"]) == 0
    assert m.OUT.read_text(encoding="utf-8").count("다음 지시") == 2 and not pf.exists()   # 재생 = 중복 X · 파일 정리


def test_r375_0047_intent_recheck_external_edit_w_recovery_and_write_failure(tmp_path, monkeypatch):
    """00470769: 의도 반영 직전 외부 편집 = 덮지 않고 의도 보존 · 중간 종료로 남은 .w(완전 JSON·30초+) = 복구 · 임시 쓰기 실패 = 의도 보존·rc 1."""
    import os as _os
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존\n", encoding="utf-8")
    m._write_intent({"manual_add": "보존할 지시"}, "manual")
    real = m._read_bytes_retry
    calls = {"n": 0}

    def edited(path, tries=40):                       # 반영 직전 재확인 읽기 때 외부 편집이 낀 것처럼
        calls["n"] += 1
        b = real(path, tries)
        return (b or b"") + "외부 편집\n".encode("utf-8") if calls["n"] == 2 else b
    monkeypatch.setattr(m, "_read_bytes_retry", edited)
    m._acquire()
    try:
        assert m._recover_pending() == 0
    finally:
        m._release()
    monkeypatch.setattr(m, "_read_bytes_retry", real)
    assert [p for p in m.pending_files() if not p.name.endswith(".w")]                      # 의도 보존
    assert "보존할 지시" not in m.OUT.read_text(encoding="utf-8")
    assert m.main(["x", "manual-add", "다음"]) == 0
    assert m.OUT.read_text(encoding="utf-8").count("보존할 지시") == 1
    w = m.OUT.with_name(m.OUT.name + ".pending.20990101T000000.1.abc.w")
    w.write_text(m.json.dumps({"id": "abc", "label": "manual", "at": 0, "manual_add": "중간 종료 지시"}), encoding="utf-8")
    old = __import__("time").time() - 120
    _os.utime(w, (old, old))
    assert m.main(["x", "manual-add", "그다음"]) == 0
    assert "중간 종료 지시" in m.OUT.read_text(encoding="utf-8") and not w.exists()
    real_wt = m.Path.write_text
    monkeypatch.setattr(m.Path, "write_text", lambda self, *a, **k: (_ for _ in ()).throw(OSError("디스크 가득"))
                        if ".tmp." in self.name else real_wt(self, *a, **k))
    assert m.main(["x", "manual-add", "디스크 실패 지시"]) == 1
    monkeypatch.setattr(m.Path, "write_text", real_wt)
    assert any("디스크 실패 지시" in p.read_text(encoding="utf-8") for p in m.pending_files() if not p.name.endswith(".w"))


def test_r375_0047_acquire_waits_for_busy_lock_and_conflict_pending_applies_line(tmp_path, monkeypatch):
    """00470769 후속: 잠금이 잠시 다른 주인에게 있으면 기한 안 재시도 ·
    교체 거부로 남은 전체 내용 보류의 기준 해시가 어긋나도 manual-add 의도로 줄 단위 반영 (영영 미반영 X)."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존\n", encoding="utf-8")
    pl = m._pl()
    real_try = pl.try_lock
    n = {"k": 0}

    def flaky(path):
        if n["k"] < 3:                                              # 다른 주인이 잠깐 쥔 상태 3회
            n["k"] += 1
            return None
        return real_try(path)
    monkeypatch.setattr(pl, "try_lock", flaky)
    assert m._acquire() is True and n["k"] == 3
    m._release()
    monkeypatch.setattr(pl, "try_lock", real_try)
    tmp = m.OUT.with_name("x.tmp")
    tmp.write_text("# 옛 기준 위 전체 내용\n", encoding="utf-8")
    m._write_pending(tmp, b"other-base", "manual", {"manual_add": "충돌 보류 지시"})          # 기준 해시 불일치
    assert m.main(["x", "manual-add", "다음"]) == 0
    t = m.OUT.read_text(encoding="utf-8")
    assert "충돌 보류 지시" in t and "옛 기준 위 전체 내용" not in t and not m.pending_files()


def test_r375_0047_unexpected_exception_keeps_intent(tmp_path, monkeypatch):
    """예기치 못한 예외로 끝나도(fatal) manual-add 지시는 의도 보류로 남는다 (rc 1 = 실패 명시 + 보존)."""
    import subprocess as _sp
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "next-actions.md").write_text("시작\n", encoding="utf-8")
    (st / "next-actions.md.lock").mkdir()                                                    # 잠금 자리에 폴더 = 비정상 상태
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    r = _sp.run([sys.executable, "-X", "utf8", str(SCRIPT), "manual-add", "예외에도 남길 지시"], env=env, capture_output=True,
                timeout=120)
    assert r.returncode == 1
    blob = "".join(p.read_text(encoding="utf-8") for p in st.glob("next-actions.md.pending.*"))
    assert "예외에도 남길 지시" in blob or "예외에도 남길 지시" in (st / "next-actions.md").read_text(encoding="utf-8")


def test_r375_def4400d_marker_single_commit_legacy_id_and_retry_recheck(tmp_path, monkeypatch):
    """def4400d: 적용 표식이 정본과 같은 교체로 기록 → 교체 직후 종료(보류 남음) 재생 중복 X · ID 없는 옛 보류도 반영(지우기만 X) ·
    교체 재시도 중 외부 편집 = 덮지 않고 최신 위에 다시."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존\n", encoding="utf-8")
    m._write_intent({"manual_add": "표식 지시"}, "manual")
    pend = [p for p in m.pending_files() if not p.name.endswith(".w")][0]
    keep = pend.read_bytes()
    assert m.main(["x", "manual-add", "다음"]) == 0
    pend.write_bytes(keep)                                                                   # 교체 직후 종료로 보류가 남은 상황
    assert m.main(["x", "manual-add", "그다음"]) == 0
    assert m.OUT.read_text(encoding="utf-8").count("표식 지시") == 1 and not pend.exists()
    legacy = m.OUT.with_name(m.OUT.name + ".pending.20990101T000000.1.legacy")
    legacy.write_text(m.json.dumps({"label": "manual", "manual_add": "옛 형식 지시"}), encoding="utf-8")
    assert m.main(["x", "manual-add", "셋째"]) == 0
    assert "옛 형식 지시" in m.OUT.read_text(encoding="utf-8") and not legacy.exists()
    real = m.os.replace
    n = {"k": 0}

    def deny_then_edit(a, b):
        if str(b) == str(m.OUT) and n["k"] == 0:
            n["k"] = 1
            with open(m.OUT, "a", encoding="utf-8") as f:                                     # 재시도 사이 외부 편집
                f.write("외부 편집 줄\n")
            raise PermissionError("공유 위반")
        return real(a, b)
    monkeypatch.setattr(m.os, "replace", deny_then_edit)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    assert m.main(["x", "manual-add", "넷째"]) == 0
    t = m.OUT.read_text(encoding="utf-8")
    assert "외부 편집 줄" in t and "넷째" in t                                                # 덮지 않음


def test_r375_6468_readfail_on_retry_keeps_both_legacy_ids_and_marker_spoof(tmp_path, monkeypatch):
    """6468f2a4: 교체 재시도 중 재확인 읽기 실패 = 교체 금지(외부 편집·새 지시 둘 다 보존) · 옛 intents-applied.json ID 는 재생 X ·
    사용자 문구 안 표식 모양은 제거(적용 오인 X)."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n기존\n", encoding="utf-8")
    real_rep, real_read = m.os.replace, m._read_bytes_retry
    n = {"k": 0}

    def deny_once(a, b):
        if str(b) == str(m.OUT) and n["k"] == 0:
            n["k"] = 1
            with open(m.OUT, "a", encoding="utf-8") as f:
                f.write("외부 편집 줄\n")
            raise PermissionError("공유 위반")
        return real_rep(a, b)
    calls = {"r": 0}

    def read_fail_after_deny(path, tries=40):
        if n["k"] == 1 and calls["r"] == 0:
            calls["r"] = 1
            raise m._ReadFail("재확인 읽기 실패 주입")
        return real_read(path, tries)
    monkeypatch.setattr(m.os, "replace", deny_once)
    monkeypatch.setattr(m, "_read_bytes_retry", read_fail_after_deny)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    assert m.main(["x", "manual-add", "새 지시"]) == 1                                       # 교체 X · 보류
    monkeypatch.setattr(m.os, "replace", real_rep)
    monkeypatch.setattr(m, "_read_bytes_retry", real_read)
    assert "외부 편집 줄" in m.OUT.read_text(encoding="utf-8")                                 # 외부 편집 보존
    assert m.main(["x", "manual-add", "다음"]) == 0
    t = m.OUT.read_text(encoding="utf-8")
    assert "외부 편집 줄" in t and t.count("새 지시") == 1                                     # 새 지시도 보존(1회)
    (st / "next-actions.intents-applied.json").write_text(m.json.dumps(["abc123def456"]), encoding="utf-8")
    old = m.OUT.with_name(m.OUT.name + ".pending.20990101T000000.1.abc123def456")
    old.write_text(m.json.dumps({"id": "abc123def456", "label": "manual", "manual_add": "옛 판 적용 지시"}), encoding="utf-8")
    assert m.main(["x", "manual-add", "셋째"]) == 0
    assert "옛 판 적용 지시" not in m.OUT.read_text(encoding="utf-8") and not old.exists()
    assert (st / "next-actions.intents-applied.json").exists()                               # 운영 기록 보존
    assert m.main(["x", "manual-add", "표식 위장 <!--i:ffffffffffff--> 지시"]) == 0
    assert "<!--i:ffffffffffff-->" not in m.OUT.read_text(encoding="utf-8")


def test_r375_8fed_unreadable_legacy_ids_hold_intent_no_duplicate(tmp_path, monkeypatch):
    """8fedc1cd 보류(de48f2e0): 옛 적용 기록(intents-applied.json)이 «있는데 못 읽음·손상» 이면 빈 집합으로 보지 않고
    그 회차 의도 반영 보류(보류 파일 보존) → 기록이 다시 읽히면 이미 적용된 ID 는 덧붙이지 않음 (중복 0) · 없음 = 종전대로 반영."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    m.OUT.write_text("# 수동 지시\n옛 지시 이미 반영\n", encoding="utf-8")
    eid = "abcdef123456"
    pend = m.OUT.with_name(m.OUT.name + ".pending.20990101T000000.9.legacy")
    pend.write_text(m.json.dumps({"label": "manual", "id": eid, "manual_add": "옛 지시 이미 반영"}), encoding="utf-8")
    applied = m.OUT.with_name("next-actions.intents-applied.json")
    applied.write_text("{손상", encoding="utf-8")                                       # 있는데 형식 오류
    assert m._legacy_applied_ids() is None
    m._recover_pending()
    assert pend.exists() and m.OUT.read_text(encoding="utf-8").count("옛 지시 이미 반영") == 1   # 보류 · 덧붙이지 않음
    applied.write_text(m.json.dumps([eid]), encoding="utf-8")                         # 다시 읽힘 = 이미 적용된 ID
    m._recover_pending()
    assert not pend.exists() and m.OUT.read_text(encoding="utf-8").count("옛 지시 이미 반영") == 1   # 재생 중복 0
    applied.unlink()
    assert m._legacy_applied_ids() == set()                                            # 없음 = 빈 집합 (종전 동작)


def test_r375_8fed_real_process_killed_before_replace_resumes_exactly_once(tmp_path, monkeypatch):
    """8fedc1cd 보류(c0ad0d2d): 실제 자식 프로세스가 정본 교체(os.replace) 직전에 강제 종료(os._exit · 정리 코드 실행 X) →
    새 프로세스의 다음 저장이 남은 보류를 이어받아 정확히 1번 반영 · 기존 지시 보존 · 보류 파일 정리."""
    import subprocess as sp
    import sys as _sys
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    out = st / "next-actions.md"
    out.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    child = (
        "import importlib.util, os, sys\n"
        f"spec = importlib.util.spec_from_file_location('na', r'{SCRIPT}')\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "real = os.replace\n"
        "def die(a, b):\n"
        "    if str(b) == str(m.OUT):\n"
        "        os._exit(9)\n"
        "    return real(a, b)\n"
        "m.os.replace = die\n"
        "m.main(['x', 'manual-add', '죽기 직전 지시'])\n"
    )
    env = dict(__import__("os").environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = sp.run([_sys.executable, "-X", "utf8", "-c", child], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 9                                                            # 실제 강제 종료
    assert "죽기 직전 지시" not in out.read_text(encoding="utf-8")                        # 정본은 교체 전 그대로
    m = _load_module(tmp_path, monkeypatch)
    assert [p for p in m.pending_files() if not p.name.endswith(".w")] or list(st.glob("next-actions.md.pending.*.w"))
    monkeypatch.setattr(m.time, "time", lambda: 10 ** 10)                              # .w 채택 최소 경과 시간 충족
    assert m.main(["x", "manual-add", "재시작 후 지시"]) == 0
    assert m.main(["x", "manual-add", "한 번 더"]) == 0
    t = out.read_text(encoding="utf-8")
    assert t.count("죽기 직전 지시") == 1 and "재시작 후 지시" in t and "기존 지시" in t
    assert not [p for p in m.pending_files() if not p.name.endswith(".w")]


def test_manual_add_goes_on_top_where_resume_reads(tmp_path):
    """2026-12-11: 맨 아래에 붙은 인계는 재개 훅(앞 4,000자만 실음)에 안 실려 아무도 못 봤다."""
    m = _load(tmp_path)
    m.OUT.write_text("- 옛 지시\n" + "- 긴 옛 기록 " * 2000 + "\n", encoding="utf-8")
    m.set_block("answer", "- 자동")
    assert m.main(["x", "manual-add", "새 인계 첫 동작"]) == 0
    assert m.main(["x", "manual-add", "- 더 새 인계"]) == 0
    head = m.resume_text(3600)[:4000]
    assert head.index("- 더 새 인계") < head.index("- 새 인계 첫 동작") < head.index("- 옛 지시")
    assert "- - " not in head
    assert "긴 옛 기록" in _utf8(m.OUT) and "- 자동" in _utf8(m.OUT)


def test_r375_0349_fsync_failure_never_replaces_and_keeps_intent(tmp_path, monkeypatch):
    """0349 잔여 (12-13 판정 «fsync 실패 … 증거 미확인»): 정본 교체 경로 3곳(갱신·보류 복구 2) 모두 임시 파일 fsync 뒤에만 교체.
    ① 의도 선기록(WAL)은 성공·그 뒤 fsync 실패 → 정본 그대로 · 임시 파일 잔존 0 · 보류 의도 보존 · 실패 종료
    ② 원인 해소 뒤 다음 실행 → 보류 지시 정확히 1번 반영 · 정본 교체 직전에 fsync."""
    m = _load_module(tmp_path, monkeypatch)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    na = st / "next-actions.md"
    na.write_text("# 수동 지시\n기존 지시\n", encoding="utf-8")
    real_fsync, calls, order = m.os.fsync, [], []

    def bad_fsync(fd):                                                            # 첫 호출(의도 선기록)만 성공 · 이후 정본용 fsync 전부 실패
        calls.append(fd)
        if len(calls) >= 2:
            raise OSError(5, "입출력 오류 (주입)")
        return real_fsync(fd)
    monkeypatch.setattr(m.os, "fsync", bad_fsync)
    assert m.main(["x", "manual-add", "새 지시"]) not in (0, None)
    assert _utf8(na).replace("\r\n", "\n") == "# 수동 지시\n기존 지시\n"        # 보류 복구·갱신 어느 경로로도 교체 안 됨
    assert not list(st.glob("next-actions.md.tmp.*"))                             # 덜 쓰인 임시 파일 잔존 0
    assert [p for p in st.glob("next-actions.md.pending.*") if not p.name.endswith(".w")]   # 의도 보존
    monkeypatch.setattr(m.os, "fsync", lambda fd: (order.append("fsync"), real_fsync(fd))[1])
    real_replace = m.os.replace
    monkeypatch.setattr(m.os, "replace", lambda a, b: (order.append("replace:" + Path(b).name), real_replace(a, b))[1])
    assert m.main(["x", "manual-add", "다른 지시"]) in (0, None)
    text = _utf8(na)
    assert text.count("새 지시") == 1 and "다른 지시" in text and "기존 지시" in text   # 보류 지시 정확히 1번 반영
    i = order.index("replace:next-actions.md")
    assert order[i - 1] == "fsync"                                                # 정본 교체 바로 전에 디스크 반영


def test_02e1_undecodable_manual_line_bytes_preserved(tmp_path):
    """R375 02e1b556 «비UTF8지시손실» (퍼징 NA-existing-bad8 재현): UTF-8·cp949 둘 다 아닌 바이트가 든 수동 지시 줄은
    U+FFFD 로 바뀌지 않고 원 바이트 그대로 · 같은 파일의 정상 줄·cp949 줄은 UTF-8 로 · 새 지시도 반영."""
    m = _load(tmp_path)
    bad = b"- \xff\xfe\xfd \xc0\x80 \xe0\x80"
    raw = bad + b"\n" + "- 정상 지시".encode("utf-8") + b"\n" + "- 옛 cp949 지시".encode("cp949") + b"\n"
    m.OUT.write_bytes(raw)
    assert m.main(["x", "manual-add", "새 지시 B"]) == 0
    after = m.OUT.read_bytes()
    assert bad in after                                                   # 원 바이트 보존
    assert "�".encode("utf-8") not in after                          # 치환 문자로 바꿔 쓰지 않음
    assert "- 정상 지시".encode("utf-8") in after and "- 옛 cp949 지시".encode("utf-8") in after and "새 지시 B".encode("utf-8") in after


@pytest.mark.parametrize("age_h,cleared", [(7, True), (1, False)])
def test_stale_auto_answer_cleared_when_no_sections(tmp_path, monkeypatch, age_h, cleared):
    """12-26 결함 점검 영역5: 섹션 없는 답만 이어지면 «gate112 결과로 확인 → gate113» 옛 안내가 하루 넘게 남았다
    → 마지막으로 쓴 지 6시간 지난 자동 칸은 비운다 · 수동 지시는 그대로 (ASNA_SRC 로 옛 판 역검증)."""
    if os.environ.get("ASNA_SRC"):
        monkeypatch.setattr(sys.modules[__name__], "SCRIPT", Path(os.environ["ASNA_SRC"]))
    m = _load(tmp_path)
    m.set_block("answer", "### 다음 작업\n- 옛 안내")
    assert m.main(["x", "manual-add", "수동 지시 유지"]) == 0
    meta = m._saved_meta_path()
    d = json.loads(meta.read_text(encoding="utf-8"))
    d["answer"] = time.time() - age_h * 3600
    meta.write_text(json.dumps(d), encoding="utf-8")
    monkeypatch.setattr(m, "_latest_assistant_content", lambda: "섹션 머리 없는 짧은 답입니다.")
    assert m.cmd_answer() == 0
    text = _utf8(m.OUT)
    assert ("옛 안내" not in text) is cleared
    assert "수동 지시 유지" in text


def test_a4_manual_add_future_stamp_replaced_with_real_time(tmp_path):
    """12-27 결함 점검 영역4 #3: manual-add 앞머리 시각이 미래(추측)면 실제 시각으로 바뀐다 · 과거·현재 시각은 그대로."""
    from datetime import datetime
    m = _load(tmp_path)
    now = datetime(2026, 12, 27, 3, 43, 6)
    out = m._fix_future_stamp("12-27 04:25 ee9343bb 고침", now)
    assert out == "12-27 03:43 ee9343bb 고침 (적힌 시각 12-27 04:25 은 미래라 실제 기록 시각으로 바꿈)"
    assert m._fix_future_stamp("12-27 03:44 정정", now) == "12-27 03:44 정정"
    assert m._fix_future_stamp("12-27 03:20 옛 기록", now) == "12-27 03:20 옛 기록"
    assert m._fix_future_stamp("시각 없는 줄", now) == "시각 없는 줄"

def test_v89_future_stamp_year_boundary_and_formats(tmp_path):
    """89차 #4·#5: 연초에 적은 전날(12-31) 기록은 과거라 그대로 · 연말에 적은 다음 해(01-01) 추측은 미래라 교정 ·
    초 포함·줄 끝 시각도 교정."""
    from datetime import datetime
    m = _load(tmp_path)
    assert m._fix_future_stamp("12-31 23:58 어제 기록", datetime(2027, 1, 1, 0, 1)) == "12-31 23:58 어제 기록"
    assert m._fix_future_stamp("01-01 00:30 추측", datetime(2026, 12, 31, 23, 50)).startswith("12-31 23:50 추측")
    assert m._fix_future_stamp("12-27 09:00:00 추측", datetime(2026, 12, 27, 4, 0)).startswith("12-27 04:00 추측")
    assert m._fix_future_stamp("12-27 09:00", datetime(2026, 12, 27, 4, 0)).startswith("12-27 04:00 (적힌 시각")

def test_v90_future_stamp_formats_and_past_window(tmp_path):
    """90차 #1·#2·#4: 연도 포함·목록 기호·한 자리 시 꼴도 교정 · 6개월 전 날짜(연도 없음)는 지난 기록이라 그대로."""
    from datetime import datetime
    m = _load(tmp_path)
    now = datetime(2026, 12, 27, 4, 0)
    assert m._fix_future_stamp("2026-12-27 09:00 추측", now).startswith("12-27 04:00 추측 (적힌 시각 2026-12-27 09:00")
    assert m._fix_future_stamp("- 12-27 09:00 추측", now).startswith("- 12-27 04:00 추측 (적힌 시각 12-27 09:00 ")
    assert m._fix_future_stamp("12-27 9:00 추측", now).startswith("12-27 04:00 추측")
    assert m._fix_future_stamp("06-20 09:00 지난 결정", now) == "06-20 09:00 지난 결정"
    assert m._fix_future_stamp("2026-06-20 09:00 지난 결정", now) == "2026-06-20 09:00 지난 결정"


def test_v90_fatal_after_pre_intent_does_not_duplicate(tmp_path):
    """90차 #3: manual-add 가 의도 보류를 먼저 쓴 뒤 예외로 끝나면 fatal 경로가 보류를 한 번 더 써서
    다음 갱신 때 같은 지시가 2줄 붙었다 → 보류는 1개 · 재생 뒤 1줄."""
    import subprocess as _sp
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "next-actions.md").write_text("시작\n", encoding="utf-8")
    src = SCRIPT.read_text(encoding="utf-8")
    lib = str(SCRIPT.parent / "lib")
    src = src.replace('os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")', repr(lib), 1)
    src = src.replace('if __name__ == "__main__":', 'def update(*a, **k):\n    raise RuntimeError("주입")\n\n\nif __name__ == "__main__":', 1)
    cp = tmp_path / "asna_fatal.py"
    cp.write_text(src, encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    r = _sp.run([sys.executable, "-X", "utf8", str(cp), "manual-add", "한 번만 남길 지시"], env=env, capture_output=True, timeout=120)
    assert r.returncode == 1
    pend = [p for p in st.glob("next-actions.md.pending.*") if not p.name.endswith(".w")]
    assert len(pend) == 1, [p.name for p in pend]
    m = _load(tmp_path)
    assert m.main(["x", "manual-add", "다음"]) == 0
    assert m.OUT.read_text(encoding="utf-8").count("한 번만 남길 지시") == 1


def test_v91_manual_add_marker_removed_without_double_space(tmp_path, monkeypatch):
    """91차 #5: 정상 manual-add 경로에서 사용자가 넣은 표식 모양을 지운 자리에 공백 두 칸('앞  뒤')이 남았다
    (fatal 경로만 정리됨) → 한 칸 (ASNA_SRC 로 옛 판 역검증)."""
    if os.environ.get("ASNA_SRC"):
        monkeypatch.setattr(sys.modules[__name__], "SCRIPT", Path(os.environ["ASNA_SRC"]))
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "next-actions.md").write_text("시작\n", encoding="utf-8")
    m = _load(tmp_path)
    assert m.main(["x", "manual-add", "앞 <!--i:0123456789ab--> 뒤"]) == 0
    body = m.OUT.read_text(encoding="utf-8")
    assert ("앞 뒤" in body, "앞  뒤" in body) == (True, False), body
