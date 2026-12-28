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
import math
import os
import re
import time
from pathlib import Path

_LIB = Path(__file__).resolve().parent
_CONFIG = _LIB.parents[1] / "config" / "adaptive-shadow.json"
_PUSH_MENTION = re.compile(r"\bgit\s+push\b[^\n·,;)\]]*")   # 자연어 속 push 언급 한 덩어리 (가운뎃점·쉼표·괄호에서 끊음)


def _load_config(path=None):
    with open(path or _CONFIG, encoding="utf-8") as f:
        return json.load(f)


def _detect_risk(message):
    """기존 approval-gate.detect_risk 재사용. 로드 실패 -> (None, 'UNKNOWN: ...') 로 불명 처리."""
    try:
        spec = importlib.util.spec_from_file_location("_approval_gate_shadow", _LIB.parent / "approval-gate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # 12-23 R375 3a432280 실측: 그림자 기록 729건 중 551건(75.6%)이 «irreversible» — 전부 정기 점검 프롬프트 속
        #   «단독 git push origin main» 언급(명령 판정기를 자연어에 그대로 적용). 그 언급 자체가 자동 허용 일반 push(is_plain_push)면
        #   위험 근거에서 뺀다 · 강제·삭제·다른 원격 등 일반 push 가 아닌 언급은 그대로 위험 (판정기는 그대로 재사용)
        text = _PUSH_MENTION.sub(lambda m: " " if mod.is_plain_push(m.group(0).strip()) else m.group(0), message or "")
        return mod.detect_risk(text), None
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
        elif "mutating_patterns" not in cfg or _any(cfg["mutating_patterns"], text):
            # 12-28 3a432280: 조회 어휘가 하나만 있어도 읽기 전용으로 보던 것 («서버 재시작하고 로그 확인») → 바꾸는 동작이 섞이면 불명
            klass, kind = "unknown", "model"
            reasons.append("바꾸는 동작이 섞임(또는 변경 어휘 설정 없음) -> 허용 모델")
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


def summarize(path=None, root=None, config=None):
    """기록 집계 (R375 3a432280 잔여: 경로별 동등성·실패율·비용·변경 정책 반례) — 읽기 전용 · 채택 판단 근거만.

    - 동등성: shadow 후보 종류(cli/model) 와 실제 선택(항상 모델 경로) 이 같은 비율 · 다르면 «채택 시 경로가 바뀌는 행»
    - 실패율: 위험 판정 로드 실패(UNKNOWN:) 와 깨진 줄
    - 비용: 실제 선택에 estimated_cost_usd 가 있는 행만 합산 · 없으면 미측정 (0 으로 채우지 않음)
    - 변경 정책 반례: adopted≠False 또는 executed_by≠existing_route 인 행 (자동 채택 금지 계약 위반)
    - 실행 결과(성공·품질) 는 기록에 없으므로 채택 가능 여부는 판정하지 않는다 (ready_to_adopt=False 고정)."""
    cfg = config or _load_config()
    if path is None:
        base = Path(root or os.environ.get("ORCHESTRATION_ROOT") or _LIB.parents[2])
        path = base / ".claude" / "state" / cfg.get("log_file", "adaptive-shadow.jsonl")
    out = {"path": str(path), "total": 0, "malformed": 0, "by_class": {}, "same_path": 0, "would_change": 0,
           "risk_load_fail": 0, "policy_violations": 0, "violation_samples": [],
           "cost_rows": 0, "cost_usd": None, "ready_to_adopt": False,
           "note": "실행 결과(성공·품질) 기록 없음 -> 채택 판단 불가 · 집계만"}
    if not Path(path).is_file():
        out["note"] = "기록 파일 없음 -> 미측정"
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                if not isinstance(r, dict):
                    raise ValueError
            except ValueError:
                out["malformed"] += 1
                continue
            out["total"] += 1
            k = str(r.get("class"))
            out["by_class"][k] = out["by_class"].get(k, 0) + 1
            if r.get("shadow_kind") == "model":
                out["same_path"] += 1
            else:
                out["would_change"] += 1
            if any(str(x).startswith("UNKNOWN:") for x in (r.get("reasons") or [])):
                out["risk_load_fail"] += 1
            if r.get("adopted") is not False or r.get("executed_by") != "existing_route":
                out["policy_violations"] += 1
                if len(out["violation_samples"]) < 5:
                    out["violation_samples"].append(r.get("ts"))
            act = r.get("actual_selection") or {}
            c = act.get("estimated_cost_usd") if isinstance(act, dict) else None
            # 12-23 3a432280 독립 판정: NaN 만 거르면 bool(int 하위형)·±Infinity·음수가 합계에 들어감 → 유효 비용 = 유한·0 이상 숫자만 · 나머지는 cost_invalid
            # 12-24 검토 B3: JSON 의 아주 큰 정수(1e309 넘는 int)는 math.isfinite 가 OverflowError 로 요약 전체를 죽였다 → 무효 비용으로 셈
            fc = None
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                try:
                    fc = float(c)
                except OverflowError:
                    fc = None
            if fc is not None and math.isfinite(fc) and fc >= 0:
                out["cost_rows"] += 1
                # 리뷰 3b4e4a5c: 행마다 유한이어도 합계가 넘치면 inf → 합계는 미측정(None) + cost_overflow (Infinity 를 내보내지 않음 · 그 뒤 더하지 않음)
                if not out.get("cost_overflow"):
                    s = (out["cost_usd"] or 0.0) + fc
                    if math.isfinite(s):
                        out["cost_usd"] = s      # 반올림은 마지막에 한 번 (행마다 하면 0.0000004 x 1,000건 = 0.0)
                    else:
                        out["cost_usd"], out["cost_overflow"] = None, True
            elif c is not None:
                out["cost_invalid"] = out.get("cost_invalid", 0) + 1
    if out["cost_usd"] is not None:
        out["cost_usd"] = round(out["cost_usd"], 6)
    n = out["total"]
    out["same_path_rate"] = round(out["same_path"] / n, 4) if n else None
    out["fail_rate"] = round((out["risk_load_fail"] + out["malformed"]) / (n + out["malformed"]), 4) if (n + out["malformed"]) else None
    return out


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["summary"]:
        print(json.dumps(summarize(sys.argv[2] if len(sys.argv) > 2 else None), ensure_ascii=False, indent=1))
        sys.exit(0)
    print("usage: adaptive_shadow.py summary [jsonl]")
    sys.exit(2)
