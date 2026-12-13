"""R375@544b050e 보완 (INDEPENDENT-20261213-544b-metrics) — 주입 자체 토큰 · 관련 문맥 비율 (읽기 전용 · 오프라인 · 유료 호출 없음).

데이터원 = 기존 측정 544b_token_cache_latency_measure.py 와 같다:
  세션 jsonl 의 UserPromptSubmit 훅 첨부(attachment.hookEvent) 주입 글 + 바로 다음 assistant message.usage.
  세션 = 기존 결과 JSON 의 sessions 목록(앞 8자) 그대로 · 위치 = claude_env.config_dirs() 아래 projects/*/<세션>.jsonl.
  차이: 기존 스크립트는 한 턴에 첨부가 여러 개면 마지막 것만 셌다 → 여기서는 같은 턴의 첨부를 모두 합친다.

1) 주입 토큰 — Claude 토크나이저가 아님 (로컬에 없음 · count_tokens API 는 유료/외부라 안 씀):
   a. 문자 수 근사 (주 지표 · «근사»): 한글 음절 × KO_TPC + ASCII × ASCII_TPC + 그 밖 × OTHER_TPC
   b. 오프라인 참고 토크나이저 (로컬 파일만 · 설치·다운로드 없음): XLM-R 계열 (HF 캐시 paraphrase-multilingual-MiniLM tokenizer.json),
      whisper 패키지 동봉 multilingual.tiktoken (GPT-2 계열 BPE). 둘 다 Claude 와 다르다.
   c. 상한 점검: 주입 근사 토큰이 같은 턴 cache_creation+input 을 넘는 턴 비율 (넘으면 근사가 과대일 가능성 · 캐시 무효 턴 제외 안 함).
2) 관련 문맥 비율 — 규칙 라벨 (아래 LABEL_RULES) · 고정 seed 표본 + 전체 모집단 둘 다.
결과에는 대화 원문을 넣지 않는다 (문단 유형·길이·토큰·해시·겹침 수만).

사용: python -X utf8 544b_relevance_injection_tokens_measure.py <기존 result.json> <out.json> <out.md>
"""
import collections
import glob
import hashlib
import importlib.util
import json
import os
import random
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, ".claude", "scripts", "lib"))
from claude_env import config_dirs  # noqa: E402

PRIOR, OUT_JSON, OUT_MD = sys.argv[1], sys.argv[2], sys.argv[3]
SEED, SAMPLE_N = 20261213, 60
KO_TPC, ASCII_TPC, OTHER_TPC = 1.0, 0.27, 0.6   # 근사 계수 (아래 md 에 근거·한계 기록)

# ---------- 문단 유형 (첫 줄 패턴 · 위에서부터 첫 일치) ----------
TYPES = [
    ("required_hook_fail", r"^\[필수 훅 실패"),
    ("approval", r"^\[사용자 승인\]"),
    ("ledger", r"^\[ledger\]"),
    ("target_confirm", r"^\[대상 확정"),
    ("auto_planner", r"^(\[auto-planner|자동 발동 트리거: auto-planner|금기:|\[MoE 자동\])"),
    ("related_experience", r"^(## 관련 이전 대화|## 관련 세션 요약|## 재사용 가능한 해결책|## .{0,3}관련 경험|## .{0,3}검증된 개선|\[Memory 자동 recall|\[4중 재사용|\[recurrence\])"),
    ("suggest", r"^(\[SUGGEST\]|\(관련 있을 때만 적용|\[2중 추천|\[효율화 제안|★ 상세 카탈로그|\[Subagent 검토\]|\[SIG\] WebSearch|\[5중 외부신호)"),
    ("emotion_signal", r"^(\[감정-상황|★ 매핑 SoT|★ 대응|\[SIGNAL\]|관련 룰: \.claude/rules/user-emoti|\[중복 요청 감지|\[짜증 감지)"),
    ("collab_notice", r"^\[협업 폴더"),
    ("usage_offload", r"^\[사용량 위임"),
    ("auth_notice", r"^\[AUTH\]"),
    ("log_errors", r"^\[로그 오류"),
    ("rules_reminder", r"^\[규칙 리마인드"),
    ("compact_reminder", r"^\[(compact|컨텍스트|자동 compact)"),
    ("update_notice", r"^\[업데이트\]"),
]
TYPES_RX = [(n, re.compile(p)) for n, p in TYPES]
RETRIEVAL_TYPES = {"related_experience", "suggest"}
REQUIRED_TYPES = {"required_hook_fail", "approval", "ledger", "target_confirm"}

LABEL_RULES = {
    "필수": "문단 유형이 required_hook_fail(필수 훅 실패 표시) · approval(승인 기록) · ledger(원장 등록) · target_confirm(대상 확정 REQUIRED 0순위) 중 하나",
    "관련": "필수 아님 + (프롬프트와 문단의 «변별 낱말» 교집합 ≥ 2개, 또는 프롬프트에 나온 파일명/경로 조각(확장자 있는 낱말·'/'포함 경로의 마지막 조각)이 문단에 나옴). "
            "변별 낱말 = 한글 2자+ (끝 조사·어미 1개 제거) 또는 영문/식별자 3자+ (소문자) 중, 전체 주입 문단의 30% 이상에 나오는 상투 낱말을 뺀 것",
    "무관": "그 외",
}
PARTICLES = sorted(["으로", "에서", "에게", "까지", "부터", "하고", "해줘", "해서", "하면", "한다", "했다", "합니다", "입니다", "이다",
                    "은", "는", "이", "가", "을", "를", "에", "의", "로", "와", "과", "도", "만", "해", "함"], key=len, reverse=True)
WORD_RX = re.compile(r"[가-힣]{2,}|[A-Za-z_][A-Za-z0-9_\-]{2,}")
FILE_RX = re.compile(r"[A-Za-z0-9_\-./\\]+\.(?:py|sh|md|json|ps1|bat|js|ts|vue|sql|txt|yaml|yml|db|jsonl)\b")


def h(s):
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:12]


def approx_tokens(s):
    ko = sum(1 for ch in s if "가" <= ch <= "힣")
    asc = sum(1 for ch in s if ord(ch) < 128)
    return ko * KO_TPC + asc * ASCII_TPC + (len(s) - ko - asc) * OTHER_TPC


def load_ref_tokenizers():
    """로컬 파일만 — 없으면 건너뜀 (다운로드 X)."""
    toks, notes = {}, []
    try:
        from tokenizers import Tokenizer
        hub = os.environ.get("HF_HUB_CACHE") or os.path.join(os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface"), "hub")
        cands = glob.glob(os.path.join(hub, "models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2", "snapshots", "*", "tokenizer.json"))
        if cands:
            tk = Tokenizer.from_file(cands[0])
            toks["xlmr_minilm"] = lambda s, tk=tk: len(tk.encode(s, add_special_tokens=False).ids)
        else:
            notes.append("xlmr_minilm: 로컬 tokenizer.json 없음")
    except Exception as e:  # noqa: BLE001
        notes.append(f"xlmr_minilm: {type(e).__name__}")
    try:
        import tiktoken
        from tiktoken.load import load_tiktoken_bpe
        spec = importlib.util.find_spec("whisper")
        path = os.path.join(os.path.dirname(spec.origin), "assets", "multilingual.tiktoken") if spec and spec.origin else ""
        if path and os.path.isfile(path):
            enc = tiktoken.Encoding(name="whisper_multilingual_local", mergeable_ranks=load_tiktoken_bpe(path),
                                    pat_str=r"""'s|'t|'re|'ve|'m|'ll|'d| ?\p{L}+| ?\p{N}+| ?[^\s\p{L}\p{N}]+|\s+(?!\S)|\s+""", special_tokens={})
            toks["tiktoken_whisper_multilingual"] = lambda s, enc=enc: len(enc.encode_ordinary(s))
        else:
            notes.append("tiktoken: 로컬 BPE 파일 없음 (cl100k/o200k 는 캐시 없음 → 다운로드 필요라 안 씀)")
    except Exception as e:  # noqa: BLE001
        notes.append(f"tiktoken_whisper: {type(e).__name__}")
    return toks, notes


def classify(first):
    for n, rx in TYPES_RX:
        if rx.search(first):
            return n
    return None


def flatten(content):
    """첨부 content → 훅 출력 문자열 목록 (JSON 문자열이면 additionalContext 추출)."""
    items = content if isinstance(content, list) else [content]
    out = []
    for x in items:
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
        st = s.strip()
        if st.startswith("{\"hookSpecificOutput\""):
            try:
                s = json.loads(st).get("hookSpecificOutput", {}).get("additionalContext", "") or ""
            except ValueError:
                pass
        if s.strip():
            out.append(s)
    return out


def paragraphs(texts):
    """빈 줄로 나눈 뒤, 알려진 머리줄이 없는 문단은 바로 앞 문단(같은 훅 출력 안)에 붙인다."""
    res = []
    for t in texts:
        cur = None
        for p in re.split(r"\n\s*\n", t):
            p = p.strip("\r\n")
            if not p.strip():
                continue
            typ = classify(p.strip().splitlines()[0].strip())
            if typ is None and cur is not None:
                cur["text"] += "\n\n" + p
                continue
            cur = {"type": typ or "other", "text": p}
            res.append(cur)
    return res


def words(s):
    out = set()
    for w in WORD_RX.findall(s):
        if re.match(r"[가-힣]", w):
            for pt in PARTICLES:
                if w.endswith(pt) and len(w) - len(pt) >= 2:
                    w = w[: -len(pt)]
                    break
            out.add(w)
        else:
            out.add(w.lower())
    return out


def file_bits(s):
    bits = set()
    for m in FILE_RX.findall(s):
        b = re.split(r"[\\/]", m)[-1].lower()
        if len(b) >= 5:
            bits.add(b)
    return bits


def find_files(prefixes):
    out = {}
    for d in config_dirs():
        for f in glob.glob(os.path.join(str(d), "projects", "*", "*.jsonl")):
            b = os.path.basename(f)[:8]
            if b in prefixes and b not in out:
                out[b] = f
    return out


def prompt_text(o):
    c = (o.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "text" for x in c) \
            and not any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
        return " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return None


def collect(files):
    turns = []
    for sid, f in files.items():
        last_prompt, atts, answer_wait = "", [], None
        for line in open(f, encoding="utf-8", errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get("type") == "user":
                p = prompt_text(o)
                if p is not None:
                    last_prompt = p
            a = o.get("attachment") or {}
            if o.get("type") == "attachment" and a.get("hookEvent") == "UserPromptSubmit":
                atts.append((a.get("type"), a.get("content") or "", o.get("timestamp")))
                continue
            if o.get("type") == "assistant":
                msg = o.get("message") or {}
                u = msg.get("usage") or {}
                if atts and u:
                    texts = []
                    for typ, c, _ in atts:
                        if typ in ("hook_additional_context", "hook_success"):
                            texts += flatten(c)
                    turn = {"session": sid, "at": atts[0][2], "prompt": last_prompt, "paras": paragraphs(texts),
                            "att_types": [x[0] for x in atts], "input_tokens": u.get("input_tokens", 0),
                            "cache_create": u.get("cache_creation_input_tokens", 0), "cache_read": u.get("cache_read_input_tokens", 0),
                            "synthetic": msg.get("model") == "<synthetic>", "answer": ""}
                    turns.append(turn)
                    answer_wait = turn
                    atts = []
                if answer_wait is not None:   # 다음 프롬프트 전까지 assistant 글 (답변 반영 보조 지표용)
                    for x in msg.get("content") or []:
                        if isinstance(x, dict) and x.get("type") == "text":
                            answer_wait["answer"] += " " + x.get("text", "")
    return turns


def pct(xs, q):
    xs = sorted(xs)
    return xs[int(round(q * (len(xs) - 1)))] if xs else None


def main():
    prior = json.load(open(PRIOR, encoding="utf-8"))
    files = find_files(set(prior["sessions"]))
    toks, tok_notes = load_ref_tokenizers()
    turns = collect(files)

    allp = [p for t in turns for p in t["paras"]]
    df = collections.Counter()
    for p in allp:
        p["words"] = words(p["text"])
        df.update(p["words"])
    common = {w for w, c in df.items() if c >= 0.30 * max(1, len(allp))}

    for t in turns:
        pw = words(t["prompt"]) - common
        pf = file_bits(t["prompt"])
        aw = words(t["answer"]) - common
        t["prompt_hash"], t["prompt_chars"] = h(t["prompt"]), len(t["prompt"])
        for p in t["paras"]:
            dw = p["words"] - common
            ov = len(pw & dw)
            fhit = len(pf & file_bits(p["text"]))
            if p["type"] in REQUIRED_TYPES:
                lab = "필수"
            elif ov >= 2 or fhit >= 1:
                lab = "관련"
            else:
                lab = "무관"
            p.update(label=lab, overlap=ov, file_hits=fhit, answer_overlap=len(aw & dw),
                     chars=len(p["text"]), approx=approx_tokens(p["text"]), hash=h(p["text"]),
                     ref={k: f(p["text"]) for k, f in toks.items()})
        t["inject_chars"] = sum(p["chars"] for p in t["paras"])
        t["inject_approx"] = sum(p["approx"] for p in t["paras"])
        t["inject_ref"] = {k: sum(p["ref"][k] for p in t["paras"]) for k in toks}
        t["total_input"] = t["input_tokens"] + t["cache_create"] + t["cache_read"]

    # <synthetic> = Claude Code 가 만든 가짜 응답 (API 호출 없음 · usage 0) → 주입이 모델에 들어가지 않았으므로 제외
    synthetic_n = sum(1 for t in turns if t["synthetic"] and t["paras"])
    with_inj = [t for t in turns if t["paras"] and not t["synthetic"]]
    rnd = random.Random(SEED)
    pool = [t for t in with_inj if t["prompt"].strip()]
    sample = sorted(rnd.sample(pool, min(SAMPLE_N, len(pool))), key=lambda t: (t["session"], t["at"]))

    def rel_stats(ts, key="approx", strict=False):
        """strict = 하한: 낱말 겹침으로 골라 넣는 검색형 문단(RETRIEVAL_TYPES)은 겹침이 설계상 보장되므로 파일명 일치일 때만 관련."""
        tot = collections.Counter()
        cnt = collections.Counter()
        for t in ts:
            for p in t["paras"]:
                v = p[key] if key in ("approx", "chars") else p["ref"][key]
                lab = p["label"]
                if strict and lab == "관련" and p["type"] in RETRIEVAL_TYPES and not p["file_hits"]:
                    lab = "무관"
                tot[lab] += v
                cnt[lab] += 1
        s = sum(tot.values()) or 1
        return {"tokens_by_label": {k: round(v) for k, v in tot.items()}, "paras_by_label": dict(cnt),
                "relevant_context_ratio": round((tot["관련"] + tot["필수"]) / s, 4),
                "required_only_ratio": round(tot["필수"] / s, 4), "related_only_ratio": round(tot["관련"] / s, 4)}

    by_type = collections.defaultdict(lambda: {"paras": 0, "approx": 0.0, "chars": 0, "labels": collections.Counter(), "ref": collections.Counter()})
    for t in with_inj:
        for p in t["paras"]:
            b = by_type[p["type"]]
            b["paras"] += 1
            b["approx"] += p["approx"]
            b["chars"] += p["chars"]
            b["labels"][p["label"]] += 1
            b["ref"].update(p["ref"])
    total_approx = sum(t["inject_approx"] for t in with_inj) or 1
    type_rows = sorted(({"type": k, "paras": v["paras"], "approx_tokens_sum": round(v["approx"]), "approx_tokens_mean": round(v["approx"] / v["paras"], 1),
                         "share_of_injection": round(v["approx"] / total_approx, 4), "chars_sum": v["chars"],
                         "ref_tokens_sum": dict(v["ref"]), "labels": dict(v["labels"])} for k, v in by_type.items()),
                       key=lambda r: -r["approx_tokens_sum"])

    ia = [t["inject_approx"] for t in with_inj]
    share = [t["inject_approx"] / t["total_input"] for t in with_inj if t["total_input"]]
    share_cc = [t["inject_approx"] / (t["cache_create"] + t["input_tokens"]) for t in with_inj if t["cache_create"] + t["input_tokens"]]
    over_ub = sum(1 for t in with_inj if t["inject_approx"] > t["cache_create"] + t["input_tokens"])
    res = {
        "criterion": "INDEPENDENT-20261213-544b-metrics · 544b050ee594a853 · 보존율중복률토큰지연실측 (주입 자체 토큰 · 관련 문맥 비율 보완)",
        "source": "세션 jsonl UserPromptSubmit 첨부 + 다음 assistant usage (기존 544b_token_cache_latency 와 같은 세션)",
        "sessions": sorted(files), "sessions_missing": sorted(set(prior["sessions"]) - set(files)),
        "turns_with_usage": len(turns), "turns_with_injection": len(with_inj), "synthetic_turns_excluded": synthetic_n,
        "tokenizer": {"primary": "문자 수 근사 (Claude 토크나이저 아님)", "coefficients": {"hangul_per_char": KO_TPC, "ascii_per_char": ASCII_TPC, "other_per_char": OTHER_TPC},
                      "reference_offline": sorted(toks), "notes": tok_notes},
        "injection_tokens": {
            "approx_sum": round(sum(ia)), "approx_per_turn_p50": round(statistics.median(ia)) if ia else None,
            "approx_per_turn_p95": round(pct(ia, 0.95)) if ia else None, "approx_per_turn_max": round(max(ia)) if ia else None,
            "chars_sum": sum(t["inject_chars"] for t in with_inj),
            "ref_sum": {k: sum(t["inject_ref"][k] for t in with_inj) for k in toks},
            "ref_per_turn_p50": {k: statistics.median([t["inject_ref"][k] for t in with_inj]) for k in toks} if with_inj else {},
            "ref_per_turn_p95": {k: pct([t["inject_ref"][k] for t in with_inj], 0.95) for k in toks} if with_inj else {},
            "share_of_turn_total_input_p50": round(statistics.median(share), 5) if share else None,
            "share_of_turn_total_input_p95": round(pct(share, 0.95), 5) if share else None,
            "share_of_turn_total_input_aggregate": round(sum(ia) / max(1, sum(t["total_input"] for t in with_inj)), 5),
            "share_of_cache_creation_plus_input_p50": round(statistics.median(share_cc), 4) if share_cc else None,
            "turns_approx_exceeds_cache_creation_plus_input": over_ub,
        },
        "by_type": type_rows,
        "label_rules": LABEL_RULES, "type_rules": dict(TYPES), "common_word_cut": {"df_threshold": 0.30, "n_common_words": len(common)},
        "relevance_sample": {"seed": SEED, "n": len(sample), "pool": len(pool), **rel_stats(sample),
                             "by_ref_tokenizer": {k: rel_stats(sample, k)["relevant_context_ratio"] for k in toks},
                             "by_chars": rel_stats(sample, "chars")["relevant_context_ratio"],
                             "strict_lower_bound": rel_stats(sample, strict=True)["relevant_context_ratio"]},
        "relevance_population": {"n": len(with_inj), **rel_stats(with_inj), "strict_lower_bound": rel_stats(with_inj, strict=True)["relevant_context_ratio"]},
        "answer_overlap_aux": {
            "desc": "보조: 무관 라벨 문단 중 변별 낱말이 그 턴 답변에 2개+ 나온 비율 (답변 반영 의심 · 라벨 과소 점검)",
            "unrelated_paras": sum(1 for t in with_inj for p in t["paras"] if p["label"] == "무관"),
            "unrelated_with_answer_overlap_ge2": sum(1 for t in with_inj for p in t["paras"] if p["label"] == "무관" and p["answer_overlap"] >= 2),
        },
        "sample_turns": [{"session": t["session"], "at": t["at"], "prompt_hash": t["prompt_hash"], "prompt_chars": t["prompt_chars"],
                          "total_input": t["total_input"], "cache_create": t["cache_create"], "inject_approx": round(t["inject_approx"]),
                          "paras": [{"type": p["type"], "chars": p["chars"], "approx": round(p["approx"]), "label": p["label"],
                                     "overlap": p["overlap"], "file_hits": p["file_hits"], "hash": p["hash"]} for p in t["paras"]]}
                         for t in sample],
    }
    with open(OUT_JSON, "w", encoding="utf-8") as fo:
        json.dump(res, fo, ensure_ascii=False, indent=1)
    write_md(res)
    print(json.dumps({k: res[k] for k in ("sessions", "turns_with_injection", "injection_tokens")}, ensure_ascii=False, indent=1))
    print(json.dumps({"sample": {k: v for k, v in res["relevance_sample"].items()}, "population": res["relevance_population"]}, ensure_ascii=False))


def write_md(r):
    it, rs, rp = r["injection_tokens"], r["relevance_sample"], r["relevance_population"]
    L = ["# R375@544b050e 보완 — 주입 자체 토큰 · 관련 문맥 비율 (오프라인 · 근사)", "",
         "판정: INDEPENDENT-20261213-544b-metrics «관련 문맥 비율과 주입 자체 토큰 … 기존 기록 또는 오프라인 fixture 라벨 및 토크나이저로 가능한 범위만 보완».",
         "스크립트 `544b_relevance_injection_tokens_measure.py` 실행 출력 (이 파일·`_result.json`) · 유료/네트워크 호출 0 · 대화 원문 미포함 (유형·길이·해시만).", "",
         "## 원천",
         f"- 기존 측정과 같은 세션 {len(r['sessions'])}개 ({', '.join(r['sessions'])}) · 누락 {r['sessions_missing'] or '없음'} · usage 있는 턴 {r['turns_with_usage']} · 주입 있는 턴 {r['turns_with_injection']}",
         "- 기존 스크립트와 차이: 한 턴 첨부 여러 개를 모두 합산 (기존은 마지막 첨부만) · `hook_additional_context`·`hook_success` 만 (hook_system_message 제외)",
         f"- `<synthetic>` 응답 턴 {r['synthetic_turns_excluded']}개 제외 (API 호출 없음 · usage 전부 0 — 주입이 모델에 안 들어감). [추정] 기존 544b_token_cache_latency 집계에 이 턴들이 섞였다면 cache_creation p50 등이 0 쪽으로 끌렸을 수 있음 (캐시 읽기 비율은 0 이 더해질 뿐이라 영향 없음)", "",
         "## 1. 주입 자체 토큰 [근사 — Claude 토크나이저 아님]",
         f"- 근사식: 한글 음절×{r['tokenizer']['coefficients']['hangul_per_char']} + ASCII×{r['tokenizer']['coefficients']['ascii_per_char']} + 그 밖×{r['tokenizer']['coefficients']['other_per_char']} 토큰/자",
         f"- 오프라인 참고 토크나이저(로컬 파일만): {', '.join(r['tokenizer']['reference_offline']) or '없음'} · 메모: {'; '.join(r['tokenizer']['notes']) or '-'}", "",
         "| 지표 | 값 |", "|---|---|",
         f"| 주입 토큰 합 (근사) | {it['approx_sum']:,} (문자 {it['chars_sum']:,}) |",
         f"| 턴당 p50 / p95 / max (근사) | {it['approx_per_turn_p50']:,} / {it['approx_per_turn_p95']:,} / {it['approx_per_turn_max']:,} |"]
    for k in r["tokenizer"]["reference_offline"]:
        L.append(f"| 참고 {k}: 합 · p50 / p95 | {it['ref_sum'][k]:,} · {it['ref_per_turn_p50'][k]:,} / {it['ref_per_turn_p95'][k]:,} |")
    L += [f"| 턴 전체 입력(input+cache_creation+cache_read) 대비 주입 비율 p50 / p95 | {it['share_of_turn_total_input_p50']:.2%} / {it['share_of_turn_total_input_p95']:.2%} |",
          f"| 같은 비율 합계 기준 | {it['share_of_turn_total_input_aggregate']:.2%} |",
          f"| cache_creation+input 대비 p50 (턴의 새 토큰 중 주입 몫 · 상한 점검) | {it['share_of_cache_creation_plus_input_p50']:.2%} |",
          f"| 근사 주입 토큰 > cache_creation+input 인 턴 | {it['turns_approx_exceeds_cache_creation_plus_input']} / {r['turns_with_injection']} |", "",
          "### 문단 유형별 (근사 토큰 · 상위순)", "", "| 유형 | 문단 수 | 토큰 합 | 평균 | 주입 중 비중 | 라벨 분포 |", "|---|---|---|---|---|---|"]
    for row in r["by_type"]:
        L.append(f"| {row['type']} | {row['paras']} | {row['approx_tokens_sum']:,} | {row['approx_tokens_mean']:,} | {row['share_of_injection']:.1%} | {row['labels']} |")
    L += ["", "## 2. 관련 문맥 비율 [규칙 라벨 · 오프라인 fixture]", "",
          "라벨 규칙 (사람이 같은 규칙으로 재판정 가능):"]
    for k, v in r["label_rules"].items():
        L.append(f"- **{k}**: {v}")
    L += [f"- 상투 낱말 제거: 전체 주입 문단의 {r['common_word_cut']['df_threshold']:.0%}+ 에 나오는 낱말 {r['common_word_cut']['n_common_words']}개", "",
          "| 범위 | 턴 | 관련 문맥 비율 (관련+필수)/전체 (근사 토큰) | 필수만 | 관련만 | 문단 수 (필수/관련/무관) |", "|---|---|---|---|---|---|",
          f"| 표본 (seed {rs['seed']}, 무작위 {rs['n']}/{rs['pool']}) | {rs['n']} | **{rs['relevant_context_ratio']:.1%}** | {rs['required_only_ratio']:.1%} | {rs['related_only_ratio']:.1%} | {rs['paras_by_label'].get('필수', 0)}/{rs['paras_by_label'].get('관련', 0)}/{rs['paras_by_label'].get('무관', 0)} |",
          f"| 전체 모집단 (같은 규칙) | {rp['n']} | {rp['relevant_context_ratio']:.1%} | {rp['required_only_ratio']:.1%} | {rp['related_only_ratio']:.1%} | {rp['paras_by_label'].get('필수', 0)}/{rp['paras_by_label'].get('관련', 0)}/{rp['paras_by_label'].get('무관', 0)} |",
          "", f"- 표본 비율의 토크나이저 민감도: 문자 기준 {rs['by_chars']:.1%} · " + " · ".join(f"{k} {v:.1%}" for k, v in rs["by_ref_tokenizer"].items()),
          f"- 하한(엄격): 검색형 문단(related_experience·suggest — 프롬프트 낱말로 골라 넣어 겹침이 설계상 보장)은 파일명 일치일 때만 관련으로 보면 표본 {rs['strict_lower_bound']:.1%} · 전체 {rp['strict_lower_bound']:.1%} → 관련 문맥 비율은 이 하한~위 값 사이로 읽는다",
          f"- 보조(라벨 과소 점검): 무관 문단 {r['answer_overlap_aux']['unrelated_paras']} 중 그 턴 답변과 변별 낱말 2개+ 겹침 {r['answer_overlap_aux']['unrelated_with_answer_overlap_ge2']}",
          "", "### 표본 목록 (재판정용 — 세션·시각으로 원본 jsonl 의 해당 턴을 찾아 문단 해시로 대조)", "",
          "| # | 세션 | 시각(UTC) | 프롬프트 해시·길이 | 주입 근사 토큰 | 문단 (유형:라벨:근사토큰) |", "|---|---|---|---|---|---|"]
    for i, t in enumerate(r["sample_turns"], 1):
        ps = " · ".join(f"{p['type']}:{p['label']}:{p['approx']}" for p in t["paras"])
        L.append(f"| {i} | {t['session']} | {t['at']} | {t['prompt_hash']}·{t['prompt_chars']} | {t['inject_approx']} | {ps} |")
    L += ["", "## 한계 (판정에 반영할 것)",
          "- [근사] 토큰 수는 Claude 토크나이저가 아니다. 근사 계수는 일반적 경험치(한글 ≈1 토큰/자, 영문 ≈4자/토큰)이며 이 데이터로 보정하지 않았다. 참고 토크나이저(XLM-R·whisper BPE)도 Claude 와 어휘가 다르다. 정확한 값은 count_tokens API(유료/외부 · 별도 승인) 필요.",
          "- [추정] 주입 비율의 분모(usage)는 턴 전체 합계라 정확하지만, 분자가 근사라 비율도 근사다. cache_creation+input 을 넘는 턴은 근사 과대 또는 캐시 경계(주입이 이미 캐시된 앞 턴과 같음) 때문일 수 있다.",
          "- [한계] 관련 문맥 비율은 «프롬프트와의 낱말·파일명 겹침» 규칙 라벨이다 — 실제로 답변에 쓰였는지(인과)를 재지 않는다. 한국어 조사 제거가 단순해 겹침이 과소/과대될 수 있다. 상투 낱말 컷(30%)·겹침 2개 기준은 임의 선택.",
          "- [편향] 라벨 규칙과 문단 유형 패턴을 같은 모델(Claude)이 정했다 — 독립 라벨러 아님. 사람 재판정 또는 다른 모델 교차 라벨 전에는 [추정] 등급.",
          "- [범위] 기존 측정과 같은 최근 세션 5개만 · 다른 프로젝트·계정 세션 미포함."]
    with open(OUT_MD, "w", encoding="utf-8") as fo:
        fo.write("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
