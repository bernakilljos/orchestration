"""8f39808f 잔여 «토큰 실측» (12-23) — 기억 검색 주입 블록(«## 📚 관련 경험»)이 매 프롬프트에 얼마의 토큰을 쓰는가.

방법 (외부 전송 0 · 로컬 대화 기록만 · 읽기 전용):
  1) 보정: 도구 루프 한 걸음(assistant 요청 A → tool_result(+렌더 첨부) → 다음 요청 B, 프롬프트·기억 블록 없음)에서
     실측 토큰 증가 = ctx(B) - ctx(A) - out(A) 를 그 tool_result + 렌더된 첨부 글자 수와 대조해 (최근 세션은 걸음마다 첨부가 붙음) «글자당 토큰» 을 잰다
     (ctx = input + cache_creation + cache_read · 같은 message.id 는 usage 최댓값 1회 · R354#27 의 last=max 교훈).
     한글 비중 구간별로 나눠 중앙값 — 기억 블록과 같은 한글 비중 구간 값을 쓴다.
  2) 기억 블록 글자 수: hook_additional_context 안 «## 📚 관련 경험» 부터 «*적용 결과는» 줄 끝까지.
  3) 턴 시작 실측: 사용자 프롬프트 턴의 첫 요청 ctx - 직전 요청 ctx - 직전 out = 프롬프트+훅 주입 전체 토큰 (직접 관측 · 블록만 분리 불가).
결과 표기: 2)×1) 은 [추정](보정 비율 적용) · 3) 은 [확인](직접 관측).
"""
import json
import re
import statistics
import sys
from pathlib import Path

PROJ = Path.home() / ".claude-personal" / "projects" / "C--pjt-orchestration-v1"
MARK, END = "## 📚 관련 경험", "*적용 결과는"


def hangul_ratio(s: str) -> float:
    if not s:
        return 0.0
    h = sum(1 for ch in s if "가" <= ch <= "힣")
    return h / len(s)


def ctx(u: dict) -> int:
    return int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))


def tool_result_text(content) -> str:
    out = []
    for c in content if isinstance(content, list) else []:
        if c.get("type") == "tool_result":
            v = c.get("content")
            if isinstance(v, str):
                out.append(v)
            elif isinstance(v, list):
                out += [x.get("text", "") for x in v if isinstance(x, dict)]
    return "".join(out)


def memory_block(att: dict) -> str:
    parts = att.get("content")
    text = "\n".join(parts) if isinstance(parts, list) else str(parts or "")
    i = text.find(MARK)
    if i < 0:
        return ""
    j = text.find(END, i)
    if j < 0:
        return text[i:]
    k = text.find("\n", j)
    return text[i: k if k >= 0 else len(text)]


def scan(path: Path):
    events = []  # 순서 보존: ("req", id, ctx, out) · ("tool", chars, text) · ("rendered",) · ("prompt",) · ("mem", text)
    seen_usage: dict = {}
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isSidechain"):
                continue
            t = d.get("type")
            if t == "assistant":
                m = d.get("message") or {}
                mid, u = m.get("id"), m.get("usage") or {}
                if not mid or not u:
                    continue
                c, o = ctx(u), int(u.get("output_tokens", 0))
                if mid in seen_usage:          # 같은 응답의 분할 줄 — 최댓값으로 갱신
                    idx = seen_usage[mid]
                    _, _, c0, o0 = events[idx]
                    events[idx] = ("req", mid, max(c0, c), max(o0, o))
                else:
                    seen_usage[mid] = len(events)
                    events.append(("req", mid, c, o))
            elif t == "user":
                m = d.get("message") or {}
                cont = m.get("content")
                tr = tool_result_text(cont)
                if tr:
                    events.append(("tool", len(tr), tr))
                elif not d.get("isMeta"):
                    events.append(("prompt",))
            elif t == "attachment":
                att = d.get("attachment") or {}
                if att.get("type") == "hook_additional_context":
                    mb = memory_block(att)
                    if mb:
                        events.append(("mem", mb))
                if d.get("rendered") or att.get("type") == "hook_additional_context":
                    rt = "".join(str(r.get("content", "")) for r in (d.get("rendered") or []) if isinstance(r, dict))
                    events.append(("rendered", len(rt), rt))   # 실제 전송 글자 — 보정 텍스트에 포함
    return events


def analyze(events):
    calib = []   # (hangul_ratio, chars, tokens)
    turn_start = []
    mems = []
    last_req = None
    between = []
    for e in events:
        if e[0] == "req":
            if last_req is not None:
                kinds = {b[0] for b in between}
                delta = e[2] - last_req[2] - last_req[3]
                if "tool" in kinds and kinds <= {"tool", "rendered"} and delta > 0:
                    text = "".join(b[2] for b in between if b[0] in ("tool", "rendered"))
                    if len(text) >= 400:
                        calib.append((hangul_ratio(text), len(text), delta))
                if "prompt" in kinds and delta > 0 and e[2] >= last_req[2] * 0.9:   # 압축(ctx 급감) 구간 제외
                    mem = [b[1] for b in between if b[0] == "mem"]
                    turn_start.append({"tokens": delta, "has_mem": bool(mem), "mem_chars": sum(len(x) for x in mem)})
            last_req, between = e, []
        else:
            between.append(e)
            if e[0] == "mem":
                mems.append(e[1])
    return calib, turn_start, mems


def main():
    files = sorted(PROJ.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:int(sys.argv[1]) if len(sys.argv) > 1 else 6]
    calib, turns, mems = [], [], []
    per_file = []
    for p in files:
        c, t, m = analyze(scan(p))
        calib += c
        turns += t
        mems += m
        per_file.append({"file": p.name[:8], "calib_steps": len(c), "prompt_turns": len(t), "mem_blocks": len(m)})
    bands = {}
    for lo, hi in ((0, .05), (.05, .2), (.2, .4), (.4, 1.01)):
        r = [tok / ch for h, ch, tok in calib if lo <= h < hi and tok / ch < 3]
        if r:
            bands[f"{lo:.2f}-{hi:.2f}"] = {"n": len(r), "median_tok_per_char": round(statistics.median(r), 4),
                                            "p25": round(statistics.quantiles(r, n=4)[0], 4) if len(r) >= 4 else None,
                                            "p75": round(statistics.quantiles(r, n=4)[2], 4) if len(r) >= 4 else None}
    mem_chars = [len(x) for x in mems]
    mem_h = statistics.median([hangul_ratio(x) for x in mems]) if mems else None
    band = None
    if mem_h is not None:
        for k in bands:
            lo, hi = map(float, k.split("-"))
            if lo <= mem_h < hi:
                band = k
    ratio = bands.get(band, {}).get("median_tok_per_char") if band else None
    est = {"median_tokens": round(statistics.median(mem_chars) * ratio) if ratio and mem_chars else None,
           "p90_tokens": round(statistics.quantiles(mem_chars, n=10)[8] * ratio) if ratio and len(mem_chars) >= 10 else None,
           "max_tokens": round(max(mem_chars) * ratio) if ratio and mem_chars else None} if mem_chars else {}
    with_m = [t["tokens"] for t in turns if t["has_mem"]]
    wo_m = [t["tokens"] for t in turns if not t["has_mem"]]
    out = {
        "files": per_file,
        "calibration": {"steps": len(calib), "bands_by_hangul_ratio": bands},
        "memory_block": {"count": len(mems), "chars_median": statistics.median(mem_chars) if mem_chars else None,
                         "chars_p90": statistics.quantiles(mem_chars, n=10)[8] if len(mem_chars) >= 10 else None,
                         "chars_max": max(mem_chars) if mem_chars else None, "hangul_ratio_median": round(mem_h, 3) if mem_h is not None else None,
                         "band_used": band, "tok_per_char": ratio, "tokens_estimate": est},
        "turn_start_observed": {"n": len(turns),
                                "with_memory_block": {"n": len(with_m), "median": statistics.median(with_m) if with_m else None},
                                "without_memory_block": {"n": len(wo_m), "median": statistics.median(wo_m) if wo_m else None}},
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
