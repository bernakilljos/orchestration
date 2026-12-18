#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
route.py — CLI tool for routing decisions and budget management.

Usage:
    python route.py [--task-type TYPE] [--estimated-tokens N] [--ambiguous] [--status]
    python route.py --set-daily-limit USD
    python route.py --clear-quota AI_TYPE
    python route.py --trip-breaker
    python route.py --reset-breaker
    python route.py --metrics [--hours N]
    python route.py --usage          # 세션·주간 사용률 위임 단계 (>=90% codex · >=95% gemini)

Examples:
    # Get routing decision
    python route.py --task-type design --estimated-tokens 5000

    # Check system status
    python route.py --status

    # Set daily budget limit
    python route.py --set-daily-limit 50.00

    # View 24-hour metrics
    python route.py --metrics --hours 24
"""

import sys
import argparse
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))

from router import route, TaskType, AiChoice
from state_db import (
    init_schema,
    get_metrics_summary,
    is_breaker_tripped,
    is_quota_exceeded,
    trip_breaker,
    reset_breaker,
    clear_quota,
    check_daily_rollover,
    add_spend,
)


def cmd_route(args):
    """Route a single task."""
    task_type = TaskType(args.task_type) if args.task_type else TaskType.DESIGN
    estimated_tokens = args.estimated_tokens or 5000
    is_ambiguous = args.ambiguous

    decision = route(task_type, estimated_tokens, is_ambiguous=is_ambiguous)

    output = {
        "ai": decision.ai.value,
        "use_thinking": decision.use_thinking,
        "thinking_budget": decision.thinking_budget,
        "use_caching": decision.use_caching,
        "worker_count": decision.worker_count,
        "estimated_cost_usd": decision.estimated_cost_usd,
        "reason": decision.reason,
        "fallback_chain": [ai.value for ai in decision.fallback_chain],
    }

    # Adaptive shadow (R375 3a432280): 기록 전용 · 위 output 의 실제 선택은 바꾸지 않음 · 실패 시 생략
    if getattr(args, "shadow_message", None):
        try:
            from adaptive_shadow import decide, record
            sh = decide(args.shadow_message, actual={"ai": output["ai"], "reason": output["reason"]})
            if sh:
                sh["recorded"] = record(sh)
                output["shadow"] = sh
        except Exception:  # noqa: BLE001
            pass

    print(json.dumps(output, indent=2))


def cmd_status(args):
    """Print system status."""
    check_daily_rollover()

    breaker = is_breaker_tripped()
    metrics = get_metrics_summary(hours=24)

    print("=== Orchestration Router Status ===\n")

    # Budget status
    from state_db import get_db
    with get_db() as conn:
        budget_row = conn.execute(
            "SELECT today_spent_usd, daily_limit_usd FROM budget WHERE id=1"
        ).fetchone()
        today_spent = budget_row[0] if budget_row else 0.0
        daily_limit = budget_row[1] if budget_row else None

    if daily_limit:
        pct = (today_spent / daily_limit * 100) if daily_limit > 0 else 0
        limit_str = f"{daily_limit:.2f}"
        status_str = "TRIPPED" if breaker else "OK"
        print(f"Budget: ${today_spent:.2f} / ${limit_str} ({pct:.1f}%) - {status_str}")
    else:
        print(f"Budget: ${today_spent:.2f} / unlimited (no limit set)")

    print()

    # Claude 플랜 사용률 위임 단계 (lib/usage_offload.py)
    try:
        from usage_offload import status as usage_status
        us = usage_status()
        use = " / ".join(f"{k} {v:.0f}%" for k, v in us["usage"].items()) or "미측정"
        print(f"Usage offload: L{us['level']} ({use}) -> {us['offload'] or 'Claude 유지'}")
    except Exception as e:  # noqa: BLE001
        print(f"Usage offload: 판정 실패 ({e})")
    print()

    # Quota status (P0b H4 fix · 2026-10-29): 하드코딩 모델 리스트 제거
    # ai-registry.yaml 참조 → 모델 추가 시 YAML 만 수정 (코드 수정 X)
    print("Quota Status:")
    try:
        from ai_registry import list_models as _list_models
        _active = _list_models("active")
        _provisional = _list_models("provisional")
        _all = _active + _provisional
    except Exception:
        # fail-closed fallback (ai-registry 로드 실패 시 최소 동작)
        _all = ["claude-opus-5-5", "claude-sonnet-5", "claude-haiku-4-5", "codex", "gemini"]
    for ai_name in _all:
        status = "EXCEEDED" if is_quota_exceeded(ai_name) else "OK"
        _avail = ""
        try:
            from ai_registry import get_model as _gm
            _m = _gm(ai_name) or {}
            if _m.get("availability") == "provisional":
                _avail = " [provisional]"
        except Exception:
            pass
        print(f"  {ai_name:<24} {status}{_avail}")

    print()

    # Metrics
    if metrics:
        print("Metrics (24h):")
        for ai, stats in metrics.items():
            sr = stats["success_rate"]
            sr_txt = f"{sr * 100:.0f}% success" if sr is not None else "success UNKNOWN (결과 기록 없음)"
            cost = stats["total_cost_usd"]
            print(
                f"  {ai:<20} "
                f"{stats['count']} calls, "
                f"{sr_txt}, "
                f"${cost:.2f} cost"
            )
    else:
        print("Metrics: No data")


def cmd_set_daily_limit(args):
    """Set daily budget limit."""
    limit_usd = float(args.set_daily_limit)
    from state_db import get_db
    with get_db() as conn:
        conn.execute(
            "UPDATE budget SET daily_limit_usd = ? WHERE id = 1",
            (limit_usd,)
        )
        conn.commit()
    print(f"Daily limit set to ${limit_usd:.2f}")


def cmd_clear_quota(args):
    """Clear quota exceeded for an AI."""
    ai_type = args.clear_quota
    clear_quota(ai_type)
    print(f"Quota cleared for {ai_type}")


def cmd_trip_breaker(args):
    """Manually trip budget breaker."""
    trip_breaker("Manual: CLI trip")
    print("Budget breaker TRIPPED")


def cmd_reset_breaker(args):
    """Reset budget breaker."""
    reset_breaker()
    print("Budget breaker RESET")


def cmd_metrics(args):
    """Print detailed metrics."""
    hours = args.hours or 24
    metrics = get_metrics_summary(hours=hours)

    print(f"=== Metrics (last {hours}h) ===\n")
    if metrics:
        for ai, stats in metrics.items():
            print(f"AI: {ai}")
            print(f"  Calls: {stats['count']}")
            sr = stats["success_rate"]
            print(f"  Success rate: {sr*100:.1f}% (결과 아는 {stats.get('outcome_known', stats['count'])}건 기준)" if sr is not None
                  else "  Success rate: UNKNOWN (결과 기록 없음 · outcome_unknown 제외)")
            print(f"  Input tokens: {stats['tokens_in']:,}")
            print(f"  Output tokens: {stats['tokens_out']:,}")
            print(f"  Total cost: ${stats['total_cost_usd']:.4f}")
            print(f"  Avg latency: {stats['avg_latency_ms']:.0f}ms")
            print(f"  Cache hits: {stats['cache_hits']}")
            print()
    else:
        print("No metrics recorded")


def model_spent_24h(conn, ai: str):
    """최근 24시간 이 모델의 기록된 지출(USD) · 조회 실패 = None (0 으로 보지 않음).
    metrics: 비용 = cost_usd · 시각 = recorded_at(epoch 초) · 모델 = model_id(«ai» 는 claude-agent:fix 같은 역할 이름일 수 있음) —
    종전엔 없는 열(total_cost_usd·ts)을 조회해 항상 0 이었다 (2026-12-17). 비용을 안 남긴 호출(NULL)은 합계에 없다."""
    try:
        return float(conn.execute(
            "SELECT COALESCE(SUM(cost_usd),0) FROM metrics "
            "WHERE (model_id=? OR ai=?) AND recorded_at >= CAST(strftime('%s','now','-1 day') AS INTEGER)",
            (ai, ai)).fetchone()[0])
    except Exception as e:  # noqa: BLE001
        print(f"[route] {ai} 지출 조회 실패 — UNKNOWN ({type(e).__name__}: {e})", file=sys.stderr)
        return None


def cmd_check(args):
    """Check if an AI can be used (quota + budget + fable-5 20% gate).

    Exits 0 if OK, 1 if any gate fails. Prints flags on stdout.
    """
    ai = args.check
    from state_db import get_db

    # SUSPEND mode 이력:
    #   2026-06-12 US export-control 로 Fable 5 / Mythos 5 suspend
    #   2026-07-01 Anthropic 이 restored (api-release 공식 statement)
    # 재-suspend 필요 시 아래 set 에 모델 ID 추가
    SUSPEND_MODELS = set()

    quota_ok = 0 if is_quota_exceeded(ai) else 1
    budget_ok = 1
    fable_ok = 0 if ai in SUSPEND_MODELS else 1
    fable_spent = 0.0
    fable_cap = None

    with get_db() as conn:
        row = conn.execute(
            "SELECT breaker_tripped, today_spent_usd, daily_limit_usd "
            "FROM budget WHERE id=1"
        ).fetchone()
        if row:
            breaker = row[0] or 0
            today_spent = row[1] or 0.0
            daily_limit = row[2]
            if breaker:
                budget_ok = 0
            if daily_limit and today_spent >= daily_limit:
                budget_ok = 0

            # P0b H3 fix (2026-10-28): fable-5 특수 분기 → ai-registry.yaml budget_cap_pct 참조
            # 하드코딩 "claude-fable-5" + 0.20 cap 제거 · 모델 자체 속성으로 일원화
            # 새 모델 (mythos-5-1 등) 이 cap 필요 시 YAML 만 수정
            try:
                import sys as _sys
                _sys.path.insert(0, str(Path(__file__).parent / "lib"))
                from ai_registry import get_budget_cap_pct
                _cap_pct = get_budget_cap_pct(ai)
            except Exception:
                _cap_pct = None
            if _cap_pct and daily_limit:
                fable_spent = model_spent_24h(conn, ai)
                fable_cap = daily_limit * (_cap_pct / 100.0)
                # SUSPEND 모드면 fable_ok 가 이미 0 → 추가 게이트 영향 X
                if ai not in SUSPEND_MODELS and (fable_spent is None or fable_spent >= fable_cap):   # 지출을 모르면 상한 확인 불가 = 통과 안 함
                    fable_ok = 0

    if ai in SUSPEND_MODELS:
        print(
            f"quota_ok={quota_ok} budget_ok={budget_ok} fable_ok=0 "
            f"SUSPEND=US-export-control-2026-06-12 "
            f"fallback=claude-opus-4-8"
        )
        ok = 0
    elif fable_cap is not None:
        # H3 fix: hardcoded 'claude-fable-5' 비교 제거 · fable_cap 존재 자체가 cap 모델 신호
        print(
            f"quota_ok={quota_ok} budget_ok={budget_ok} cap_ok={fable_ok} "
            f"spent={'UNKNOWN' if fable_spent is None else f'${fable_spent:.2f}'} cap=${fable_cap:.2f}"
        )
        ok = quota_ok and budget_ok and fable_ok
    else:
        print(f"quota_ok={quota_ok} budget_ok={budget_ok}")
        ok = quota_ok and budget_ok

    # 주간 Fable 비중 상한 (계정 단위 · 일 USD 한도와 별개 · 2026-12-18 R375) — 가벼운 조회. 신규 호출 직전 권위 경로 = --fable-reserve
    if ai not in SUSPEND_MODELS:
        try:
            from fable_cap import is_fable_family, check as _fable_check
            if is_fable_family(ai):
                w = _fable_check()
                if w.get("measured") is False:
                    print(f"weekly=NOT_MEASURED reserve_required=1 fallback={w['fallback']}", file=sys.stderr)   # stdout 계약(종전 출력) 보존
                else:
                    print(f"weekly_ok={1 if w['ok'] else 0} weekly_share={w.get('share_pct')} weekly_cap={w.get('cap_pct')}"
                          + ("" if w["ok"] else f" weekly_reason={w['reason']!r} fallback={w['fallback']}"))
                    if not w["ok"]:
                        ok = 0
        except Exception as e:  # noqa: BLE001
            print(f"weekly_ok=0 weekly_reason='UNKNOWN: {type(e).__name__}: {e}'", file=sys.stderr)
            ok = 0
    sys.exit(0 if ok else 1)


def cmd_fable(args):
    """신규 Fable 자동 호출 전 원자적 예약 / 정산 / 해제 / 조회 (계정 단위 주간 비중 · fable_cap.py)."""
    import json as _j
    from fable_cap import reserve, settle, release, check
    act, rid = args.fable, args.request_id
    if act in ("reserve", "settle", "release") and not rid:
        print(_j.dumps({"ok": False, "reason": "--request-id 필수 (재시도 이중 계산 방지 키)"}, ensure_ascii=False))
        sys.exit(2)
    if act == "reserve":
        out = reserve(rid, args.model or "claude-fable-5-2", args.est_usd)
    elif act == "settle":
        out = settle(rid, args.usd)
    elif act == "release":
        out = release(rid)
    else:
        out = check()
    print(_j.dumps(out, ensure_ascii=False))
    sys.exit(0 if out.get("ok") else 1)


def cmd_usage(args):
    """Claude 플랜 사용률 위임 단계를 JSON 으로."""
    from usage_offload import status as usage_status
    print(json.dumps(usage_status(), ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description="Route tasks and manage budget/quota"
    )

    # Route command
    parser.add_argument(
        "--task-type",
        choices=["design", "implement", "verify", "document", "refactor", "simple"],
        help="Task classification",
    )
    parser.add_argument(
        "--estimated-tokens", type=int, help="Estimated input tokens"
    )
    parser.add_argument(
        "--ambiguous", action="store_true", help="Task is ambiguous"
    )

    parser.add_argument(
        "--shadow-message",
        help="shadow 판정(기록 전용): 요청 문장을 정형/읽기전용/가역 여부로 분류해 기록 · 실제 선택은 불변",
    )

    # Status command
    parser.add_argument("--status", action="store_true", help="Print system status")

    # Budget/quota commands
    parser.add_argument(
        "--set-daily-limit", help="Set daily budget limit (USD)"
    )
    parser.add_argument("--clear-quota", help="Clear quota for AI type")
    parser.add_argument("--trip-breaker", action="store_true", help="Trip budget breaker")
    parser.add_argument(
        "--reset-breaker", action="store_true", help="Reset budget breaker"
    )

    # Metrics
    parser.add_argument("--metrics", action="store_true", help="Print detailed metrics")
    parser.add_argument("--hours", type=int, help="Hours to include in metrics")

    parser.add_argument(
        "--usage", action="store_true",
        help="Claude plan usage offload level (session/weekly >=90%% codex, >=95%% gemini)",
    )

    # Check (quota + budget + fable-5 20% gate)
    parser.add_argument(
        "--check",
        help="Check if AI can be used (e.g. --check claude-fable-5). "
             "Exits 0 if OK, 1 if any gate fails.",
    )

    # Fable 계열 주간 비중 상한 (계정 단위) — 신규 Fable 자동 호출 전 예약 → 호출 후 정산
    parser.add_argument("--fable", choices=["reserve", "settle", "release", "status"],
                        help="Fable weekly-share cap: reserve|settle|release|status (일 USD 한도와 별개)")
    parser.add_argument("--request-id", help="예약 멱등 키 (같은 호출의 재시도는 같은 id)")
    parser.add_argument("--model", help="--fable reserve 대상 모델")
    parser.add_argument("--est-usd", type=float, help="--fable reserve 추정 비용 (없으면 보류)")
    parser.add_argument("--usd", type=float, help="--fable settle 실측 비용 (없으면 비용 불명 → 보류 유지)")

    args = parser.parse_args()

    # Initialize DB schema
    init_schema()

    if args.fable:
        return cmd_fable(args)

    # Route routing decision (default)
    if args.task_type or args.estimated_tokens or args.ambiguous or args.shadow_message:
        cmd_route(args)
    elif args.status:
        cmd_status(args)
    elif args.set_daily_limit:
        cmd_set_daily_limit(args)
    elif args.clear_quota:
        cmd_clear_quota(args)
    elif args.trip_breaker:
        cmd_trip_breaker(args)
    elif args.reset_breaker:
        cmd_reset_breaker(args)
    elif args.metrics:
        cmd_metrics(args)
    elif args.check:
        cmd_check(args)
    elif args.usage:
        cmd_usage(args)
    else:
        # Default: show status
        cmd_status(args)


if __name__ == "__main__":
    main()
