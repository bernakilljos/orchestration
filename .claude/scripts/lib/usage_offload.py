#!/usr/bin/env python3
"""usage_offload.py — Claude 플랜 사용률(세션·주간)에 따라 일을 codex·gemini 로 넘기는 정본 1곳.

근거 2026-10-17 사용자 지시: «세션 90% 주간 90%면 codex도 시키고 95%이상이면 gemini도 시키자».

단계 (세션 five_hour · 주간 seven_day 중 **높은 쪽** 기준):
  level 0  (< CODEX_PCT)   평소대로
  level 1  (>= CODEX_PCT)  구현·리팩터·단순 작업 -> codex (Claude 는 설계·확인)
  level 2  (>= GEMINI_PCT) 위 + 검증·문서·대량 조사 -> gemini (Claude 는 최종 판단·커밋만)
  설계(design)·애매한 작업은 어느 단계든 Claude 에 남긴다 (D10 Gemini 자동 채택 금지와 정합).

입력: <계정 설정 폴더>/state/rate-limits.json — statusline_context.py 가 stdin rate_limits 로 쓰는 캐시.
      resets_at 이 지난 키는 이미 풀린 값이라 버린다. 파일이 없으면 level 0 (미측정은 넘기지 않음).
      신뢰 상태(usage_trust): 손상·비유한·bool·범위 밖·미래/오래된 측정은 유효 잔여로 보지 않는다 (UNKNOWN·STALE).
임계: 환경변수 USAGE_OFFLOAD_CODEX_PCT / USAGE_OFFLOAD_GEMINI_PCT 로 조정 (기본 90 / 95).
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from claude_env import config_dir, env_num  # noqa: E402

CODEX_PCT = env_num("USAGE_OFFLOAD_CODEX_PCT", 90.0, 1, 100)    # BASIS: agreed(2026-10-17 사용자 지시)
GEMINI_PCT = env_num("USAGE_OFFLOAD_GEMINI_PCT", 95.0, 1, 100)  # BASIS: agreed(2026-10-17 사용자 지시)
# 멈춤선 ≠ 위임 단계 (12-16 실측): 위임 2단계(95%)를 «자동 이어하기 멈춤» 으로 같이 써서 주간 95%↑ 동안 게이트 대기마다 개발이 멈췄다
#   (후보 37·열린 요청 37 인데 independent_next = "") · 멈춤선은 사용자 결정 99% (12-15 «99프로까지»)
STOP_PCT = env_num("USAGE_STOP_PCT", 99.0, 1, 100)              # BASIS: agreed(2026-12-15 사용자 지시)
# 측정값 유효 시간 — 이보다 오래된 키는 STALE (종전 request-ledger 의 캐시 파일 90분 기준을 키별 측정 시각으로 옮김)
MAX_AGE_SEC = env_num("USAGE_CACHE_MAX_AGE_SEC", 5400.0, 60, 7 * 86400)      # BASIS: 기존 정책(request-ledger BG_MAX_MIN 90분)
FUTURE_SKEW_SEC = env_num("USAGE_CACHE_FUTURE_SKEW_SEC", 300.0, 0, 3600)    # BASIS: 시계 오차 허용(그보다 미래 = 측정 시각 손상)
RATE_CACHE = Path(os.environ.get("USAGE_RATE_CACHE") or config_dir() / "state" / "rate-limits.json")

LABEL = {"five_hour": "세션", "seven_day": "주간"}

# level 별로 넘기는 작업 종류 -> 대상 AI
OFFLOAD = {
    1: {"implement": "codex", "refactor": "codex", "simple": "codex"},
    2: {"implement": "codex", "refactor": "codex", "simple": "codex",
        "verify": "gemini", "document": "gemini"},
}


def _finite(v) -> bool:
    """숫자로 믿을 수 있는 값 — bool(True=1)·NaN·Inf·문자열은 측정값이 아니다."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def usage_trust(path: Path | None = None, now: float | None = None) -> dict:
    """사용량 캐시의 신뢰 상태 — 화면·라우터·Stop·배정 admission 이 같이 쓰는 판정 근거 1곳 (R375 04046372 P0-1).

    반환 {'state': VALID|UNKNOWN|STALE|EXHAUSTED, 'usage': {유효 키: %}, 'keys': {키: {'state','reason'}}, 'partial', 'reason'}
      키 상태  VALID   범위 안 유한 수치 + 측정 시각이 MAX_AGE_SEC 이내 + 리셋 전
               RESET   resets_at 이 지남 (이미 풀린 창 — 옛 값을 쓰지 않는다)
               ABSENT  캐시에 그 키가 없음 (statusline 이 아직 못 받음)
               STALE   측정 시각이 오래됨 (key_ts → ts → 파일 수정 시각 순 · 구 형식 호환)
               UNKNOWN 수치·측정 시각이 손상 (NaN·Inf·bool·범위 밖·미래 시각)
      전체     유효 키 하나라도 멈춤선(STOP_PCT) 이상 → EXHAUSTED (다른 키가 UNKNOWN·STALE 이어도 풀리지 않는다)
               손상 키 있음 → UNKNOWN · 오래된 키 있음 → STALE · 유효 키만(+RESET·ABSENT = partial) → VALID
               유효 키 없음(파일 없음·깨짐·빈 객체·두 창 만료) → UNKNOWN
    UNKNOWN·STALE 은 «여유 있음» 이 아니다 — 잔여 사용량을 지어내지 않는다 (수치만 읽고 비밀값은 다루지 않음)."""
    path = RATE_CACHE if path is None else path
    now = time.time() if now is None else now
    out = {"state": "UNKNOWN", "usage": {}, "keys": {}, "partial": False, "reason": ""}
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        mtime = Path(path).stat().st_mtime
    except FileNotFoundError:
        out["reason"] = "캐시 없음"
        return out
    except Exception as e:  # noqa: BLE001 — 깨진 JSON·권한·인코딩
        out["reason"] = f"캐시 읽기 실패({type(e).__name__})"
        return out
    rl = d.get("rate_limits") if isinstance(d, dict) else None
    if not isinstance(rl, dict):
        out["reason"] = "rate_limits 없음(빈 객체·형식 다름)"
        return out
    key_ts = d.get("key_ts") if isinstance(d.get("key_ts"), dict) else {}
    for k in LABEL:
        v = rl.get(k)
        if not isinstance(v, dict):
            out["keys"][k] = {"state": "ABSENT", "reason": "키 없음"}
            continue
        pct, reset = v.get("used_percentage"), v.get("resets_at")
        if _finite(reset) and reset < now:
            out["keys"][k] = {"state": "RESET", "reason": "리셋 지남"}   # 이미 리셋됨 — 옛 값으로 넘기지 않는다
            continue
        if not _finite(pct) or not 0 <= pct <= 100:
            out["keys"][k] = {"state": "UNKNOWN", "reason": "수치 손상(비유한·bool·범위 밖·숫자 아님)"}
            continue
        if k in key_ts:
            ts = key_ts[k]
        elif "ts" in d:
            ts = d["ts"]
        else:
            ts = mtime                                  # 구 형식(측정 시각 기록 없음) — 파일 수정 시각
        if not _finite(ts) or ts < 0 or ts > now + FUTURE_SKEW_SEC:
            out["keys"][k] = {"state": "UNKNOWN", "reason": "측정 시각 손상·미래"}
            continue
        if now - ts > MAX_AGE_SEC:
            out["keys"][k] = {"state": "STALE", "reason": f"측정 후 {int((now - ts) // 60)}분 경과"}
            continue
        out["keys"][k] = {"state": "VALID", "reason": ""}
        out["usage"][k] = float(pct)
    states = {k: i["state"] for k, i in out["keys"].items()}
    bad = [k for k, s in states.items() if s == "UNKNOWN"]
    stale = [k for k, s in states.items() if s == "STALE"]
    if stop_reached(out["usage"]):
        out["state"] = "EXHAUSTED"
        out["reason"] = "유효 키가 멈춤선 이상"
    elif bad:
        out["reason"] = "손상 키: " + ", ".join(f"{LABEL[k]}({out['keys'][k]['reason']})" for k in bad)
    elif stale:
        out["state"] = "STALE"
        out["reason"] = "오래된 키: " + ", ".join(f"{LABEL[k]}({out['keys'][k]['reason']})" for k in stale)
    elif out["usage"]:
        out["state"] = "VALID"
    else:
        out["reason"] = "유효한 측정 없음(" + ", ".join(f"{LABEL[k]} {s}" for k, s in states.items()) + ")"
    out["partial"] = bool(out["usage"]) and len(out["usage"]) < len(LABEL)
    return out


def read_usage(path: Path | None = None, now: float | None = None) -> dict:
    """{'five_hour': pct, 'seven_day': pct} — 신뢰할 수 있는 키만 (없음·리셋 지남·손상·오래된 키는 빠진다 · 판정 근거 usage_trust)."""
    return usage_trust(path, now)["usage"]


def level_of(usage: dict) -> tuple[int, float, str]:
    """(level, 기준 %, 기준 키). 둘 중 높은 쪽."""
    if not usage:
        return 0, 0.0, ""
    key = max(usage, key=lambda k: usage[k])
    pct = usage[key]
    lvl = 2 if pct >= GEMINI_PCT else 1 if pct >= CODEX_PCT else 0
    return lvl, pct, key


def stop_reached(usage: dict) -> bool:
    """세션·주간 중 높은 쪽이 멈춤선(STOP_PCT) 이상 — 자동 이어하기·고비용 배정을 멈출 때만 쓴다 (위임 단계와 별개)."""
    return bool(usage) and max(usage.values()) >= STOP_PCT


def cli_available(ai: str) -> bool:
    return shutil.which(ai) is not None


def offload_target(task_type: str, usage: dict | None = None) -> str | None:
    """이 작업 종류를 넘길 AI ('codex'|'gemini') 또는 None (Claude 유지)."""
    lvl, _, _ = level_of(read_usage() if usage is None else usage)
    ai = OFFLOAD.get(lvl, {}).get(task_type)
    if ai and not cli_available(ai):
        return None
    return ai


def status(usage: dict | None = None) -> dict:
    trust = usage_trust() if usage is None else None
    usage = trust["usage"] if trust else usage
    lvl, pct, key = level_of(usage)
    return {
        "level": lvl,
        "pct": pct,
        "basis": LABEL.get(key, ""),
        "usage": {LABEL[k]: v for k, v in usage.items()},
        "trust": trust["state"] if trust else "",          # VALID·UNKNOWN·STALE·EXHAUSTED (usage 를 직접 넘긴 호출은 "")
        "trust_reason": trust["reason"] if trust else "",
        "stop": stop_reached(usage),
        "thresholds": {"codex": CODEX_PCT, "gemini": GEMINI_PCT},
        "offload": OFFLOAD.get(lvl, {}),
        "cli": {"codex": cli_available("codex"), "gemini": cli_available("gemini")},
    }


def notice(usage: dict | None = None) -> str:
    """프롬프트 주입 문구 — level 0 이면 빈 문자열."""
    s = status(usage)
    if s["level"] == 0:
        return ""
    use = " · ".join(f"{k} {v:.0f}%" for k, v in s["usage"].items())
    miss = [a for a, ok in s["cli"].items() if not ok]
    tail = f" (CLI 없음: {', '.join(miss)} → 해당 작업은 Claude 유지)" if miss else ""
    if s["level"] == 1:
        body = (f"구현·리팩터·단순 반복은 codex 로 넘겨라 — task-instruction.md 작성 후 "
                f"`python .claude/scripts/auto-dispatch.py` (codex-rules.md). Claude 는 설계·검증·커밋만.")
    else:
        body = (f"구현·리팩터·단순 반복 → codex, 검증·문서·대량 조사 → gemini (task-instruction.md 필수). "
                f"Claude 는 최종 판단·커밋·사용자 답변만. Gemini 결과는 자동 채택 X (D10).")
    return (f"[사용량 위임 L{s['level']}] {use} ≥ {CODEX_PCT if s['level'] == 1 else GEMINI_PCT:.0f}% "
            f"({s['basis']} 기준) — {body}{tail}")


if __name__ == "__main__":
    print(json.dumps(status(), ensure_ascii=False, indent=2))
