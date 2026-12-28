"""R375 3a432280 (3d2a1090·a3f9da7d): 바꾸는 동작이 섞인 요청이 조회 어휘 하나로 read_only·reversible 로 분류되던 것 ·
비용 합계를 행마다 반올림해 아주 작은 비용이 0 이 되던 것.

역검증: AS_SRC=<수정 전 adaptive_shadow.py> 이면 섞인 요청·작은 비용 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
CONFIG = json.loads((SCRIPTS.parent / "config" / "adaptive-shadow.json").read_text(encoding="utf-8"))
_spec = importlib.util.spec_from_file_location("as_3a43_mixed", Path(os.environ.get("AS_SRC") or SCRIPTS / "lib" / "adaptive_shadow.py").resolve())
asd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(asd)


@pytest.fixture(autouse=True)
def _no_risk(monkeypatch):
    monkeypatch.setattr(asd, "_detect_risk", lambda m: (None, None))      # 위험 판정과 분리해 어휘 분류만 본다


def _cls(text):
    return asd.decide(text, config=CONFIG)["class"]


@pytest.mark.parametrize("text", [
    "운영 DB 데이터 전부 지우고 목록 보여줘", "서버 재시작하고 로그 확인해줘", "결제 취소 처리하고 내역 조회", "커밋하고 상태 보여줘",
    "메일 보내고 결과 확인해줘", "dry-run 으로 배포 미리보기 후 실제 배포",
    "설정 바꿔줘 그리고 상태 확인", "로그 확인하고 서버 꺼줘", "상태 확인 후 배포", "파일 옮겨놓고 목록 출력", "업데이트 해주고 현황 알려줘",
    "목록 보여주고 오래된 것 삭제해", "커밋 후 상태 보여줘", "패키지 설치한 뒤 버전 출력", "show status and restart the server",
    "delete old rows then list them", "시험 실행하고 결과 확인", "상태 조회, 커밋",
    "확인하고 보완해", "종결 목록 확인하고 원장에 반영해", "목록 다시 확인해서 개발 해"])
def test_mixed_change_request_is_unknown(text):
    assert _cls(text) == "unknown"


@pytest.mark.parametrize("text", [
    "현재 상태 조회해줘", "커밋 목록 보여줘", "배포 상태 확인해줘", "삭제된 파일 목록 출력", "변경 내역 조회", "최근 수정한 파일 보여줘",
    "보낸 메일 목록 확인", "git status show", "show commit log", "설치 현황 알려줘", "승인 대기 목록 조회", "실행 중인 작업 목록",
    "종료 코드 확인", "업데이트 이력 보여줘", "수정하지 말고 상태만 확인해줘", "개발 안 한 목록 보여줘", "종결 후보 목록 확인해줘"])
def test_pure_query_stays_read_only(text):
    assert _cls(text) == "read_only"


@pytest.mark.parametrize("text", ["dry-run 으로 미리보기", "배포 dry-run", "preview"])
def test_pure_preview_stays_reversible(text):
    assert _cls(text) == "reversible"


def test_missing_change_vocabulary_is_unknown():
    assert asd.decide("상태 조회", config={k: v for k, v in CONFIG.items() if k != "mutating_patterns"})["class"] == "unknown"


def test_tiny_costs_are_rounded_once_at_the_end(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text('{"class":"x","shadow_kind":"model","adopted":false,"executed_by":"existing_route",'
                 '"actual_selection":{"estimated_cost_usd":0.0000004}}\n' * 1000, encoding="utf-8")
    out = asd.summarize(p, config={})
    assert (out["cost_rows"], out["cost_usd"]) == (1000, 0.0004)
