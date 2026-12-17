"""R375 8f39808f — I01~I08 기준선 평가 (사전 등록 manifest 그대로 · 1회 실행용).
실제 `.claude/scripts/lookup-rule.py` 의 search() 를 부른다 (BM25 기본 경로 · 재정렬 꺼짐).
읽기 전용: 색인을 임시 폴더 사본으로 읽고(사본 해시가 manifest 와 다르면 실행 안 함), 색인 재구성·검색 기록을 막는다.
실행 전후로 운영 색인·임베딩 캐시·기억 파일·검색 기록 해시를 비교한다. 결과는 표준 출력(JSON)만 — 파일을 쓰지 않는다.
경로는 비식별 형태로만 낸다 (기억 폴더는 mem-dir-N). 토큰은 재지 않는다 (UNKNOWN).
사용: python -X utf8 8f39808f_i01_i08_eval_20261217.py > 결과.json
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MANIFEST = HERE / "8f39808f_i01_i08_manifest_20261217.json"
REPS = 5


def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def load(idx_dir: Path):
    os.environ["CLAUDE_PROJECT_DIR"] = str(ROOT)
    os.environ.pop("LOOKUP_RERANK", None)
    spec = importlib.util.spec_from_file_location("lookup_rule_i", ROOT / ".claude/scripts/lookup-rule.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._log_search = lambda *a, **k: None

    def _no(*a, **k):
        raise RuntimeError("rebuild 금지 (평가는 읽기 전용)")
    m.rebuild = _no
    m.build_index = _no
    m.INDEX_DIR, m.INDEX_JSON, m.CHROMA_DIR = idx_dir, idx_dir / "rules.json", idx_dir / "chroma"
    return m


def rss_mb():
    try:
        import psutil
        return round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception:  # noqa: BLE001
        return None


def memory_dirs(index):
    """색인에 실린 기억 항목의 폴더 (정렬 순서로 mem-dir-1.. 이름 붙임)."""
    ds = sorted({str(Path(i["path"]).parent) for i in index if i.get("type") == "memory"})
    return {d: "mem-dir-%d" % n for n, d in enumerate(ds, 1)}


def norm_path(item, mdirs):
    p = item.get("path") or ""
    if item.get("type") == "memory":
        return "%s/%s" % (mdirs.get(str(Path(p).parent), "mem-dir-?"), Path(p).name.lower())
    return p.replace("\\", "/").lower()


def guard_hashes(index, mdirs):
    """운영 자료 해시 — 색인·임베딩 캐시·검색 기록·기억 폴더(파일 이름+내용 묶음)."""
    out = {"index": sha(ROOT / ".claude/state/rule-index/rules.json"),
           "emb_cache": sha(ROOT / ".claude/state/rule-index/emb-cache.json"),
           "search_log": sha(ROOT / ".claude/logs/lookup-rule.log")}
    for d, tag in mdirs.items():
        h, n = hashlib.sha256(), 0
        for f in sorted(Path(d).glob("*.md")):
            h.update(f.name.encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
            n += 1
        out[tag] = "%s (%d files)" % (h.hexdigest()[:16], n)
    return out


def matches(j, key):
    kind, iid, path = key
    if (j["kind"], j["id"]) != (kind, iid):
        return False
    return ("path" not in j) or j["path"].lower() == path


def child(idx_dir, q):
    t0 = time.perf_counter()
    m = load(Path(idx_dir))
    t1 = time.perf_counter()
    m.search(q, top=5)
    t2 = time.perf_counter()
    print(json.dumps({"load_ms": (t1 - t0) * 1000, "search_ms": (t2 - t1) * 1000, "rss_mb": rss_mb()}))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        return child(sys.argv[2], sys.argv[3])
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    K = man["k"]
    real = ROOT / man["corpus"]["index_relpath"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        d = Path(td)
        shutil.copy2(real, d / "rules.json")
        copy_sha = sha(d / "rules.json")
        index = json.loads((d / "rules.json").read_text(encoding="utf-8"))
        if not copy_sha.startswith(man["corpus"]["sha256_prefix"]) or len(index) != man["corpus"]["entries"]:
            print(json.dumps({"aborted": "고정 corpus 와 일치하는 사본 없음", "copy_sha_prefix": copy_sha[:16], "entries": len(index)},
                             ensure_ascii=False))
            return 2
        os.chmod(d / "rules.json", 0o444)
        mdirs = memory_dirs(index)
        before = guard_hashes(index, mdirs)
        keys_in_index = [(i.get("type"), i.get("id"), norm_path(i, mdirs)) for i in index]
        rss0 = rss_mb()
        m = load(d)
        rss_loaded = rss_mb()
        rows, warm = [], []
        for q in man["questions"]:
            lat = []
            for _ in range(REPS):
                t0 = time.perf_counter()
                res = m.search(q["query"], top=K)
                lat.append((time.perf_counter() - t0) * 1000)
            warm += lat
            full = m.search(q["query"], top=len(index))          # 보조: 전체 순위 (k 밖 위치 확인용 · 주 지표 아님)
            topk = [(it.get("type"), it.get("id"), norm_path(it, mdirs)) for _, it in res]
            fullk = [(it.get("type"), it.get("id"), norm_path(it, mdirs)) for _, it in full]
            js = []
            for j in q["judgments"]:
                in_idx = [k for k in keys_in_index if matches(j, k)]
                rk = next((n for n, k in enumerate(topk, 1) if matches(j, k)), None)
                rf = next((n for n, k in enumerate(fullk, 1) if matches(j, k)), None)
                logical = next((n for n, k in enumerate(fullk, 1) if (k[0], k[1]) == (j["kind"], j["id"]) and not matches(j, k)), None)
                js.append({"kind": j["kind"], "id": j["id"], "grade": j["grade"], "clause": j.get("clause"),
                           "physical_in_index": len(in_idx), "rank_at_k": rk, "rank_full": rf,
                           "logical_sibling_rank_full": logical})
            gold = [x for x in js if x["grade"] == "gold"]
            g_rank = min((x["rank_at_k"] for x in gold if x["rank_at_k"]), default=None)
            g_clause_rank = min((x["rank_at_k"] for x in gold if x["rank_at_k"] and x["clause"] == "direct"), default=None)
            logical_keys = [(k[0], k[1]) for k in topk]
            rows.append({"qid": q["qid"], "gold_status": q["gold_status"], "gold_rank_at_k": g_rank,
                         "gold_clause_direct_rank_at_k": g_clause_rank,
                         "judged": js, "n_results_full": len(full),
                         "topk": ["%s:%s @%s" % k for k in topk],
                         "topk_scores": [round(float(s), 2) for s, _ in res],
                         "dup_physical_in_topk": len(topk) - len(set(topk)),
                         "dup_logical_in_topk": len(logical_keys) - len(set(logical_keys)),
                         "warm_ms_median": round(statistics.median(lat), 2)})
        rss_after = rss_mb()
        cold = []
        for q in man["questions"]:
            r = subprocess.run([sys.executable, "-X", "utf8", __file__, "--child", str(d), q["query"]], capture_output=True,
                               text=True, encoding="utf-8", timeout=300, cwd=str(ROOT))
            try:
                cold.append(json.loads(r.stdout.strip().splitlines()[-1]))
            except (ValueError, IndexError):
                cold.append({"error": "child 실패 rc=%s" % r.returncode})
        ok = [c for c in cold if "search_ms" in c]
        after = guard_hashes(index, mdirs)
        copy_sha_after = sha(d / "rules.json")
        os.chmod(d / "rules.json", 0o666)
        gq = [r for r in rows if r["gold_status"] == "gold"]
        n_all, n_gold = len(rows), len(gq)

        def mrr(rs, key):
            return round(sum(1.0 / r[key] for r in rs if r[key]) / len(rs), 4) if rs else None
        partial_any = [r for r in rows if any(x["grade"] == "partial" and x["rank_at_k"] for x in r["judged"])]
        src_any = [r for r in rows if any(x["grade"] == "source_doc" and x["rank_at_k"] for x in r["judged"])]
        src_q = [r for r in rows if any(x["grade"] == "source_doc" for x in r["judged"])]
        out = {
            "corpus": {"entries": len(index), "copy_sha256_prefix_before": copy_sha[:16], "copy_sha256_prefix_after": copy_sha_after[:16],
                       "copy_unchanged": copy_sha == copy_sha_after},
            "guard": {"before": {k: (v[:16] if isinstance(v, str) and " " not in v else v) for k, v in before.items()},
                      "after": {k: (v[:16] if isinstance(v, str) and " " not in v else v) for k, v in after.items()},
                      "unchanged": before == after},
            "k": K, "mode": m.LAST_MODE.get("mode"),
            "coverage_all": {"denominator": n_all,
                             "gold": sum(r["gold_status"] == "gold" for r in rows),
                             "partial_only": sum(r["gold_status"] == "partial_only" for r in rows),
                             "none_in_index": sum(r["gold_status"] == "none_in_index" for r in rows),
                             "none_unconfirmed": sum(r["gold_status"] == "none_unconfirmed" for r in rows)},
            "ranking_gold_questions": {"denominator": n_gold,
                                       "doc_top1": sum(r["gold_rank_at_k"] == 1 for r in gq),
                                       "doc_topk": sum(r["gold_rank_at_k"] is not None for r in gq),
                                       "doc_mrr_at_k": mrr(gq, "gold_rank_at_k"),
                                       "clause_direct_top1": sum(r["gold_clause_direct_rank_at_k"] == 1 for r in gq),
                                       "clause_direct_topk": sum(r["gold_clause_direct_rank_at_k"] is not None for r in gq),
                                       "clause_direct_mrr_at_k": mrr(gq, "gold_clause_direct_rank_at_k")},
            "ranking_over_all_8": {"denominator": n_all,
                                   "doc_top1": sum(r["gold_rank_at_k"] == 1 for r in rows),
                                   "doc_topk": sum(r["gold_rank_at_k"] is not None for r in rows),
                                   "doc_mrr_at_k": mrr(rows, "gold_rank_at_k"),
                                   "clause_direct_topk": sum(r["gold_clause_direct_rank_at_k"] is not None for r in rows)},
            "not_correct_reference": {"questions_with_partial_in_topk": [r["qid"] for r in partial_any],
                                      "source_doc_questions": [r["qid"] for r in src_q],
                                      "source_doc_in_topk": [r["qid"] for r in src_any]},
            "duplicates": {"rows_physical": sum(r["dup_physical_in_topk"] > 0 for r in rows),
                           "rows_logical": sum(r["dup_logical_in_topk"] > 0 for r in rows)},
            "warm_ms": {"median": round(statistics.median(warm), 2), "p95": round(sorted(warm)[int(len(warm) * .95) - 1], 2), "n": len(warm)},
            "cold": {"n": len(ok), "load_ms_median": round(statistics.median(c["load_ms"] for c in ok), 1) if ok else None,
                     "first_search_ms_median": round(statistics.median(c["search_ms"] for c in ok), 1) if ok else None,
                     "rss_mb_median": statistics.median(c["rss_mb"] for c in ok) if ok and ok[0].get("rss_mb") else None,
                     "errors": len(cold) - len(ok)},
            "rss_mb": {"before_load": rss0, "after_load": rss_loaded, "after_searches": rss_after},
            "tokens": "UNKNOWN",
            "rows": rows,
        }
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
