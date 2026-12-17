import runpy
from pathlib import Path


SCRIPT = Path(".ai-collab/evidence/R375/a3137f0e_env_ledger_20261217.py")


def test_environment_ledger_keeps_references_out_of_invocation_proof():
    module = runpy.run_path(str(SCRIPT))
    report = module["build_report"]({
        "rows": [
            {"file": ".claude/hooks/live.sh", "caller": "caller unknown", "caller_resolved": {"proven": True, "class": "훅 등록(settings.json)"}, "verify_id": ["test_live"], "class": "ext_cmd", "scope": "kit 자체", "guarded": True},
            {"file": "plugins/name.py", "caller": "caller unknown", "caller_resolved": {"proven": False, "class": "UNKNOWN · 이름 언급", "refs": ["guide.txt"]}, "verify_id": ["시험 없음"], "class": "ai_cli", "scope": "kit 자체", "guarded": False},
            {"file": "setup/run.bat", "caller": "직접: installer", "verify_id": ["시험 없음"], "class": "ext_cmd", "scope": "대상 프로젝트(설치)", "guarded": True},
            {"file": "plugins/orphan.py", "caller": "호출자 미확인", "verify_id": ["시험 없음"], "class": "db", "scope": "kit 자체", "guarded": False},
            {"file": "plugins/indirect.py", "caller": "SessionStart (경유 .claude/scripts/router.py)", "verify_id": ["시험 없음"], "class": "ai_cli", "scope": "kit 자체", "guarded": True},
        ]
    })

    assert report["classification"] == {
        "invocation_proven": 1,
        "reference_candidate": 1,
        "direct_entry_proven": 1,
        "unresolved": 1,
        "legacy_graph_candidate": 1,
    }
    assert report["untested_points"] == 4
    assert report["unknown_47_reconciliation"]["current_authoritative_unknown_points"] == 3
    assert "plugins/name.py" in report["unresolved_files"]
    assert "plugins/indirect.py" in report["unresolved_files"]
