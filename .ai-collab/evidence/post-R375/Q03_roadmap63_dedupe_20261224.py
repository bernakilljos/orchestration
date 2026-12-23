#!/usr/bin/env python3
"""R793 리뷰 781e2cdc P1 «63 plugin 후보 중복 제거 기준 · 원본/배포 목록 실제 비교» — 읽기 전용 대조.
재현: python -X utf8 .ai-collab/evidence/post-R375/Q03_roadmap63_dedupe_20261224.py
이름 63개 = Q03_agent_inventory_20261213.json roadmap.names (로드맵 원문 재집계 · 12-13) — 다시 파싱하지 않고 재사용.
기준 (먼저 맞는 것 하나):
  C1 같은 이름 plugin 있음 (plugins/<이름>/)
  C2 이름은 다르지만 같은 기능 정본이 있음 → 새로 만들지 않음 (아래 ALIAS · 정본 파일이 실제로 있어야 인정 · 없으면 C4)
  C3 kit 범위 밖 [추정 분류] — 생활·사업 업무 도메인 = 설치 대상 프로젝트 몫 (12-23 사용자 «kit = 인프라·설계»)
  C4 후보 유지 (정본 없음 · 필요할 때 새로)
"""
import json, os, sys
KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
inv = json.load(open(os.path.join(KIT, ".ai-collab/evidence/post-R375/Q03_agent_inventory_20261213.json"), encoding="utf-8"))
names = [n for p in ("p1", "p2", "p3") for n in inv["roadmap"]["names"][p]]
ALIAS = {  # 이름 → 같은 기능 정본 (판단 = 사람 · 존재 = 스크립트 확인)
    "sec_secret": "plugins/sec_scan", "sec_audit": ".claude/commands/security.md",
    "test_unit": "plugins/test_gen", "test_e2e": ".claude/commands/validate.md",
    "perf_monitor": ".claude/commands/performance.md", "perf_optimize": ".claude/commands/performance.md",
    "ai_vectordb": ".claude/commands/exec_offline-vector.md", "ai_eval": "plugins/eval_quality",
    "edu_slide": "plugins/design_ppt", "biz_pitch": ".claude/commands/pitch.md",
    "i18n_translate": ".claude/commands/translate.md", "i18n_seo": ".claude/commands/design_web-seo-meta.md",
    "data_crawl": "plugins/mcp_web", "cost_instagram": ".claude/commands/ig-upload.md",
    "cost_blog": ".claude/commands/design_web-blog.md",
}
OUT_OF_SCOPE = {"life_lotto", "life_finance", "life_saju", "life_diary", "biz_corp", "biz_contract", "biz_ir"}
rows, cnt = [], {"C1": 0, "C2": 0, "C3": 0, "C4": 0}
for n in names:
    if os.path.isdir(os.path.join(KIT, "plugins", n)):
        c, ev = "C1", f"plugins/{n}"
    elif n in ALIAS and os.path.exists(os.path.join(KIT, ALIAS[n])):
        c, ev = "C2", ALIAS[n]
    elif n in OUT_OF_SCOPE:
        c, ev = "C3", "설치 대상 프로젝트 몫 [추정]"
    else:
        c, ev = "C4", ("정본 없음" + (f" (ALIAS {ALIAS[n]} 파일 없음)" if n in ALIAS else ""))
    cnt[c] += 1
    rows.append((n, c, ev))
alias_missing = [n for n in ALIAS if not os.path.exists(os.path.join(KIT, ALIAS[n]))]
print(json.dumps({"total": len(names), "count": cnt, "alias_missing": alias_missing}, ensure_ascii=False))
for r in rows:
    print("|", " | ".join(r), "|")
sys.exit(0 if len(names) == 63 and not alias_missing else 1)
