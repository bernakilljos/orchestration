"""R375 128b0e41 · 토큰 효율 실측 (12-15 사용자 지시) — 기존 자산만 읽음 (새 엔진·DB 없음):
  .claude/state/sessions.db (turns·tool_calls · session-history-db.py 가 jsonl 에서 적재) · git log · .ai-collab/state.json review_items_done.
지표 (일 단위 · KST 아님 · 기록 ts 그대로 UTC 날짜):
  계측: 턴 수 · 입력/캐시읽기/캐시쓰기/출력 토큰 (메인·서브에이전트 구분) · 도구 호출·오류 수 · 원장·상태 조회 명령 수 ·
        작업 커밋(fix/feat) 수 · 보고 커밋 수 · 종결(review_items_done) 수 · 커밋 1건당·종결 1건당 토큰
  [추정]/[미측정]: 반복 실패 분석 토큰(오류 뒤 연속 턴 근사) · 재분석 비용(압축·재개 직후 N 턴) — 근사임을 출력에 표시
사용: python -X utf8 token_efficiency_measure_20261215.py [시작일 YYYY-MM-DD] [끝일] > 결과.json"""
import json
import re
import sqlite3
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB = ROOT / ".claude" / "state" / "sessions.db"
LEDGER_RX = re.compile(r"request-ledger\.py|ai-collab-report\.py|state\.json|lanes|review-item")


def main(start: str, end: str) -> dict:
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    day = defaultdict(lambda: defaultdict(float))
    for d, agent, n, inp, cr, cw, out in c.execute(
            "select substr(ts,1,10), coalesce(agent_id,'')<>'' , count(*), sum(input_tokens), sum(cache_read), sum(cache_create),"
            " sum(output_tokens) from turns where substr(ts,1,10) between ? and ? group by 1,2", (start, end)):
        k = "sub" if agent else "main"
        for name, v in (("turns", n), ("input", inp), ("cache_read", cr), ("cache_create", cw), ("output", out)):
            day[d][f"{k}_{name}"] += v or 0
    for d, n, err, ledger in c.execute(
            "select substr(ts,1,10), count(*), sum(is_error), sum(case when tool_name in ('Bash','PowerShell') and ("
            " input_brief like '%request-ledger%' or input_brief like '%ai-collab-report%' or input_brief like '%state.json%') then 1 else 0 end)"
            " from tool_calls where substr(ts,1,10) between ? and ? group by 1", (start, end)):
        day[d]["tool_calls"], day[d]["tool_errors"], day[d]["ledger_lookups"] = n, err or 0, ledger or 0
    for d, n in c.execute("select substr(ts,1,10), count(*) from tool_calls where tool_name='Agent' and substr(ts,1,10) between ? and ? "
                          "group by 1", (start, end)):
        day[d]["agent_calls"] = n
    log = subprocess.run(["git", "-C", str(ROOT), "log", f"--since={start}T00:00:00Z", f"--until={end}T23:59:59Z",
                          "--date=format-local:%Y-%m-%d", "--format=%ad|%s", "--no-merges"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", env={"TZ": "UTC", **__import__("os").environ})
    for ln in log.stdout.splitlines():
        d, _, subj = ln.partition("|")
        kind = "dev_commits" if re.match(r"(fix|feat|perf)\b", subj) else ("report_commits" if re.match(r"(report|evidence|ledger)\b", subj) else "")
        if kind:
            day[d][kind] += 1
    st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    for v in (st.get("review_items_done") or {}).values():
        at = str((v or {}).get("at") or (v or {}).get("done_at") or "")[:10] if isinstance(v, dict) else ""
        if start <= at <= end:
            day[at]["closures"] += 1
    out = {}
    for d in sorted(day):
        x = dict(day[d])
        tot = sum(x.get(f"{k}_{n}", 0) for k in ("main", "sub") for n in ("input", "cache_create", "output"))
        x["billable_like_tokens"] = tot        # 캐시 읽기 제외 (요금 비중 작음 · 별도 표시) — [계측]
        x["per_dev_commit"] = round(tot / x["dev_commits"]) if x.get("dev_commits") else None
        x["per_closure"] = round(tot / x["closures"]) if x.get("closures") else None
        out[d] = x
    return {"source": "sessions.db turns·tool_calls + git log + state.json review_items_done", "range": [start, end],
            "notes": ["토큰 = turns 기록 값 그대로 (계측)", "closures 는 review_items_done 의 at/done_at 날짜 · 없으면 미집계 [미측정 가능]",
                      "개선 후 비교는 같은 스크립트를 수정 반영 뒤 기간에 다시 실행 — 지금 결과는 개선 전 기준선"], "days": out}


if __name__ == "__main__":
    a = sys.argv[1:] + ["2026-12-11", "2026-12-15"][len(sys.argv[1:]):]
    print(json.dumps(main(a[0], a[1]), ensure_ascii=False, indent=1))
