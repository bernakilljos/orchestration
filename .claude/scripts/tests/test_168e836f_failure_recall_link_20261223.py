"""R375 168e836fb6a93466 «오류 학습 소비자» (12-23 독립 부분 판정): 워커 실패 훅은 failure-patterns.json 의 failures[] 에 쓰고
/recall·/learn·/summarize 는 patterns[] 만 읽어, 기록이 성공해도 조회가 0건이던 것.
계약: 실패 원문(failures[])은 그대로 · 같은 파일 patterns[] 에 정규화 후보(FP-AUTO-*)가 올라가 실제 /recall 문서의 검색 코드로 찾힌다.
반례: 같은 실패 중복 · 동시 기록 · 저장 실패(기존 내용 보존) · 무관한 실패가 섞이지 않음 · 기존 형식(사람이 쓴 patterns·옛 목록) 보존.
역검증: R168E836F_HOOK / R168E836F_RECALL 로 수정 전 사본을 지정. 기록은 tmp 프로젝트에만."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("R168E836F_HOOK") or ROOT / "plugins" / "exec_learning" / "hooks" / "hook-worker-failure.sh")
RECALL = Path(os.environ.get("R168E836F_RECALL") or ROOT / "plugins" / "exec_learning" / "commands" / "recall.md")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _env(proj):
    return {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}


def _payload(cmd="claude-auto audit", err="Exit code 7\nMissing dependency foo at line 12", tid="toolu_A", **kw):
    return {"session_id": "s1", "hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
            "tool_input": {"command": cmd}, "tool_use_id": tid, "error": err, "is_interrupt": False, **kw}


def _hook(proj, payload):
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload).encode("utf-8"), capture_output=True, env=_env(proj), timeout=120)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _file(proj):
    return proj / ".claude" / "learning" / "failure-patterns.json"


def _data(proj):
    return json.loads(_file(proj).read_text(encoding="utf-8"))


def _seed(proj, obj=None):
    d = proj / ".claude" / "learning"
    d.mkdir(parents=True, exist_ok=True)
    (d / "optimization-rules.json").write_text('{"rules": []}', encoding="utf-8")
    if obj is not None:
        _file(proj).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _recall(proj, keyword):
    """실제 /recall 문서의 검색 코드 블록을 그대로 실행 (소비자 = 문서 안 코드)."""
    code = re.search(r"```python\n(.*?)```", RECALL.read_text(encoding="utf-8"), re.S).group(1).replace("$ARGUMENTS", keyword)
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=str(proj), capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")


def _context_line(doc: Path, proj, label):
    """명령 문서 Context 의 !`…` 한 줄을 실제 셸로 실행."""
    line = next(l for l in doc.read_text(encoding="utf-8").splitlines() if l.startswith(f"- {label}"))
    cmd = re.search(r"!`(.*)`", line).group(1)
    r = subprocess.run([BASH, "-c", cmd], cwd=str(proj), capture_output=True, timeout=60)
    return r.stdout.decode("utf-8", "replace").strip()


def test_normal_failure_still_recorded_in_failures(tmp_path):
    """정상 입력 · 기존 계약(수정 전 판도 통과): 실패 원문은 failures[] 에 그대로."""
    _seed(tmp_path)
    rc, out = _hook(tmp_path, _payload())
    assert rc == 0 and "기록됨" in out
    e = _data(tmp_path)["failures"][-1]
    assert e["exit_code"] == 7 and "Missing dependency" in e["stderr_snippet"] and e["tool_use_id"] == "toolu_A"
    assert e["command"] == "claude-auto audit" and e["session"] == "s1"


def test_recorded_failure_is_found_by_recall(tmp_path):
    _seed(tmp_path)
    _hook(tmp_path, _payload())
    rc, out = _recall(tmp_path, "missing dependency")
    assert rc == 0, out
    assert "실패 패턴: 1개" in out and "FP-AUTO-" in out and "claude-auto" in out
    d = _data(tmp_path)
    p = d["patterns"][0]
    assert p["count"] == 1 and p["status"] == "candidate" and d["failures"][0]["pattern_id"] == p["id"]
    assert "FP-AUTO-" in _context_line(RECALL, tmp_path, "실패 패턴")


def test_same_failure_not_duplicated(tmp_path):
    _seed(tmp_path)
    _hook(tmp_path, _payload(tid="toolu_A"))
    _hook(tmp_path, _payload(tid="toolu_A"))                    # 같은 도구 호출이 두 번 전달
    d = _data(tmp_path)
    assert len(d["failures"]) == 1 and len(d["patterns"]) == 1 and d["patterns"][0]["count"] == 1
    _hook(tmp_path, _payload(tid="toolu_B", err="Exit code 7\nMissing dependency foo at line 99"))   # 같은 종류 · 숫자만 다름
    d = _data(tmp_path)
    assert len(d["failures"]) == 2 and len(d["patterns"]) == 1 and d["patterns"][0]["count"] == 2


def test_unrelated_failures_do_not_mix(tmp_path):
    _seed(tmp_path)
    _hook(tmp_path, _payload(tid="t1"))
    _hook(tmp_path, _payload(cmd="codex-auto 4", err="Exit code 1\nquota exceeded for model", tid="t2"))
    _hook(tmp_path, _payload(cmd="pytest -q", err="Exit code 1\nassert missing dependency", tid="t3"))       # 워커 아님 = 기록 대상 아님
    _hook(tmp_path, _payload(cmd="gemini-auto x", err="user interrupt", tid="t4", is_interrupt=True))         # 사용자 중단 = 패턴 아님
    d = _data(tmp_path)
    assert len(d["patterns"]) == 2 and [f["tool_use_id"] for f in d["failures"]] == ["t1", "t2", "t4"]
    assert "pattern_id" not in d["failures"][2]
    _, a = _recall(tmp_path, "missing dependency")
    _, b = _recall(tmp_path, "quota exceeded")
    _, c = _recall(tmp_path, "no-such-keyword-zzz")
    assert "실패 패턴: 1개" in a and "claude-auto" in a and "codex-auto" not in a
    assert "실패 패턴: 1개" in b and "codex-auto" in b and "claude-auto" not in b
    assert "실패 패턴: 0개" in c


def test_concurrent_records_all_kept(tmp_path):
    _seed(tmp_path)
    n = 6
    # 12-27 b31 게이트: 전체 회귀 부하에서 훅 6초 예산을 넘겨 «기록 안 됨»(정직한 실패 알림)으로 떨어짐(HEAD 판도 같음) — 이 시험은 동시 기록 보존을 보므로 예산만 넉넉히
    env = {**_env(tmp_path), "HWF_BUDGET_SEC": "60"}
    procs = [subprocess.Popen([BASH, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
             for _ in range(n)]
    for i, p in enumerate(procs):
        p.stdin.write(json.dumps(_payload(tid=f"toolu_C{i}")).encode("utf-8"))
        p.stdin.close()
    outs = [p.stdout.read().decode("utf-8", "replace") for p in procs]
    for p in procs:
        p.wait(timeout=120)
    saved = sum("기록됨" in o for o in outs)
    d = _data(tmp_path)                                         # 파일은 항상 온전한 JSON
    assert len(d["failures"]) == saved and len({f["tool_use_id"] for f in d["failures"]}) == saved
    assert len(d["patterns"]) == 1 and d["patterns"][0]["count"] == saved
    assert saved == n, outs
    learn = tmp_path / ".claude" / "learning"
    assert not list(learn.glob("*.tmp.*")), list(learn.glob("*.tmp.*"))      # 임시 파일은 어느 OS 든 남지 않음
    locks = list(learn.glob("*.lock"))
    if os.name == "nt":
        assert not locks, locks                                              # Windows: 아무도 기다리지 않으면 잠금 파일을 지움
    else:
        # R375#6 C 묶음 (12-27): 훅은 POSIX 에서 열린 잠금 파일을 지우면 두 잠금이 생겨 상호 배제가 깨지므로 일부러 남긴다
        #   (hook-worker-failure.sh 끝 finally) → 이 시험이 Windows 동작만 기대해 Linux CI 3.12~3.14 에서 실패했다.
        #   POSIX 계약 = 파일은 남아도 아무도 쥐고 있지 않음 (다음 기록이 바로 잡을 수 있음)
        import fcntl
        for lk in locks:
            with open(lk, "a+b") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)      # 쥔 프로세스가 남아 있으면 BlockingIOError
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


@pytest.mark.skipif(os.name != "nt", reason="공유 거부로 여는 것은 Windows 전용")
def test_lock_file_briefly_unopenable_is_retried_not_dropped(tmp_path):
    """먼저 끝난 기록이 잠금 파일을 지우는 순간처럼 잠깐 못 여는 동안 기록을 버리지 않고 기다렸다가 저장한다."""
    import ctypes
    import threading
    import time
    _seed(tmp_path)
    lk = tmp_path / ".claude" / "learning" / "failure-patterns.json.lock"
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateFileW(str(lk), 0x80000000, 0, None, 2, 0x80, None)              # 공유 없음 = 다른 프로세스가 열면 거부
    p = subprocess.Popen([BASH, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**_env(tmp_path), "HWF_BUDGET_SEC": "60"})
    try:
        p.stdin.write(json.dumps(_payload()).encode("utf-8"))
        p.stdin.close()
        t_end = time.time() + 8                                                  # 옛 판은 이 사이에 «저장 실패» 로 끝난다
        while time.time() < t_end and p.poll() is None:
            time.sleep(0.1)
        early = p.poll() is not None
    finally:
        threading.Thread(target=k.CloseHandle, args=(h,)).start()
    out = p.stdout.read().decode("utf-8", "replace")
    p.wait(timeout=90)
    assert (early, "기록됨" in out, len(_data(tmp_path)["failures"])) == (False, True, 1), out


def test_save_failure_keeps_existing_content_and_is_not_reported_saved(tmp_path):
    _seed(tmp_path)
    broken = '{"patterns": [{"id": "FP-001", "trigger": "수동 패턴", "fix": "고침"}], "failures": ['    # 잘린 JSON
    _file(tmp_path).write_text(broken, encoding="utf-8")
    rc, out = _hook(tmp_path, _payload())
    assert rc == 0 and "저장 실패" in out and "기록됨" not in out
    assert _file(tmp_path).read_text(encoding="utf-8") == broken   # 해석 못 한 파일을 빈 구조로 덮어쓰지 않음


def test_existing_formats_preserved(tmp_path):
    manual = {"id": "FP-001", "category": "코드", "trigger": "수동 패턴", "symptom": "s", "root_cause": "r", "fix": "수동 해결",
              "prevention": "p", "date": "2026-12-01", "count": 3}
    old_fail = {"ts": "2026-12-22T00:00:00Z", "command": "gemini-auto verify", "exit_code": 3, "stderr_snippet": "old failure text",
                "session": "s0", "tool_use_id": "toolu_OLD", "is_interrupt": False}
    _seed(tmp_path, {"patterns": [manual], "failures": [old_fail], "extra": {"keep": 1}})
    _hook(tmp_path, _payload())
    d = _data(tmp_path)
    assert d["patterns"][0] == manual and d["extra"] == {"keep": 1}
    assert {k: v for k, v in d["failures"][0].items() if k != "pattern_id"} == old_fail
    assert len(d["patterns"]) == 3                               # 수동 1 + 이전 판이 남긴 기록 1 + 이번 1
    _, out = _recall(tmp_path, "old failure text")
    assert "실패 패턴: 1개" in out and "gemini-auto" in out
    _, out = _recall(tmp_path, "수동 패턴")
    assert "FP-001" in out and "수동 해결" in out


def test_legacy_list_file_kept_as_patterns(tmp_path):
    legacy = [{"name": "writer-violation", "symptoms": "Codex 외 AI가 파일 수정 시도", "detection": "locked_files 체크",
               "prevention_rules": ["locked_files 등록"], "severity": "high", "count": 0}]
    _seed(tmp_path, legacy)
    rc, out = _recall(tmp_path, "writer-violation")              # 훅이 쓰기 전(목록 그대로)에도 조회 가능
    assert rc == 0 and "실패 패턴: 1개" in out and "writer-violation" in out, out
    rc, out = _hook(tmp_path, _payload())
    assert "기록됨" in out
    d = _data(tmp_path)
    assert d["patterns"][0] == legacy[0] and len(d["patterns"]) == 2 and len(d["failures"]) == 1
    rc, out = _recall(tmp_path, "writer-violation")
    assert rc == 0 and "실패 패턴: 1개" in out and "writer-violation" in out, out


@pytest.mark.skipif(bool(os.environ.get("R168E836F_HOOK")), reason="역검증 실행에서는 현재 판 문서 대조 생략")
def test_learn_summarize_counts_and_synced_copies(tmp_path):
    _seed(tmp_path)
    _hook(tmp_path, _payload())
    cmds = ROOT / "plugins" / "exec_learning" / "commands"
    assert _context_line(cmds / "learn.md", tmp_path, "실패 패턴 수") == "1 개"
    assert _context_line(cmds / "summarize.md", tmp_path, "실패 패턴 수") == "1"
    for name in ("recall.md", "learn.md", "summarize.md"):       # 원본(plugins) ↔ sync 복사본(.claude/commands)
        assert (cmds / name).read_bytes() == (ROOT / ".claude" / "commands" / name).read_bytes(), name
    a = (ROOT / "plugins" / "exec_learning" / "hooks" / "hook-worker-failure.sh").read_text(encoding="utf-8").splitlines()
    b = (ROOT / ".claude" / "hooks" / "hook-worker-failure.sh").read_text(encoding="utf-8").splitlines()
    diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    # 저장소 최상위 계산 한 줄만 다름 (12-26 설계 검증 12차 F8: 줄 번호가 아니라 그 줄 내용으로 대조 · 앞쪽 주석이 늘면 번호만 바뀜)
    # 13차 결함 7: 한쪽(plugins)만 보면 .claude 사본의 그 줄이 무엇으로 바뀌어도 통과 → 두 사본 모두 REPO_ROOT 대입 한 줄이어야 한다
    assert len(diff) == 1 and len(a) == len(b), diff
    import re as _re
    rx = _re.compile(r'^REPO_ROOT="\$\{CLAUDE_PROJECT_DIR:-\$\(cd "\$\(dirname "\$0"\)(?:/\.\.)+" && pwd\)\}"$')
    assert rx.match(a[diff[0]]) and rx.match(b[diff[0]]), (a[diff[0]], b[diff[0]])

def test_first_record_created_inside_lock_without_outside_write(tmp_path):
    """리뷰 3b4e4a5c: 파일이 없을 때 잠금 밖에서 빈 구조를 써, 먼저 끝난 동시 기록을 늦게 온 쪽이 덮을 수 있었다 →
    잠금 밖 셸에 기록 파일 쓰기가 없고(정적) · 파일 없이 시작해도 동시 기록이 모두 남는다(실행)"""
    import re as _re
    src = HOOK.read_text(encoding="utf-8")
    shell = src.split("<<'PYEOF'")[0]
    outside = _re.findall(r">\s*\"\$PATTERNS_FILE\"", shell)
    (tmp_path / ".claude" / "learning").mkdir(parents=True)
    n = 4
    procs = [subprocess.Popen([BASH, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(tmp_path))
             for _ in range(n)]
    for i, p in enumerate(procs):
        p.stdin.write(json.dumps(_payload(tid=f"toolu_F{i}")).encode("utf-8"))
        p.stdin.close()
    outs = [p.stdout.read().decode("utf-8", "replace") for p in procs]
    for p in procs:
        p.wait(timeout=120)
    saved = sum("기록됨" in o for o in outs)
    assert (outside, saved, len(_data(tmp_path)["failures"])) == ([], n, n), outs


# 12-27 설계 검증 125차 A: 시험 전용 예산 HWF_BUDGET_SEC 는 1~120 정수만 · 앞자리 0(08 = 8진수 산술 오류)·4자리 이상·문자는 운영 값 6
@pytest.mark.parametrize("val,want", [("", "6"), ("60", "60"), ("1", "1"), ("120", "120"), ("121", "6"), ("0", "6"), ("08", "6"),
                                      ("007", "6"), ("abc", "6"), ("6x", "6"), ("-5", "6"), ("99999999999999999999", "6")])
def test_budget_override_accepts_only_plain_1_to_120(val, want):
    line = next(x for x in HOOK.read_text(encoding="utf-8").splitlines() if x.startswith("_hwf_budget=6;"))
    r = subprocess.run([BASH, "-c", line + '\necho "$_hwf_budget"'], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "HWF_BUDGET_SEC": val})
    assert (r.stdout.strip(), r.stderr.strip()) == (want, "")
