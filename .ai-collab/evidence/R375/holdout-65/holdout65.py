"""65차: lookup-rule TF vs hybrid 같은 질의 비교 — hit@1·hit@5·top5 중복·top1 대체됨(최신성)·지연·peak RSS.
질의·정답은 결과 확인 전에 고정 (작성자 = 구현자 → 독립 holdout 아님 · 보고에 명시). 사용: python holdout65.py <root> <tf|hybrid>"""
import importlib.util
import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
MODE = sys.argv[2]
Q = [
    ("자연어 지워 승인 기록", "feedback_natural_delete_approval"),
    ("git push 자동 일반 push", "feedback_git_push_autonomous"),
    ("stash push pop 함정", "feedback_stash_push_pop_trap"),
    ("저사양 PC 16GB 무거운 작업 하나씩", "feedback_low_ram_conservative"),
    ("하드 경로 사용자명 박지 마", "feedback_no_hardcoded_paths"),
    ("산출물 v2 버전 접미사", "feedback_no_version_suffix"),
    ("회사 개인 계정 전환", "reference_claude_account_switch"),
    ("매월 AI 기술 지도 점검", "project_monthly_ai_tech_map_check"),
    ("보고는 항상 한글", "feedback_report_in_korean"),
    ("rebase ours theirs 자동 선택", "feedback_rebase_no_auto_ours"),
    ("MCP 30초 압축 재연결", "reference_mcp_timeout_compact"),
    ("Fable 5 활용 전략 예산 게이트", "project_fable_5_usage_strategy"),
    ("대상 확정 첫 줄", "feedback_confirm_target_first"),
    ("여백은 실패 디자인", "feedback_no_whitespace_design"),
    ("명령 먼저 실행해 보고 넘김", "feedback_run_before_handing_commands"),
    ("default Opus 모델", None),          # 정답 파일 없음 — 최신성(1위가 대체된 사실인지)만 본다
]


def main():
    os.environ["LOOKUP_RERANK"] = "1" if MODE == "hybrid" else "0"
    sys.stdout, real = io.StringIO(), sys.stdout
    spec = importlib.util.spec_from_file_location("lr", ROOT / ".claude" / "scripts" / "lookup-rule.py")
    lr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lr)
    sys.stdout = real
    rows, lat = [], []
    for q, want in Q:
        t0 = time.perf_counter()
        res = lr.search(q, top=5)
        lat.append((time.perf_counter() - t0) * 1000)
        ids = [it.get("id") for _, it in res]
        titles = [it.get("title", "") for _, it in res]
        rows.append({"q": q, "want": want, "top5": ids, "hit1": bool(want) and ids[:1] == [want],
                     "hit5": bool(want) and want in ids, "dup5": len(ids) - len(set(ids)),
                     "top1_superseded": bool(titles) and titles[0].startswith("[대체됨"), "mode": lr.LAST_MODE.get("mode")})
    try:
        import psutil
        mi = psutil.Process().memory_info()
        rss = round(getattr(mi, "peak_wset", mi.rss) / 2 ** 20, 1)
    except Exception:  # noqa: BLE001
        rss = None
    graded = [r for r in rows if r["want"]]
    out = {"mode": MODE, "n": len(rows), "graded": len(graded),
           "hit1": sum(r["hit1"] for r in graded), "hit5": sum(r["hit5"] for r in graded),
           "dup5_total": sum(r["dup5"] for r in rows), "top1_superseded": sum(r["top1_superseded"] for r in rows),
           "latency_ms_first": round(lat[0], 1), "latency_ms_median_rest": round(sorted(lat[1:])[len(lat[1:]) // 2], 1),
           "peak_rss_mb": rss, "rows": rows}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
