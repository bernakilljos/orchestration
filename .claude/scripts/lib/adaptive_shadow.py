# -*- coding: utf-8 -*-
"""Adaptive Intelligence shadow 판정 (R375 3a432280 · Q02/Q04/Q05).

모델 선택 전에 요청이 '정형·읽기 전용/가역' 인지 계산해 사유와 함께 **기록만** 한다.
- 실제 선택은 절대 바꾸지 않는다 (adopted=False 고정 · 자동 채택 금지 · 채택 전환은 사람 판정 뒤).
- 위험 판정은 기존 approval-gate.detect_risk 재사용 (새 위험 사전 만들지 않음).
- 어떤 예외든 삼키고 None 반환 -> 호출부는 기존 경로 그대로.
- 승인·권한·한도·독립 검증은 건드리지 않는다 (이 모듈은 그 경로를 호출하지 않는다).
"""
import importlib.util
import json
import os
import re
import time
from pathlib import Path

_LIB = Path(__file__).resolve().parent
_CONFIG = _LIB.parents[1] / "config" / "adaptive-shadow.json"


def _load_config(path=None):
    with open(path or _CONFIG, encoding="utf-8") as f:
        return json.load(f)


def _detect_risk(message):
    """기존 approval-gate.detect_risk 재사용. 로드 실패 -> (None, 'UNKNOWN: ...') 로 불명 처리."""
    try:
        spec = importlib.util.spec_from_file_location("_approval_gate_shadow", _LIB.parent / "approval-gate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.detect_risk(message), None
    except Exception as e:  # noqa: BLE001
        return None, "UNKNOWN: 위험 판정 로드 실패 %s" % type(e).__name__


def _any(patterns, text):
    return [p for p in patterns if re.search(p, text, re.IGNORECASE)]


def decide(message, actual=None, config=None):
    """shadow 판정 dict. 예외 시 None (호출부는 기존 경로)."""
    try:
        cfg = config or _load_config()
        text = message or ""
        reasons = []
        risk, risk_err = _detect_risk(text)
        if risk_err:
            reasons.append(risk_err)
        if risk:
            klass, kind = "risky", "model"
            reasons.append("위험 패턴(%s) -> 승인 게이트 대상 · 모델/기존 경로 유지" % risk["category"])
        elif risk_err:
            klass, kind = "unknown", "model"
        elif _any(cfg["model_required_patterns"], text):
            klass, kind = "unknown", "model"
            reasons.append("판단·설계 어휘 -> 허용 모델")
        elif _any(cfg["read_only_patterns"], text):
            klass, kind = "read_only", cfg["candidates"]["read_only"]["kind"]
            reasons.append("읽기 전용 어휘 -> 기존 CLI/Skill 후보")
        elif _any(cfg["reversible_patterns"], text):
            klass, kind = "reversible", cfg["candidates"]["reversible"]["kind"]
            reasons.append("가역(dry-run/미리보기) 어휘 -> 기존 CLI/Skill 후보")
        else:
            klass, kind = "unknown", "model"
            reasons.append("근거 불충분 -> 허용 모델")
        cand = cfg["candidates"].get(klass, {}).get("candidate")
        return {
            "mode": "shadow", "adopted": False, "class": klass, "shadow_kind": kind,
            "shadow_candidate": cand, "reasons": reasons,
            "actual_selection": actual,   # 실제 실행 선택 (코드 판단과 분리해 그대로 전달)
            "executed_by": "existing_route",
        }
    except Exception:  # noqa: BLE001
        return None


def record(decision, root=None, config=None):
    """jsonl 한 줄 append (실패는 삼킴). 반환 = 기록 여부."""
    if not decision:
        return False
    try:
        cfg = config or _load_config()
        base = Path(root or os.environ.get("ORCHESTRATION_ROOT") or _LIB.parents[2])
        d = base / ".claude" / "state"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / cfg.get("log_file", "adaptive-shadow.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": int(time.time()), **decision}, ensure_ascii=False) + "\n")
        return True
    except Exception:  # noqa: BLE001
        return False
