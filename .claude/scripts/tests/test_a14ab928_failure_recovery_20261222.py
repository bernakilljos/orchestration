"""R375 리뷰 a14ab928 «USER-URGENT-20261222-EXISTING-DESIGN-EXECUTION-TRACE §3 실행 반례» — 하위 작업 시험 실패 → 사용자 재지시 없이
원시 rc·원문 확보 → 표적 재현 → 판정(정상/일시적/결정적/환경/UNKNOWN) → 보류·재개 조건. 증거 a14ab928_failure_recovery_trace_20261222.md.

재현된 결함 (수정 전 판 = KIT_SRC 로 HEAD 사본을 지정하면 실패):
  ① SubagentStop 훅이 공식 입력 last_assistant_message 를 읽지 않음 (대화 기록 파일이 없는 에이전트는 검사 누락 · 12-22 16:35 실측)
  ② «재실행은 하지 않았습니다»·«재현 필요» 같은 부정문을 재실행 흔적으로 봐 통과
  ③ PASS 판정 줄의 `&& PASS_SIGN=1` 이 주석에 먹혀 confidence 낮은 PASS 경고가 한 번도 안 남 (set -e 로 PASS 없는 보고는 rc 1)
  ④ 영어 보고(cause not determined)·브라우저 외 종류(API·DB·CLI) 안내 없음 — 차단 사유가 Playwright 만 가리킴
  ⑤ 표적 재현·판정 수단 없음 (real_repair_chain reproduce = 1회 실행 · 분류·반복 상한·중복 방지·자원 경계·원문 가림 없음)
  ⑥ 메인이 백그라운드 시험 실패를 «원인 미확인·추정» 으로 끝내도 Stop 원장 검사가 통과 (하위 에이전트만 막힘)
운영 원장·state·DB 는 건드리지 않는다 (전부 tmp · CLAUDE_PROJECT_DIR 주입)."""
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import orch_names as _orch_names  # noqa: E402  (12-23 3490ba71: DB 파일 이름은 명칭 변환기 정본)

KIT = Path(os.environ.get("KIT_SRC") or Path(__file__).resolve().parents[3])
HOOK = KIT / ".claude" / "hooks" / "verify-subagent-confidence.sh"
RRC = KIT / ".claude" / "scripts" / "lib" / "real_repair_chain.py"
LEDGER = KIT / ".claude" / "scripts" / "request-ledger.py"
BASH = shutil.which("bash")
UNPROVEN = "브라우저 시험 1개 실패했습니다. 원인은 확인하지 못했고 게이트 부하 탓으로 [추정]합니다."


# ── SubagentStop 훅 ────────────────────────────────────────────────
def _hook(tmp_path, payload):
    (tmp_path / "plugins").mkdir(exist_ok=True)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload, ensure_ascii=False), capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=90)
    out = (r.stdout or "").strip()
    return (json.loads(out) if out.startswith("{") else {}), r


needs_bash = pytest.mark.skipif(not BASH, reason="bash 없음")


@needs_bash
def test_hook_reads_official_last_assistant_message(tmp_path):
    """대화 기록 파일이 없어도 공식 필드만으로 판정 (Claude Code hooks 문서 SubagentStop input · 설치본 2.1.354 실측)."""
    o, _ = _hook(tmp_path, {"hook_event_name": "SubagentStop", "agent_id": "a1", "stop_hook_active": False,
                            "agent_transcript_path": str(tmp_path / "없는파일.jsonl"), "last_assistant_message": UNPROVEN})
    assert o.get("decision") == "block", o


@needs_bash
@pytest.mark.parametrize("text", [
    "시험 1개 실패했습니다. 원인은 확인하지 못했습니다. 재실행은 하지 않았습니다.",
    "API 계약 시험 1건 실패(HTTP 500). 원인 미확인 — 재현 필요.",
    "DB 마이그레이션 시험 실패. 원인은 모르겠고 잠금 경합으로 [추정]합니다.",
    "CLI 종료 코드 시험 실패 (rc 3). 간헐 실패로 보입니다.",
    "2 tests failed. The root cause was not determined; did not rerun.",
])
def test_hook_blocks_all_test_kinds_and_negated_rerun(tmp_path, text):
    o, _ = _hook(tmp_path, {"agent_id": "a1", "last_assistant_message": text})
    assert o.get("decision") == "block", (text, o)
    assert "repro" in (o.get("reason") or ""), "차단 사유가 공통 재현 수단을 안내해야 한다 (브라우저 전용 아님)"


@needs_bash
@pytest.mark.parametrize("text", [
    "시험 12개 모두 통과했습니다.",
    UNPROVEN + " 같은 시험을 단독으로 3회 다시 돌려 2회 실패를 재현했고 오류 원문은 logs/x.txt 에 저장했습니다.",
    "시험 1개 실패. 단독 3회 재실행 결과 3회 모두 통과해 재현되지 않았습니다 — 판정 ENVIRONMENT, 원인 미확인.",
    "시험 실패 1건 — 원인: conftest.py:41 의 포트 고정 (오류 원문 logs/a.txt).",
])
def test_hook_passes_normal_and_proven(tmp_path, text):
    o, _ = _hook(tmp_path, {"agent_id": "a1", "last_assistant_message": text})
    assert o.get("decision") != "block", (text, o)


@needs_bash
def test_hook_reads_handback_tool_report(tmp_path):
    """설치본 실측(12-22 17:06 agent a85edbb3…): 하위 에이전트 최종 보고는 글이 아니라 SubagentHandback 도구 호출 입력(message)으로 나간다 —
    마지막 «글» 은 그 앞의 진행 문장(Still running…)이라 그것만 읽으면 실제 보고를 검사하지 못한다."""
    tp = tmp_path / "agent.jsonl"
    rows = [{"message": {"role": "assistant", "content": [{"type": "text", "text": "Still running; I'll wait for the notification."}]}},
            {"message": {"role": "assistant", "content": [{"type": "tool_use", "name": "SubagentHandback", "input": {"message": UNPROVEN}}]}},
            {"message": {"role": "user", "content": [{"type": "tool_result", "content": "Report delivered to your caller."}]}}]
    tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    o, _ = _hook(tmp_path, {"agent_id": "a1", "agent_transcript_path": str(tp), "last_assistant_message": "Still running; I'll wait for the notification."})
    assert o.get("decision") == "block", o


@needs_bash
def test_hook_no_infinite_block(tmp_path):
    o, _ = _hook(tmp_path, {"agent_id": "a1", "last_assistant_message": UNPROVEN, "stop_hook_active": True})
    assert o.get("decision") != "block"


@needs_bash
def test_hook_low_confidence_pass_warns_and_rc0(tmp_path):
    o, r = _hook(tmp_path, {"agent_id": "a1", "last_assistant_message": "Confidence 3 · 결과 PASS"})
    assert "PASS 라벨" in json.dumps(o, ensure_ascii=False), (o, r.stderr[-300:])
    o2, r2 = _hook(tmp_path, {"agent_id": "a1", "last_assistant_message": "Confidence 3 · 결과 보류"})
    assert r2.returncode == 0 and "PASS 라벨" not in json.dumps(o2, ensure_ascii=False)


@needs_bash
def test_hook_two_violations_one_json(tmp_path):
    """confidence·safety 둘 다 위반이어도 출력은 JSON 1개 (종전 = 2개 이어 출력 → Extra data 파싱 실패)."""
    (tmp_path / "plugins").mkdir(exist_ok=True)
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps({"agent_id": "a1", "result": "Confidence 3 · Safety 5 · 결과 PASS",
                                                            "last_assistant_message": "Confidence 3 · Safety 5 · 결과 PASS"}),
                       capture_output=True, text=True, encoding="utf-8", env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path)), timeout=90)
    o = json.loads(r.stdout)            # JSON 2개면 여기서 실패
    assert "confidence=3" in o["systemMessage"] and "safety=5" in o["systemMessage"]


@needs_bash
def test_hook_records_unproven_event(tmp_path):
    _hook(tmp_path, {"agent_id": "agent-xyz", "last_assistant_message": UNPROVEN})
    log = (tmp_path / ".claude" / "logs" / "subagent-confidence.log").read_text(encoding="utf-8")
    assert "UNPROVEN" in log and "agent-xyz" in log


# ── 표적 재현·판정 CLI (real_repair_chain.py repro) ─────────────────
_WRAP = ("import sys, json; sys.path.insert(0, sys.argv[1]); import real_repair_chain as m; "
         "a = sys.argv; r = m.reproduce_classified(a[2], a[3], runs=int(a[4]), first_rc=(int(a[5]) if len(a) > 5 else None), "
         "admission={'level': __import__('os').environ.get('T_ADMISSION', 'normal'), 'reason': '시험 주입: 메모리'}); print(json.dumps(r, ensure_ascii=False)); "
         "sys.exit(m.repro_exit_code(r['verdict']))")


def _repro(root, cmd, *extra, wait=True, admission="normal"):
    """CLI 와 같은 경로(reproduce_classified → repro_exit_code) · 자원 판정만 주입 — 실제 메모리 상태에 시험이 좌우되지 않게
    (12-22 17:06 실측: 게이트 부하로 메모리 blocked → 주입 없이는 4건이 HELD_RESOURCE 로 실패).
    전부 하위 프로세스 + CLAUDE_PROJECT_DIR=tmp — 실행 원장(orca.db)·runner.log·회로 상태·원문 파일이 운영 저장소에 남지 않는다."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), PYTHONUTF8="1", T_ADMISSION=admission)
    extra = [str(x) for x in extra] or ["3"]
    argv = [sys.executable, "-X", "utf8", "-c", _WRAP, str(RRC.parent), str(root), cmd, *extra]
    if not wait:
        return subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    r = subprocess.run(argv, env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    try:
        return json.loads(r.stdout), r
    except ValueError:
        raise AssertionError(f"JSON 아님 rc={r.returncode} out={r.stdout[-400:]} err={r.stderr[-600:]}")


def test_repro_cli_entry_runs(tmp_path):
    """실제 CLI 진입(자원 판정 주입 없음) — 판정 값이 정해진 집합 안이고 종료 코드가 그 판정과 맞는다 (보류여도 정상 동작)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path), PYTHONUTF8="1")
    r = subprocess.run([sys.executable, "-X", "utf8", str(RRC), "repro", str(tmp_path), f'"{sys.executable}" -c "print(1)"', "1"],
                       env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    d = json.loads(r.stdout)
    assert d["verdict"] in ("NORMAL", "HELD_RESOURCE") and r.returncode == (0 if d["verdict"] == "NORMAL" else 3), d
    assert d["next"] and d["admission"]["level"]


def _exec_rows(root):
    db = _orch_names.state_db_path(root)
    if not db.exists():
        return []
    c = sqlite3.connect(str(db))
    try:
        return c.execute("select task_id, exit_code, worker_id from executions order by exec_id").fetchall()
    finally:
        c.close()


PY = f'"{sys.executable}"'


def test_repro_deterministic(tmp_path):
    d, r = _repro(tmp_path, f'{PY} -c "import sys; print(\'boom 원문\'); sys.exit(1)"', 3, 1)
    assert d["verdict"] == "DETERMINISTIC" and d["rcs"] == [1, 1, 1] and r.returncode == 1, d
    raw = Path(d["raw_path"])
    assert raw.is_file() and "boom 원문" in raw.read_text(encoding="utf-8")
    rows = _exec_rows(tmp_path)
    assert len(rows) == 3 and all(x[1] == 1 and x[2] == "failure-repro" for x in rows), rows   # 실행 원장 기록


def test_repro_transient_not_hidden_as_normal(tmp_path):
    flag = tmp_path / "flag.txt"
    code = f"import sys,pathlib; p=pathlib.Path(r'{flag}'); n=int(p.read_text()) if p.exists() else 0; p.write_text(str(n+1)); sys.exit(1 if n==0 else 0)"
    d, r = _repro(tmp_path, f'{PY} -c "{code}"', 3, 1)
    assert d["verdict"] == "TRANSIENT" and d["rcs"] == [1, 0] and r.returncode == 1, d   # 섞이면 거기서 멈춤 · 통과로 닫지 않음
    assert d["next"]


def test_repro_normal_control(tmp_path):
    d, r = _repro(tmp_path, f'{PY} -c "print(1)"', 2)
    assert d["verdict"] == "NORMAL" and d["rcs"] == [0, 0] and r.returncode == 0, d


def test_repro_environment_when_only_original_run_failed(tmp_path):
    d, r = _repro(tmp_path, f'{PY} -c "print(1)"', 2, 1)
    assert d["verdict"] == "ENVIRONMENT" and r.returncode == 1, d   # 처음 실패(rc 1) · 단독 전부 통과 = 정상으로 닫지 않음


def test_repro_runs_are_capped(tmp_path):
    d, _ = _repro(tmp_path, f'{PY} -c "import sys; sys.exit(1)"', 99, 1)
    assert len(d["rcs"]) <= 5, d


def test_repro_same_failure_repeat_limit(tmp_path):
    cmd = f'{PY} -c "import sys; sys.exit(2)"'
    verdicts = [_repro(tmp_path, cmd, 1, 2)[0]["verdict"] for _ in range(4)]
    assert verdicts[0] == "DETERMINISTIC" and "HELD_REPEAT" in verdicts, verdicts
    n_before = len(_exec_rows(tmp_path))
    d, r = _repro(tmp_path, cmd, 1, 2)
    assert d["verdict"] == "HELD_REPEAT" and r.returncode == 3 and d["next"], d
    assert len(_exec_rows(tmp_path)) == n_before, "상한 뒤에는 다시 실행하지 않는다"


def test_repro_no_duplicate_while_running(tmp_path):
    cmd = f'{PY} -c "import time; time.sleep(6)"'
    p = _repro(tmp_path, cmd, 1, wait=False)
    try:
        d = None
        for _ in range(40):                      # 첫 실행이 잠금을 잡을 때까지 (부하 중 기동 지연 허용)
            time.sleep(0.25)
            if (tmp_path / ".claude" / "state" / "repro-locks").is_dir() and _exec_rows(tmp_path):
                break
        d, r = _repro(tmp_path, cmd, 1)
        assert d["verdict"] == "HELD_RUNNING" and r.returncode == 3, d
    finally:
        p.communicate(timeout=120)
    assert len(_exec_rows(tmp_path)) == 1, "같은 명령을 겹쳐 실행하지 않는다"


def test_repro_masks_secrets_in_raw(tmp_path):
    d, _ = _repro(tmp_path, f'{PY} -c "import sys; print(\'token=abc123SECRETxyz\'); sys.exit(1)"', 1, 1)
    txt = Path(d["raw_path"]).read_text(encoding="utf-8")
    assert "abc123SECRETxyz" not in txt and "MASKED" in txt


def _load_rrc():
    spec = importlib.util.spec_from_file_location("rrc_a14ab928", RRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_repro_resource_blocked_does_not_run(tmp_path):
    d, r = _repro(tmp_path, f'{PY} -c "print(1)"', 1, admission="blocked")
    assert d["verdict"] == "HELD_RESOURCE" and d["rcs"] == [] and "메모리" in d["next"] and r.returncode == 3, d
    assert _exec_rows(tmp_path) == []


def test_repro_writes_only_under_project_root(tmp_path):
    """운영 저장소 runner.log 가 늘지 않는다 (12-22 메인 지적: 운영 로그의 repro 실패 줄이 상태줄 오류 경보를 올림 —
    그 줄은 시험이 아니라 실제 추적 실행분이었지만, 시험이 운영 로그를 건드리지 않음을 고정)."""
    real = Path(__file__).resolve().parents[3] / ".claude" / "logs" / "runner.log"
    before = real.stat().st_size if real.exists() else 0
    d, _ = _repro(tmp_path, f'{PY} -c "import sys; sys.exit(1)"', 1, 1)
    assert d["verdict"] == "DETERMINISTIC"
    assert "failure-repro" in (tmp_path / ".claude" / "logs" / "runner.log").read_text(encoding="utf-8")
    grown = (real.read_text(encoding="utf-8", errors="replace")[before:] if real.exists() else "")
    assert str(tmp_path) not in grown and d["fingerprint"] not in grown


@pytest.mark.parametrize("first,rcs,classes,want", [
    (1, [1, 1, 1], [], "DETERMINISTIC"), (1, [1, 0], [], "TRANSIENT"), (1, [0, 0, 0], [], "ENVIRONMENT"),
    (None, [0, 0], [], "NORMAL"), (0, [0], [], "NORMAL"), (1, [], [], "UNKNOWN"), (1, [-3], [], "UNKNOWN"),
    (1, [1, 1], ["not_found"], "ENVIRONMENT"), (1, [-2, -2], ["timeout"], "DETERMINISTIC"),
])
def test_classify_reruns_five_kinds(first, rcs, classes, want):
    assert _load_rrc().classify_reruns(first, rcs, classes) == want


# ── Stop 원장 검사 (메인이 직접 받은 백그라운드 실패) ───────────────
SID = "sess-a14ab928"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_a14ab928", LEDGER)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(m, "_gate_loop_file", lambda sid: tmp_path / f"loop-{sid}.json")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    monkeypatch.setattr(m, "_memory_blocked", lambda: False)
    monkeypatch.setattr(m, "_usage_exhausted", lambda: False)
    monkeypatch.setattr(m, "independent_next", lambda payload, data: "")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    return m


def _gate(rl, msg):
    rl.LEDGER.write_text(json.dumps({"session_id": SID, "requests": []}, ensure_ascii=False), encoding="utf-8")
    rl._STOP_PAYLOAD = {"session_id": SID, "last_assistant_message": msg, "background_tasks": []}
    return rl.cmd_gate()


def test_stop_gate_blocks_unproven_failure_once(rl, capsys):
    msg = "백그라운드 시험 1개가 실패했습니다. 그 실패의 원인은 확인하지 못했습니다. 부하 때문이라는 건 [추정]입니다."
    assert _gate(rl, msg) == 2
    assert "repro" in capsys.readouterr().err
    assert _gate(rl, msg) == 0, "같은 보고로 두 번 막지 않는다 (무한 반복 X)"


@pytest.mark.parametrize("msg", [
    "시험 12개 모두 통과했습니다.",
    "시험 1개 실패 — 단독으로 3회 다시 돌려 3회 모두 실패를 재현했습니다(DETERMINISTIC). 원인: a.py:10.",
    "사용자가 «원인 미확인 실패» 라고 쓴 문서를 정리했습니다.",
])
def test_stop_gate_passes_normal(rl, msg):
    assert _gate(rl, msg) == 0
