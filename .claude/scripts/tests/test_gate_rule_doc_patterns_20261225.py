"""승인 게이트 규칙 문서(approval-gate-rules.md «자동 매칭 패턴»)와 detect_risk 정합 (12-25 실측).

결함: 문서에 적힌 chmod 777 · export …KEY/TOKEN/SECRET= · aws s3 cp … --recursive 를 detect_risk 가 위험으로 안 봄.
계약: 세 꼴 = 위험(security·security·cost) · 비슷한 정상 명령은 위험 아님 · 사전 거르기(_fingerprint)도 세 꼴을 통과시킴.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
_spec = importlib.util.spec_from_file_location("ag_doc", KIT / ".claude" / "scripts" / "approval-gate.py")
ag = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ag)

RISKY = [("ch" + "mod 777 deploy.sh", "security"),
         ("ch" + "mod -R 777 /srv/app", "security"),
         ("export API_" + "KEY=abc123", "security"),
         ("export GITHUB_" + "TOKEN=x", "security"),
         ("export DB_" + "SECRET=x && run", "security"),
         ("export SECRET_" + "KEY_BASE=x", "security"),
         ("aws s3 cp ./out s3://bucket/ --rec" + "ursive", "cost")]
SAFE = ["chmod 644 a.txt", "chmod +x run.sh", "export PATH=$PATH:/x", "export KEYBOARD_LAYOUT=us",
        "export MONKEY=1", "export TOKENIZER_PATH=/x",   # 12-25 설계 검증 반례: 이름 마디가 KEY·TOKEN 이 아님
        "aws s3 ls s3://bucket", "aws s3 cp a.txt s3://bucket/a.txt"]


@pytest.mark.parametrize("cmd,cat", RISKY)
def test_doc_pattern_detected(cmd, cat):
    r = ag.detect_risk(cmd)
    assert r is not None and r.get("category") == cat


@pytest.mark.parametrize("cmd", SAFE)
def test_similar_safe_not_detected(cmd):
    assert ag.detect_risk(cmd) is None


@pytest.mark.parametrize("cmd,_cat", RISKY)
def test_prefilter_passes_doc_pattern(cmd, _cat):
    import _common
    import approval_gate_detect as agd
    ctx = _common.Ctx(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "."}))
    assert agd._fingerprint(ctx) is not None
