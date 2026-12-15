"""R375 8f39808f «독립holdout_최신성_RSS토큰» (2026-12-15) — 기억·규칙 검색(lookup-rule BM25 기본 경로)을
조정에 쓰지 않은 holdout 질의로 잰다: 정확도(1위·5위 안) · 최신성(대체 관계 쌍에서 최신이 위) · 중복(top5 같은 id) ·
cold(새 프로세스 첫 검색)/warm(같은 프로세스 반복) 지연 · RSS · 출력 크기(글자·UTF-8 바이트).
읽기 전용: 운영 색인 rules.json 을 임시 폴더로 복사해 읽고, 검색 기록(_log_search)·색인 재구성(rebuild)은 막는다.
단독 실행 전제(사용자 지시 12-15 «성능 좋은 시점엔 하나만») · 사용: python -X utf8 8f39808f_holdout_measure.py > 결과.json
"""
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
REPS = 5
# holdout: 12-15 BM25 수정 동결 뒤 새로 쓴 질의 · 기존 평가 32문항(dfa14fe6)·15문항과 겹치지 않음 · 정답은 Claude 가 메모리 본문 보고 지정(독립 채점자 아님)
HOLDOUT = [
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
]
# 최신성: (질의, 최신 id, 옛 id) — 같은 주제의 나중 결정이 위에 와야 함
RECENCY = [("h06", "feedback_statusline_frozen_1027_final", "feedback_statusline_frozen_1027")]


def load(idx_dir: Path):
    os.environ["CLAUDE_PROJECT_DIR"] = str(ROOT)
    os.environ.pop("LOOKUP_RERANK", None)
    spec = importlib.util.spec_from_file_location("lookup_rule_h", ROOT / ".claude/scripts/lookup-rule.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._log_search = lambda *a, **k: None

    def _no(*a, **k):
        raise RuntimeError("rebuild 금지 (측정은 읽기 전용)")
    m.rebuild = _no
    m.INDEX_DIR, m.INDEX_JSON, m.CHROMA_DIR = idx_dir, idx_dir / "rules.json", idx_dir / "chroma"
    return m


def rss_mb():
    try:
        import psutil
        return round(psutil.Process().memory_info().rss / 2**20, 1)
    except Exception:  # noqa: BLE001
        return None


def render(res):
    return "\n".join(f"{i}. [{it['type']}] {it.get('title','')}\n   {(it.get('body') or '').strip().splitlines()[0][:100] if it.get('body') else ''}"
                     for i, (_, it) in enumerate(res, 1))


def child(idx_dir, q):
    """cold 1회: 새 프로세스에서 모듈 적재 + 첫 검색."""
    t0 = time.perf_counter()
    m = load(Path(idx_dir))
    t1 = time.perf_counter()
    res = m.search(q, top=5)
    t2 = time.perf_counter()
    print(json.dumps({"load_ms": (t1 - t0) * 1000, "search_ms": (t2 - t1) * 1000, "rss_mb": rss_mb()}))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        return child(sys.argv[2], sys.argv[3])
    real = ROOT / ".claude/state/rule-index/rules.json"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        d = Path(td)
        shutil.copy2(real, d / "rules.json")
        index = json.loads((d / "rules.json").read_text(encoding="utf-8"))
        ids = {(i.get("type"), i.get("id")) for i in index}
        rss0 = rss_mb()
        m = load(d)
        rss_loaded = rss_mb()
        rows, warm = [], []
        for qid, q, gold in HOLDOUT:
            lat = []
            for _ in range(REPS):
                t0 = time.perf_counter()
                res = m.search(q, top=5)
                lat.append((time.perf_counter() - t0) * 1000)
            warm += lat
            top = [(it.get("type"), it.get("id")) for _, it in res]
            rank = top.index(("memory", gold)) + 1 if ("memory", gold) in top else None
            txt = render(res)
            rows.append({"qid": qid, "query": q, "gold": gold, "gold_in_index": ("memory", gold) in ids, "rank": rank,
                         "top5": [f"{t}:{i}" for t, i in top], "dup_in_top5": len(top) - len(set(top)),
                         "out_chars": len(txt), "out_bytes": len(txt.encode("utf-8")),
                         "warm_ms_median": round(statistics.median(lat), 2)})
        rec = []
        for qid, new, old in RECENCY:
            q = next(x[1] for x in HOLDOUT if x[0] == qid)
            full = [(it.get("type"), it.get("id")) for _, it in m.search(q, top=50)]
            rn = full.index(("memory", new)) + 1 if ("memory", new) in full else None
            ro = full.index(("memory", old)) + 1 if ("memory", old) in full else None
            rec.append({"qid": qid, "newer": new, "older": old, "rank_newer": rn, "rank_older": ro,
                        "newer_above": bool(rn and (ro is None or rn < ro))})
        rss_after = rss_mb()
        cold = []
        for qid, q, _ in HOLDOUT[:6]:
            r = subprocess.run([sys.executable, "-X", "utf8", __file__, "--child", str(d), q], capture_output=True, text=True,
                               encoding="utf-8", timeout=120, cwd=str(ROOT))
            try:
                cold.append(json.loads(r.stdout.strip().splitlines()[-1]))
            except (ValueError, IndexError):
                cold.append({"error": (r.stderr or "")[-300:]})
        ok = [c for c in cold if "search_ms" in c]
        n = len(rows)
        out = {
            "index_entries": len(index), "holdout_n": n, "gold_missing_from_index": [r["gold"] for r in rows if not r["gold_in_index"]],
            "top1": sum(r["rank"] == 1 for r in rows), "top5": sum(r["rank"] is not None for r in rows),
            "dup_rows": sum(r["dup_in_top5"] > 0 for r in rows), "recency": rec,
            "warm_ms": {"median": round(statistics.median(warm), 2), "p95": round(sorted(warm)[int(len(warm) * .95) - 1], 2), "n": len(warm)},
            "cold": {"n": len(ok), "load_ms_median": round(statistics.median(c["load_ms"] for c in ok), 1) if ok else None,
                     "first_search_ms_median": round(statistics.median(c["search_ms"] for c in ok), 1) if ok else None,
                     "rss_mb_median": statistics.median(c["rss_mb"] for c in ok) if ok and ok[0].get("rss_mb") else None,
                     "errors": [c for c in cold if "error" in c]},
            "rss_mb": {"before_load": rss0, "after_load": rss_loaded, "after_searches": rss_after},
            "out_chars_median": statistics.median(r["out_chars"] for r in rows),
            "out_bytes_median": statistics.median(r["out_bytes"] for r in rows),
            "rows": rows,
        }
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
