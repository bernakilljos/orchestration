#!/usr/bin/env python3
"""
router.py — 24/7 quota/budget-aware routing for Orchestration v1.

All tasks are routed before execution. Routes based on:
- Budget breaker state (daily spend limit)
- AI quota exceeded flags
- Task type and token estimate
- Retry count and prior AI choice

Returns RouteDecision with selected AI, thinking budget, caching flag, and fallback chain.
"""

from dataclasses import dataclass, field
from typing import Optional, List
from enum import Enum
import os
import sys
from pathlib import Path

# Add lib path
sys.path.insert(0, str(Path(__file__).parent))

from state_db import (
    is_breaker_tripped,
    is_quota_exceeded,
    get_metrics_summary,
    check_daily_rollover,
    add_spend,
)
from pricing import estimate_cost, PRICING
import orch_names as _orch_names  # 정본 이름 맵·레거시 alias (단일 출처)


class TaskType(str, Enum):
    """Task classification."""
    DESIGN = "design"          # Architecture, design, decisions
    IMPLEMENT = "implement"    # Code implementation
    VERIFY = "verify"          # Validation, review, summary
    DOCUMENT = "document"      # Documentation, research
    REFACTOR = "refactor"      # Code refactoring
    SIMPLE = "simple"          # Template filling, minor edits


# 12-30 결함 50건 21번: 모델 이름이 여기 박혀 있어 registry 가 새 모델을 골라도 옛 이름(opus-4-7·sonnet-4-6·haiku-4-5)으로 되돌아갔다
#   → 등급마다 ai-registry.yaml 의 첫 활성 모델을 쓴다 (registry 를 못 읽거나 그 등급에 활성 모델이 없으면 종전 이름)
def _model_now(family: str, legacy: str) -> str:
    try:
        from ai_registry import current_model
        return current_model(family)
    except Exception:  # noqa: BLE001 — registry 모듈이 없음 = 종전 동작
        return legacy


class AiChoice(str, Enum):
    """Available AI choices.

    Claude 3개는 등급 자리다 — 값은 registry 가 정하고, 이름 뒤의 번호(4_7·4_6·4_5)는 기존 호출자 호환용으로만 남긴다.

    P0b H4 (2026-10-29) · 호환 어댑터 패턴:
      - 기존 enum 멤버는 유지 (하위 호환 · 외부 호출자 깨짐 방지)
      - 신규 모델은 ai-registry.yaml 등록 후 _registry_resolve() 로 접근
      - Router 선택 로직은 ai_registry.preferred_for() 참조 (아래 route())
    """
    CLAUDE_OPUS_4_7 = _model_now("opus", "claude-opus-5-5")
    CLAUDE_SONNET_4_6 = _model_now("sonnet", "claude-sonnet-5-5")
    CLAUDE_HAIKU_4_5 = _model_now("haiku", "claude-haiku-5-5")
    CODEX = "codex"
    GEMINI = "gemini"
    WAIT = "wait"               # Cannot start now
    BREAKER = "breaker"         # Budget exceeded

    @classmethod
    def _missing_(cls, value):
        """등록된 다른 모델 이름(기록에 남은 옛 이름 포함) → 같은 등급 자리 · 모르는 이름은 종전처럼 ValueError."""
        return _registry_resolve(value) if isinstance(value, str) else None


def _registry_resolve(name: str) -> Optional[AiChoice]:
    """ai-registry 모델명 → AiChoice (호환 어댑터).

    registry 에만 있고 enum 미등록이면 가장 가까운 tier 로 fallback 매핑.
    """
    # 직접 매치
    for choice in AiChoice:
        if choice.value == name:
            return choice
    # tier 기반 fallback
    try:
        from ai_registry import get_model
        m = get_model(name) or {}
        tier = m.get("tier", "")
        if tier in ("default", "fallback", "cost_fallback", "legacy", "mythos_class", "access_gated"):
            return AiChoice.CLAUDE_OPUS_4_7
        if tier == "balanced":
            return AiChoice.CLAUDE_SONNET_4_6
        if tier == "fast_verify":
            return AiChoice.CLAUDE_HAIKU_4_5
        if tier == "long_context":
            return AiChoice.GEMINI
        if tier == "external_coder":
            return AiChoice.CODEX
    except Exception:
        pass
    return None


def registry_preferred(task_type_str: str, tokens: int = 0) -> Optional[AiChoice]:
    """Registry 참조로 preferred AI 반환 (H4 중앙화 helper).

    모델 추가 시 ai-registry.yaml 만 수정하면 자동 반영.
    """
    try:
        from ai_registry import preferred_for, is_available
        name = preferred_for(task_type_str, tokens=tokens)
        if name and is_available(name):
            return _registry_resolve(name)
    except Exception:
        pass
    return None


@dataclass
class RouteDecision:
    """Routing decision output."""
    ai: AiChoice
    use_thinking: bool = False
    thinking_budget: int = 0        # tokens; 0 = no thinking
    use_caching: bool = True        # prompt caching enabled
    worker_count: int = 1           # parallel workers (for codex)
    reason: str = ""                # decision rationale (logs)
    estimated_cost_usd: float = 0.0 # predicted cost
    wait_seconds: int = 0           # WAIT/BREAKER: delay before retry
    fallback_chain: List[AiChoice] = field(default_factory=list)


def route(
    task_type: TaskType,
    estimated_tokens: int,
    is_ambiguous: bool = False,
    retry_count: int = 0,
    prior_ai: Optional[AiChoice] = None,
    resources: Optional[dict] = None,
) -> RouteDecision:
    """
    Route a task to the best available AI.

    Decision logic (in order):
    1. Check budget breaker — if tripped, return BREAKER
    2. Check daily rollover (UTC midnight)
    3. Build quota map (check each AI)
    4. Select preferred AI by task type:
       - DESIGN/REFACTOR/ambiguous -> Opus 자리 + thinking
       - IMPLEMENT <200 tokens -> Sonnet 자리
       - IMPLEMENT 200-800k -> Opus 자리
       - IMPLEMENT >=800k -> Codex (parallel) or Gemini 1M
       - VERIFY -> Haiku 자리 (default), Gemini if >500k
       - DOCUMENT -> Sonnet 자리
       - SIMPLE -> Sonnet 자리
       - retry_count >0 AND prior_ai=(Sonnet/Haiku) -> Opus 자리
    5. Check preferred AI quota. If exceeded, use fallback_chain.
    6. If all exceeded -> WAIT with backoff
    7. Auto-enable thinking if DESIGN/REFACTOR or ambiguous or retry_count>0

    Args:
        task_type: Classification of task
        estimated_tokens: Estimated input tokens for task
        is_ambiguous: True if task description is unclear
        retry_count: Number of prior attempts
        prior_ai: Which AI was used last (if retry)

    Returns:
        RouteDecision with routing choice and metadata
    """
    # 65차 P1: 입력 크기 추정의 형식 검증 — bool(True=1)·실수·None(누락) 을 정상 크기로 보지 않는다 (추정하지 않고 보류)
    if isinstance(estimated_tokens, bool) or not isinstance(estimated_tokens, int):
        return RouteDecision(ai=AiChoice.WAIT, reason="입력 토큰 추정 형식 오류 (%s) — 크기를 추정하지 않고 보류"
                             % type(estimated_tokens).__name__)

    check_daily_rollover()

    # Step 1: Check budget breaker
    if is_breaker_tripped():
        return RouteDecision(
            ai=AiChoice.BREAKER,
            reason="Budget breaker is tripped (daily limit exceeded)",
            wait_seconds=3600,
        )

    # Step 2: Build quota availability map
    quota_map = {
        AiChoice.CLAUDE_OPUS_4_7: not is_quota_exceeded(AiChoice.CLAUDE_OPUS_4_7.value),
        AiChoice.CLAUDE_SONNET_4_6: not is_quota_exceeded(AiChoice.CLAUDE_SONNET_4_6.value),
        AiChoice.CLAUDE_HAIKU_4_5: not is_quota_exceeded(AiChoice.CLAUDE_HAIKU_4_5.value),
        AiChoice.CODEX: not is_quota_exceeded("codex"),
        AiChoice.GEMINI: not is_quota_exceeded("gemini"),
    }

    # Step 3: Select preferred AI by task type
    # P0b H4 (2026-10-29): Registry 우선 참조 (preferred_for) · 미매치 시 기존 로직
    preferred_ai = None
    fallback_chain = []
    use_thinking = False
    thinking_budget = 0

    # H4 중앙화: ai-registry 참조 (preferred + fallback_chain 모두 registry 기반)
    _registry_pref = registry_preferred(task_type.value, estimated_tokens)
    _registry_fb: List[AiChoice] = []
    if _registry_pref:
        try:
            from ai_registry import preferred_for, fallback_chain as _ai_fb
            primary_name = preferred_for(task_type.value, estimated_tokens)
            if primary_name:
                for fb_name in _ai_fb(primary_name, estimated_tokens):
                    resolved = _registry_resolve(fb_name)
                    if resolved and resolved not in _registry_fb and resolved != _registry_pref:
                        _registry_fb.append(resolved)
        except Exception:
            _registry_fb = []

    # 63차 M01: registry 가 «맞는 모델 없음»(None) 을 줬는데 아래 기존 분기가 context 를 보지 않고 기본 모델을 강제 선택하던 것 →
    #   입력 크기를 알고(>0) 등록된 활성 모델 중 하나도 맞지 않으면 보류(WAIT) + 분할 필요 사유 (억지 선택 X)
    #   입력 추정이 음수 = 잘못된 입력 → 보류
    try:
        from ai_registry import fits as _fits, list_models as _lm
        if estimated_tokens < 0:
            return RouteDecision(ai=AiChoice.WAIT, reason="입력 토큰 추정이 음수 — 잘못된 입력 (보류)")
        if estimated_tokens > 0 and not _registry_pref and _lm() and not any(_fits(n, estimated_tokens) for n in _lm()):
            return RouteDecision(ai=AiChoice.WAIT, reason="context 초과 — 입력+출력 여유가 맞는 활성 모델 없음 · 입력 분할 필요 (보류)")
    except ImportError:
        pass

    # P0b H1·H2 fix (2026-10-28): 하드코딩 임계값 (200·500k·800k) 제거
    # ai-registry.yaml routing_thresholds 참조 · 모델 추가 시 YAML 만 수정
    try:
        from ai_registry import get_routing_threshold as _grt, get_thinking_budget as _gtb
        _SMALL = _grt("small_task_tokens") or 2000
        _MEDIUM = _grt("medium_task_tokens") or 20000
        _LARGE = _grt("large_task_tokens") or 200000
        _RECALL = _grt("recall_task_tokens") or 800000
        _THINK_HIGH = _gtb("high") or 8000
        _THINK_MED = _gtb("medium") or 4000
    except Exception:
        # fail-closed to conservative defaults (ai-registry 로드 실패 시 작동 유지)
        _SMALL, _MEDIUM, _LARGE, _RECALL = 2000, 20000, 200000, 800000
        _THINK_HIGH, _THINK_MED = 8000, 4000

    if task_type == TaskType.DESIGN or task_type == TaskType.REFACTOR or is_ambiguous:
        preferred_ai = AiChoice.CLAUDE_OPUS_4_7
        use_thinking = True
        thinking_budget = _THINK_HIGH
        fallback_chain = [
            AiChoice.CLAUDE_SONNET_4_6,
            AiChoice.CLAUDE_HAIKU_4_5,
            AiChoice.GEMINI,
        ]

    elif task_type == TaskType.IMPLEMENT:
        if estimated_tokens < _SMALL:
            preferred_ai = AiChoice.CLAUDE_SONNET_4_6
            fallback_chain = [
                AiChoice.CLAUDE_HAIKU_4_5,
                AiChoice.CLAUDE_OPUS_4_7,
            ]
        elif estimated_tokens < _RECALL:
            preferred_ai = AiChoice.CLAUDE_OPUS_4_7
            fallback_chain = [
                AiChoice.CODEX,
                AiChoice.GEMINI,
                AiChoice.CLAUDE_SONNET_4_6,
            ]
        else:
            # >= recall: prefer Codex or Gemini (long context 처리)
            if quota_map[AiChoice.CODEX]:
                preferred_ai = AiChoice.CODEX
                fallback_chain = [
                    AiChoice.GEMINI,
                    AiChoice.CLAUDE_OPUS_4_7,
                ]
            else:
                preferred_ai = AiChoice.GEMINI
                fallback_chain = [
                    AiChoice.CODEX,
                    AiChoice.CLAUDE_OPUS_4_7,
                ]

    elif task_type == TaskType.VERIFY:
        # VERIFY 는 Haiku 가 default · 큰 context (recall 이상) 는 Gemini
        if estimated_tokens < _RECALL:
            preferred_ai = AiChoice.CLAUDE_HAIKU_4_5
            fallback_chain = [
                AiChoice.CLAUDE_SONNET_4_6,
                AiChoice.CLAUDE_OPUS_4_7,
            ]
        else:
            preferred_ai = AiChoice.GEMINI
            fallback_chain = [
                AiChoice.CLAUDE_OPUS_4_7,
                AiChoice.CLAUDE_HAIKU_4_5,
            ]

    elif task_type == TaskType.DOCUMENT:
        preferred_ai = AiChoice.CLAUDE_SONNET_4_6
        fallback_chain = [
            AiChoice.CLAUDE_HAIKU_4_5,
            AiChoice.CLAUDE_OPUS_4_7,
        ]

    elif task_type == TaskType.SIMPLE:
        preferred_ai = AiChoice.CLAUDE_SONNET_4_6
        fallback_chain = [
            AiChoice.CLAUDE_HAIKU_4_5,
            AiChoice.CLAUDE_OPUS_4_7,
        ]

    else:
        # Fallback for unknown type
        preferred_ai = AiChoice.CLAUDE_OPUS_4_7
        use_thinking = True
        thinking_budget = _THINK_HIGH
        fallback_chain = [
            AiChoice.CLAUDE_SONNET_4_6,
            AiChoice.CLAUDE_HAIKU_4_5,
            AiChoice.GEMINI,
        ]

    # Step 4: Handle retry logic (P0b H2 fix · ai-registry thinking_budget 참조)
    if retry_count > 0 and prior_ai in (
        AiChoice.CLAUDE_SONNET_4_6,
        AiChoice.CLAUDE_HAIKU_4_5,
    ):
        # If smaller model failed, escalate to Opus
        preferred_ai = AiChoice.CLAUDE_OPUS_4_7
        use_thinking = True
        thinking_budget = _THINK_MED if retry_count == 1 else _THINK_HIGH
        fallback_chain = [
            AiChoice.CLAUDE_SONNET_4_6,
            AiChoice.CLAUDE_HAIKU_4_5,
            AiChoice.GEMINI,
        ]

    # Step 4.5: Claude 플랜 사용률 위임 (세션·주간 중 높은 쪽 >=90% codex · >=95% gemini 추가)
    #   정본: lib/usage_offload.py. 설계·애매한 작업은 Claude 유지.
    offload_note = ""
    offload_tgt = None
    # 04046372 P0-2: 멈춤선(usage_offload.STOP_PCT · 유효 측정) 도달 = Claude 신규 선택 금지 — 위임·registry·재시도 승격·fallback 어느
    #   경로로도 되돌아가지 않는다 · 판정 근거는 화면·Stop·배정과 같은 usage_trust · 판정 실패·UNKNOWN·STALE 은 멈춤을 지어내지 않음(평소 라우팅)
    usage_stop = False
    try:
        from usage_offload import usage_trust as _usage_trust
        usage_stop = _usage_trust().get("state") == "EXHAUSTED"
    except Exception:  # noqa: BLE001
        usage_stop = False
    if usage_stop and (task_type == TaskType.DESIGN or is_ambiguous):
        # 설계·애매한 작업은 Claude 판단 몫 (Gemini 자동 채택 X · D10) → 다른 모델로 넘기지 않고 명시적 보류
        return RouteDecision(ai=AiChoice.WAIT, wait_seconds=600,
                             reason="사용량 멈춤선 도달 — 설계·애매한 작업은 Claude 판단 몫이라 다른 모델로 넘기지 않고 보류 (한도 회복 뒤 재평가)")
    if task_type != TaskType.DESIGN and not is_ambiguous:
        try:
            from usage_offload import offload_target, level_of, read_usage
            tgt = offload_target(task_type.value)
            if tgt:
                tgt_ai = AiChoice(tgt)
                if quota_map[tgt_ai]:
                    lvl, pct, _ = level_of(read_usage())
                    fallback_chain = [preferred_ai] + [a for a in fallback_chain if a not in (preferred_ai, tgt_ai)]
                    preferred_ai = tgt_ai
                    offload_tgt = tgt_ai
                    use_thinking, thinking_budget = False, 0
                    offload_note = f" [usage-offload L{lvl} {pct:.0f}%]"
        except Exception:
            pass  # noqa: BLE001 — 사용률 판정 실패 시 평소 라우팅

    # H4 중앙화 적용 (2026-10-29): Registry preferred 가 유효하고 quota OK 면 승격
    # 하드코딩 분기 결과보다 Registry 가 더 최신 (예: Opus 4.7 → Opus 5.5 자동 승격)
    _registry_decided = False
    # 04046372 P0-2: 사용량 위임으로 고른 대상은 registry 가 Claude 로 되돌리지 않는다 (종전: 위임 표시는 남고 선택은 Claude)
    if _registry_pref and _registry_pref != preferred_ai and not offload_note:
        if _registry_pref in quota_map and quota_map[_registry_pref]:
            # 기존 preferred 를 fallback 맨 앞에 보존
            prev = preferred_ai
            preferred_ai = _registry_pref
            # Registry fallback_chain 사용 · 기존 preferred 를 뒤에 보존
            new_fb = list(_registry_fb)
            if prev not in new_fb:
                new_fb.append(prev)
            fallback_chain = new_fb
            _registry_decided = True

    # Step 5: Check preferred AI quota
    # 64차 M01: 최종 선택 모델 자체가 입력+출력 여유에 맞는지 모든 경로에서 검증 — registry 선택이 None 이어도 다른 활성 모델
    #   하나가 맞으면 아래 하드코딩 분기로 내려와 맞지 않는 모델(예: 1M 창에 150만 토큰)을 고르던 것 → quota OK 이면서 맞는
    #   첫 후보 · 후보가 전부 안 맞으면 WAIT(분할) · 크기 모름(0) = 종전 동작 · registry 를 못 읽으면 종전 동작(검증 불가 표시)
    size_unverified = []

    def _ok_size(ai) -> bool:
        if estimated_tokens <= 0:
            return True
        try:
            from ai_registry import fits as _f2, get_model as _gm, list_models as _lm2
            if not _lm2():                               # registry 비어 있음·손상 = 크기 검증 불가 → 종전 enum 동작 + 사유 명시
                size_unverified.append(ai.value)
                return True
            return _f2(ai.value, estimated_tokens) if _gm(ai.value) else False
        except ImportError:
            size_unverified.append(ai.value)
            return True
    selected_ai = None
    size_rejected = []
    stop_rejected = []

    def _stop_blocked(ai) -> bool:
        return usage_stop and ai is not None and ai.value.startswith("claude")

    for ai in [preferred_ai] + [a for a in fallback_chain if a != preferred_ai]:
        if ai is None or not quota_map.get(ai, False):
            continue
        if _stop_blocked(ai):
            stop_rejected.append(ai.value)
            continue
        if not _ok_size(ai):
            size_rejected.append(ai.value)
            continue
        selected_ai = ai
        break
    if not selected_ai and stop_rejected:
        _why = (" · 위임 후보 %s 는 입력+출력 여유 부족" % ", ".join(size_rejected)) if size_rejected else ""
        return RouteDecision(ai=AiChoice.WAIT, wait_seconds=600,
                             reason="사용량 멈춤선 도달 — Claude 후보 %s 제외%s · 위임 가능한 다른 실행자 없음 (보류 · 한도 회복 뒤 재평가)"
                             % (", ".join(stop_rejected), _why))
    if not selected_ai and size_rejected:
        return RouteDecision(ai=AiChoice.WAIT, reason="context 초과 — 후보 %s 모두 입력+출력 여유 부족 · 입력 분할 필요 (보류)"
                             % ", ".join(size_rejected))
    # 65차 P1: registry 를 못 읽어 크기 검증이 불가(UNKNOWN)한데 입력이 크면 검증 없이 고르지 않고 분할 보류 ·
    #   작은 입력(기본 64000 미만 · 가장 작은 활성 창 200k − 출력 여유 128k 보다 낮게 둔 안전 상한)은 종전 enum 동작 유지
    try:
        _unv_max = int(_orch_names.env_get("ORCH_ROUTE_UNVERIFIED_MAX_TOKENS", "64000"))
    except ValueError:
        _unv_max = 64000
    if selected_ai and size_unverified and estimated_tokens >= _unv_max:
        return RouteDecision(ai=AiChoice.WAIT, reason="context 크기 검증 불가(UNKNOWN · registry 비어 있음·읽기 실패) + 입력 %d ≥ %d — "
                             "검증 없이 선택하지 않고 입력 분할 필요 (보류)" % (estimated_tokens, _unv_max))
    # 65차 P1: 반환 fallback_chain 도 실행 경계에서 안전한 후보만 — 선택 모델 제외 · quota OK · 크기 맞음(검증 가능할 때)
    safe_fallback = [a for a in fallback_chain
                     if a not in (None, selected_ai, AiChoice.WAIT, AiChoice.BREAKER) and quota_map.get(a, False) and _ok_size(a)
                     and not _stop_blocked(a)]

    # Step 6: If all exceeded, return WAIT
    if not selected_ai:
        # Find AI with nearest recovery time
        quota_map_exceeded = {
            ai: is_quota_exceeded(ai.value) for ai in AiChoice
            if ai not in (AiChoice.WAIT, AiChoice.BREAKER)
        }
        wait_seconds = 600  # Default 10 min
        return RouteDecision(
            ai=AiChoice.WAIT,
            reason="All AI quotas exceeded",
            wait_seconds=wait_seconds,
        )

    # Step 7: Estimate cost
    estimated_cost = 0.0
    if selected_ai not in (AiChoice.WAIT, AiChoice.BREAKER):
        estimated_cost = estimate_cost(
            selected_ai.value,
            tokens_in=estimated_tokens,
            tokens_out=int(estimated_tokens * 0.5),  # Conservative estimate
        )

    reason = f"{task_type.value} -> {selected_ai.value}"
    if is_ambiguous:
        reason += " (ambiguous)"
    if use_thinking:
        reason += f" + thinking({thinking_budget})"
    if offload_tgt is not None and selected_ai != offload_tgt:
        # 위임 대상을 실제로는 못 골랐으면 «위임함» 으로 적지 않는다 (화면·설명과 실제 선택 일치)
        offload_note = " [usage-offload 대상 %s 선택 불가(%s) → %s]" % (
            offload_tgt.value, "입력+출력 여유 부족" if offload_tgt.value in size_rejected else "quota", selected_ai.value)
    reason += offload_note
    if stop_rejected:
        reason += " [usage-stop — Claude 후보 제외]"
    if size_unverified:
        reason += " [context 크기 검증 불가 — registry 비어 있음·읽기 실패]"
    wc = _worker_count(selected_ai, resources)
    # 실측 문구(RAM%·CPU%)는 호출마다 달라져 같은 입력의 route 출력 불변 계약(test_adaptive_shadow)을 깬다 → 결과 수만 남김
    #   (측정 근거 = `repair_sandbox.py worker-cap <모델>` · gate22 회귀 2건 원인)
    reason += " [worker_cap %d]" % wc["workers"]

    return RouteDecision(
        ai=selected_ai,
        use_thinking=use_thinking,
        thinking_budget=thinking_budget,
        use_caching=True,
        worker_count=wc["workers"],
        reason=reason,
        estimated_cost_usd=estimated_cost,
        fallback_chain=safe_fallback,
    )



def _worker_model_key(ai: AiChoice) -> str:
    """AiChoice → orca-workers-config.json workers 키 (codex·gemini·haiku·claude)."""
    v = getattr(ai, "value", str(ai))
    if v.startswith("claude-haiku"):
        return "haiku"
    if v.startswith("claude"):
        return "claude"
    return v


def _worker_count(ai: AiChoice, cm: Optional[dict] = None) -> dict:
    """R375 a9a4cd89 P1: 동시 워커 수 = repair_sandbox.worker_cap (설정 상한 · RAM 표 · CPU 여유) — 종전 고정 상수(codex 4 · 그 외 1) 대체.
    cm = 자원 측정값 주입(시험·호출자) · None 이면 worker_cap 이 직접 측정 · 판정 실패 = UNKNOWN 보수 1."""
    key = _worker_model_key(ai)
    try:
        import repair_sandbox
        r = repair_sandbox.worker_cap(key, cm)
        return {"model": key, "workers": int(r["workers"]), "reason": str(r.get("reason", ""))}
    except Exception as e:  # noqa: BLE001
        return {"model": key, "workers": 1, "reason": "UNKNOWN(worker_cap 실패: %s) → 1" % type(e).__name__}


def register_outcome(
    decision: RouteDecision,
    tokens_in: int,
    tokens_out: int,
    success: bool,
    cost_usd: Optional[float] = None,
    cache_hit: bool = False,
    error_class: Optional[str] = None,
    task_id: Optional[str] = None,
) -> None:
    """
    Record task outcome to metrics and budget.

    Automatically:
    - Records metric row with tokens, cost, error_class
    - Updates today_spent_usd via add_spend()
    - Trips breaker if daily limit exceeded
    - Sets quota_exceeded if error_class in (quota, rate_limit)

    Args:
        decision: RouteDecision from route()
        tokens_in: Actual input tokens used
        tokens_out: Actual output tokens generated
        success: True if task completed successfully
        cost_usd: Actual cost (optional; will be calculated if omitted)
        cache_hit: True if prompt cache was hit
        error_class: 'quota' | 'rate_limit' | None
        task_id: Optional task identifier for tracking
    """
    from state_db import (
        record_metric,
        add_spend,
        is_breaker_tripped,
        trip_breaker,
        set_quota_exceeded,
    )
    import time

    # Calculate cost if not provided
    if cost_usd is None:
        cost_usd = estimate_cost(
            decision.ai.value,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )

    # Record metric
    record_metric(
        ai=decision.ai.value,
        model_id=decision.ai.value,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        latency_ms=0,
        success=success,
        task_id=task_id,
        cache_hit=cache_hit,
        error_class=error_class,
    )

    # Update budget
    if success and cost_usd > 0:
        add_spend(cost_usd)

    # Handle quota errors
    if error_class in ("quota", "rate_limit"):
        # Expire in 2 hours
        expires_at = int(time.time()) + 7200
        set_quota_exceeded(
            decision.ai.value,
            expires_at=expires_at,
            error_msg=error_class,
        )


if __name__ == "__main__":
    # Test routing
    decision = route(TaskType.DESIGN, 5000)
    print(f"DESIGN (5k tokens): {decision.ai.value}")
    print(f"  Thinking: {decision.use_thinking}, budget={decision.thinking_budget}")
    print(f"  Cost: ${decision.estimated_cost_usd:.4f}")
    print(f"  Reason: {decision.reason}")
    print()

    decision = route(TaskType.IMPLEMENT, 100)
    print(f"IMPLEMENT (100 tokens): {decision.ai.value}")
    print(f"  Reason: {decision.reason}")
    print()

    decision = route(TaskType.VERIFY, 1_000_000)
    print(f"VERIFY (1M tokens): {decision.ai.value}")
    print(f"  Reason: {decision.reason}")
