"""66차: lookup-rule TF vs hybrid 같은 질의 비교 (65차 질의·정답 그대로 · 작성자 = 구현자 → 독립 holdout 아님).
지표: hit@1·hit@5 · top5 내용 중복(종류·id·본문 해시 같음) 과 id 충돌(id 같고 내용 다름) 분리 · 1위 최신성 = 대체됨 + 만료 ·
cold = 첫 질의(모듈·색인·모델 적재 포함) · warm = 나머지 질의 중앙값 · peak_wset = 이 프로세스 최대 물리 메모리(psutil, Windows) ·
고정 색인 SHA256·질의 SHA256·환경 기록. 사용: python holdout.py <root> <tf|hybrid> (실행마다 새 프로세스 · ABBA 는 호출자가 순서 지정)"""
import hashlib
import importlib.util
import io
import platform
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
        keys = [(it.get("type"), it.get("id"), hashlib.sha1((it.get("body") or "").encode("utf-8")).hexdigest()) for _, it in res]
        same_content = len(keys) - len(set(keys))
        id_collision = (len(keys) - same_content) - len(set((k[0], k[1]) for k in set(keys)))
        rows.append({"q": q, "want": want, "top5": ids, "hit1": bool(want) and ids[:1] == [want],
                     "hit5": bool(want) and want in ids, "dup5_content": same_content, "id_collision5": id_collision,
                     "top1_stale": bool(titles) and titles[0].startswith(("[대체됨", "[만료")),
                     "mode": lr.LAST_MODE.get("mode")})
    try:
        import psutil
        mi = psutil.Process().memory_info()
        rss = round(getattr(mi, "peak_wset", mi.rss) / 2 ** 20, 1)
    except Exception:  # noqa: BLE001
        rss = None
    graded = [r for r in rows if r["want"]]
    idx = lr.INDEX_JSON
    idx_sha = hashlib.sha256(idx.read_bytes()).hexdigest() if idx.exists() else None
    q_sha = hashlib.sha256(json.dumps(Q, ensure_ascii=False).encode("utf-8")).hexdigest()
    out = {"mode": MODE, "n": len(rows), "graded": len(graded),
           "hit1": sum(r["hit1"] for r in graded), "hit5": sum(r["hit5"] for r in graded),
           "dup5_content_total": sum(r["dup5_content"] for r in rows), "id_collision5_total": sum(r["id_collision5"] for r in rows),
           "top1_stale": sum(r["top1_stale"] for r in rows),
           "cold_ms": round(lat[0], 1), "warm_median_ms": round(sorted(lat[1:])[len(lat[1:]) // 2], 1),
           "peak_wset_mb": rss, "index_sha256": idx_sha, "queries_sha256": q_sha,
           "env": {"python": platform.python_version(), "os": platform.platform()}, "rows": rows}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
