"""12-22 사용자 «할 수 있는 걸 안 하고 못한다/미확인이라 함» — 증거 proactive_verification_gap_20261222.md.
재현: 하위 에이전트가 브라우저 시험 실패를 «원인 미확인 · 부하 탓 [추정]» 으로 보고 → 재현 없이 종료 · 혼자 돌려도 실패.
결함 ①: verify-subagent-confidence.sh 는 결과를 .result/.output/.response 에서 읽는데 실제 SubagentStop 입력엔 그 필드가 없다
         (12-22 subagent-last-payload.json 실측: agent_transcript_path 만 있음) → 검사가 한 번도 돌지 않았다.
결함 ②: «실패 + 원인 추정/미확인» 인데 다시 돌린 흔적이 없는 보고를 막는 장치가 없다.
결함 ③: PASS 판정 정규식 [OK] 가 문자 집합이라 O·K 한 글자만 있어도 PASS 로 봤다.
기대: 대화 기록에서 마지막 보고를 읽고 ②면 1회 종료 차단(이유 = 지금 단독 재현) · stop_hook_active 면 통과(무한 반복 X).
HOOK_SRC 로 다른 판(HEAD 사본)을 지정해 역검증."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("HOOK_SRC") or ROOT / ".claude" / "hooks" / "verify-subagent-confidence.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _run(tmp_path, text, stop_active=False):
    (tmp_path / "plugins").mkdir(exist_ok=True)
    tp = tmp_path / "agent.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": "시험 돌려"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}]
    tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    payload = {"hook_event_name": "SubagentStop", "agent_id": "a1", "agent_transcript_path": str(tp),
               "stop_hook_active": stop_active}
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload, ensure_ascii=False), capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=60)
    out = (r.stdout or "").strip()
    return json.loads(out) if out.startswith("{") else {}


UNPROVEN = "브라우저 시험 1개 실패했습니다. 원인은 확인하지 못했고 게이트 부하 탓으로 [추정]합니다."


def test_unproven_failure_blocks_stop_once(tmp_path):
    o = _run(tmp_path, UNPROVEN)
    assert o.get("decision") == "block" and "재현" in (o.get("reason") or ""), o


def test_no_infinite_block_when_stop_hook_active(tmp_path):
    assert _run(tmp_path, UNPROVEN, stop_active=True).get("decision") != "block"


def test_rerun_evidence_passes(tmp_path):
    t = UNPROVEN + " 같은 시험을 단독으로 3회 다시 돌려 2회 실패를 재현했고 오류 원문은 logs/x.txt 에 저장했습니다."
    assert _run(tmp_path, t).get("decision") != "block"


def test_plain_success_passes(tmp_path):
    assert _run(tmp_path, "시험 12개 모두 통과했습니다.").get("decision") != "block"


def test_ok_char_class_not_pass(tmp_path):
    """confidence 3 + 글자 'O' 만 있는 보고가 PASS 로 잡히면 안 된다 (종전 [OK] 문자 집합)."""
    o = _run(tmp_path, "Confidence 3 · 결과 Observed only")
    assert "PASS 라벨" not in json.dumps(o, ensure_ascii=False)
