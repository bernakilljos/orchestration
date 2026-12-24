"""R375@fb767756 2단계 — ChatGPT(검토자) 판정 ↔ Claude(구현자) 요청 대조.

Claude 쪽 = R375_107key_20261219.md «key 별 표» 의 «요청» 칸 (12-19 · 107 key · 1 종결 승인 / 2 부분 인정 / 3 보완 검토 / 4 추가 검증 / 6 외부 차단)
ChatGPT 쪽 = .ai-collab/state.json review_approvals (검토자 승인이 원격 리뷰에서 수집된 기록 · key·근거 SHA·시각)
  · 대조 기간 = 12-19 문서 커밋 이후 승인만 (그 전 승인은 이 요청에 대한 판정이 아님)
      + .ai-collab/reviews/R375.md 의 구조화 판정 블록 {"request_id":"R375","key":…,"verdict":…} (key 별 파일 안 마지막 판정)
한계(숨기지 않음): 판정 블록 순서 = 파일 안 위치(시각 칸 없음) · 블록도 승인 기록도 없으면 «판정 없음».
지표: Claude 가 종결을 요청한 key 중 승인 비율(구현자 오합격 상한) · Claude 가 부분·보완으로 낮춘 key 중 승인(구현자 과소 판정)
사용: python -X utf8 .ai-collab/evidence/R375/fb767756_chatgpt_claude_compare_20261224.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]
DOC = HERE / "R375_107key_20261219.md"
ROW = re.compile(r"^\|\s*`?([0-9a-f]{16})`?\s*\|[^|]*\|[^|]*\|\s*([0-9])\s*([^|]*?)\s*\|", re.M)


def doc_commit_time() -> str:
    out = subprocess.run(["git", "log", "-1", "--diff-filter=A", "--format=%cI", "--", str(DOC.relative_to(KIT))],
                         cwd=str(KIT), capture_output=True, text=True, encoding="utf-8").stdout.strip()
    return out


def main() -> int:
    text = DOC.read_text(encoding="utf-8")
    claude = {k: (int(n), lab.strip()) for k, n, lab in ROW.findall(text)}
    since = doc_commit_time()
    st = json.loads((KIT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    # 시각 비교는 같은 표기(UTC ISO)로 — 문서 커밋 시각(+09:00)을 UTC 로
    from datetime import datetime, timezone
    since_utc = datetime.fromisoformat(since).astimezone(timezone.utc).isoformat() if since else ""
    appr = {}
    for a in st.get("review_approvals") or []:
        if a.get("rid") == "R375" and a.get("at", "") >= since_utc:
            appr.setdefault(a["key"], a)
    rev = (KIT / ".ai-collab" / "reviews" / "R375.md").read_text(encoding="utf-8", errors="replace")
    last = {}
    for m in re.finditer(r'\{"request_id"\s*:\s*"R375"\s*,\s*"key"\s*:\s*"([0-9a-f]{16})"\s*,\s*"verdict"\s*:\s*"(\w+)"', rev):
        last[m.group(1)] = m.group(2)
    rows, cnt = [], Counter()
    for k, (n, lab) in sorted(claude.items(), key=lambda x: x[1][0]):
        g = "승인" if k in appr else ("블록:" + last[k] if k in last else "판정 없음")
        cnt[(n, g)] += 1
        rows.append({"key": k, "claude": "%d %s" % (n, lab), "chatgpt": g,
                     "approval_at": (appr.get(k) or {}).get("at")})
    types = sorted({n for n, _ in claude.values()})
    table = [{"claude_type": t, "label": next(l for n, l in claude.values() if n == t),
              "count": sum(1 for n, _ in claude.values() if n == t),
              "verdicts": {g: c for (n, g), c in cnt.items() if n == t}} for t in types]
    other = sorted(k for k in appr if k not in claude)
    out = {"since": since, "since_utc": since_utc, "claude_keys": len(claude), "approvals_since": len(appr),
           "by_claude_type": table, "approved_outside_107": len(other), "rows": rows,
           "limit": "블록 순서 = 파일 위치 · 블록·승인 둘 다 없으면 판정 없음"}
    dst = HERE / "fb767756_chatgpt_claude_compare_20261224.json"
    tmp = dst.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, dst)
    print("기준 %s 이후 · Claude key %d · ChatGPT 승인 %d (107 밖 %d)" % (since, len(claude), len(appr), len(other)))
    for t in table:
        print("Claude %d %-8s %3d건 → %s" % (t["claude_type"], t["label"], t["count"],
                                            " · ".join("%s %d" % kv for kv in sorted(t["verdicts"].items()))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
