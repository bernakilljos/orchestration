"""R375@544b050e 잔여 — 문자 수가 아닌 기존 기록에서 산출: 입력 토큰·캐시·지연·필수 문단 보존율 (읽기 전용 · 유료 호출 없음).

원천 (모두 기존 기록 · 새 계측 없음):
- 대화 기록 transcript jsonl: UserPromptSubmit 훅 첨부(attachment.hookEvent) 의 주입 글 · 다음 assistant message.usage
  (input_tokens · cache_creation_input_tokens · cache_read_input_tokens — API 가 실제 청구한 값)
- .claude/logs/prompt-dispatch.log: 디스패처 total ms (시각 대조 ±5초)
필수 문단 보존율: 사람 프롬프트마다 직전 20분(디스패처 dedupe TTL) 안에 «대상 확정» 문단이 한 번 이상 주입됐는가.
  dedupe 가 같은 문단을 20분 안에 다시 넣지 않으므로, 창 안 1회 이상이면 보존으로 본다.

사용: python 544b_token_cache_latency_measure.py <transcript_dir[;dir2]> <dispatch_log> <최근 세션 수> <out.json>
"""
import glob
import json
import os
import re
import statistics
import sys
from datetime import datetime, timedelta, timezone

TDIRS, LOG, NSESS, OUT = sys.argv[1].split(";"), sys.argv[2], int(sys.argv[3]), sys.argv[4]   # 계정별 설정 폴더 여러 개 (; 구분)
REQ = "[대상 확정 REQUIRED"
TTL = timedelta(seconds=1200)
# 적용 대상 판정: «대상 확정» 문단은 auto-planner TRIGGER_PATTERN 이 맞는 프롬프트에만 붙는다 — 정본 모듈에서 읽는다 (하드코딩 X)
_PL = os.path.join(os.path.dirname(os.path.abspath(LOG)), "..", "hooks", "prompt", "user_prompt_auto_planner.py")
_m = re.search(r'^TRIGGER_PATTERN = "(.*)"$', open(_PL, encoding="utf-8").read(), re.M)
TRIGGER = re.compile(_m.group(1)) if _m else None


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load_log():
    rows = []
    rx = re.compile(r"^\[(\S+)\] total=(\d+)ms")
    for line in open(LOG, encoding="utf-8", errors="replace"):
        m = rx.match(line)
        if m:
            try:
                rows.append((datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z"), int(m.group(2))))
            except ValueError:
                pass
    return rows


def pct(xs, q):
    xs = sorted(xs)
    return xs[int(q * (len(xs) - 1))] if xs else None


def main():
    files = sorted([g for d in TDIRS for g in glob.glob(os.path.join(d, "*.jsonl"))], key=os.path.getmtime, reverse=True)[:NSESS]
    logrows = load_log()
    turns = []
    for f in files:
        pending = None
        last_req = None
        last_prompt = ""
        for line in open(f, encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            a = o.get("attachment") or {}
            if o.get("type") == "user":
                c = (o.get("message") or {}).get("content")
                if isinstance(c, str):
                    last_prompt = c
                elif isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "text" for x in c):
                    last_prompt = " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
            if o.get("type") == "attachment" and a.get("hookEvent") == "UserPromptSubmit":
                text = a.get("content") or ""
                if isinstance(text, list):   # hook_additional_context: 문자열 목록
                    text = "\n".join(str(x) for x in text)
                try:
                    so = json.loads(a.get("stdout") or "{}")
                    text = text or so.get("hookSpecificOutput", {}).get("additionalContext", "")
                except ValueError:
                    pass
                t = ts(o["timestamp"])
                if REQ in text:
                    last_req = t
                pending = {"session": os.path.basename(f)[:8], "at": o["timestamp"], "inject_chars": len(text),
                           "req_in_window": bool(last_req and t - last_req <= TTL),
                           "req_applicable": bool(TRIGGER and TRIGGER.search(last_prompt))}
                continue
            if pending and o.get("type") == "assistant":
                u = (o.get("message") or {}).get("usage") or {}
                if u:
                    pending.update(input_tokens=u.get("input_tokens", 0), cache_create=u.get("cache_creation_input_tokens", 0),
                                   cache_read=u.get("cache_read_input_tokens", 0))
                    t = ts(pending["at"])
                    near = [ms for lt, ms in logrows if abs((lt - t).total_seconds()) <= 5]
                    pending["dispatch_ms"] = min(near) if near else None
                    turns.append(pending)
                    pending = None
    human = turns
    res = {"sessions": [os.path.basename(f)[:8] for f in files], "prompt_turns": len(human)}
    if human:
        ic = [t["inject_chars"] for t in human]
        cc = [t["cache_create"] for t in human]
        cr = [t["cache_read"] for t in human]
        it = [t["input_tokens"] for t in human]
        dm = [t["dispatch_ms"] for t in human if t.get("dispatch_ms") is not None]
        res.update({
            "inject_chars_p50": statistics.median(ic), "inject_chars_p95": pct(ic, 0.95),
            "uncached_input_tokens_p50": statistics.median(it),
            "cache_creation_tokens_p50": statistics.median(cc), "cache_creation_tokens_p95": pct(cc, 0.95),
            "cache_read_tokens_p50": statistics.median(cr),
            "cache_read_ratio": round(sum(cr) / max(1, sum(cr) + sum(cc) + sum(it)), 4),
            "dispatch_ms_matched": len(dm), "dispatch_ms_p50": statistics.median(dm) if dm else None,
            "dispatch_ms_p95": pct(dm, 0.95), "dispatch_ms_max": max(dm) if dm else None,
            "required_paragraph_retention_all": round(sum(1 for t in human if t["req_in_window"]) / len(human), 4),
            "required_applicable_turns": sum(1 for t in human if t["req_applicable"]),
            "required_paragraph_retention_applicable": round(sum(1 for t in human if t["req_applicable"] and t["req_in_window"]) / max(1, sum(1 for t in human if t["req_applicable"])), 4),
            "required_missing_applicable": [t["at"] for t in human if t["req_applicable"] and not t["req_in_window"]][:20],
        })
    res["turns"] = human
    with open(OUT, "w", encoding="utf-8") as fo:
        json.dump(res, fo, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "turns"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
