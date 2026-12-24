"""R375 훅 I/O 조사 R1 (12-20): 원장 등록 경로의 «AI 예약 문구인가» 판정이 매 프롬프트 대화 기록 전체를 읽던 것
(중앙 107ms · 큰 세션 650~700ms) → 파일별 완결 줄 오프셋 캐시로 늘어난 부분만 읽는다.

계약: 판정은 정본 user_approval.scheduled_by_agent(project_dir 없이 · 원장 호출부와 같은 인자)와 같다.
  늘어남·미완결 끝 줄·잘림/교체·하위 작업 파일 추가·캐시 손상에서도 같고, 승인 경로 함수는 바꾸지 않는다.
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

import pytest

PROMPT_DIR = Path(__file__).resolve().parents[2] / "hooks" / "prompt"


def _load(name, fn):
    if str(PROMPT_DIR) not in sys.path:
        sys.path.insert(0, str(PROMPT_DIR))
    sp = importlib.util.spec_from_file_location(name, PROMPT_DIR / fn)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture
def mods(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    return _load("lar_r1_test", "ledger_auto_register.py"), _load("ua_r1_test", "user_approval.py")


def _tool_line(name, prompt):
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": name, "input": {"prompt": prompt, "delaySeconds": 600}}]}}, ensure_ascii=False) + "\n"


def _user_line(text):
    return json.dumps({"type": "user", "message": {"content": text}}, ensure_ascii=False) + "\n"


def _same(lar, ua, tr, prompt):
    got = lar._scheduled_prompt(prompt, {"transcript_path": str(tr)})
    ref = ua.scheduled_by_agent(prompt, str(tr))
    assert got == ref, (prompt, got, ref)
    return got


def test_growth_partial_line_and_equivalence(mods, tmp_path):
    lar, ua = mods
    tr = tmp_path / "s.jsonl"
    tr.write_text(_user_line("안녕") + _tool_line("ScheduleWakeup", "[점검]  주기   확인"), encoding="utf-8")
    assert _same(lar, ua, tr, "[점검] 주기 확인") is True            # 공백 정규화 같음
    assert _same(lar, ua, tr, "사람이 쓴 지시") is False
    # 미완결 끝 줄: 정본도 json 해석 실패로 못 찾음 → 같음 · 줄이 완성되면 다음 호출에서 찾는다
    line = _tool_line("CronCreate", "새 예약 문구")
    with open(tr, "a", encoding="utf-8") as f:
        f.write(line[:40])
    assert _same(lar, ua, tr, "새 예약 문구") is False
    with open(tr, "a", encoding="utf-8") as f:
        f.write(line[40:])
    assert _same(lar, ua, tr, "새 예약 문구") is True
    # 예약 도구가 아닌 도구 이름은 인정 안 함
    with open(tr, "a", encoding="utf-8") as f:
        f.write(_tool_line("Bash", "다른 도구"))
    assert _same(lar, ua, tr, "다른 도구") is False


def test_reads_only_appended_bytes(mods, tmp_path, monkeypatch):
    lar, _ = mods
    tr = tmp_path / "s.jsonl"
    tr.write_text(_user_line("x" * 5000) * 50 + _tool_line("ScheduleWakeup", "A"), encoding="utf-8")
    assert lar._scheduled_prompt("A", {"transcript_path": str(tr)})
    seen = []
    real = lar._collect
    monkeypatch.setattr(lar, "_collect", lambda data, found, s: (seen.append(len(data)), real(data, found, s)))
    before = tr.stat().st_size
    with open(tr, "a", encoding="utf-8") as f:
        f.write(_tool_line("ScheduleWakeup", "B"))
    assert lar._scheduled_prompt("B", {"transcript_path": str(tr)})
    assert seen == [tr.stat().st_size - before]                     # 늘어난 줄만 읽음 (앞 250KB 재읽기 없음)
    seen.clear()
    assert lar._scheduled_prompt("A", {"transcript_path": str(tr)})
    assert seen == []                                               # 변화 없음 = 읽기 0


def test_truncation_subagent_and_corrupt_cache(mods, tmp_path):
    lar, ua = mods
    tr = tmp_path / "s.jsonl"
    tr.write_text(_tool_line("ScheduleWakeup", "옛 문구") + _user_line("y") * 20, encoding="utf-8")
    assert _same(lar, ua, tr, "옛 문구") is True
    tr.write_text(_user_line("z"), encoding="utf-8")                # 잘림·교체 → 옛 캐시 결과를 쓰면 안 됨
    assert _same(lar, ua, tr, "옛 문구") is False
    sub = tmp_path / "s" / "subagents" / "a"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text(_tool_line("CronCreate", "하위 예약"), encoding="utf-8")
    assert _same(lar, ua, tr, "하위 예약") is True                  # 나중에 생긴 하위 작업 기록도 본다
    for p in (Path(tempfile.gettempdir()) / "orch-sched-cache").glob("*.json"):
        p.write_text("{깨짐", encoding="utf-8")
    assert _same(lar, ua, tr, "하위 예약") is True                  # 캐시 손상 = 처음부터 다시
    assert _same(lar, ua, tr, "없는 문구") is False


def test_missing_transcript_registers_as_user_request(mods, tmp_path):
    lar, _ = mods
    assert lar._scheduled_prompt("무엇이든", {"transcript_path": str(tmp_path / "없음.jsonl")}) is False
    assert lar._scheduled_prompt("무엇이든", {}) is False


class _Ctx:
    def __init__(self, payload):
        self.payload = payload
        self.labels = []
        self.mark = self.labels.append


def test_r5_registration_uses_saved_entry_without_reread(tmp_path, monkeypatch):
    """R5 (12-20): 등록 뒤 원장 전체를 다시 읽지 않고 잠금 안에서 저장한 항목 사본을 쓴다 — 저장본과 같고 결과 문구도 같다."""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    lar = _load("lar_r5_test", "ledger_auto_register.py")
    res = lar._append_ledger_entry("이 파일 고쳐줘", "s-r5", "execute")
    assert res["status"] == "registered" and isinstance(res.get("entry"), dict)
    saved = json.loads((tmp_path / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    on_disk = next(r for r in saved["requests"] if r["id"] == res["request_id"])
    assert res["entry"] == on_disk                                  # 사본 = 저장본
    opened = []
    real_open = open

    def spy(p, *a, **k):
        opened.append(str(p))
        return real_open(p, *a, **k)
    monkeypatch.setattr("builtins.open", spy)
    out = lar.run(_Ctx({"prompt": "이 함수 수정해줘", "session_id": "s-r5b"}))
    assert out.startswith("[ledger] + R")
    ledger_reads = [p for p in opened if p.endswith("request-ledger.json")]
    # 등록 뒤 호출부가 원장 파일을 다시 열지 않음 (HEAD 판 = 1회 · 잠금 갱신은 builtins.open 을 쓰지 않음)
    assert ledger_reads == [], ledger_reads


def test_approval_path_scans_bytes_not_text(mods, tmp_path, monkeypatch):
    """12-23 승인어 훅 12초 초과: 승인 경로 판정이 기록 전체를 글자로 줄마다 풀어 읽지 않는다 (판정은 그대로)."""
    import builtins
    _, ua = mods
    tr = tmp_path / "big.jsonl"
    tr.write_text(_user_line("y" * 2000) * 200 + _tool_line("CronCreate", "예약 문구") + _user_line("끝"), encoding="utf-8")
    real, text_opens = builtins.open, []
    def spy(f, mode="r", *a, **k):
        if str(f) == str(tr) and "b" not in mode:
            text_opens.append(mode)
        return real(f, mode, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    assert ua.scheduled_by_agent("예약 문구", str(tr)) is True
    assert ua.scheduled_by_agent("사람 글", str(tr)) is False
    assert text_opens == []


def test_byte_scan_same_verdict_edge_cases(mods, tmp_path):
    _, ua = mods
    sub = tmp_path / "s" / "subagents" / "a"
    sub.mkdir(parents=True)
    tr = tmp_path / "s.jsonl"
    tr.write_text("", encoding="utf-8")
    assert ua.scheduled_by_agent("A", str(tr)) is False                                   # 빈 파일
    tr.write_text(_user_line("CronCreate 라는 글만") + _tool_line("ScheduleWakeup", "B").rstrip("\n"), encoding="utf-8")
    assert ua.scheduled_by_agent("B", str(tr)) is True                                     # 끝 줄 개행 없음
    assert ua.scheduled_by_agent("CronCreate 라는 글만", str(tr)) is False                  # 사람 글 속 이름
    (sub / "x.jsonl").write_text(_tool_line("CronCreate", "하위 예약").replace("\n", "\r\n"), encoding="utf-8")
    assert ua.scheduled_by_agent("하위 예약", str(tr)) is True                              # 하위 작업·CRLF
    assert ua.scheduled_by_agent("A", str(tmp_path / "none.jsonl")) is True                # 못 읽음 = fail closed
