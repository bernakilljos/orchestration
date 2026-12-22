"""12-22 사용자 «서브 실행 2 · 아래 목록 4개 · 안맞는데 · 결함을 증명하고 개선».

추적 훅을 고친 뒤에도 상태줄은 2개로 셌다. 원인 = 상태줄 `_finished`: 에이전트 기록 끝의 마지막 응답에 도구 호출이 없고
2분 넘게 조용하면 «끝남» 으로 뺀다. 자기 백그라운드 시험을 기다리며 턴을 끝낸 에이전트가 정확히 그 모양이라 빠졌다.
기대: 추적 파일이 «자기 백그라운드 대기(bg_ids)» 로 열어 둔 에이전트는 기록 모양과 관계없이 센다.
SL_SRC 로 다른 판(수정 전 사본)을 불러 역검증."""
import datetime as _d
import importlib.util
import json
import os
import re
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
SRC = Path(os.environ.get("SL_SRC") or SCRIPTS / "statusline_context.py")


@pytest.fixture
def sl(tmp_path, monkeypatch):
    for d in (".claude/state", ".claude/logs", "plugins"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("sl_waitbg", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._MEMO.clear()
    return m


def _finished_transcript(p: Path):
    p.write_text(json.dumps({"message": {"role": "assistant", "content": [{"type": "text", "text": "백그라운드 시험을 기다립니다"}]}}) + "\n",
                 encoding="utf-8")
    old = time.time() - 600
    os.utime(p, (old, old))


def _agents(proj, waiting_bg):
    st = (_d.datetime.now(_d.timezone.utc) - _d.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tp = proj / "agent-w.jsonl"
    _finished_transcript(tp)
    w = {"id": "w1", "type": "general-purpose", "description": "🟣상 대기", "model": "opus", "start_ts": st, "transcript": str(tp)}
    if waiting_bg:
        w["bg_ids"] = ["bxyz"]
    r = {"id": "r1", "type": "general-purpose", "description": "🟣상 실행", "model": "opus", "start_ts": st}
    (proj / ".claude" / "state" / "active-agents.json").write_text(json.dumps([w, r], ensure_ascii=False), encoding="utf-8")


def _plain(x):
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", x or "")


def test_waiting_bg_agent_counted(sl, tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "cwd_to_proj_dir", lambda cwd: str(tmp_path))
    _agents(tmp_path, waiting_bg=True)
    a = _plain(sl.extra_gauges(str(tmp_path), {})["agents"])
    assert "실행 2" in a and "멈춤의심" not in a, a   # 기다리는 중인 에이전트는 조용한 게 정상


def test_finished_agent_without_bg_still_dropped(sl, tmp_path, monkeypatch):
    monkeypatch.setattr(sl, "cwd_to_proj_dir", lambda cwd: str(tmp_path))
    _agents(tmp_path, waiting_bg=False)
    a = _plain(sl.extra_gauges(str(tmp_path), {})["agents"])
    assert "실행 1" in a, a
