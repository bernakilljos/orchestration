"""R793@8219a9b4 (검토 P1) — 에이전트 원본(plugins/*/agents) ↔ 배포본(.claude/agents) 실제 비교 + 등록기 호출 fixture (읽기 전용).

검토 원문: «D1 model inline comment 파싱 및 등록 frontmatter·capability·원본/배포 정합부터 보완 … 원본/배포 목록 실제 비교·호출 fixture를 제출»
재사용: lib/agent_registry._parse_frontmatter · load_agents · MODEL_ALIAS · TOOL_CAPS (새 판정기 없음 · 파일 수정 없음)
비교 칸:
  deploy_only   배포본만 있고 같은 이름 원본 없음
  origin_only   원본만 있고 배포본 없음 (README 제외)
  same          배포본 바이트 = 원본 중 하나 (어느 원본인지 기록)
  drift         같은 이름 원본은 있으나 어느 것과도 바이트 다름 → frontmatter 키별 차이(name·description·tools·model)
  origin_split  같은 이름 원본이 여러 곳 · 서로 내용 다름 (어느 것이 배포되는지 규칙 필요)
호출 fixture (실제 모델 호출 없음 · 등록기가 dispatch 에 넘길 값):
  등록기가 읽은 model 이 실제 모델 ID 형식(claude-…)인가 · 별칭 미등록 값(예: fable) · 주석 잔재(#) · tools 미선언(=전체 권한) · capability 0
사용: python -X utf8 .ai-collab/evidence/post-R375/R793_origin_deploy_compare_20261224.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
from lib import agent_registry as ar  # noqa: E402

KEYS = ("name", "description", "tools", "model")


def _h(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]


def _meta(p: Path) -> dict:
    m, _ = ar._parse_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
    return {k: m.get(k) for k in KEYS}


def main() -> int:
    dep = {p.name: p for p in sorted((KIT / ".claude" / "agents").glob("*.md"))}
    org = defaultdict(list)
    for p in sorted((KIT / "plugins").glob("*/agents/*.md")):
        if p.name.lower() != "readme.md":
            org[p.name].append(p)
    rows = []
    for name in sorted(set(dep) | set(org)):
        d, os_ = dep.get(name), org.get(name, [])
        hashes = {str(p.relative_to(KIT)).replace("\\", "/"): _h(p) for p in os_}
        split = len(set(hashes.values())) > 1
        if d is None:
            kind, src, diff = "origin_only", None, {}
        elif not os_:
            kind, src, diff = "deploy_only", None, {}
        else:
            dh = _h(d)
            src = next((k for k, v in hashes.items() if v == dh), None)
            kind, diff = ("same", {}) if src else ("drift", {})
            if not src:
                dm = _meta(d)
                for k in hashes:
                    om = _meta(KIT / k)
                    dk = [x for x in KEYS if (om.get(x) or "") != (dm.get(x) or "")]
                    diff[k] = dk or ["본문만 다름"]
        rows.append({"name": name, "kind": kind, "deploy_source": src, "origin_split": split,
                     "origins": hashes, "frontmatter_diff": diff})
    fixtures = []
    for a in ar.load_agents():
        if a.get("file") is None:
            continue
        fp = KIT / ".claude" / "agents" / a["file"]
        raw = _meta(fp) if fp.is_file() and fp.suffix == ".md" else {"model": "(선언 파일)", "tools": "(선언 파일)"}
        m = a["model"]
        issues = []
        if not str(m).startswith("claude-"):
            issues.append("모델 ID 형식 아님(%s) — 별칭 미등록" % m)
        if "#" in str(m):
            issues.append("모델 값에 주석 잔재")
        if raw.get("tools") is None:
            issues.append("tools 미선언 = 전체 도구")
        if not a["capabilities"]:
            issues.append("capability 0")
        fixtures.append({"agent": a["name"], "file": a["file"], "model_raw": raw.get("model"), "model_dispatch": m,
                         "tools_n": len(a["tools"]), "capabilities": a["capabilities"], "issues": issues})
    from collections import Counter
    out = {"compare": rows, "compare_counts": dict(Counter(r["kind"] for r in rows)),
           "origin_split_names": [r["name"] for r in rows if r["origin_split"]],
           "fixtures": fixtures, "fixture_issue_agents": [f["agent"] for f in fixtures if f["issues"]],
           "manifest_errors": list(ar.MANIFEST_ERRORS)}
    dst = HERE / "R793_origin_deploy_compare_20261224.json"
    tmp = dst.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, dst)
    print("비교:", out["compare_counts"], "· 원본 내용 갈림:", len(out["origin_split_names"]))
    for r in rows:
        if r["kind"] != "same" or r["origin_split"]:
            print("  %-28s %-12s 배포원본=%s 갈림=%s 차이=%s" % (r["name"], r["kind"], r["deploy_source"], r["origin_split"],
                                                       json.dumps(r["frontmatter_diff"], ensure_ascii=False)[:160]))
    print("호출 fixture: 등록 %d · 문제 %d" % (len(fixtures), len(out["fixture_issue_agents"])))
    for f in fixtures:
        if f["issues"]:
            print("  %-24s model=%s → %s · %s" % (f["agent"], f["model_raw"], f["model_dispatch"], " · ".join(f["issues"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
