#!/usr/bin/env python3
"""
Model pricing per 1M tokens (2026-10-02 basis, USD — claude-api skill 모델표 2026-09-25 대조).
Source: https://docs.anthropic.com/en/docs/about-claude/models

tokenizer_factor:
    같은 텍스트가 각 모델의 tokenizer 로 얼마나 많은 토큰을 생성하는지 배수.
    기준 = Opus 4.7 tokenizer (=1.0). Opus 4.7 계열 (Fable 5, Sonnet 5, Mythos 5) 는
    이전 세대 대비 텍스트당 ~30% 더 많은 토큰 -> factor=1.3 (2026-07-02 api-release 공지).
    Opus 5 (2026-07-24) 는 4.8 계열 tokenizer 유지 -> factor=1.0.
    estimate_cost 는 이 factor 를 적용해 실제 청구 토큰을 재산정.
"""

PRICING = {
    # === 12-23 공식 단가표 대조 추가 (https://platform.claude.com/docs/en/about-claude/pricing · 본문 확인) ===
    #   5분 캐시 쓰기 = 입력×1.25 · 1시간 캐시 쓰기 = 입력×2 (공식 표 «Cache operation multiplier»)
    #   이 행이 없으면 접두사가 짧은 claude-fable-5·claude-opus-5 행이 대신 잡혀 틀린 단가가 된다
    "claude-fable-5-2": {
        "input": 8.0,
        "output": 40.0,
        "cache_write": 10.0,
        "cache_write_1h": 16.0,
        "cache_read": 0.2,
        "tokenizer_factor": 1.0,
    },
    "claude-mythos-5-2": {
        "input": 8.0,
        "output": 40.0,
        "cache_write": 10.0,
        "cache_write_1h": 16.0,
        "cache_read": 0.2,
        "tokenizer_factor": 1.0,
    },
    "claude-opus-5-6": {
        "input": 4.0,
        "output": 20.0,
        "cache_write": 5.0,
        "cache_write_1h": 8.0,
        "cache_read": 0.2,
        "tokenizer_factor": 1.0,
    },
    "claude-sonnet-5-6": {
        "input": 2.0,
        "output": 10.0,
        "cache_write": 2.5,
        "cache_write_1h": 4.0,
        "cache_read": 0.1,
        "tokenizer_factor": 1.0,
    },
    "claude-haiku-5-5": {
        # 프롬프트(캐시 포함) 10만 토큰 초과 요청은 long_factor 배 ($0.50/$2.50 · 캐시 단가도 같은 배수)
        "long_over": 100_000,
        "long_factor": 5,
        "input": 0.1,
        "output": 0.5,
        "cache_write": 0.125,
        "cache_write_1h": 0.2,
        "cache_read": 0.01,
        "tokenizer_factor": 1.0,
    },
    # === Opus 5.5 (2026-09-22 신규 default) ===
    # BASIS: agreed(2026-10-02, CLAUDE.md §3.2 가격표 $4/$20 · cache_read $0.20.
    #   cache_write 는 input×1.25 관행. tokenizer 공식 공지 없어 1.0 — 공지 나오면 갱신)
    "claude-opus-5-5": {
        "input": 4.0,
        "output": 20.0,
        "cache_write": 5.0,
        "cache_write_1h": 8,
        "cache_read": 0.2,
        "tokenizer_factor": 1.0,
    },
    # === Opus 5 (2026-07-24 신규 default, 4.8 대비 step-change) ===
    "claude-opus-5": {
        "input": 5.0,
        "output": 25.0,
        "cache_write": 6.25,
        "cache_write_1h": 10,
        "cache_read": 0.5,
        "tokenizer_factor": 1.0,  # 4.8 계열 tokenizer
        # 1M context 기본+최대, 128k 출력, thinking on-by-default.
        # BREAKING: thinking:{"type":"disabled"} + effort xhigh/max -> 400 error
    },
    # === Opus 4.7 계열 tokenizer (factor 1.0 기준) ===
    "claude-opus-4-7": {
        "input": 5.0,
        "output": 25.0,
        "cache_write": 6.25,
        "cache_write_1h": 10,
        "cache_read": 0.5,
        "tokenizer_factor": 1.0,
        # 2026-07-24: fast mode 제거 (400 error) — fast 는 4.8/Opus 5 로 마이그레이션
    },
    # === Opus 4.8 (2026-05-28 default->호환 fallback 2026-07-24, 4.7 대비 저렴) ===
    "claude-opus-4-8": {
        "input": 5.0,
        "output": 25.0,
        "cache_write": 6.25,
        "cache_write_1h": 10,
        "cache_read": 0.5,
        "tokenizer_factor": 1.0,  # 이전 tokenizer 사용
    },
    # === Fable 5 / Mythos 5 (2026-07-01 RESTORED, Opus 4.7 tokenizer) ===
    "claude-fable-5": {
        "input": 10.0,
        "output": 50.0,
        "cache_write": 12.5,
        "cache_write_1h": 20,
        "cache_read": 1.0,
        "tokenizer_factor": 1.3,  # 30% 더 많은 토큰
    },
    # === Fable 5.1 / Mythos 5.1 (2026-09-01, cache read $0.25 = 75% 저렴) ===
    "claude-fable-5-1": {
        "input": 10.0,
        "output": 50.0,
        "cache_write": 12.5,
        "cache_write_1h": 20,
        "cache_read": 0.25,
        "tokenizer_factor": 1.3,
    },
    "claude-mythos-5-1": {
        "input": 10.0,
        "output": 50.0,
        "cache_write": 12.5,
        "cache_write_1h": 20,
        "cache_read": 0.25,
        "tokenizer_factor": 1.3,
    },
    "claude-mythos-5": {
        "input": 10.0,
        "output": 50.0,
        "cache_write": 12.5,
        "cache_write_1h": 20,
        "cache_read": 1.0,
        "tokenizer_factor": 1.3,
    },
    # === Sonnet ===
    "claude-sonnet-4-6": {
        "input": 3.0,
        "output": 15.0,
        "cache_write": 3.75,
        "cache_write_1h": 6,
        "cache_read": 0.3,
        "tokenizer_factor": 1.0,
    },
    # === Sonnet 5.5 ===
    "claude-sonnet-5-5": {
        "input": 2.0,
        "output": 10.0,
        "cache_write": 2.5,
        "cache_write_1h": 4,
        "cache_read": 0.1,
        "tokenizer_factor": 1.3,
    },
    # === Sonnet 5 (2026-07-02 신규, Opus 4.7 tokenizer -> 실효 비용 ~30% ↑) ===
    "claude-sonnet-5": {
        "input": 2.0,
        "output": 10.0,
        "cache_write": 2.5,
        "cache_write_1h": 4,
        "cache_read": 0.2,
        "tokenizer_factor": 1.3,
    },
    # === Haiku ===
    "claude-haiku-4-5": {
        "input": 1.0,
        "output": 5.0,
        "cache_write": 1.25,
        "cache_write_1h": 2,
        "cache_read": 0.1,
        "tokenizer_factor": 1.0,
    },
    # === Non-Anthropic ===
    "codex": {
        "input": 2.5,
        "output": 10.0,
        "cache_write": None,
        "cache_read": None,
        "tokenizer_factor": 1.0,
    },
    "gemini": {                       # Gemini 3.8 Flash 표준 단가 (ai.google.dev/gemini-api/docs/pricing · 2027-01-01 부터)
        "input": 1.5,
        "output": 7.5,
        "cache_write": None,
        "cache_read": 0.15,
        "tokenizer_factor": 1.0,
    },
}


def rates_for(model_id: str):
    """모델 id (접미 '[1m]'·날짜 포함 가능) → PRICING 항목. 가장 긴 접두사 우선. 없으면 None.

    statusline 등 다른 스크립트는 단가를 따로 두지 말고 이것을 쓴다 (단가 정본 = 이 파일).
    """
    if not model_id:
        return None
    best = None
    for key in PRICING:
        if model_id.startswith(key) and (best is None or len(key) > len(best)):
            best = key
    return PRICING.get(best) if best else None


def _long_factor(p: dict, prompt_tokens: int) -> float:
    """요청 1건의 프롬프트 길이(새 입력 + 캐시 읽기 + 캐시 쓰기)에 따른 단가 배수 (공식 pricing 문서 «long context»)."""
    over = p.get("long_over")
    return p.get("long_factor", 1) if over and prompt_tokens > over else 1


def usage_cost(model: str, usage: dict) -> float:
    """API 응답 usage 한 개(실제 청구 토큰) → USD. 12-23: 캐시 쓰기를 5분·1시간으로 나눠 센다.

    usage.cache_creation.ephemeral_1h_input_tokens 가 있으면 그만큼은 1시간 단가(입력×2),
    나머지 cache_creation_input_tokens 는 5분 단가(입력×1.25 · API 기본 TTL). 실제 토큰이므로 tokenizer_factor 는 쓰지 않는다.
    종전 statusline 은 전부 5분 단가로 세어, 1시간 캐시만 쓰는 Claude Code 세션 비용을 낮게 보였다.
    """
    p = PRICING.get(model) or rates_for(model)
    if not p or not isinstance(usage, dict):
        return 0.0
    ti = usage.get("input_tokens") or 0
    to = usage.get("output_tokens") or 0
    tr = usage.get("cache_read_input_tokens") or 0
    tw = usage.get("cache_creation_input_tokens") or 0
    cc = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    t1h = min(cc.get("ephemeral_1h_input_tokens") or 0, tw)
    cw = p.get("cache_write") or 0.0
    cw1h = p.get("cache_write_1h") or ((p.get("input") or 0.0) * 2)
    cost = (ti * (p.get("input") or 0.0) + to * (p.get("output") or 0.0) + tr * (p.get("cache_read") or 0.0)
            + (tw - t1h) * cw + t1h * cw1h) / 1_000_000
    return round(cost * _long_factor(p, ti + tr + tw), 6)


def estimate_cost(
    model: str,
    tokens_in: int,
    tokens_out: int,
    cache_hit_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """
    Calculate USD cost for API call.

    Args:
        model: Model key from PRICING dict
        tokens_in: 입력 합계 (캐시 읽기·쓰기 포함). API usage 의 input_tokens 는 캐시를 뺀 값이라 그대로 넘기면
            캐시만큼 또 빠진다 — API 응답에는 usage_cost 를 쓴다 (12-31)
        tokens_out: Output tokens
        cache_hit_tokens: Input tokens from cache hit (charged at reduced rate)
        cache_write_tokens: Input tokens added to cache (charged at write rate)

    Returns:
        float: Estimated cost in USD, rounded to 6 decimals
    """
    p = PRICING.get(model) or rates_for(model)
    if not p:
        return 0.0

    # tokenizer_factor 로 실제 청구 토큰 재산정 (Opus 4.7 계열은 텍스트당 ~30% 더 많음)
    factor = p.get("tokenizer_factor", 1.0)
    tokens_in = int(tokens_in * factor)
    tokens_out = int(tokens_out * factor)
    cache_hit_tokens = int(cache_hit_tokens * factor)
    cache_write_tokens = int(cache_write_tokens * factor)

    cost = 0.0

    # Regular input tokens (minus cache)
    regular_input = tokens_in - cache_hit_tokens - cache_write_tokens
    if regular_input > 0:
        cost += (regular_input / 1_000_000) * p["input"]

    # Output tokens
    cost += (tokens_out / 1_000_000) * p["output"]

    # Cache write tokens (higher rate)
    if cache_write_tokens > 0 and p["cache_write"]:
        cost += (cache_write_tokens / 1_000_000) * p["cache_write"]

    # Cache hit tokens (lower rate)
    if cache_hit_tokens > 0 and p["cache_read"]:
        cost += (cache_hit_tokens / 1_000_000) * p["cache_read"]

    return round(cost * _long_factor(p, tokens_in), 6)


if __name__ == "__main__":
    # Smoke test: 1000 in / 500 out per model
    tests = [
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-fable-5",
        "claude-mythos-5",
        "claude-sonnet-5",
        "claude-sonnet-4-6",
        "claude-haiku-4-5",
        "codex",
        "gemini",
    ]
    print(f"{'model':<22} {'cost (1k in / 500 out)':<26} {'tokenizer_factor'}")
    for m in tests:
        cost = estimate_cost(m, 1000, 500)
        factor = PRICING[m].get("tokenizer_factor", 1.0)
        print(f"{m:<22} ${cost:.6f}                  {factor}")
