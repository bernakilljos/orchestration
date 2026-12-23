"""R375 8f39808f 잔여 «독립 holdout·최신성·중복·cold/warm·RSS·토큰» — 기준선(BM25 이전 낱말 빈도 합산) 대 BM25 같은 조건 대조 (2026-12-23).

같은 조건 = 같은 색인 사본(운영 rules.json 을 임시 폴더로 복사 · 읽기 전용) · 같은 질의 · 같은 search() 후처리(대체됨 1/3 · 같은 내용 하나만)
  · 같은 파이썬 · 방식마다 새 프로세스. 바뀌는 것은 점수 함수 하나뿐:
  - bm25     = 지금 .claude/scripts/lookup-rule.py 의 rank()
  - baseline = BM25 도입 직전 커밋(BASE_COMMIT)의 score() 를 git 에서 꺼내 그대로 실행 (복사·재작성 아님)
hybrid(임베딩 재정렬)·조항 검색은 끈 채 (LOOKUP_RERANK·LOOKUP_CLAUSES 제거). 검색 기록·색인 재구성은 막는다. 외부 전송·모델 호출 없음.

사용: python -X utf8 8f39808f_holdout_rss_tokens_20261223.py > 8f39808f_holdout_rss_tokens_20261223.json
"""
import ast
import hashlib
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE_COMMIT = "2544e5a5"          # BM25 도입(1b9fd508) 바로 앞 판
REPS = 5
COLD_N = 8
METHODS = ("baseline", "bm25")

# 새 holdout 22문항 — 12-23 에 새로 쓴 질의 · 검색을 돌려 보기 전에 질의·정답을 정함 · 결과를 본 뒤 고치지 않음.
#   정답 지정자 = 구현자(Claude) — 기억·규칙의 설명 줄을 보고 지정 (독립 채점자 아님).
#   group recent = 정답 문서가 12-17 이후 만들어졌거나 고쳐진 것 (12-15 평가·12-11 BM25 동결 뒤) · older = 그 전 문서.
HOLDOUT = [
    ("n01", "recent", "항목 해시 번호만 쓰면 뭔지 모르겠어 옆에 풀이 좀 달아줘", "memory", "feedback_explain_ids_in_parentheses"),
    ("n02", "recent", "원인도 모르면서 짐작으로 코드 바꾸지 말고 재현부터 해", "memory", "feedback_prove_cause_before_fix"),
    ("n03", "recent", "for 문으로 여러 건 한꺼번에 덮어쓰기 전에 몇 건인지 먼저 봐", "memory", "feedback_bulk_write_check_targets"),
    ("n04", "recent", "다 됐다고 하기 전에 프로세스 살아있는지 로그부터 확인해", "memory", "feedback_check_before_reporting_numbers"),
    ("n05", "recent", "깃허브 토큰 만료 교체 얘기 그만해 내가 알아서 할게", "memory", "feedback_token_scope_user_handles"),
    ("n06", "recent", "비공개 저장소 clone 시험했더니 로그인이 날아가서 push 가 안 돼", "memory", "feedback_git_auth_probe_erases_login"),
    ("n07", "recent", "테스트 타임아웃은 일단 길게 잡고 한 달 뒤에 줄이자", "memory", "project_test_time_limit_generous"),
    ("n08", "recent", "고치기 전 버전에서 실패하고 고친 뒤 통과하는 걸 꼭 보여줘", "memory", "feedback_reverse_verify_mandatory"),
    ("n09", "recent", "playwright 화면 시험 깨지면 시키지 않아도 직접 띄워서 봐", "memory", "feedback_browser_tests_proactive"),
    ("n10", "recent", "다른 창이 잠가 둔 파일 때문에 기다리지 말고 넘겨받아 써", "memory", "feedback_dont_wait_on_other_session"),
    ("n11", "recent", "ChatGPT 검토 판정 종류가 몇 가지였지 번호로 요청해", "memory", "feedback_review_verdict_8types"),
    ("n12", "recent", "게이트 워커 수를 환경변수로 박아두지 마", "memory", "feedback_gate_workers_auto"),
    ("o01", "older", "내가 만든 임시 파일이랑 백업은 확인 끝나면 스스로 정리해", "memory", "feedback_auto_cleanup_own_artifacts"),
    ("o02", "older", "훅이 불러오는 라이브러리 고치다 문법 오류 나면 셸이 다 막혀", "memory", "feedback_hook_lib_patch_safety"),
    ("o03", "older", "MCP 30초 타임아웃 표시가 세션 시작 때 계속 보여", "memory", "reference_mcp_timeout_compact"),
    ("o04", "older", "대상 프로젝트 실제 로그로 재현하지 말고 복사본에서 해", "memory", "feedback_target_logs_isolated_only"),
    ("o05", "older", "나한테 명령 주기 전에 네가 먼저 돌려봐", "memory", "feedback_run_before_handing_commands"),
    ("o06", "older", "명령은 파워셸 기준으로 줘 리눅스 말고", "memory", "feedback_windows_first_commands"),
    ("o07", "older", "창이 뜨지 않게 서버를 백그라운드로 띄우는 방법", "rule", "no-visible-windows"),
    ("o08", "older", "간헐적으로만 실패하고 사람마다 결과가 다른 버그 조사", "rule", "environment-dependent-bug"),
    ("o09", "older", "계측 값을 메모리에만 두지 말고 파일에 남겨", "rule", "measurement-two-deaths"),
    ("o10", "older", "오래된 bak tmp 파일 자동 정리 기준", "rule", "cleanup-policy"),
]

# 중복 검사 대상 — 저장소에 원문이 남아 있는 이전 평가 질의·정답 (12-15 h01~h12 · 12-17 I01~I08). 66차 15문항·32문항 원문은 저장소에 없음(미확인).
PRIOR = [
    ("h01", "cpu 한가할 때 재는 실측은 다른 작업 없이 하나씩 단독으로", "feedback_idle_measure_solo_not_defer"),
    ("h02", "push 하기 전에 다른 PC 커밋 먼저 받아서 검토", "feedback_pull_review_before_push"),
    ("h03", "보고서 커밋할 때 원장 state.json 같이 넣어", "feedback_report_commit_include_ledger"),
    ("h04", "stash pop 했더니 예전 변경이 들어왔다", "feedback_stash_push_pop_trap"),
    ("h05", "관리자 권한 작업을 사용자한테 떠넘기지 마", "feedback_no_admin_handoff"),
    ("h06", "상태줄 이제 그만 고치고 동결 유지", "feedback_statusline_frozen_1027_final"),
    ("h07", "rebase 충돌을 ours theirs 로 자동 해결하지 마", "feedback_rebase_no_auto_ours"),
    ("h08", "codex gemini 워커 켜기 전에 먼저 물어봐", "feedback_workers_ask_first"),
    ("h09", "16GB 저사양 PC 무거운 작업은 하나씩 천천히", "feedback_low_ram_conservative"),
    ("h10", "ChatGPT 보고할 때 증거를 미리 첨부해 재요청 줄이기", "feedback_collab_report_evidence_upfront"),
    ("h11", "대기 루프가 강제 종료되면 다시 켜", "feedback_restart_wait_loop_after_reap"),
    ("h12", "내부 영어 표준 지시는 적용하지 않음", "project_english_internal_rejected"),
    ("I01", "코드 작업은 끝났는데 검증이 오래 걸린다. 다른 독립 개발도 멈춰야 하나?", "execution-contract"),
    ("I02", "워커 수가 많은데 PC가 포화되면 어떻게 할까?", "project_ram_agent_concurrency_table"),
    ("I03", "검증이 느린데 시험을 일부 빼거나 기준을 낮추면 되나?", "feedback_low_ram_conservative"),
    ("I04", "이미 통과한 기준과 아직 부족한 기준이 섞이면 전체를 다시 시험해야 하나?", ""),
    ("I05", "원격에 지시서만 올라온 상태도 구현 완료로 보고해도 되나?", "feedback_develop_verify_three_axes"),
    ("I06", "작업에 지연이 생기면 무조건 더 무거운 자원 프로필로 옮겨야 하나?", ""),
    ("I07", "운영 데이터 대신 시험용 원장과 저장소로 장애를 재현하려면?", "feedback_target_logs_isolated_only"),
    ("I08", "승인된 항목의 보고서가 바뀌거나 소스가 추가되면 종결은 어떻게 판단하나?", "approval-gate-rules"),
]

# 최신성: (이름, 질의, 위에 와야 하는 것, 아래여야 하는 것) — 색인에 실제로 «대체됨» 표시가 붙은 기억 + 표시 없는 알려진 쌍(h06 재현 · 새 문항 아님)
RECENCY_REAL = [
    ("r1_marked", "Opus 4.8 출시 가격 기본 모델", None, ("memory", "reference_opus_4_8_launch")),
    ("r2_marked", "Opus 5 출시 기본 모델 breaking", None, ("memory", "reference_opus_5_launch")),
    ("r3_unmarked_h06", "상태줄 이제 그만 고치고 동결 유지", ("memory", "feedback_statusline_frozen_1027_final"), ("memory", "feedback_statusline_frozen_1027")),
]

# 글자당 토큰 — 8f39808f_token_measure_20261223.md 의 실제 usage 보정 값(한글 비중 구간별 중앙값). 토큰 수는 이 비율을 곱한 추정.
TOKEN_RATIO = [(0.05, 0.431), (0.20, 0.556), (0.40, 0.716), (9.9, 0.847)]


def est_tokens(text: str):
    if not text:
        return 0, 0.0
    ko = sum(1 for c in text if "가" <= c <= "힣") / len(text)
    return round(len(text) * next(r for lim, r in TOKEN_RATIO if ko < lim)), round(ko, 3)


def baseline_source() -> str:
    """BM25 직전 판에서 tokenize()·score() 두 함수의 소스만 꺼낸다 (그 판은 불러오는 순간 출력 통로를 바꾸므로 통째로 불러오지 않음)."""
    blob = subprocess.run(["git", "show", BASE_COMMIT + ":.claude/scripts/lookup-rule.py"], capture_output=True, cwd=str(ROOT), timeout=60).stdout.decode("utf-8")
    tree = ast.parse(blob)
    parts = [ast.get_source_segment(blob, n) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("tokenize", "score")]
    assert len(parts) == 2, "기준선 함수 추출 실패"
    return "import re\nfrom collections import Counter\n\n" + "\n\n".join(parts) + "\n"


def load(idx_dir: Path, method: str, base_py: str):
    os.environ["CLAUDE_PROJECT_DIR"] = str(ROOT)
    os.environ.pop("LOOKUP_RERANK", None)
    os.environ.pop("LOOKUP_CLAUSES", None)
    spec = importlib.util.spec_from_file_location("lookup_rule_hx", ROOT / ".claude/scripts/lookup-rule.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._log_search = lambda *a, **k: None

    def _no(*a, **k):
        raise RuntimeError("rebuild 금지 (측정은 읽기 전용)")
    m.rebuild = _no
    m.INDEX_DIR, m.INDEX_JSON, m.CHROMA_DIR = idx_dir, idx_dir / "rules.json", idx_dir / "chroma"
    if method == "baseline":
        ns = {}
        exec(compile(Path(base_py).read_text(encoding="utf-8"), base_py, "exec"), ns)
        m.rank = lambda q, index: [(ns["score"](q, it), it) for it in index]
    return m


def mem():
    try:
        import psutil
        i = psutil.Process().memory_info()
        return {"rss_mb": round(i.rss / 2**20, 1), "peak_mb": round(getattr(i, "peak_wset", 0) / 2**20, 1) or None}
    except Exception:  # noqa: BLE001
        return {"rss_mb": None, "peak_mb": None}


def render(res):
    return "\n".join(f"{i}. [{it['type']}] {it.get('title','')}\n   {(it.get('body') or '').strip().splitlines()[0][:100] if it.get('body') else ''}"
                     for i, (_, it) in enumerate(res, 1))


def rank_of(top, key):
    return top.index(key) + 1 if key in top else None


def child_cold(idx_dir, method, base_py, qid):
    q = next(x[2] for x in HOLDOUT if x[0] == qid)
    t0 = time.perf_counter()
    m = load(Path(idx_dir), method, base_py)
    t1 = time.perf_counter()
    m.search(q, top=5)
    t2 = time.perf_counter()
    print(json.dumps({"load_ms": (t1 - t0) * 1000, "search_ms": (t2 - t1) * 1000, **mem()}))


def child_run(idx_dir, method, base_py):
    d = Path(idx_dir)
    m0 = mem()
    m = load(d, method, base_py)
    m1 = mem()
    rows, warm = [], []
    for qid, group, q, typ, gold in HOLDOUT:
        lat = []
        for _ in range(REPS):
            t0 = time.perf_counter()
            res = m.search(q, top=5)
            lat.append((time.perf_counter() - t0) * 1000)
        warm += lat
        top = [(it.get("type"), it.get("id")) for _, it in res]
        full = [(it.get("type"), it.get("id")) for _, it in m.search(q, top=10 ** 6)]
        txt = render(res)
        tok, ko = est_tokens(txt)
        rows.append({"qid": qid, "group": group, "gold": "%s:%s" % (typ, gold), "rank5": rank_of(top, (typ, gold)), "rank_all": rank_of(full, (typ, gold)),
                     "top5": ["%s:%s" % t for t in top], "dup_in_top5": len(top) - len(set(top)),
                     "out_chars": len(txt), "out_bytes": len(txt.encode("utf-8")), "ko_share": ko, "est_tokens": tok,
                     "warm_ms_median": round(statistics.median(lat), 2)})
    m2 = mem()
    rec = []
    for name, q, newer, older in RECENCY_REAL:
        res = m.search(q, top=10 ** 6)
        full = [(it.get("type"), it.get("id")) for _, it in res]
        ro, rn = rank_of(full, older), rank_of(full, newer) if newer else None
        first_current = next((i + 1 for i, (_, it) in enumerate(res) if not it.get("stale")), None)
        rec.append({"name": name, "rank_older": ro, "rank_newer": rn, "first_not_superseded_rank": first_current,
                    "pass": bool(rn and (ro is None or rn < ro)) if newer else bool(first_current and (ro is None or first_current < ro))})
    # 격리 반례: 색인 사본(메모리 안)에서 옛 기억에만 대체 표시를 붙였을 때 새 기억이 위로 오는가 (운영 기억·색인 변경 없음)
    index = json.loads(m.INDEX_JSON.read_text(encoding="utf-8"))
    name, q, newer, older = RECENCY_REAL[2]
    alt = [dict(it, stale=True) if (it.get("type"), it.get("id")) == older else it for it in index]
    alt_dir = d / ("alt_" + method)
    alt_dir.mkdir(exist_ok=True)
    (alt_dir / "rules.json").write_text(json.dumps(alt, ensure_ascii=False), encoding="utf-8")
    keep = m.INDEX_JSON
    m.INDEX_JSON = alt_dir / "rules.json"
    full = [(it.get("type"), it.get("id")) for _, it in m.search(q, top=10 ** 6)]
    m.INDEX_JSON = keep
    rn, ro = rank_of(full, newer), rank_of(full, older)
    rec.append({"name": "r4_isolated_mark_on_copy", "rank_older": ro, "rank_newer": rn, "pass": bool(rn and (ro is None or rn < ro))})
    # 프롬프트 훅 주입(recall · 최대 2건 × 160자) — BM25 판에만 있는 경로 (기준선 판에는 이 함수가 없었음)
    inj = None
    if method == "bm25":
        inj = []
        for qid, _, q, typ, gold in HOLDOUT:
            got = m.recall(q)
            block = "\n".join("- %s: %s" % (n, b) for n, b in got)
            tok, ko = est_tokens(block)
            inj.append({"qid": qid, "n": len(got), "gold_in": gold in [n for n, _ in got], "chars": len(block), "ko_share": ko, "est_tokens": tok})
    print(json.dumps({"method": method, "rows": rows, "warm_all": [round(x, 3) for x in warm], "recency": rec, "inject": inj,
                      "mem": {"before_load": m0, "after_load": m1, "after_searches": m2, "end": mem()}}, ensure_ascii=False))


def grams(text):
    import re
    out = []
    for w in re.findall(r"[가-힣]+|[a-z][a-z0-9]+", text.lower()):
        out += ([w[i:i + 2] for i in range(len(w) - 1)] or [w]) if "가" <= w[0] <= "힣" else [w]
    return set(out)


def agg(vals):
    s = sorted(vals)
    return {"median": round(statistics.median(s), 2), "p95": round(s[max(0, int(len(s) * .95) - 1)], 2), "max": round(s[-1], 2), "n": len(s)}


def summarize(run, cold):
    rows = run["rows"]

    def acc(rs):
        n = len(rs)
        return {"n": n, "top1": sum(r["rank5"] == 1 for r in rs), "top5": sum(r["rank5"] is not None for r in rs),
                "mrr5": round(sum(1.0 / r["rank5"] for r in rs if r["rank5"]) / n, 3) if n else None,
                "gold_scored_zero": sum(r["rank_all"] is None for r in rs)}
    ok = [c for c in cold if "search_ms" in c]
    return {
        "all": acc(rows), "recent": acc([r for r in rows if r["group"] == "recent"]), "older": acc([r for r in rows if r["group"] == "older"]),
        "dup_rows_top5": sum(r["dup_in_top5"] > 0 for r in rows),
        "warm_ms": agg(run["warm_all"]),
        "cold": {"n": len(ok), "errors": len(cold) - len(ok),
                 "load_ms": agg([c["load_ms"] for c in ok]) if ok else None, "first_search_ms": agg([c["search_ms"] for c in ok]) if ok else None,
                 "process_wall_ms": agg([c["wall_ms"] for c in ok]) if ok else None,
                 "rss_mb": agg([c["rss_mb"] for c in ok]) if ok and ok[0].get("rss_mb") else None,
                 "peak_mb": agg([c["peak_mb"] for c in ok]) if ok and ok[0].get("peak_mb") else None},
        "warm_process_mem": run["mem"],
        "out_top5": {"chars": agg([r["out_chars"] for r in rows]), "bytes": agg([r["out_bytes"] for r in rows]),
                     "est_tokens": agg([r["est_tokens"] for r in rows]), "ko_share_median": round(statistics.median(r["ko_share"] for r in rows), 3)},
        "recency": run["recency"],
    }


def main():
    a = sys.argv[1:]
    if a and a[0] == "--cold":
        return child_cold(a[1], a[2], a[3], a[4])
    if a and a[0] == "--run":
        return child_run(a[1], a[2], a[3])
    real = ROOT / ".claude/state/rule-index/rules.json"
    env_before = {}
    try:
        import psutil
        env_before = {"cpu_pct_1s": psutil.cpu_percent(interval=1), "ram_pct": psutil.virtual_memory().percent, "python_procs": sum(1 for p in psutil.process_iter(["name"]) if "python" in (p.info["name"] or "").lower())}
    except Exception:  # noqa: BLE001
        pass
    sha_before = hashlib.sha256(real.read_bytes()).hexdigest()[:16]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        d = Path(td)
        shutil.copy2(real, d / "rules.json")
        base_py = d / "baseline_score.py"
        base_py.write_text(baseline_source(), encoding="utf-8")
        index = json.loads((d / "rules.json").read_text(encoding="utf-8"))
        ids = [(i.get("type"), i.get("id")) for i in index]
        # 중복 검사 (검색 실행 전): 정답 겹침 · 질의 겹침(2글자 조각 자카드)
        prior_gold = {g for _, _, g in PRIOR if g}
        dup = {"prior_n": len(PRIOR), "gold_overlap": sorted({h[4] for h in HOLDOUT} & prior_gold),
               "gold_repeated_within": len(HOLDOUT) - len({(h[3], h[4]) for h in HOLDOUT}), "query_pairs": []}
        for h in HOLDOUT:
            best = max(((len(grams(h[2]) & grams(p[1])) / (len(grams(h[2]) | grams(p[1])) or 1), p[0]) for p in PRIOR))
            dup["query_pairs"].append({"qid": h[0], "nearest_prior": best[1], "jaccard": round(best[0], 3)})
        dup["max_jaccard"] = max(x["jaccard"] for x in dup["query_pairs"])
        gold_missing = [h[0] for h in HOLDOUT if (h[3], h[4]) not in ids]
        gold_multi = [h[0] for h in HOLDOUT if ids.count((h[3], h[4])) > 1]

        def spawn(args, timeout=600):
            t0 = time.perf_counter()
            r = subprocess.run([sys.executable, "-X", "utf8", __file__] + args, capture_output=True, text=True, encoding="utf-8", timeout=timeout, cwd=str(ROOT))
            wall = (time.perf_counter() - t0) * 1000
            try:
                out = json.loads(r.stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                out = {"error": (r.stderr or "")[-400:]}
            out["wall_ms"] = round(wall, 1)
            return out
        runs, cold = {}, {m: [] for m in METHODS}
        for qid in [h[0] for h in HOLDOUT][:COLD_N]:                 # cold: 방식 번갈아 (부하 변동이 한쪽에 몰리지 않게)
            for meth in METHODS:
                cold[meth].append(spawn(["--cold", str(d), meth, str(base_py), qid], 120))
        for meth in METHODS:
            runs[meth] = spawn(["--run", str(d), meth, str(base_py)])
        sha_after = hashlib.sha256(real.read_bytes()).hexdigest()[:16]
        out = {
            "date": "2026-12-23", "base_commit": BASE_COMMIT, "index_entries": len(index), "index_sha256_16": sha_before, "index_unchanged": sha_before == sha_after,
            "hybrid": "off", "clauses": "off", "reps": REPS, "cold_n": COLD_N, "env_before": env_before,
            "holdout_n": len(HOLDOUT), "gold_missing_from_index": gold_missing, "gold_id_in_index_more_than_once": gold_multi, "duplicate_check": dup,
            "token_method": "글자 수 × 실제 usage 보정 비율(한글 비중 구간별 · 8f39808f_token_measure_20261223) = 추정 · 공식 토크나이저 직접 계산 아님",
            "summary": {m: (summarize(runs[m], cold[m]) if "rows" in runs[m] else {"error": runs[m]}) for m in METHODS},
            "inject_bm25": runs["bm25"].get("inject"),
            "rows": {m: runs[m].get("rows") for m in METHODS},
            "cold_raw": cold,
        }
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
