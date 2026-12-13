"""R795 Q05: workflow-run for_each·when — 종전 «TODO (steps 선형만)» 라 YAML 의 for_each 가 조용히 한 번만 실행되던 것.
실제 하위 프로세스로 스크립트를 항목마다 실행하고 결과 파일로 확인 (mock 아님)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "workflow-run.py"


@pytest.fixture()
def wr(tmp_path, monkeypatch):
    pytest.importorskip("yaml")
    spec = importlib.util.spec_from_file_location("wr_q05", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "LOG", tmp_path / "wf.log")
    rec = tmp_path / "rec.py"
    rec.write_text("import sys\nopen(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[2] + '\\n')\n"
                   "sys.exit(3 if sys.argv[2] == 'bad' else 0)\n", encoding="utf-8")
    return m, rec, tmp_path / "out.txt"


def _step(rec, out, **kw):
    return {"id": "s", "script": str(rec), "args": [str(out), "{item}"], **kw}


def test_for_each_runs_once_per_item(wr):
    m, rec, out = wr
    r = m.run_step(_step(rec, out, for_each="{tasks}"), {"tasks": ["a", "b", "c"]})
    assert r["status"] == "OK" and r["for_each"] == 3
    assert out.read_text(encoding="utf-8").split() == ["a", "b", "c"]


def test_for_each_json_string_list_and_failure_propagates(wr):
    m, rec, out = wr
    r = m.run_step(_step(rec, out, for_each="{tasks}"), {"tasks": json.dumps(["x", "bad", "y"])})
    assert r["status"] == "FAIL(3)" and [x["status"] for x in r["items"]] == ["OK", "FAIL(3)", "OK"]


@pytest.mark.parametrize("expr,ctx", [("{adopt_list + gaps}", {"adopt_list": [1]}), ("{missing}", {}),
                                      ("{tasks}", {"tasks": "not json"}), ("{tasks}", {"tasks": 5})])
def test_for_each_unresolved_is_explicit_skip_not_silent_run(wr, expr, ctx):
    m, rec, out = wr
    r = m.run_step(_step(rec, out, for_each=expr), ctx)
    assert r["status"] == "SKIP_FOREACH_UNRESOLVED" and not out.exists()


@pytest.mark.parametrize("val,ran", [(True, True), (False, False), ("false", False), ("0", False), ("yes", True), ([], False)])
def test_when_condition(wr, val, ran):
    m, rec, out = wr
    r = m.run_step({**_step(rec, out, when="{go}"), "args": [str(out), "w"]}, {"go": val})
    assert (r["status"] == "OK") is ran and out.exists() is ran


def test_when_unresolved_and_tool_step_unchanged(wr):
    m, rec, out = wr
    assert m.run_step(_step(rec, out, when="{nope}"), {})["status"] == "SKIP_WHEN_UNRESOLVED"
    r = m.run_step({"id": "t", "tool": "WebSearch", "for_each": "{x}"}, {"x": [1, 2]})
    assert r["status"] == "SKIP_TOOL"                                      # 도구 단계는 종전대로 Claude 영역 안내
