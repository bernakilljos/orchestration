"""12-25 실측(세션 116ad088 15:39): 유휴 실측 후보 4건을 내 상태줄 계약 시험(pytest) 중 «자원(CPU)» 으로 BLOCKED 기록했지만
CPU 50.2% < 80% 라 무효 → Stop 훅이 매 턴 재안내. 리뷰 R375 3530행 = «유휴 구간에만 · 간섭 구간은 따로».
보완(설계 2판 · .ai-collab/evidence/R375/measure_interference_design5_20261225.md): `BLOCKED: 측정 간섭: pid <n>` 기록 때
dispatch-end 가 psutil 로 그 pid 를 직접 재서 interferer={pid, create_time} 저장(조상·오래된·무거운 시험 아닌 pid 는 미기록) →
dispatch_recent_blocked 는 후보 본문이 측정 작업이고 그 pid 가 같은 create_time 으로 살아 있을 때만 제외.
운영 원장·state 는 건드리지 않는다 (경로 전부 tmp). 각 단언의 기대값은 하나."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

psutil = pytest.importorskip("psutil")

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
SID = "sess-test-mi25"
MEAS = "R375@aaaaaaaaaaaaaaaa"
PLAIN = "R375@bbbbbbbbbbbbbbbb"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_mi25", os.environ.get("RL_SRC") or SCRIPT)   # RL_SRC = 옛 판 역검증
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    st = {"runnable": [{"id": MEAS, "text": f"{MEAS} (검토 P1) M03 질문 p95 유휴 구간 ABBA 실측"},
                       {"id": PLAIN, "text": f"{PLAIN} (검토 P1) 승인 안내 문구 정리"}]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    # 실제 사용량·메모리 상태에 기대지 않음 (앞 시험이 사용량 캐시를 unknown 으로 남기면 고비용 배정 거부 → 순서 의존 실패 · 12-25 실측)
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": "low", "text": f"{k} low (주입)"})
    return m


@pytest.fixture()
def heavy():
    """명령줄에 pytest 가 든 자식 (무거운 시험 모사) — 끝나면 정리."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)  # pytest 모사"])
    yield p
    p.kill()
    p.wait(timeout=10)


def _cancel(rl, cid, evidence):
    rl.cmd_dispatch("start", cid, agent="claude")
    gen = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()
           if json.loads(x).get("cid") == cid and json.loads(x).get("event") == "start"][-1]["gen"]
    rl.cmd_dispatch("end", cid, result="cancelled", evidence=evidence, token=gen)


def _last_end(rl, cid):
    return [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()
            if json.loads(x).get("cid") == cid and json.loads(x).get("event") == "end"][-1]


def _ev(pid):
    return f"BLOCKED: 측정 간섭: pid {pid} (상태줄 계약 시험) · 재평가 조건 = 그 시험 종료 뒤"


def test_live_heavy_pid_excludes_measure_candidate(rl, heavy):
    _cancel(rl, MEAS, _ev(heavy.pid))
    assert MEAS in rl.dispatch_recent_blocked()


def test_heavy_pid_exit_reoffers(rl, heavy):
    _cancel(rl, MEAS, _ev(heavy.pid))
    heavy.kill()
    heavy.wait(timeout=10)
    assert MEAS not in rl.dispatch_recent_blocked()


def test_no_pid_not_excluded(rl):
    _cancel(rl, MEAS, "BLOCKED: 측정 간섭: 상태줄 계약 시험 · 재평가 조건 = 종료 뒤")
    assert MEAS not in rl.dispatch_recent_blocked()


def test_pid_reuse_create_time_mismatch_reoffers(rl, heavy):
    _cancel(rl, MEAS, _ev(heavy.pid))
    rows = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    for r in rows:
        if r.get("event") == "end" and r.get("cid") == MEAS and r.get("interferer"):
            r["interferer"]["create_time"] = r["interferer"]["create_time"] - 1000.0   # 재사용 모사
    rl.DISPATCH_LOG.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    assert MEAS not in rl.dispatch_recent_blocked()


def test_v92_non_measure_candidate_warns_at_record(rl, heavy, capsys):
    """92차 D2: 측정 간섭을 기록했는데 후보 본문이 측정 작업이 아니면 Stop 이 다시 안내함 → 기록 때 알린다 (조용한 실패 X)."""
    _cancel(rl, PLAIN, _ev(heavy.pid))
    assert "측정 작업으로 판정되지 않음" in capsys.readouterr().out
    _cancel(rl, MEAS, _ev(heavy.pid))
    assert "측정 작업으로 판정되지 않음" not in capsys.readouterr().out


def test_non_measure_candidate_not_excluded(rl, heavy):
    _cancel(rl, PLAIN, _ev(heavy.pid))
    assert PLAIN not in rl.dispatch_recent_blocked()


def test_ancestor_pid_not_recorded(rl):
    _cancel(rl, MEAS, _ev(os.getppid()))
    assert "interferer" not in _last_end(rl, MEAS)


def test_long_lived_non_test_pid_not_recorded(rl):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])   # 무거운 시험 아님
    try:
        _cancel(rl, MEAS, _ev(p.pid))
        assert "interferer" not in _last_end(rl, MEAS)
    finally:
        p.kill()
        p.wait(timeout=10)


def test_old_pid_beyond_ttl_not_recorded(rl, heavy, monkeypatch):
    monkeypatch.setenv("ORCH_BLOCKED_CANCEL_TTL_MIN", "0")       # TTL 0 = 기록 시각보다 이전에 시작한 pid 는 전부 «오래됨»
    _cancel(rl, MEAS, _ev(heavy.pid))
    assert "interferer" not in _last_end(rl, MEAS)


def test_psutil_error_not_excluded(rl, heavy, monkeypatch):
    _cancel(rl, MEAS, _ev(heavy.pid))

    def boom(*a, **k):
        raise RuntimeError("조회 실패 주입")
    monkeypatch.setattr(psutil, "Process", boom)
    assert MEAS not in rl.dispatch_recent_blocked()


def test_interferer_not_in_hard(rl, heavy):
    _cancel(rl, MEAS, _ev(heavy.pid))
    assert _last_end(rl, MEAS).get("hard") == []


def test_full_review_text_counts_when_runnable_truncated(rl, heavy):
    """12-25 실사용: 2f1a5cb7 runnable text(앞 200자)에는 측정 낱말이 없고 지시 전문(review_items_seen)에만 «계측»·«WPR» 이 있었다."""
    key = "cccccccccccccccc"
    sp = rl.ROOT / ".ai-collab" / "state.json"
    st = json.loads(sp.read_text(encoding="utf-8"))
    st["runnable"].append({"id": f"R375@{key}", "text": f"R375@{key} (검토 N1) 전체 파일 인벤토리: 크기 분포"})
    st["review_items_seen"] = {key: {"text": "전체 파일 인벤토리 … 토큰·Git checkout 비용을 호출별 계측. Windows WPR/WPA 물리 I/O"}}
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    _cancel(rl, f"R375@{key}", _ev(heavy.pid))
    assert f"R375@{key}" in rl.dispatch_recent_blocked()


# 12-25 설계 검증(커밋 5a5820e6 대상) 반례 3건 — 옛 판 실패 → 새 판 통과
def test_judge_result_waiting_is_judge_not_external(rl):
    """① «외부/사용자 결정 — 독립 검토 결과 대기» 의 «결과 대기» 는 아직 안 나온 결과 = 판정 대기."""
    a = rl._hold_reason_audit("BLOCKED: 외부/사용자 결정 — 독립 검토 결과 대기 · 재평가 조건 = 결과 수신", True, {})
    assert a["judge"] is True


def test_unmeasured_wording_is_not_measure_task(rl):
    """② «미측정» 문구 정리는 측정 작업이 아님."""
    assert rl._MEASURE_TASK_RX.search("상태줄 미측정 문구 수정") is None


def test_v93_measure_regex_needs_measure_context(rl):
    """93차 D1·D2: 측정 맥락 낱말이 있을 때만 측정 작업 · 이름표·경로·날짜·diff 의 슬래시 비교는 아님 (92차 넓힘 되돌림)."""
    pos = ["검출력 및 실제 wall time 비교", "A/B 비교 측정 표", "복사 방식 속도 비교", "CPU/시간 실측"]
    neg = ["A/B 결과 정리", "A/B/C 3개 verified 유지", "A/B/C 중 실행 가능", "kit/target 비교 표 문구 정리",
           "plugins/exec_orch 비교", "12/27 비교 보고서 정리", "HEAD/작업본 비교로 누락 확인", "docs/guide.txt 문구 수정 · 12/27 보고"]
    assert ([bool(rl._MEASURE_TASK_RX.search(x)) for x in pos], [bool(rl._MEASURE_TASK_RX.search(x)) for x in neg]) == ([True] * 4, [False] * 8)


def test_hard_category_survives_interferer_exit(rl, heavy):
    """③ 간섭 pid 가 끝나도 같은 기록의 외부/사용자 결정은 그대로 제외."""
    _cancel(rl, MEAS, f"BLOCKED: 측정 간섭: pid {heavy.pid} · 외부/사용자 결정: 사용자 결정 대기(장비 지정) · 재평가 조건 = 사용자 결정")
    assert _last_end(rl, MEAS).get("hard") == ["외부/사용자 결정"]
    heavy.kill()
    heavy.wait(timeout=10)
    assert MEAS in rl.dispatch_recent_blocked()
