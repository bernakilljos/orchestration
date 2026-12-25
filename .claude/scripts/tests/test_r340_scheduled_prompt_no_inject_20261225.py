"""R340#2 (12-25 재발): 예약 도구(CronCreate·ScheduleWakeup)가 넣은 주기 프롬프트에 보조 훅 주입이 매번 붙었다.
실측(세션 116ad088 대화 기록): UserPromptSubmit 주입 중 예약 프롬프트 몫 628회 · 1,784,149자(78%) · 하루 37만 자 안팎.
12-18 대책은 «cron 문구를 [LOOP] 로 시작» 이라는 운영 약속뿐이라 새 세션이 크론을 다시 만들 때 빠져 재발했다.
공식 hooks 문서에는 예약 발동을 구분하는 입력 필드가 없다 → 대화 기록의 예약 도구 입력 문구와 일치하는지로 판정
(정본 ledger_auto_register._scheduled_prompt 재사용). 각 단언의 기대값은 하나."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path.insert(0, str(HOOKS / "prompt"))
import _common  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("prompt_dispatch_r340", HOOKS / "prompt-dispatch.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PD = _load()
CRON_TEXT = "[10분 주기 점검] 저장소에서 git fetch 뒤 새 지시가 있으면 처리"


@pytest.fixture(autouse=True)
def _iso_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("TMP", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path))
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def _transcript(tmp_path, scheduled_prompt=None):
    p = tmp_path / "sess.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": "시작"}}]
    if scheduled_prompt:
        rows.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "CronCreate",
             "input": {"cron": "*/10 * * * *", "prompt": scheduled_prompt}}]}})
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return str(p)


def _ctx(prompt, transcript=""):
    return _common.Ctx(json.dumps({"prompt": prompt, "transcript_path": transcript, "session_id": "s-r340"},
                                  ensure_ascii=False))


def _ran(ctx):
    sched = PD._agent_scheduled(ctx)
    return [n for n, _m in PD.HOOKS if not PD._skip_for_scheduled(n, sched)]


def test_cron_prompt_runs_only_required_and_record(tmp_path):
    ctx = _ctx(CRON_TEXT, _transcript(tmp_path, CRON_TEXT))
    assert sorted(_ran(ctx)) == sorted(set(PD.REQUIRED_HOOKS) | PD.SCHEDULED_KEEP)


def test_cron_prompt_whitespace_normalized(tmp_path):
    ctx = _ctx("  [10분 주기 점검]   저장소에서 git fetch 뒤\n새 지시가 있으면 처리 ", _transcript(tmp_path, CRON_TEXT))
    assert PD._agent_scheduled(ctx) is True


def test_human_prompt_runs_all(tmp_path):
    ctx = _ctx("이 파일 고쳐줘", _transcript(tmp_path, CRON_TEXT))
    assert _ran(ctx) == [n for n, _m in PD.HOOKS]


def test_no_transcript_fail_open_runs_all():
    ctx = _ctx(CRON_TEXT, "")
    assert _ran(ctx) == [n for n, _m in PD.HOOKS]


def test_unreadable_transcript_fail_open(tmp_path):
    ctx = _ctx(CRON_TEXT, str(tmp_path / "없음.jsonl"))
    assert PD._agent_scheduled(ctx) is False


@pytest.mark.parametrize("p", ["[LOOP] 점검", "<task-notification>x</task-notification>"])
def test_loop_marker_counts_as_scheduled(p):
    assert PD._agent_scheduled(_ctx(p, "")) is True


def test_required_hooks_never_skipped():
    assert [n for n in PD.REQUIRED_HOOKS if PD._skip_for_scheduled(n, True)] == []


def test_schedulewakeup_sentinel_text_mismatch_runs_all(tmp_path):
    """설계 검증 반례: ScheduleWakeup 의 자리표시 문구(<<autonomous-loop-dynamic>>)는 발동 때 다른 글로 바뀐다
    → 문구 불일치 = 사람 입력과 같이 전부 실행 (주입이 줄지 않을 뿐 안내 누락 없음 · fail-open)."""
    p = tmp_path / "s2.jsonl"
    p.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t2", "name": "ScheduleWakeup",
         "input": {"delaySeconds": 600, "prompt": "<<autonomous-loop-dynamic>>"}}]}}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    ctx = _ctx("자율 반복 지침 본문", str(p))
    assert _ran(ctx) == [n for n, _m in PD.HOOKS]


def test_partial_line_at_end_not_counted(tmp_path):
    """설계 검증 반례(반쯤 쓴 결과): 예약 도구 줄이 개행 없이 끝나면(쓰는 중) 아직 예약으로 보지 않는다."""
    p = tmp_path / "s3.jsonl"
    line = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t3", "name": "CronCreate", "input": {"prompt": CRON_TEXT}}]}}, ensure_ascii=False)
    p.write_text(line, encoding="utf-8")
    assert PD._agent_scheduled(_ctx(CRON_TEXT, str(p))) is False
