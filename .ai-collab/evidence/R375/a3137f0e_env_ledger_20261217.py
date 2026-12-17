"""Build the 2026-12-17 view from the existing 578-row external dependency ledger."""
import json
import sys
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
SOURCE = HERE / "a3137f0e_ext_ledger_20261215.json"
DEFAULT_OUTPUT = HERE / "a3137f0e_env_ledger_20261217.json"


def classify_row(row):
    resolved = row.get("caller_resolved")
    if isinstance(resolved, dict) and resolved.get("proven") is True:
        return "invocation_proven"
    if isinstance(resolved, dict) and resolved.get("proven") is False:
        return "reference_candidate" if resolved.get("refs") else "unresolved_no_reference"
    caller = str(row.get("caller", ""))
    if caller.startswith("직접:"):
        return "direct_entry_proven"
    if caller and not caller.startswith("호출자 미확인"):
        return "legacy_graph_candidate"
    return "unresolved"


def path_group(rel):
    parts = Path(rel).parts
    if len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0] if parts else "<unknown>"


def build_report(source):
    rows = source["rows"]
    status = Counter(classify_row(row) for row in rows)
    untested = [row for row in rows if row.get("verify_id") == ["시험 없음"]]
    by_class = Counter(row.get("class", "UNKNOWN") for row in untested)
    by_scope = Counter(row.get("scope", "UNKNOWN") for row in untested)
    by_common_path = Counter(path_group(row.get("file", "")) for row in untested)
    by_screening_bucket = Counter(
        (row.get("class", "UNKNOWN"), row.get("scope", "UNKNOWN"), "보호 후보 있음" if row.get("guarded") else "보호 후보 없음")
        for row in untested
    )
    candidate_kinds = Counter(
        (row.get("caller_resolved") or {}).get("class", "UNKNOWN")
        for row in rows if classify_row(row) in ("reference_candidate", "unresolved_no_reference")
    )
    unresolved_files = sorted({
        row.get("file", "") for row in rows
        if classify_row(row) not in ("invocation_proven", "direct_entry_proven")
    })
    return {
        "source": SOURCE.name,
        "points": len(rows),
        "classification": dict(status),
        "invocation_proof_method": "caller_resolved.proven=true는 기존 AST import/dynamic-load/subprocess, settings.json hook, shell/install 실행 줄 분류. 기존 caller의 직접:는 직접 진입 링크. 경유/비어 있지 않은 caller는 basename/import 후보 전파를 포함할 수 있어 호출 증명으로 승격하지 않음",
        "invocation_proof_by_kind": dict(Counter(
            (row.get("caller_resolved") or {}).get("class", "기존 직접 진입")
            for row in rows if classify_row(row) in ("invocation_proven", "direct_entry_proven")
        )),
        "reference_candidate_by_kind": dict(candidate_kinds),
        "legacy_graph_candidate_points": status["legacy_graph_candidate"],
        "unresolved_files": unresolved_files,
        "untested_points": len(untested),
        "untested_by_dependency_class": dict(by_class),
        "untested_by_scope": dict(by_scope),
        "untested_by_common_path": dict(by_common_path),
        "untested_screening_buckets": [
            {"dependency_class": cls, "scope": scope, "guarded_hint": hint, "points": count}
            for (cls, scope, hint), count in sorted(by_screening_bucket.items())
        ],
        "untested_rows": untested,
        "unknown_47_reconciliation": {
            "task_expected": 47,
            "current_authoritative_unknown_points": status["reference_candidate"] + status["unresolved_no_reference"] + status["unresolved"] + status["legacy_graph_candidate"],
            "historical_note": "47은 2026-12-15 중간 집계(문서 언급 31 + 참조 없음 16). 후속 정정은 이름/문서/시험 참조를 실행 증거로 보지 않는다. 현 정본 320점 재분류는 proven 149 + 비실행 참조 162 + 무참조 9이고, 다른 258개 중 직접 진입 44만 기존 링크로 남기며 전파 그래프 후보 214는 확정 증거로 세지 않는다.",
            "unresolved_files_count": len(unresolved_files),
            "status": "작업서 숫자와 정정된 현 정본 불일치; 47을 강제하지 않고 현재 JSON을 사용",
        },
    }


def main():
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    report = build_report(source)
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUTPUT
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + chr(10), encoding="utf-8")
    print(json.dumps({
        "output": out.as_posix(),
        "points": report["points"],
        "classification": report["classification"],
        "untested_points": report["untested_points"],
        "untested_by_dependency_class": report["untested_by_dependency_class"],
        "unresolved_files": len(report["unresolved_files"]),
        "unknown_47_reconciliation": report["unknown_47_reconciliation"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
