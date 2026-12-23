"""05d5f0da 재집계 (12-23 오후) — permission-blocks.jsonl 의 하위 에이전트 자연 발생 권한 사건 (읽기 전용 · 기록 원문 값만)."""
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
rows = [json.loads(l) for l in (ROOT / ".claude/logs/permission-blocks.jsonl").read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
new = [r for r in rows if "agent_id" in r]
sub = [r for r in new if r.get("agent_id")]
out = {"total": len(rows), "new_format": len(new), "main": len(new) - len(sub), "subagent": len(sub),
       "distinct_agents": len({r["agent_id"] for r in sub}),
       "by_type_tool_mode": collections.Counter(f"{r.get('agent_type')}|{r.get('tool')}|{r.get('permission_mode')}" for r in sub),
       "by_reason": collections.Counter(r.get("reason_category") for r in sub),
       "fields_complete": all(all(r.get(k) for k in ("agent_id", "agent_type", "permission_mode", "session", "tool_use_id")) for r in sub),
       "first": sub[0]["at_local"] if sub else None, "last": sub[-1]["at_local"] if sub else None,
       "rows": [{k: r.get(k) for k in ("at_local", "agent_id", "agent_type", "tool", "permission_mode", "status", "reason_category", "what")} for r in sub]}
print(json.dumps(out, ensure_ascii=False, indent=1, default=dict))
