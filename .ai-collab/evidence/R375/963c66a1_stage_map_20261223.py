"""R375 963c66a1 (N1 잔여 «7계층별 nodeid·실행 횟수·setup/call/teardown·fixture·subprocess·CPU/RAM/I/O·검증 계약 매핑»).

새 시험 실행 없음 — ① 게이트 결과 JSON(단계별 planned/executed/outcome/collection/coordination) 재집계
② 시험 파일 정적 분석(AST: subprocess·fixture 정의·autouse/session·tmp_path·monkeypatch 사용) 을 단계 분류(classify_test_stage)로 묶음.
게이트 기록에 단계별 setup/call/teardown·CPU/RAM/I/O 가 없으면 «미측정» 으로 둔다 (0 으로 채우지 않음).
사용: python -X utf8 963c66a1_stage_map_20261223.py <kit 루트> <regression-gate.json> [out.json]
"""
import ast
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path


def static_features(path: Path) -> dict:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError, OSError):
        return {"parse_error": 1}
    f = Counter()
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            if n.name.startswith("test_"):
                f["test_funcs"] += 1
                args = {a.arg for a in n.args.args}
                f["uses_tmp_path"] += int(bool(args & {"tmp_path", "tmpdir", "tmp_path_factory"}))
                f["uses_monkeypatch"] += int("monkeypatch" in args)
            for d in n.decorator_list:
                src = ast.unparse(d)
                if "fixture" in src:
                    f["fixtures"] += 1
                    f["autouse"] += int("autouse=True" in src)
                    f["session_scope"] += int("scope=\"session\"" in src or "scope='session'" in src)
                    f["module_scope"] += int("scope=\"module\"" in src or "scope='module'" in src)
        if isinstance(n, ast.Call):
            s = ast.unparse(n.func)
            if s.startswith("subprocess.") or s in ("Popen", "run", "check_output"):
                f["subprocess_calls"] += 1
            if s.endswith(("sqlite3.connect", "connect")) and "sqlite" in s:
                f["sqlite_connect"] += 1
    return dict(f)


def main(argv):
    root = Path(argv[1]).resolve()
    gate = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    sys.path.insert(0, str(root / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv  # noqa: E402
    rules = iv._stage_rules()
    tests = sorted((root / ".claude" / "scripts" / "tests").rglob("test_*.py"))
    by_stage = defaultdict(lambda: {"files": 0, **{k: 0 for k in ("test_funcs", "fixtures", "autouse", "session_scope", "module_scope",
                                                                     "subprocess_calls", "uses_tmp_path", "uses_monkeypatch",
                                                                     "sqlite_connect", "parse_error")}, "files_with_subprocess": 0})
    for t in tests:
        st = iv.classify_test_stage(t, rules) or "unclassified"
        feat = static_features(t)
        row = by_stage[st]
        row["files"] += 1
        row["files_with_subprocess"] += int(feat.get("subprocess_calls", 0) > 0)
        for k, v in feat.items():
            row[k] = row.get(k, 0) + v
    recorded = []
    for s in gate.get("stages") or []:
        ex = s.get("execution") or {}
        recorded.append({"stage": s.get("stage"), "name": s.get("name"), "status": s.get("status"),
                         "planned_count": ex.get("planned_count", len(ex.get("planned_ids") or []) or None),
                         "executed_count": ex.get("executed_count", len(ex.get("executed_ids") or []) or None),
                         "outcome_counts": ex.get("outcome_counts"), "collection_sec": ex.get("collection_sec"),
                         "coordination_sec": ex.get("coordination_sec"), "duration_sec": ex.get("duration_sec"),
                         "setup_call_teardown": "미측정 (게이트 기록에 단계별 칸 없음)",
                         "cpu_ram_io": "미측정 (게이트 전체 memory_during 만 · 단계별 없음)"})
    out = {"gate_tree": gate.get("tree"), "gate_status": gate.get("status"), "gate_summary": gate.get("summary"),
           "gate_memory_during": gate.get("memory_during"), "recorded_stages": recorded,
           "static_by_stage": dict(by_stage), "test_files": len(tests)}
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if len(argv) > 3:
        Path(argv[3]).write_text(txt, encoding="utf-8")
    print(txt[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
