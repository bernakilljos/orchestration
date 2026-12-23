#!/usr/bin/env python3
"""R354 #27 잔여 — 실제 토큰 usage 전후 · 단가 산식 검산 · 기록 기반 품질 대리 지표 (읽기 전용).

사용: python -X utf8 r354_27_usage_cost_20261223.py <저장소 루트> <출력 json> <jsonl 폴더> [<jsonl 폴더> ...]

- 대화 기록 jsonl 을 한 줄씩 읽는다 (파일 전체 로드 X · 한 번에 한 파일).
- 사용자 발화 원문은 저장하지 않는다 (sha256 앞 12자리·글자 수만).
- 같은 message.id 의 여러 줄은 필드별 max 로 한 번만 센다 (R344#1 규칙 · last 와 다르면 따로 센다).
- 비용 = 작업 트리 .claude/scripts/lib/pricing.py usage_cost (정본) · 독립 대조 = .claude/config/official-pricing.json 단가로 다시 계산.
- 유료 API·모델 호출 없음.
"""
import datetime as dt
import hashlib
import importlib.util
import json
import os
import random
import statistics
import sys
from pathlib import Path

CUT_SHA = "1b9fd508"          # 프롬프트 주입 훅 변경 (auto_planner 기억 recall RAG→BM25 · inject_experience hits 제거)
SEED = 20261223
BOOT = 2000
HUMAN_EXCLUDE_PREFIX = ("<task-notification", "<command-", "<local-command", "<bash-", "[Request interrupted",
                        "Caveat:", "<system-reminder>", "[LOOP]", "This session is being continued")
USAGE_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def load_pricing(root: Path):
    spec = importlib.util.spec_from_file_location("pricing_wt", root / ".claude/scripts/lib/pricing.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def parse_ts(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def is_tool_result(content):
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def human_kind(o):
    """사람 입력 판정. 반환 (True/False, 판정 경로)."""
    if o.get("type") != "user" or o.get("isSidechain"):
        return False, ""
    m = o.get("message") or {}
    ct = m.get("content")
    if is_tool_result(ct):
        return False, ""
    org = o.get("origin")
    if isinstance(org, dict):
        return org.get("kind") == "human", "origin"
    if o.get("isMeta") or o.get("isCompactSummary") or o.get("promptSource") == "system":
        return False, "fallback"
    t = text_of(ct).lstrip()
    if not t or t.startswith(HUMAN_EXCLUDE_PREFIX):
        return False, "fallback"
    return True, "fallback"


def shingles(t):
    t = "".join(t.split())
    return {t[i:i + 3] for i in range(max(0, len(t) - 2))}


def att_len(a):
    c = a.get("content")
    if isinstance(c, list):
        return sum(len(x) if isinstance(x, str) else len(json.dumps(x, ensure_ascii=False)) for x in c)
    if isinstance(c, str):
        return len(c)
    return 0


def scan_file(path: Path, dedup: dict):
    """한 파일 스트리밍. 반환 = 턴 목록 (원문 없음)."""
    turns = []
    cur = None
    prev_sh = {}
    sess_turn_idx = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if '"type":"user"' not in ln and '"type":"assistant"' not in ln and '"type":"attachment"' not in ln \
                    and '"turn_duration"' not in ln:
                continue
            try:
                o = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            t = o.get("type")
            if t == "assistant":
                if o.get("isSidechain"):
                    continue
                m = o.get("message") or {}
                u = m.get("usage")
                mid = m.get("id")
                if not isinstance(u, dict) or not mid:
                    continue
                d = dedup.get(mid)
                cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
                vals = {k: (u.get(k) or 0) for k in USAGE_FIELDS}
                vals["eph_1h"] = cc.get("ephemeral_1h_input_tokens") or 0
                vals["eph_5m"] = cc.get("ephemeral_5m_input_tokens") or 0
                if d is None:
                    d = {"model": m.get("model"), "n": 0, "max": dict(vals), "last": dict(vals), "first": dict(vals),
                         "sum": {k: 0 for k in vals}, "differs": False, "ts": o.get("timestamp")}
                    dedup[mid] = d
                else:
                    if vals != d["last"]:
                        d["differs"] = True
                    for k, v in vals.items():
                        d["max"][k] = max(d["max"][k], v)
                    d["last"] = dict(vals)
                d["n"] += 1
                for k, v in vals.items():
                    d["sum"][k] += v
                if cur is not None:
                    if cur["first_id"] is None:
                        cur["first_id"] = mid
                    cur["ids"].add(mid)
                    cur["last_ts"] = o.get("timestamp") or cur["last_ts"]
                    for b in m.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            cur["tool_ids"].add(b.get("id"))
                continue
            if t == "attachment":
                a = o.get("attachment") or {}
                if cur is not None and cur["first_id"] is None and a.get("type") == "hook_additional_context" \
                        and a.get("hookEvent") == "UserPromptSubmit":
                    cur["inject_chars"] += att_len(a)
                continue
            if t == "system":
                if o.get("subtype") == "turn_duration" and cur is not None and cur["dur_ms"] is None:
                    cur["dur_ms"] = o.get("durationMs")
                continue
            if t != "user":
                continue
            m = o.get("message") or {}
            ct = m.get("content")
            if is_tool_result(ct):
                if cur is not None:
                    for b in ct:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            cur["tool_results"] += 1
                            if b.get("is_error"):
                                cur["tool_errors"] += 1
                continue
            txt = text_of(ct)
            if cur is not None and txt.lstrip().startswith("[Request interrupted"):
                cur["interrupted"] = True
                continue
            ok, how = human_kind(o)
            if not ok:
                continue
            sid = o.get("sessionId") or path.stem
            sh = shingles(txt)
            p = prev_sh.get(sid)
            jac = None
            if p is not None and len(sh) >= 6 and len(p) >= 6:
                jac = len(sh & p) / len(sh | p)
            prev_sh[sid] = sh
            idx = sess_turn_idx.get(sid, 0)
            sess_turn_idx[sid] = idx + 1
            if turns and turns[-1]["session"] == sid[:8]:
                turns[-1]["next_jaccard"] = jac
            cur = {"file": path.name[:8], "session": sid[:8], "ts": o.get("timestamp"), "how": how,
                   "prompt_sha12": hashlib.sha256(txt.encode("utf-8", "replace")).hexdigest()[:12] if len(txt) >= 20 else None,  # 짧은 발화(승인어 가능)는 해시도 남기지 않음
                   "prompt_len": len(txt), "turn_idx": idx, "inject_chars": 0, "first_id": None, "ids": set(),
                   "tool_ids": set(), "tool_results": 0, "tool_errors": 0, "interrupted": False, "dur_ms": None,
                   "last_ts": None, "next_jaccard": None, "cc_version": o.get("version")}
            turns.append(cur)
    return turns


def q(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def boot_diff(a, b, stat, rng):
    if len(a) < 2 or len(b) < 2:
        return None
    out = []
    for _ in range(BOOT):
        ra = [a[rng.randrange(len(a))] for _ in a]
        rb = [b[rng.randrange(len(b))] for _ in b]
        out.append(stat(rb) - stat(ra))
    return [round(q(out, 0.025), 6), round(q(out, 0.975), 6)]


def compare(pre, post, key, rng):
    a = [r[key] for r in pre if r.get(key) is not None]
    b = [r[key] for r in post if r.get(key) is not None]
    med = statistics.median
    p90 = lambda v: q(v, 0.9)  # noqa: E731
    res = {"n_pre": len(a), "n_post": len(b)}
    if a:
        res.update(pre_median=round(med(a), 6), pre_p90=round(p90(a), 6))
    if b:
        res.update(post_median=round(med(b), 6), post_p90=round(p90(b), 6))
    if len(a) >= 2 and len(b) >= 2:
        res["median_diff_post_minus_pre"] = round(med(b) - med(a), 6)
        res["median_diff_ci95"] = boot_diff(a, b, med, rng)
        res["p90_diff_post_minus_pre"] = round(p90(b) - p90(a), 6)
        res["p90_diff_ci95"] = boot_diff(a, b, p90, rng)
    return res


def rate(rows, pred):
    n = len(rows)
    k = sum(1 for r in rows if pred(r))
    return {"n": n, "k": k, "rate": round(k / n, 4) if n else None}


def ctx_bucket(c):
    if c is None:
        return "?"
    return "<100k" if c < 100_000 else "100-300k" if c < 300_000 else "300-600k" if c < 600_000 else ">=600k"


def main():
    root = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2])
    dirs = [Path(x) for x in sys.argv[3:]]
    pricing = load_pricing(root)
    official = json.loads((root / ".claude/config/official-pricing.json").read_text(encoding="utf-8"))
    import subprocess
    cut_iso = subprocess.run(["git", "-C", str(root), "show", "-s", "--format=%cI", CUT_SHA],
                             capture_output=True, text=True).stdout.strip()
    cut = parse_ts(cut_iso)
    files = []
    for d in dirs:
        if d.is_dir():
            files += sorted(d.glob("*.jsonl"))
    all_turns, dedup_stats, per_file = [], {"lines_with_usage": 0, "unique_ids": 0, "ids_multi_line": 0,
                                            "ids_values_differ": 0, "line_count_dist": {},
                                            "fields_differ": {}, "last_ne_max": 0}, []
    total = {"last": {}, "max": {}, "sum": {}}
    for fp in files:
        dedup = {}
        turns = scan_file(fp, dedup)
        # 턴에 usage 붙이기 (id 단위 max = 한 번만)
        for tr in turns:
            ids = tr.pop("ids")
            tids = tr.pop("tool_ids")
            tr["tool_uses"] = len({x for x in tids if x})
            fid = tr.pop("first_id")
            tr["api_calls"] = len(ids)
            if fid and fid in dedup:
                d = dedup[fid]
                u = d["max"]
                tr["model"] = d["model"]
                for k in USAGE_FIELDS:
                    tr["first_" + k] = u[k]
                tr["first_eph_1h"] = u["eph_1h"]
                tr["first_context"] = u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]
                usage = {k: u[k] for k in USAGE_FIELDS}
                usage["cache_creation"] = {"ephemeral_1h_input_tokens": u["eph_1h"]}
                tr["first_cost"] = pricing.usage_cost(d["model"] or "", usage)
                tc = 0.0
                tt = {k: 0 for k in USAGE_FIELDS}
                for i in ids:
                    di = dedup[i]
                    ui = {k: di["max"][k] for k in USAGE_FIELDS}
                    for k in USAGE_FIELDS:
                        tt[k] += ui[k]
                    ui["cache_creation"] = {"ephemeral_1h_input_tokens": di["max"]["eph_1h"]}
                    tc += pricing.usage_cost(di["model"] or "", ui)
                tr["turn_cost"] = round(tc, 6)
                tr["turn_tokens_billed_input_side"] = tt["input_tokens"] + tt["cache_creation_input_tokens"] + tt["cache_read_input_tokens"]
                tr["turn_output_tokens"] = tt["output_tokens"]
            else:
                tr["model"] = None
            t0, t1 = parse_ts(tr["ts"]), parse_ts(tr.pop("last_ts"))
            tr["wall_s_first_to_last"] = round((t1 - t0).total_seconds(), 3) if t0 and t1 else None
            tr["dur_s"] = round(tr.pop("dur_ms") / 1000, 3) if tr.get("dur_ms") else None
            tr.pop("dur_ms", None)
            tr["tool_err_rate"] = round(tr["tool_errors"] / tr["tool_results"], 4) if tr["tool_results"] else None
            tr["period"] = "pre" if t0 and t0 < cut else "post" if t0 else "?"
        # 중복 통계
        for mid, d in dedup.items():
            dedup_stats["lines_with_usage"] += d["n"]
            dedup_stats["unique_ids"] += 1
            if d["n"] > 1:
                dedup_stats["ids_multi_line"] += 1
                dedup_stats["line_count_dist"][str(d["n"])] = dedup_stats["line_count_dist"].get(str(d["n"]), 0) + 1
            if d["differs"]:
                dedup_stats["ids_values_differ"] += 1
                for k in d["max"]:
                    if d["max"][k] != d["first"][k] or d["max"][k] != d["last"][k]:
                        dedup_stats["fields_differ"][k] = dedup_stats["fields_differ"].get(k, 0) + 1
            if d["last"] != d["max"]:
                dedup_stats["last_ne_max"] += 1
            mdl = d["model"] or "?"
            for mode in ("last", "max", "sum"):
                agg = total[mode].setdefault(mdl, {k: 0 for k in list(USAGE_FIELDS) + ["eph_1h", "eph_5m", "responses"]})
                for k in USAGE_FIELDS + ("eph_1h", "eph_5m"):
                    agg[k] += d[mode][k]
                agg["responses"] += 1
        per_file.append({"file": fp.name[:8], "dir": fp.parent.parent.parent.name, "size_mb": round(fp.stat().st_size / 1e6, 1),
                         "human_turns": len(turns), "unique_ids": len(dedup),
                         "how": {h: sum(1 for t in turns if t["how"] == h) for h in ("origin", "fallback")}})
        all_turns += turns
        del dedup

    # 모델별 비용: 정본 usage_cost vs official json 독립 계산
    cost_check = {}
    for mode in ("last", "max", "sum"):
        for mdl, a in total[mode].items():
            usage = {k: a[k] for k in USAGE_FIELDS}
            usage["cache_creation"] = {"ephemeral_1h_input_tokens": a["eph_1h"]}
            c_pr = pricing.usage_cost(mdl, usage)
            r = official["models"].get(mdl)
            c_off = None
            if r:
                c_off = round((a["input_tokens"] * r["input"] + a["output_tokens"] * r["output"]
                               + a["cache_read_input_tokens"] * r["cache_read"]
                               + (a["cache_creation_input_tokens"] - a["eph_1h"]) * r["cache_write"]
                               + a["eph_1h"] * r["cache_write_1h"]) / 1e6, 6)
            c_all5m = None
            p = pricing.rates_for(mdl)
            if p:
                c_all5m = round((a["input_tokens"] * p["input"] + a["output_tokens"] * p["output"]
                                 + a["cache_read_input_tokens"] * (p["cache_read"] or 0)
                                 + a["cache_creation_input_tokens"] * (p["cache_write"] or 0)) / 1e6, 6)
            cost_check.setdefault(mode, {})[mdl] = dict(a, cost_pricing_py=c_pr, cost_official_json=c_off,
                                                        cost_if_all_5m=c_all5m)
    drift = {}
    for mdl, r in official["models"].items():
        p = pricing.PRICING.get(mdl) or {}
        diff = {k: (r[k], p.get(k)) for k in r if p.get(k) is None or float(p.get(k)) != float(r[k])}
        if diff:
            drift[mdl] = diff

    rng = random.Random(SEED)
    valid = [t for t in all_turns if t.get("model") and t["model"] != "<synthetic>" and t["period"] in ("pre", "post")]
    pre = [t for t in valid if t["period"] == "pre"]
    post = [t for t in valid if t["period"] == "post"]
    metrics = ["first_input_tokens", "first_cache_creation_input_tokens", "first_cache_read_input_tokens",
               "first_output_tokens", "first_context", "first_cost", "inject_chars", "turn_cost", "api_calls",
               "dur_s", "wall_s_first_to_last"]
    overall = {k: compare(pre, post, k, rng) for k in metrics}
    strata = {}
    for t in valid:
        t["ctx_bucket"] = ctx_bucket(t.get("first_context"))
    keys = sorted({(t["model"], t["ctx_bucket"]) for t in valid})
    for mdl, cb in keys:
        a = [t for t in pre if t["model"] == mdl and t["ctx_bucket"] == cb]
        b = [t for t in post if t["model"] == mdl and t["ctx_bucket"] == cb]
        if len(a) >= 10 and len(b) >= 10:
            strata[f"{mdl}|{cb}"] = {k: compare(a, b, k, rng) for k in
                                     ("first_cache_creation_input_tokens", "first_cost", "inject_chars", "turn_cost")}
        else:
            strata[f"{mdl}|{cb}"] = {"n_pre": len(a), "n_post": len(b), "skipped": "n<10"}
    # 위약(placebo) 분할: 전 구간을 중앙 시각으로 다시 나눔 — 변경 없이도 생기는 추세 크기
    pre_sorted = sorted(pre, key=lambda t: t["ts"])
    h = len(pre_sorted) // 2
    placebo = {k: compare(pre_sorted[:h], pre_sorted[h:], k, rng) for k in
               ("first_cache_creation_input_tokens", "first_cost", "inject_chars", "turn_cost")}
    placebo["split_ts"] = pre_sorted[h]["ts"] if pre_sorted else None

    def quality(rows):
        return {
            "reinstruct_jaccard>=0.6": rate([r for r in rows if r.get("next_jaccard") is not None],
                                             lambda r: r["next_jaccard"] >= 0.6),
            "reinstruct_jaccard>=0.8": rate([r for r in rows if r.get("next_jaccard") is not None],
                                             lambda r: r["next_jaccard"] >= 0.8),
            "interrupted": rate(rows, lambda r: r["interrupted"]),
            "turns_with_tool_error": rate([r for r in rows if r["tool_results"]], lambda r: r["tool_errors"] > 0),
            "tool_error_pooled": {"errors": sum(r["tool_errors"] for r in rows),
                                  "results": sum(r["tool_results"] for r in rows)},
        }
    qual = {"pre": quality(pre), "post": quality(post),
            "tool_err_rate_turn": compare(pre, post, "tool_err_rate", rng)}

    # 손계산 표본: 비용 최대·중앙·1h 캐시 있는 것 각 1건
    with_cost = sorted([t for t in valid if t.get("first_cost") is not None], key=lambda t: t["first_cost"])
    samples = []
    if with_cost:
        picks = [with_cost[-1], with_cost[len(with_cost) // 2]]
        one_h = [t for t in with_cost if t.get("first_eph_1h")]
        mixed = [t for t in one_h if t["first_eph_1h"] < t["first_cache_creation_input_tokens"]]
        picks += (mixed[:1] or one_h[:1])
        for t in picks:
            samples.append({k: t.get(k) for k in ("file", "ts", "model", "first_input_tokens",
                                                  "first_cache_creation_input_tokens", "first_eph_1h",
                                                  "first_cache_read_input_tokens", "first_output_tokens", "first_cost")})
    model_mix = {}
    for t in valid:
        model_mix.setdefault(t["period"], {}).setdefault(t["model"], 0)
        model_mix[t["period"]][t["model"]] += 1
    version_mix = {}
    for t in valid:
        version_mix.setdefault(t["period"], {}).setdefault(str(t.get("cc_version")), 0)
        version_mix[t["period"]][str(t.get("cc_version"))] += 1

    res = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "cut_sha": CUT_SHA, "cut_time": cut_iso,
        "seed": SEED, "bootstrap": BOOT, "files": per_file,
        "turns_total": len(all_turns), "turns_valid": len(valid), "pre_n": len(pre), "post_n": len(post),
        "model_mix": model_mix, "cc_version_mix": version_mix,
        "dedup": dedup_stats, "cost_check": cost_check, "pricing_drift_vs_official": drift,
        "overall": overall, "strata_model_ctx": strata, "placebo_pre_split": placebo, "quality_proxy": qual,
        "hand_check_samples": samples,
        "turn_rows": [{k: v for k, v in t.items()} for t in valid],
    }
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("cut_time", "turns_total", "turns_valid", "pre_n", "post_n",
                                          "model_mix", "dedup", "pricing_drift_vs_official")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
