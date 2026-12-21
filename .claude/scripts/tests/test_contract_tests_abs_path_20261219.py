# -*- coding: utf-8 -*-
"""12-19 실측: 승인 관문은 pytest 를 절대 경로로 돌리라고 안내하는데 contract_tests 는 상대 경로만 대조해,
통과한 시험을 «미실행» 으로 막았다. 이 저장소의 절대 경로는 인정하고 다른 폴더(격리 사본)의 통과는 인정하지 않는다."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SID = "abs-path"


def test_absolute_path_run_counts_only_for_this_repo(tmp_path):
    spec = importlib.util.spec_from_file_location("ct_abs", ROOT / ".claude/scripts/lib/contract_tests.py")
    ct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ct)
    proj = tmp_path / "repo"
    t = proj / ".claude/scripts/tests"
    t.mkdir(parents=True)
    code = proj / ".claude/scripts/widget_core.py"
    code.write_text("x = 1\n", encoding="utf-8")
    (t / "test_widget.py").write_text("import widget_core\n", encoding="utf-8")
    full = (t / "test_widget.py").resolve().as_posix()
    forms = [full, full.replace("/", "\\")]
    if full[1:2] == ":":
        forms.append("/" + full[0].lower() + full[2:])     # Git Bash 표기
    ok = "== 3 passed in 1.0s =="
    for form in forms:
        ct.record_edit(proj, SID, str(code))
        ct.record_bash(proj, SID, f'python -m pytest "{full.replace("/repo/", "/repo-copy/")}"', ok)
        assert ct.pending(proj, SID), "다른 폴더의 통과를 인정함"
        ct.record_bash(proj, SID, f'python -m pytest "{form}"', ok)
        assert ct.pending(proj, SID) == {}, form
