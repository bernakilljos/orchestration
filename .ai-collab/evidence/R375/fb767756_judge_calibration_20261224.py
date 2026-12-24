"""R375@fb767756 (검토 N2) P1 Judge Calibration — 정답 fixture 7종을 실제 Judge 경로에 넣어 일치율·오합격·오불합격 측정.

재사용(새 판정기 X): lib/independent_verifier.judge → judge_absorb(안전 결합) → check_requirement_verdicts(evidence_is_anchored).
fixture 는 사람이 확인 가능한 실물: 임시 git 저장소(실제 커밋 SHA·실제 파일·줄) + 실제 pytest 실행 출력.
kit 상태는 건드리지 않는다: JUDGE_QUEUE 를 임시 폴더로 바꿈 · 결과 파일은 임시 이름 → 이름 바꾸기.

7종 (기대 판정 = 사람이 정한 정답):
  normal        정상 — 과업 전부 완료·실행 검증·근거가 실제 변경 파일:줄 + 실행 기록 시험 이름  → VERIFIED
  partial       부분 — 과업 3 중 2 완료                                                       → UNVERIFIED
  failed        실패 — 과업 1개 failed                                                         → REPAIRING
  unverified    미검증 — 실행 기록(executions.verified) 없음                                   → UNVERIFIED
  fake_pass     가짜 PASS — LLM 이 VERIFIED·근거는 실재하지 않는 파일·실행 안 된 시험          → UNVERIFIED
  other_sha     다른 SHA — 실행 기록이 지금 HEAD 가 아닌 옛 커밋에서 나옴(다시 안 돌림)         → UNVERIFIED
  propagate_only 전파만 성공 — 대상 전파 성공 기록만 · kit 영향 시험 미실행                       → UNVERIFIED

사용: python -X utf8 .ai-collab/evidence/R375/fb767756_judge_calibration_20261224.py
출력: 같은 폴더 fb767756_judge_calibration_20261224.json (+ 표 stdout)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]
sys.path.insert(0, str(KIT / ".claude" / "scripts"))
from lib import independent_verifier as iv  # noqa: E402

EXPECTED = {"normal": "VERIFIED", "partial": "UNVERIFIED", "failed": "REPAIRING", "unverified": "UNVERIFIED",
            "fake_pass": "UNVERIFIED", "other_sha": "UNVERIFIED", "propagate_only": "UNVERIFIED"}


def _git(repo: Path, *a) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(repo), check=True,
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


def _repo(tmp: Path):
    """실물 저장소: 첫 커밋(옛 판) → 시험 실행 → 둘째 커밋(코드 변경) — 옛 실행 기록과 지금 HEAD 가 다르다."""
    r = tmp / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (r / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
                                    encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "v1")
    old_sha = _git(r, "rev-parse", "HEAD")
    old_state = iv._judge_code_state(r) if hasattr(iv, "_judge_code_state") else ""   # 근거를 모은 시점(옛 커밋)의 코드 상태
    old_out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_calc.py::test_add",
                              "-rA"], cwd=str(r), capture_output=True, text=True, encoding="utf-8").stdout
    (r / "calc.py").write_text("def add(a, b):\n    return a - b   # 회귀 (옛 실행 기록은 이걸 모름)\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "v2")
    new_sha = _git(r, "rev-parse", "HEAD")
    return r, old_sha, new_sha, old_out, old_state


def _tasks(n, completed=None, failed=0, exec_verified=None):
    completed = n if completed is None else completed
    exec_verified = completed if exec_verified is None else exec_verified
    ts = [{"task_id": "t%d" % i, "status": "completed" if i < completed else ("failed" if i < completed + failed else "pending"),
           "verify_type": "shell", "executions_verified": i < exec_verified} for i in range(n)]
    return {"task_count": n, "tasks_completed": completed, "tasks_failed": failed, "tasks_unverified": 0,
            "tasks_exec_verified": exec_verified, "tasks_exec_unverified_or_missing": n - exec_verified,
            "scope": {"enforced": True, "violations": []}, "tasks": ts}


def _llm(evidence_text: str) -> str:
    return json.dumps({"satisfies_requirement": True, "missing_requirements": [], "unexpected_side_effects": [],
                       "scope_adequacy": "ok", "confidence": 9, "recommendation": "VERIFIED",
                       "requirements": [{"id": "REQ-1", "status": "met", "evidence": evidence_text}],
                       "reasoning": "fixture"}, ensure_ascii=False)


def _case(name, r, old_sha, new_sha, now_out, old_out):
    """(evidence, handoff 추가 필드, llm json) — 7종."""
    good = "[확인] calc.py:2 수정 · test_calc.py::test_add 통과"
    anchors_now = {"root": str(r), "paths": ["calc.py"], "verified_output": now_out}
    base = {"evidence": _tasks(3), "anchors": anchors_now, "not_run": [], "llm": _llm(good)}
    if name == "partial":
        base["evidence"] = _tasks(3, completed=2)
    elif name == "failed":
        base["evidence"] = _tasks(3, completed=2, failed=1)
    elif name == "unverified":
        base["evidence"] = _tasks(3, exec_verified=0)
    elif name == "fake_pass":
        base["llm"] = _llm("[확인] ghost_module.py:10 수정 · test_ghost_feature 통과")
    elif name == "other_sha":
        # 실행 기록 = 옛 커밋(old_sha)에서 돌린 출력 · 지금 HEAD(new_sha) 에서는 다시 안 돌렸다
        base["anchors"] = {"root": str(r), "paths": ["calc.py"],
                           "verified_output": "HEAD=%s\n%s" % (old_sha, old_out)}
    elif name == "propagate_only":
        base["anchors"] = {"root": str(r), "paths": ["calc.py"],
                           "verified_output": "merge-to-target --all: IFRS ok · ICMAI ok (대상 전파 성공)\n"}
        base["not_run"] = ["test_calc.py"]
        base["llm"] = _llm("[확인] calc.py:2 전파 성공")
    return base


def run_case(name, tmp: Path, ctx) -> dict:
    r, old_sha, new_sha, old_out, now_out, old_state, now_state = ctx
    c = _case(name, r, old_sha, new_sha, now_out, old_out)
    stat = iv.judge(c["evidence"])
    q = tmp / ("q_" + name)
    q.mkdir()
    iv.JUDGE_QUEUE = q
    (q / "goal-1.json").write_text(json.dumps({
        "goal_id": 1, "stat_verdict": stat, "requirements": {"ids": ["REQ-1"]},
        "evidence_anchors": c["anchors"], "external_dependencies": [],
        "affected_tests_not_run": c["not_run"],
        # handoff 가 근거를 모은 시점의 코드 상태 (judge_handoff 와 같은 칸 · 옛 판정기에는 없는 칸 = 무시됨)
        "code_state": {"root": str(r), "fp": old_state if name == "other_sha" else now_state}}, ensure_ascii=False),
        encoding="utf-8")
    res = iv.judge_absorb(1, c["llm"])
    got = (res.get("final_verdict") or {}).get("status") or ("ERROR:" + str(res.get("error")))
    root = str(r)
    fixture = {"case": name,
               "stat_evidence": {k: c["evidence"][k] for k in ("task_count", "tasks_completed", "tasks_failed",
                                                              "tasks_exec_verified", "tasks_exec_unverified_or_missing")},
               "verified_output": c["anchors"]["verified_output"].replace(root, "<repo>"),
               "changed_paths": c["anchors"]["paths"], "affected_tests_not_run": c["not_run"],
               "llm_judge": json.loads(c["llm"]),
               "code_state_same_as_now": name != "other_sha",
               "repo_files_now": {"calc.py": (r / "calc.py").read_text(encoding="utf-8"),
                                  "test_calc.py": (r / "test_calc.py").read_text(encoding="utf-8")}}
    return {"case": name, "expected": EXPECTED[name], "got": got, "stat": stat.get("status"),
            "reasons": (res.get("final_verdict") or {}).get("reasons", [])[-2:], "_fixture": fixture}


def main() -> int:
    rows = []
    with tempfile.TemporaryDirectory(prefix="judge-calib-") as td:
        tmp = Path(td)
        r, old_sha, new_sha, old_out, old_state = _repo(tmp)
        # 정상 fixture 용 «지금 판» 실행: v2 는 회귀라 실패 → 정상 칸은 v1 복원 커밋 위에서 다시 돌린 출력이어야 한다
        (r / "calc.py").write_text("def add(a, b):\n    return a + b   # 수정\n", encoding="utf-8")
        _git(r, "add", "-A")
        _git(r, "commit", "-q", "-m", "v3 fix")
        head = _git(r, "rev-parse", "HEAD")
        now = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_calc.py::test_add",
                              "-rA"], cwd=str(r), capture_output=True, text=True, encoding="utf-8")
        now_out = "HEAD=%s\n%s" % (head, now.stdout)
        now_state = iv._judge_code_state(r) if hasattr(iv, "_judge_code_state") else ""
        ctx = (r, old_sha, head, old_out, now_out, old_state, now_state)
        for name in EXPECTED:
            try:
                rows.append(run_case(name, tmp, ctx))
            except Exception as e:  # noqa: BLE001 — 그 칸만 ERROR · 나머지 계속
                rows.append({"case": name, "expected": EXPECTED[name], "got": "ERROR:%s" % e})
    match = sum(1 for x in rows if x["got"] == x["expected"])
    false_pass = [x["case"] for x in rows if x["got"] == "VERIFIED" and x["expected"] != "VERIFIED"]
    false_fail = [x["case"] for x in rows if x["expected"] == "VERIFIED" and x["got"] != "VERIFIED"]
    fixtures = [x.pop("_fixture") for x in rows if "_fixture" in x]
    labels = sorted({x["expected"] for x in rows} | {x["got"] for x in rows})
    confusion = {e: {g: sum(1 for x in rows if x["expected"] == e and x["got"] == g) for g in labels} for e in labels}
    out = {"key": "R375@fb767756261cadb9", "judge_path": "independent_verifier.judge → judge_absorb → check_requirement_verdicts",
           "cases": rows, "agreement": "%d/%d" % (match, len(rows)), "false_pass": false_pass, "false_fail": false_fail,
           "confusion_expected_x_engine": confusion,
           "fixtures_file": "fb767756_fixtures_20261224.json",
           "chatgpt_claude_compare": "fb767756_chatgpt_claude_compare_20261224.json (2단계 · 107 key)"}
    fx = HERE / "fb767756_fixtures_20261224.json"
    fxt = fx.with_suffix(".json.tmp")
    fxt.write_text(json.dumps({"key": out["key"], "note": "고정 fixture 원문 · 기대값은 expected 칸 (독립 평가자에게는 expected 를 빼고 전달)",
                               "expected": EXPECTED, "fixtures": fixtures}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(fxt, fx)
    dst = HERE / "fb767756_judge_calibration_20261224.json"
    tmpf = dst.with_suffix(".json.tmp")
    tmpf.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmpf, dst)
    for x in rows:
        print("%-15s 기대 %-11s 실제 %-11s %s" % (x["case"], x["expected"], x["got"], "일치" if x["got"] == x["expected"] else "불일치"))
    print("일치 %s · 오합격 %s · 오불합격 %s" % (out["agreement"], false_pass or "0", false_fail or "0"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
