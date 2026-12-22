"""12-22 실행 추적 감사(USER-URGENT-20261222-EXISTING-DESIGN-EXECUTION-TRACE 2항 · workflow):
workflow-run.py 와 01~08 YAML 의 인자·출력·분기·하위 체인·재진입 계약.
- 실제 도구를 돌리지 못한 단계(SKIP_TOOL·SKIP_NO_SCRIPT·미해석·ERROR)를 «OK» 로 세지 않는다 · 정상 조건 skip 은 OK.
- YAML 인자는 실제 CLI 정본과 맞는다 (임시 프로젝트 폴더의 DB 로 실제 실행 · 운영 DB 를 쓰지 않는다).
역검증: WORKFLOW_RUN_UNDER_TEST·WORKFLOWS_UNDER_TEST 로 수정 전 판을 가리키면 실패한다."""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parents[1]
ENGINE = Path(os.environ.get("WORKFLOW_RUN_UNDER_TEST") or SCRIPTS / "workflow-run.py")
WF = Path(os.environ.get("WORKFLOWS_UNDER_TEST") or ROOT / ".claude" / "workflows")


def _yaml(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


def _step(name, sid):
    return next(s for s in _yaml(name)["steps"] if s.get("id") == sid)


def _cli(script, args, proj):
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / script), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "ORCHESTRATION_ROOT": str(proj),
                            "PYTHONUTF8": "1"})
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _fill(args, **kw):
    out = []
    for a in args:
        for k, v in kw.items():
            a = a.replace("{" + k + "}", str(v))
        out.append(a)
    return out


@pytest.fixture()
def wr(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("wr_contract", ENGINE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "LOG", tmp_path / "wf.log")
    wf = tmp_path / "wf"
    wf.mkdir()
    monkeypatch.setattr(m, "WORKFLOWS", wf)

    def script(name, body):
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        return p.as_posix()

    def chain(name, steps, **kw):
        (wf / f"{name}.yaml").write_text(yaml.safe_dump({"name": name, "steps": steps, **kw}, allow_unicode=True),
                                         encoding="utf-8")
    m.t_script, m.t_chain, m.t_tmp = script, chain, tmp_path
    return m


# ── 공통: 미실행을 완료로 세지 않는다 ─────────────────────────────────────────────

@pytest.mark.parametrize("step", [
    {"id": "t", "tool": "WebSearch"},
    {"id": "n", "desc": "스크립트 없음"},
    {"id": "f", "script": "__S__", "for_each": "{missing}"},
    {"id": "w", "script": "__S__", "when": "{missing}"},
    {"id": "a", "script": "__S__", "args": ["{goal_id}"]},
    {"id": "s", "switch": {"x": {"tool": "Edit"}}},
], ids=["tool", "no_script", "foreach_unresolved", "when_unresolved", "args_unresolved", "switch_unresolved"])
def test_not_executed_step_is_not_chain_ok(wr, step):
    marker = wr.t_tmp / "ran.txt"
    s = wr.t_script("mark.py", f"open(r'{marker.as_posix()}', 'a').write('x')\n")
    step = {k: (s if v == "__S__" else v) for k, v in step.items()}
    wr.t_chain("c1", [step, {"id": "after", "script": s}], next_chain="c2")
    r = wr.run_chain("c1", {})
    assert r["status"] == "INCOMPLETE" and r["status"] != "OK"
    assert r["not_executed"] == [step["id"]] and r["next_chain"] is None
    assert not marker.exists()                     # 미해석 인자를 글자 그대로 넘겨 실행하지 않고 · 뒤 단계도 돌리지 않는다


def test_error_status_is_fail_and_legit_skip_is_ok(wr, monkeypatch):
    s = wr.t_script("ok.py", "print('ok')\n")
    wr.t_chain("skip", [{"id": "w", "script": s, "when": "{go}"}, {"id": "e", "script": s, "for_each": "{xs}"},
                        {"id": "run", "script": s}])
    r = wr.run_chain("skip", {"go": False, "xs": []})
    assert r["status"] == "OK" and [x["status"] for x in r["steps"]] == ["SKIP_WHEN", "SKIP_FOREACH_EMPTY", "OK"]
    assert wr.summarize([r]) == {"steps_executed_ok": 1, "steps_dry_preview": 0, "steps_skipped_by_condition": 2, "steps_not_executed": 0,
                                 "steps_failed": 0, "chains": {"skip": "OK"}}

    def boom(*a, **k):
        raise OSError("injected")
    monkeypatch.setattr(wr.subprocess, "run", boom)
    wr.t_chain("err", [{"id": "x", "script": s}], on_failure="skip")
    r = wr.run_chain("err", {})
    assert r["status"] == "FAIL" and r["next_chain"] == "skip" and r["steps"][0]["status"].startswith("ERROR")


def test_exit_code_distinguishes_incomplete(wr, monkeypatch, capsys):
    wr.t_chain("c1", [{"id": "t", "tool": "WebFetch"}])
    monkeypatch.setattr(sys, "argv", ["workflow-run.py", "--chain", "c1"])
    assert wr.main() == 4
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["steps_not_executed"] == 1 and out["summary"]["chains"] == {"c1": "INCOMPLETE"}
    monkeypatch.setattr(sys, "argv", ["workflow-run.py", "--chain", "c1", "--dry"])
    assert wr.main() == 0                          # 미리보기는 실행이 아니므로 DRY (도구 단계는 not_executed 로 표시)
    out = json.loads(capsys.readouterr().out)
    assert out["results"][0]["status"] == "DRY" and out["results"][0]["not_executed"] == ["t"]


# ── 01: 목표 설명 인자 · goal_id 출력 전달 ──────────────────────────────────────

def test_01_goal_description_is_the_prompt_not_an_option_name(tmp_path):
    args = _fill(_step("01-goal.yaml", "register_goal")["args"], user_prompt="로그인 화면 고쳐", session_id="s1")
    rc, out = _cli("lib/supervisor.py", args, tmp_path)
    assert rc == 0, out
    gid = json.loads(out.strip().splitlines()[0])["goal_id"]
    rc, out = _cli("lib/supervisor.py", ["show", str(gid)], tmp_path)
    assert json.loads(out)["description"] == "로그인 화면 고쳐"


def test_step_outputs_flow_to_next_step_and_next_chain(wr):
    emit = wr.t_script("emit.py", "import json\nprint(json.dumps({'goal_id': 7, 'status': 'PENDING'}))\n")
    show = wr.t_script("show.py", f"import sys\nopen(r'{(wr.t_tmp / 'got.txt').as_posix()}', 'a').write(sys.argv[1] + '\\n')\n")
    wr.t_chain("a", [{"id": "reg", "script": emit, "outputs": ["goal_id", "nope"]},
                     {"id": "use", "script": show, "args": ["{goal_id}"]}], next_chain="b")
    wr.t_chain("b", [{"id": "use2", "script": show, "args": ["next-{goal_id}"]}])
    res = wr.run_full("a", {})
    assert [r["status"] for r in res] == ["OK", "OK"]
    assert res[0]["steps"][0]["outputs"] == ["goal_id"] and res[0]["steps"][0]["outputs_missing"] == ["nope"]
    assert (wr.t_tmp / "got.txt").read_text(encoding="utf-8").split() == ["7", "next-7"]


# ── 02·03: tech_discovery 명령 이름·인자 ────────────────────────────────────────

@pytest.mark.parametrize("wf,sid", [("02-discovery.yaml", "scan_existing"), ("02-discovery.yaml", "trigger_websearch"),
                                    ("02-discovery.yaml", "classify"), ("03-research.yaml", "compare")])
def test_02_03_tech_discovery_subcommand_exists(tmp_path, wf, sid):
    st = _step(wf, sid)
    rc, out = _cli(st["script"].replace(".claude/scripts/", ""), st["args"][:1], tmp_path)   # 명령만 = usage (DB 접근 전)
    assert "unknown cmd" not in out and "usage" in out, out
    assert "--goal" not in st["args"] and "--items" not in st["args"]


def test_02_classify_runs_on_project_path(tmp_path):
    st = _step("02-discovery.yaml", "classify")
    rc, out = _cli("lib/tech_discovery.py", _fill(st["args"], project_root=tmp_path, goal_id=1), tmp_path)
    assert rc == 0 and json.loads(out)["ok"] is True, out


def test_03_required_web_steps_block_completion():
    spec = importlib.util.spec_from_file_location("wr_real", ENGINE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.LOG = Path(os.devnull)
    m._log = lambda msg: None
    ch = _yaml("03-research.yaml")
    assert [s.get("tool") for s in ch["steps"][:2]] == ["WebSearch", "WebFetch"]
    statuses = [m.run_step(s, {"websearch_queries": [1]}, dry=True)["status"] for s in ch["steps"][:2]]
    assert statuses == ["SKIP_TOOL", "SKIP_TOOL"] and all(m.status_kind(x) == "not_executed" for x in statuses)


# ── 04: 실 분해 명령 · route/argparse 옵션 ─────────────────────────────────────

def test_04_decompose_uses_real_implementation(tmp_path):
    rc, out = _cli("init-state-db.py", [], tmp_path)                    # tasks 표 (운영에선 SessionStart ensure-state 가 만든다)
    assert rc == 0, out
    rc, out = _cli("lib/supervisor.py", ["create", "문서 오타 수정 [CMD: echo hi]"], tmp_path)
    gid = json.loads(out.strip().splitlines()[0])["goal_id"]
    st = _step("04-plan.yaml", "decompose")
    rc, out = _cli("lib/supervisor.py", _fill(st["args"], goal_id=gid), tmp_path)
    d = json.loads(out)
    assert rc == 0 and d.get("note") != "STUB_NOT_IMPLEMENTED" and isinstance(d["tasks"], list) and d["tasks"], out
    assert "tasks" in st["outputs"]


def _flags(node, out):
    if isinstance(node, dict):
        if isinstance(node.get("script"), str):
            out.append((node["script"], [a for a in node.get("args") or [] if isinstance(a, str)]))
        for v in node.values():
            _flags(v, out)
    elif isinstance(node, list):
        for v in node:
            _flags(v, out)
    return out


@pytest.mark.parametrize("wf", sorted(p.name for p in WF.glob("0*.yaml")))
def test_every_option_flag_is_defined_by_the_called_script(wf):
    """YAML 이 넘기는 --옵션 은 그 스크립트 소스에 정의돼 있어야 한다 (route --tasks/--class · anti-ping-pong --task 류)."""
    bad = []
    for script, args in _flags(_yaml(wf), []):
        src = (ROOT / script).read_text(encoding="utf-8", errors="replace")
        for a in args:
            if re.fullmatch(r"--[a-z][a-z0-9-]*", a) and a not in src:
                bad.append((script, a))
    assert not bad, bad


def test_04_route_and_classify_and_scope_args():
    route = _step("04-plan.yaml", "route")
    assert route["args"][0].startswith("--")       # route.py 는 하위 명령이 없다 (decide X)
    assert _step("04-plan.yaml", "classify_tasks")["args"]            # 분류할 문장을 넘긴다
    sl = _step("04-plan.yaml", "scope_lock")
    assert sl["args"][0] == "activate" and "--files" not in sl["args"] and sl.get("when")


# ── 05: switch 분기 · 확장자별 실행기 ───────────────────────────────────────────

def test_05_switch_selects_branch(wr):
    d = _step("05-execute.yaml", "dispatch")
    r = wr.run_step(d, {"routing": {"mode": "direct"}})
    assert r["status"] == "SKIP_TOOL" and r["branch"] == "direct"      # Claude 도구 분기 = 미실행으로 정직 표시
    assert wr.run_step(d, {})["status"] == "SKIP_SWITCH_UNRESOLVED"
    s = wr.t_script("b.py", f"open(r'{(wr.t_tmp / 'b.txt').as_posix()}', 'w').write('ran')\n")
    r = wr.run_step({"id": "sw", "switch_on": "{mode}", "switch": {"x": {"tool": "Edit"}, "y": {"script": s}}}, {"mode": "y"})
    assert r["status"] == "OK" and r["branch"] == "y" and (wr.t_tmp / "b.txt").read_text() == "ran"


def test_05_06_scripts_run_with_their_own_interpreter(wr):
    out = wr.t_tmp / "sh.txt"
    sh = wr.t_script("ok.sh", f"#!/bin/bash\necho ran > '{out.as_posix()}'\nexit 0\n")
    interp = wr._interpreter(Path(sh))
    if interp is None:
        pytest.skip("bash 없음")
    assert "python" not in Path(interp[0]).name.lower()
    r = wr.run_step({"id": "sh", "script": sh}, {})
    assert r["status"] == "OK" and out.read_text().strip() == "ran", r
    if os.name == "nt":
        bat = wr.t_script("ok.bat", "@echo off\r\necho ran\r\nexit /b 0\r\n")
        r = wr.run_step({"id": "bat", "script": bat}, {})
        assert r["status"] == "OK" and "ran" in r["stdout"], r


def test_05_cli_args_match(tmp_path):
    assert "--task" not in _step("05-execute.yaml", "anti_ping_pong_check")["args"]
    fa = _step("05-execute.yaml", "file_audit")
    assert len(fa.get("args") or []) >= 2          # audit_file_write.py <action> <path> (인자 없으면 usage · exit 0 · 기록 0건)


# ── 06: when 조건 ───────────────────────────────────────────────────────────────

def test_06_smoke_when_is_evaluated(wr):
    st = _step("06-verify.yaml", "smoke_screen")
    r = wr.run_step(st, {"files_modified": ["src/App.vue", "a.py"]}, dry=True)
    assert r["status"] == "DRY" and r["for_each"] == 2, r
    assert Path(r["items"][0]["cmd"][0]).name.lower().startswith(("bash", "sh"))
    assert wr.run_step(st, {"files_modified": ["a.py"]}, dry=True)["status"] == "SKIP_WHEN"
    assert wr.run_step(st, {}, dry=True)["status"] == "SKIP_WHEN_UNRESOLVED"


# ── 07: 하위 체인 실제 실행 · verify→repair→verify 재진입 · recurrence 인자 ──────

def _repair_loop(wr, fixable):
    cnt = wr.t_tmp / "verify.count"
    fixed = wr.t_tmp / "fixed"
    verify = wr.t_script("verify.py", f"import os, sys\nopen(r'{cnt.as_posix()}', 'a').write('v')\n"
                                      f"sys.exit(0 if os.path.exists(r'{fixed.as_posix()}') else 1)\n")
    fix = wr.t_script("fix.py", f"open(r'{fixed.as_posix()}', 'w').write('1')\n" if fixable else "pass\n")
    learn = wr.t_script("learn.py", f"import sys\nopen(r'{(wr.t_tmp / 'learn.txt').as_posix()}', 'a').write(sys.argv[1] + '\\n')\n")
    wr.t_chain("06-verify", [{"id": "t", "script": verify}], next_chain="08-learn", on_failure="07-repair")
    wr.t_chain("07-repair", [{"id": "fix", "script": fix}, {"id": "re_verify", "workflow": "06-verify"}],
               next_chain="06-verify", on_halt="08-learn")
    wr.t_chain("08-learn", [{"id": "l", "script": learn, "args": ["{outcome}"]}])
    return wr.run_full("06-verify", {}), cnt


def test_07_repair_reenters_verify_and_subchain_really_runs(wr):
    res, cnt = _repair_loop(wr, fixable=True)
    assert [(r["chain"], r["status"]) for r in res] == [("06-verify", "FAIL"), ("07-repair", "OK"), ("06-verify", "OK"),
                                                        ("08-learn", "OK")]
    sub = res[1]["steps"][1]
    assert sub["status"] == "OK" and sub["subchain"]["status"] == "OK"
    assert cnt.read_text() == "vvv"                # 최초 검증 + 하위 재검증 + 재진입 검증 (표시만 하고 넘어가지 않는다)
    assert (wr.t_tmp / "learn.txt").read_text().split() == ["success"]


def test_07_unfixable_goes_to_learn_with_fail_outcome_and_is_bounded(wr):
    res, cnt = _repair_loop(wr, fixable=False)
    assert [(r["chain"], r["status"]) for r in res] == [("06-verify", "FAIL"), ("07-repair", "FAIL"), ("08-learn", "OK")]
    assert res[1]["steps"][1]["status"] == "FAIL_SUBCHAIN"
    assert (wr.t_tmp / "learn.txt").read_text().split() == ["fail"]    # 실패 결과가 learn 입력으로 전달된다
    ok = wr.t_script("ok.py", "pass\n")
    wr.t_chain("p", [{"id": "a", "script": ok}], next_chain="q")
    wr.t_chain("q", [{"id": "b", "script": ok}], next_chain="p")
    loop = wr.run_full("p", {}, max_hops=50)
    assert loop[-1]["status"] == "LOOP_DETECTED" and len(loop) == 2 * wr.MAX_CHAIN_VISITS + 1


def test_07_08_recurrence_record_positional_contract(tmp_path):
    for wf, sid, var in (("07-repair.yaml", "recurrence_track", "recurrence_rule"),
                         ("08-learn.yaml", "recurrence_promote", "learn_recurrence_rule")):
        st = _step(wf, sid)
        assert st["args"][0] == "record" and st["args"][1] == "{" + var + "}" and st["when"] == "{" + var + "}", st
        rule = "wf-contract-" + sid
        rc, out = _cli("recurrence-tracker.py", _fill(st["args"], **{var: rule, "goal_id": 3, "outcome": "fail",
                                                                     "root_cause_candidates": "timeout"}), tmp_path)
        d = json.loads(out.strip().splitlines()[-1])
        assert rc == 0 and d["rule_id"] == rule and "promoted_level" in d, out
    assert "root_cause_candidates" in _step("07-repair.yaml", "diagnose")["outputs"]


# ── 08: 승격 단계는 조건부(정상 skip) · 기본값 선언 ─────────────────────────────

def test_08_promote_step_is_legit_skip_without_rule(wr):
    st = _step("08-learn.yaml", "recurrence_promote")
    dflt = {i["name"]: i["default"] for i in _yaml("08-learn.yaml")["inputs"] if "default" in i}
    assert dflt.get("learn_recurrence_rule") == ""
    assert wr.run_step(st, {**dflt, "goal_id": 1, "outcome": "success"})["status"] == "SKIP_WHEN"
    s = wr.t_script("ok.py", "pass\n")
    wr.t_chain("d", [{"id": "p", "script": s, "when": "{rule}"}], inputs=[{"name": "rule", "default": ""}])
    assert wr.run_chain("d", {})["status"] == "OK"                      # 선언된 기본값 = 정상 skip (미해석 아님)
