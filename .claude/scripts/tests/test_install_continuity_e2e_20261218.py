# -*- coding: utf-8 -*-
"""R375 afd4ca4c (전파 후 실제 개발 연속성 수용시험) — 격리 설치본에서 실행 계약을 다시 확인한다.

정본 전파기(merge-to-target.py --apply)로 임시 폴더에 실제 설치한 뒤, **설치된 사본**(대상/.claude/…)을 실행한다:
  설치 = release 와 바이트 일치 · 등록된 Hook 스크립트 존재 · statusline 설치 wrapper 실제 렌더 · 대상 자신의 DB 초기화
  A 장시간 백그라운드 대기 = Stop 허용(완료 처리 아님) · B 대기 중 독립 작업 계속 · C Python 문법 오류는 그 파일만 차단→수정 뒤 통과 ·
  D 게이트 대기·사용자 중지 존중 · 백그라운드 종료·알림 누락 뒤 이어가기
기존 kit 시험(test_r338_background_wait · test_edit_syntax_feedback)의 같은 함수를 설치 사본 경로로 바꿔 호출한다 (계약 중복 정의 X).
홈(USERPROFILE·HOME·CLAUDE_CONFIG_DIR)을 임시 폴더로 돌려 ~/.claude·운영 원장·등록 목록에 쓰지 않는다 (임시 대상은 자동 전파 목록에 등록되지 않는다).
실제 대상 PC 세션의 load ACK 는 이 시험 범위가 아니다 (PENDING)."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

# 설치(merge-to-target --apply)·설치본 실행이 무거워 병렬 단계 부하에서 fixture 가 흔들림 → 직렬 timing 단계 (gate9 fixture 오류 10건)
pytestmark = pytest.mark.timing

ROOT = Path(__file__).resolve().parents[3]
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _git(*a) -> bytes:
    return subprocess.run(["git", *a], capture_output=True, cwd=ROOT, creationflags=NW).stdout


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    if not (ROOT / ".git").exists() or not _git("rev-parse", "HEAD").strip():
        pytest.skip("git 저장소 아님 — 커밋 고정 전파 불가")
    base = tmp_path_factory.mktemp("install-e2e")
    home, target = base / "home", base / "target"
    home.mkdir()
    target.mkdir()
    # 12-24: 게이트가 주는 ORCHESTRATION_ROOT(=kit 작업트리)를 물려받으면 설치본 DB 초기화가 대상 DB 대신 kit DB 로 가 차단됨
    #   (게이트 e634af36 기준선·작업본 모두 실패 · 재현 ORCHESTRATION_ROOT=kit 1 failed) → CLAUDE_PROJECT_DIR 와 같이 «기준 폴더» 값이라 함께 뺀다
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("CLAUDE_PROJECT_DIR", "ORCHESTRATION_ROOT")}
    env.update({"USERPROFILE": str(home), "HOME": str(home), "CLAUDE_CONFIG_DIR": str(home), "PYTHONUTF8": "1"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/merge-to-target.py"), str(target), "--apply"],
                       capture_output=True, env=env, timeout=900, cwd=str(ROOT), stdin=subprocess.DEVNULL, creationflags=NW)
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    if r.returncode != 0:
        pytest.fail("격리 설치 실패 rc=%d\n%s" % (r.returncode, out[-3000:]))
    # 설치 직후 스냅숏 — 같은 모듈의 다른 시험이 설치본에서 훅·DB 초기화를 실행해 상태 파일을 만들어도 «설치가 복사했나» 판정이 흔들리지 않게
    cc = target / ".claude/context-cache"
    snap = {
        "orca_enabled": (target / ".claude/orca-enabled").exists(),
        "state": sorted(n for n in ("orca.db", "request-ledger.json", "sessions.db", "merge-targets.txt") if (target / ".claude/state" / n).exists()),
        "context_cache": sorted(x.name for x in cc.iterdir()) if cc.is_dir() else [],
        "home_queue": (home / ".claude/orca").exists(),
    }
    return {"target": target, "home": home, "env": env, "out": out, "head": _git("rev-parse", "HEAD").decode().strip(), "snap": snap}


def _run(installed, args, stdin=None, timeout=120, **env_over):
    env = dict(installed["env"], CLAUDE_PROJECT_DIR=str(installed["target"]), PYTHONIOENCODING="utf-8", **env_over)
    return subprocess.run(args, input=stdin, capture_output=True, env=env, timeout=timeout, cwd=str(installed["target"]), creationflags=NW)


# ── installed: release 와 일치 · 설정이 가리키는 것이 실제로 있음 ─────────────────────────
def test_installed_files_match_release_bytes(installed):
    t = installed["target"]
    prov = json.loads((t / ".claude/state/kit-merge-provenance.json").read_text(encoding="utf-8"))
    assert prov.get("head") == installed["head"] and prov.get("rc") == 0 and prov.get("complete") is True, {k: prov.get(k) for k in ("head", "rc", "complete", "status")}
    bad, n = [], 0
    for ln in _git("ls-tree", "-r", "HEAD", ".claude/hooks", ".claude/scripts/lib", ".claude/config").decode("utf-8", "replace").splitlines():
        meta, rel = ln.split("\t", 1)
        if rel.startswith('"'):
            continue
        f = t / rel
        if not f.is_file():
            bad.append("없음 " + rel)
            continue
        data = f.read_bytes().replace(b"\r\n", b"\n")
        sha = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        raw = f.read_bytes()
        if meta.split()[2] not in (sha, hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()):
            bad.append("다름 " + rel)
        n += 1
    assert n > 100 and not bad, bad[:10]


def test_registered_hooks_point_at_installed_scripts_and_statusline_is_wrapper(installed):
    """파일이 있다는 것만으로 «활성» 이라 하지 않는다 — 여기서는 «설정이 가리키는 스크립트가 설치돼 있다» 까지만 (실제 세션 로드는 별개)."""
    t = installed["target"]
    st = json.loads((t / ".claude/settings.json").read_text(encoding="utf-8"))
    cmds = [h.get("command", "") for groups in (st.get("hooks") or {}).values() for g in groups for h in g.get("hooks", [])]
    assert len(cmds) >= 30
    missing = sorted({m.group(1) for c in cmds for m in re.finditer(r"\$CLAUDE_PROJECT_DIR/([\w./-]+)", c) if not (t / m.group(1)).exists()})
    assert not missing, missing
    kit_sl = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["statusLine"]["command"]
    assert st["statusLine"]["command"] == kit_sl and "statusline-wrapper.sh" in kit_sl


def test_install_does_not_copy_kit_runtime_state_or_enable_workers(installed):
    snap = installed["snap"]                                                          # 설치 직후 상태 (시험 순서 무관)
    assert not snap["orca_enabled"]                                                   # 새 설치 기본 = 워커 꺼짐
    assert snap["state"] == [], "kit 운영 상태가 대상에 복사됨: %s" % snap["state"]
    assert snap["context_cache"] == [], snap["context_cache"]
    assert not snap["home_queue"]


# ── executed: 설치된 statusline · DB 초기화 실제 실행 ────────────────────────────────
def test_installed_statusline_wrapper_renders(installed):
    from test_setup_module_rc_20261218 import BASH
    if not BASH:
        pytest.skip("bash 없음")
    t = installed["target"]
    payload = json.dumps({"session_id": "e2e", "cwd": str(t), "workspace": {"current_dir": str(t), "project_dir": str(t)},
                          "model": {"id": "claude-opus-5-5", "display_name": "Opus"}, "transcript_path": ""}).encode("utf-8")
    t0 = time.time()
    r = _run(installed, [BASH, (t / ".claude/scripts/statusline-wrapper.sh").as_posix()], stdin=payload, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 0 and len([ln for ln in out.splitlines() if ln.strip()]) >= 1, (r.returncode, out[-500:], r.stderr.decode("utf-8", "replace")[-500:])
    assert "Traceback" not in out and "Traceback" not in r.stderr.decode("utf-8", "replace")
    assert time.time() - t0 < 60


def test_installed_db_init_creates_targets_own_db_and_is_rerunnable(installed):
    t = installed["target"]
    db = t / ".claude/state/orca.db"
    for _ in range(2):                                                              # 두 번째 = 재실행(업그레이드 경로)도 0
        r = _run(installed, [sys.executable, "-X", "utf8", str(t / ".claude/scripts/init-state-db.py")])
        assert r.returncode == 0, (r.stdout + r.stderr).decode("utf-8", "replace")[-1500:]
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        tabs = {x[0] for x in con.execute("select name from sqlite_master where type='table'")}
        assert "schema_version" in tabs and len(tabs) >= 5, sorted(tabs)
        assert con.execute("select count(*) from schema_version").fetchone()[0] >= 1
        assert con.execute("pragma integrity_check").fetchone()[0] == "ok"
        assert con.execute("pragma foreign_key_check").fetchall() == []
    finally:
        con.close()


# ── C: 문법 오류는 그 파일만 차단 → 수정 뒤 통과 (설치된 PostToolUse 디스패처) ───────────────
def _post(installed, path: Path) -> list:
    t = installed["target"]
    r = _run(installed, [sys.executable, "-X", "utf8", str(t / ".claude/hooks/tool-dispatch.py"), "post"],
             stdin=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(path)}, "session_id": "e2e", "cwd": str(t)}).encode("utf-8"))
    objs = []
    for ln in r.stdout.decode("utf-8", "replace").splitlines():
        if ln.strip().startswith("{"):
            try:
                objs.append(json.loads(ln))
            except ValueError:
                pass
    return objs


def test_c_syntax_error_blocks_only_that_file_then_passes_after_fix(installed):
    work = installed["target"] / "scripts"
    work.mkdir(exist_ok=True)
    bad, good = work / "generate_broken.py", work / "independent_ok.py"
    bad.write_text("def f(:\n    return 1\n", encoding="utf-8")
    good.write_text("def g():\n    return 2\n", encoding="utf-8")
    blocks = [o for o in _post(installed, bad) if o.get("decision") == "block"]
    assert blocks and "generate_broken.py" in json.dumps(blocks, ensure_ascii=False), blocks        # Claude 가 받는 형식으로 그 파일을 짚는다
    assert not [o for o in _post(installed, good) if o.get("decision") == "block"]                  # 무관한 독립 작업은 막지 않는다
    bad.write_text("def f():\n    return 1\n", encoding="utf-8")
    assert not [o for o in _post(installed, bad) if o.get("decision") == "block"]                   # 수정 → 재검증 통과


# ── A·B·D: 기존 Stop 계약 시험을 설치 사본으로 실행 ──────────────────────────────────
@pytest.fixture
def stop_contract(installed, monkeypatch, tmp_path):
    import test_r314_e2e_scenarios as r314
    import test_r338_background_wait as r338
    t = installed["target"]
    led, hook = t / ".claude/scripts/request-ledger.py", t / ".claude/hooks/prompt/ledger_auto_register.py"
    assert led.is_file() and hook.is_file()
    monkeypatch.setattr(r314, "LEDGER_PY", led)
    monkeypatch.setattr(r314, "HOOK", hook)
    monkeypatch.setattr(r338, "LEDGER_PY", led)
    for k, v in (("USAGE_RATE_CACHE", str(tmp_path / "rate.json")), ("ORCH_MAX_COMMIT_PERCENT", "100"), ("ORCH_MIN_COMMIT_FREE_GB", "0"),
                 ("ORCH_MIN_PHYS_FREE_GB", "0"), ("ORCH_TASK_EST_GB", "0"), ("USERPROFILE", str(installed["home"])), ("HOME", str(installed["home"])),
                 ("CLAUDE_CONFIG_DIR", str(installed["home"]))):
        monkeypatch.setenv(k, v)
    return r338


@pytest.mark.parametrize("name", [
    "test_official_background_tasks_field_preferred",              # A: 백그라운드가 도는 동안 Stop 허용 · 완료 처리 아님
    "test_gate_running_continues_with_next_independent_work",      # B·D: 게이트 대기 중 다음 독립 작업을 계속
    "test_unrelated_session_and_user_stop_are_respected",          # D: 사용자 «멈춰»·무관한 세션 존중
    "test_failed_cancelled_lost_notice_and_resumed_session",       # 백그라운드 실패·취소·알림 누락 뒤 이어가기
])
def test_stop_contract_holds_on_installed_copy(stop_contract, tmp_path, monkeypatch, name):
    fn = getattr(stop_contract, name)
    import inspect
    kw = {p: {"tmp_path": tmp_path, "monkeypatch": monkeypatch}[p] for p in inspect.signature(fn).parameters}
    fn(**kw)


# ── R375 945b2878 ③: 설치본 한 벌에서 처음부터 끝까지 한 흐름 ─────────────────────────────
def test_single_flow_on_installed_copy(stop_contract, installed, monkeypatch):
    """처음 보는 번호 다음으로 지시 등록 → 게이트 대기 중 무관한 작업 착수 → 게이트 끝 = 재개 안내 정확히 1회 →
    산출물이 없으면 완료 거부 → 만들면 완료 → 남은 일이 없으면 멈춤 허용. 설치본의 원장·훅만 실행한다."""
    import test_r314_e2e_scenarios as r314
    r338, t = stop_contract, installed["target"]
    # 전파는 커밋된 판만 보내므로 이번 판의 원장 스크립트만 덧씌운다 (게시 뒤에는 같은 내용)
    shutil.copyfile(ROOT / ".claude/scripts/request-ledger.py", t / ".claude/scripts/request-ledger.py")
    led = t / ".claude/scripts/request-ledger.py"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", r338.SID)
    Path(os.environ["USAGE_RATE_CACHE"]).write_text(json.dumps({"rate_limits": {"five_hour": {"used_percentage": 10, "resets_at": time.time() + 3600}}}),
                                                    encoding="utf-8")      # 사용량 자료가 없으면 새 배정을 막는 것이 정상 동작
    p = t / ".claude/state/request-ledger.json"
    p.write_text(json.dumps({"requests": [{"id": "R73519", "desc": "옛 요청", "status": "completed", "verification": "PASS",
                                           "evidence": "시험 자료", "session_id": "old"}]}, ensure_ascii=False), encoding="utf-8")
    r314._prompt(t, "월간 보고서 만들어줘", r338.SID)
    got = {"등록": [r["id"] for r in r314._reqs(t)]}

    r338._state(t)                                                      # 후보 2개
    s = r338._stop(t, background_tasks=r338.GATE_BG)                    # A(게이트) 대기 중
    got["대기 중 착수 안내"] = (s.returncode, "첫 작업" in s.stderr)
    cid = "R9@aaaaaaaaaaaaaaaa"
    b = r314._cli(t, led, "dispatch-start", cid, "--agent", "claude")
    got["B 착수"] = b.returncode
    tok = re.search(r"token (\w+)", b.stdout + b.stderr)
    got["B 끝냄"] = r314._cli(t, led, "dispatch-end", cid, "--result", "done", "--evidence", "임시 설치본 시험 통과",
                            "--token", tok.group(1) if tok else "").returncode
    st = json.loads((t / ".ai-collab/state.json").read_text(encoding="utf-8"))
    st["review_items_done"] = {"aaaaaaaaaaaaaaaa": {}, "bbbbbbbbbbbbbbbb": {}}
    (t / ".ai-collab/state.json").write_text(json.dumps(st), encoding="utf-8")

    log = t / ".claude/logs/gate-reuse.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": int(time.time()) + 1, "event": "gate-published", "tree": "abcabcabcabc", "event_id": "abcabcabcabc:e2e",
                            "status": "pass"}) + "\n")
    texts = [(lambda x: x.stderr + x.stdout)(r338._stop(t, background_tasks=[])) for _ in range(3)]
    got["재개 안내"] = [x.count("[게이트 완료 이벤트] abcabcabcabc:e2e") for x in texts]

    def done():
        return r314._cli(t, led, "complete", "R73520", "--verification", "PASS", "--evidence", "outputs/monthly.md 생성").returncode
    got["산출물 없이 완료"] = done()
    (t / "outputs").mkdir(exist_ok=True)
    (t / "outputs/monthly.md").write_text("보고서", encoding="utf-8")
    got["산출물 뒤 완료"] = done()
    end = r338._stop(t, background_tasks=[])
    got["끝나면 멈춤"] = end.returncode
    assert got == {"등록": ["R73519", "R73520"], "대기 중 착수 안내": (2, True), "B 착수": 0, "B 끝냄": 0, "재개 안내": [1, 0, 0],
                   "산출물 없이 완료": 2, "산출물 뒤 완료": 0, "끝나면 멈춤": 0}, end.stderr[-1500:]


def test_installed_workflow_chain_really_runs_once(installed):
    """168e836f 이관분: 설치본의 workflow-run.py 가 설치본의 정의·스크립트로 체인 하나(08 learn · 외부 호출 없음)를 끝까지 돌린다."""
    t = installed["target"]
    ini = _run(installed, [sys.executable, "-X", "utf8", str(t / ".claude/scripts/init-state-db.py")])
    r = _run(installed, [sys.executable, "-X", "utf8", str(t / ".claude/scripts/workflow-run.py"), "--chain", "learn",
                         "--input", json.dumps({"goal_id": "e2e", "outcome": "success", "files_modified": "", "diff_report": ""})], timeout=300)
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    assert (ini.returncode, r.returncode) == (0, 0), out[-3000:]
    steps = {x["id"]: x["status"] for x in json.loads(r.stdout.decode("utf-8"))["results"][0]["steps"]}
    assert steps == {"save_solution": "OK", "recurrence_promote": "SKIP_WHEN", "memory_candidate": "OK",         # 재발 규칙을 안 줬으므로 SKIP 이 정상
                     "standing_requirement_check": "OK", "close_ledger": "OK"}, out[-3000:]
