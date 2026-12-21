"""R375 c873d8ba (12-22 사용자 «종류별로 개발») — 열린 key 를 실제 원장 기준으로 A~E lane 에 1회 분류 (읽기 전용).

분모 = .ai-collab/state.json review_items_seen(rid=R375) − review_items_done (ai-collab-report view 와 같은 «열린 key»).
분류 근거(우선순위 순 · 한 key = 한 lane):
  A 즉시 종결  : 보고서에서 이미 «종결해 주세요/부분 종결해 주세요/판정해 주세요/확인 요청» 을 낸 key (= 독립 검토 대기 · 개발 재실행 금지)
  D 환경/승인  : 원문이 운영 원장·DB 복구/삭제, 실제 PC 설치·전파, 대상 프로젝트, 유료 모델, VS Code 재기동, 다른 PC 를 요구
  C 장기 검증  : 원문이 6~8시간·장시간·ABBA·전체 회귀 교차·반복 3회+ 게이트 실측을 요구
  E 구조 개발  : 원문이 Adaptive/기억/경험/스케줄링/Hierarchical/Durable/Decision Replay 등 구조 기능
  B 단기 개발  : 나머지 (표적 수정·시험으로 끝낼 수 있는 후보)
A 를 먼저 보는 이유: 이미 판정 요청한 key 를 다시 개발하면 «동일 증거 재제출·중복 개발 금지» 위반.
결과: 같은 폴더 lanes_c873d8ba_20261222.json · 요약은 표준 출력."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("lanes_c873d8ba_20261222.json")

A_RX = re.compile(r"(종결해 주세요|부분 종결해 주세요|판정해 주세요|확인 요청|종결 승인 요청|부분 인정 요청)")
D_RX = re.compile(r"운영 원장|원장 (?:복구|오염)|orca\.db|실제 (?:PC|설치|운영)|설치/업데이트|롤백|전파|대상 프로젝트|IFRS|ICMAI|"
                  r"유료|VS ?Code (?:재기동|cold)|다른 PC|MCP|MODS|SVN|서버 (?:재시작|인스턴스)|운영 서버|Stage E|plugin\.json")
C_RX = re.compile(r"[68]\s*~\s*8?\s*시간|장시간|ABBA|교차 (?:비교|측정)|최소 3회|3회 이상|반복 측정|WPR|RSS 추세|cold/warm")
E_RX = re.compile(r"Adaptive|기억|경험|Scheduling|스케줄|Hierarchical|Durable|Decision Replay|Skill Distill|Predictive|AI 판단|학습")


def main() -> None:
    st = json.loads((ROOT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    seen, done = st.get("review_items_seen") or {}, st.get("review_items_done") or {}
    op = {k: v for k, v in seen.items() if isinstance(v, dict) and v.get("rid") == "R375" and k not in done}
    report = (ROOT / ".ai-collab" / "reports" / "R375.md").read_text(encoding="utf-8", errors="replace")
    asked = set()
    for ln in report.splitlines():
        if A_RX.search(ln):
            asked.update(re.findall(r"\b([0-9a-f]{8})(?:[0-9a-f]{8})?\b", ln))
    rows = []
    for k, v in op.items():
        t = str(v.get("text") or "")
        if k[:8] in asked:
            lane, why = "A", "보고서 종결·판정 요청 제출됨"
        elif D_RX.search(t):
            lane, why = "D", D_RX.search(t).group(0)
        elif C_RX.search(t):
            lane, why = "C", C_RX.search(t).group(0)
        elif E_RX.search(t):
            lane, why = "E", E_RX.search(t).group(0)
        else:
            lane, why = "B", "표적 수정·시험 후보"
        rows.append({"key": k, "prio": v.get("prio"), "lane": lane, "why": why, "text": t[:160]})
    rows.sort(key=lambda r: (r["lane"], str(r["prio"]), r["key"]))
    OUT.write_text(json.dumps({"denominator": len(op), "rows": rows}, ensure_ascii=False, indent=1),
                   encoding="utf-8", newline="\n")
    c = Counter(r["lane"] for r in rows)
    print(json.dumps({"denominator": len(op), "lanes": dict(sorted(c.items())),
                      "B": [(r["key"][:8], r["text"][:70]) for r in rows if r["lane"] == "B"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
