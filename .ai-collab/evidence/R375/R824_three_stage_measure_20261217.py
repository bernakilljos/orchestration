"""R824 T8: 회귀 게이트 이력의 symbol-first·nodeid 집합·reuse-shadow를 읽기 전용 집계."""
from __future__ import annotations

import base64
import json
import re
import zlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE = ROOT / ".claude" / "state"


class JSONObject(dict):
    def __init__(self, pairs):
        super().__init__()
        self.duplicate_keys = []
        for key, value in pairs:
            if key in self:
                self.duplicate_keys.append(key)
            self[key] = value


def _decode(encoded: str) -> str:
    return zlib.decompress(base64.b64decode(encoded)).decode("utf-8")


def summarize_node_sets(node: dict | None) -> dict:
    if not isinstance(node, dict) or not node.get("planned_z") or not node.get("executed_z"):
        return {"available": False, "completeness": "UNKNOWN", "reason": "압축 P/E nodeid 원문 없음"}
    planned_rows = [line for line in _decode(node["planned_z"]).splitlines() if line]
    executed_rows = [line for line in _decode(node["executed_z"]).splitlines() if line]
    executed_pairs = [line.split("\t", 1) for line in executed_rows]
    malformed = sum(len(pair) != 2 for pair in executed_pairs)
    executed_pairs = [pair for pair in executed_pairs if len(pair) == 2]
    planned = set(planned_rows)
    executed = {pair[0] for pair in executed_pairs}
    outcomes = Counter(pair[1] for pair in executed_pairs)
    missing = planned - executed
    extra = executed - planned
    duplicate_count = (len(planned_rows) - len(planned)) + (len(executed_pairs) - len(executed))
    run_complete = node.get("complete") is True and node.get("runs") == node.get("runs_recorded")
    metadata_agrees = (node.get("planned") == len(planned_rows)
                       and node.get("executed") == len(executed_pairs)
                       and node.get("missing") == len(missing)
                       and node.get("extra") == len(extra))
    complete = run_complete and metadata_agrees and not missing and not extra and not duplicate_count and not malformed
    return {
        "available": True,
        "completeness": "COMPLETE" if complete else "INCOMPLETE/UNKNOWN",
        "runs": node.get("runs"), "runs_recorded": node.get("runs_recorded"),
        "planned_metadata": node.get("planned"), "executed_metadata": node.get("executed"),
        "planned_rows": len(planned_rows), "planned_unique": len(planned),
        "executed_rows": len(executed_pairs), "executed_unique": len(executed),
        "missing": len(missing), "extra": len(extra), "duplicates": duplicate_count,
        "malformed_executed_rows": malformed, "outcomes": dict(sorted(outcomes.items())),
        "planned_sha": node.get("planned_sha"),
        "metadata_complete": node.get("complete"), "metadata_agrees": metadata_agrees,
        "set_equal": not missing and not extra,
        "reason": None if complete else "완료/회차/개수/집합 검증 중 하나 이상 미충족",
    }


def summarize_gate(path: Path) -> dict:
    duplicates = []
    try:
        with path.open("r", encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=JSONObject)
    except (OSError, ValueError) as exc:
        return {"file": path.name, "parse": "ERROR", "error": "%s: %s" % (type(exc).__name__, exc)}

    def collect_dups(value, where="$" ):
        if isinstance(value, JSONObject):
            duplicates.extend("%s.%s" % (where, key) for key in value.duplicate_keys)
            for key, child in value.items():
                collect_dups(child, "%s.%s" % (where, key))
        elif isinstance(value, list):
            for i, child in enumerate(value):
                collect_dups(child, "%s[%d]" % (where, i))

    collect_dups(data)
    shadow = data.get("reuse_shadow") or {}
    sf = data.get("symbol_first") or {}
    summary = sf.get("summary") or ""
    failed_match = re.search(r"([0-9]+) failed", summary)
    sf_failures = int(failed_match.group(1)) if failed_match else None
    if sf.get("rc") is None:
        early = "UNKNOWN: symbol_first 미기록"
    elif sf.get("rc") != 0 or sf_failures:
        early = "발견" if sf_failures is not None else "실패(rc=%s)" % sf.get("rc")
    else:
        early = "미발생: symbol_first 통과"

    stages = data.get("stages") or []
    integration = next((s for s in stages if s.get("stage") == 7), {})
    execution = integration.get("execution_sets") or {}
    node = summarize_node_sets(data.get("node_sets"))
    at = data.get("at")
    return {
        "file": path.name,
        "parse": "OK",
        "duplicate_json_keys": duplicates,
        "at_utc": datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds") if isinstance(at, (int, float)) else None,
        "tree": data.get("tree"), "status": data.get("status"), "risk_tier": data.get("risk_tier"),
        "summary": data.get("summary"),
        "symbol_first": {
            "available": bool(sf), "names": sf.get("names"), "tests": sf.get("tests"),
            "summary": summary or None, "rc": sf.get("rc"), "sec": sf.get("sec"),
            "failed_in_phase": sf_failures,
        },
        "early_failure_detection": early,
        "node_sets": node,
        "execution_sets": {
            "planned_nodes": execution.get("planned_nodes"), "executed_nodes": execution.get("executed_nodes"),
            "missing_nodes": execution.get("missing_nodes"), "reuse_mode": execution.get("reuse_mode"),
            "note": execution.get("note"),
        },
        "reuse_shadow": {
            "mode": shadow.get("mode"), "status": shadow.get("status"),
            "reusable": shadow.get("reusable"), "counterexamples": shadow.get("counterexamples"),
            "reason": shadow.get("reason"),
        },
        "reused_nodes": execution.get("reused_nodes", node.get("reused")),
    }


def analyze(files=None) -> dict:
    paths = list(files) if files is not None else sorted(STATE.glob("regression-gate.*.json"))
    rows = [summarize_gate(Path(path)) for path in paths]
    rows = [row for row in rows if row.get("parse") == "OK"]
    rows.sort(key=lambda row: row.get("at_utc") or "")
    complete_sets = sum(row["node_sets"].get("completeness") == "COMPLETE" for row in rows)
    data = {
        "source_count": len(paths), "parsed_count": len(rows),
        "parse_errors": [str(r) for r in paths if summarize_gate(Path(r)).get("parse") != "OK"],
        "complete_node_set_gates": complete_sets,
        "reuse_remains_off": all(row["reuse_shadow"].get("mode") in (None, "off") for row in rows),
        "observed_reused_nodes": sum((row.get("reused_nodes") or 0) for row in rows),
        "rows": rows,
    }
    return data


def markdown(data: dict) -> str:
    early_failures = [r for r in data["rows"] if r["symbol_first"].get("failed_in_phase")]
    passed_then_failed = [r for r in data["rows"] if r["symbol_first"].get("rc") == 0
                          and re.search(r"[1-9][0-9]* failed", r.get("summary") or "")]
    lines = [
        "# R824 T8 · 3단계 측정 (재사용은 계속 OFF)", "",
        "기준 시각: 2026-12-17 KST. 읽기 전용 입력은 `.claude/state/regression-gate.*.json`이며, 원장·요청·운영 DB를 읽거나 변경하지 않았다.",
        "압축된 planned/executed nodeid 원문은 base64+zlib로 풀고, 집합·중복·결과 수를 직접 재계산했다. JSON 속성은 Python의 정확한 대소문자 구분 파서로 읽었다.", "",
        "## 게이트별 증거", "",
        "| 게이트 파일 | 상태 | symbol-first (초) | 실제 symbol 단계 실패 | P/E 집합 | P/E/결과 요약 | reuse-shadow | 실제 재사용 |",
        "|---|---|---:|---|---|---|---|---:|",
    ]
    for row in data["rows"]:
        sf = row["symbol_first"]
        ns = row["node_sets"]
        if ns.get("available"):
            sets = "%s, P=%s/%s, E=%s/%s, 누락=%s, 추가=%s, 중복=%s" % (
                ns["completeness"], ns.get("planned_rows"), ns.get("planned_unique"),
                ns.get("executed_rows"), ns.get("executed_unique"), ns.get("missing"), ns.get("extra"), ns.get("duplicates"))
            outcomes = ", ".join("%s %s" % (k, v) for k, v in ns.get("outcomes", {}).items())
        else:
            sets, outcomes = "UNKNOWN", row["execution_sets"].get("note", "")
        lines.append("| `%s` | %s | %s | %s | %s | %s | %s/%s | %s |" % (
            row["file"], row.get("status"), sf.get("sec") if sf.get("available") else "UNKNOWN",
            row["early_failure_detection"], sets, outcomes,
            row["reuse_shadow"].get("mode", "UNKNOWN"), row["reuse_shadow"].get("status", "UNKNOWN"),
            row.get("reused_nodes") if row.get("reused_nodes") is not None else "UNKNOWN"))
    lines += [
        "", "## 판정", "",
        "- 전수 입력 %d개 중 JSON 파싱 성공 %d개; 완전한 P/E nodeid 집합으로 자체 재검증된 게이트 %d개." % (
            data["source_count"], data["parsed_count"], data["complete_node_set_gates"]),
        "- 세 개의 계측 필드가 모두 채워진 최근 소규모 게이트는 없다. 해당 게이트는 `symbol_first`와 압축 `node_sets`가 없어 UNKNOWN이다.",
        "- 재사용 설정은 모든 기록에서 OFF 또는 미기록이다. 관측된 실제 재사용 node 수는 %d이며, shadow의 재사용 가능 수/반례 수는 대부분 기록이 없어 UNKNOWN이다." % data["observed_reused_nodes"],
        "- symbol-first가 변경 함수 시험 실패를 실제로 먼저 잡은 기록은 %d건이다%s. 이 실행은 전체/영향 단계를 생략했다. 실패 조기 발견 시각은 게이트 시작부터 기록된 단계 시간이며, 비교군이 없어 절감 시간은 UNKNOWN이다." % (
            len(early_failures), (" (`%s`, %.1f초)" % (early_failures[0]["file"], early_failures[0]["symbol_first"]["sec"]) if early_failures else "")),
        "- symbol-first는 통과했지만 뒤 단계에서 실패한 이력은 %d건이다%s. 이 경우 조기 실패 발견은 없었고, symbol-first의 시간을 실패 탐지 시간으로 읽지 않았다." % (
            len(passed_then_failed), (" (" + "; ".join("`%s` %.1f초" % (r["file"], r["symbol_first"]["sec"])
                                                         for r in passed_then_failed) + ")" if passed_then_failed else "")),
        "- reuse mode를 켜지 않았다. incomplete staging, skip-only 및 planned/executed 불일치 레코드는 완전한 증거로 승격하지 않았다.",
        "", "상세 수치는 같은 경로의 `R824_three_stage_measure_20261217.json`에 있다.", "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    result = analyze()
    out = Path(__file__).with_suffix("")
    (out.parent / "R824_three_stage_measure_20261217.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out.parent / "R824_three_stage_measure_20261217.md").write_text(markdown(result), encoding="utf-8")
    print("게이트 %d개 파싱 / 완전 P-E 집합 %d개 / 실제 재사용 node %d" % (
        result["parsed_count"], result["complete_node_set_gates"], result["observed_reused_nodes"]))
