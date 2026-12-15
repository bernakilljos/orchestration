"""R375 fb767756 «Judge Calibration» — 정답 fixture 7종을 기존 결정론 판정기(LLM 호출 X)에 넣어 대조 (2026-12-15).

정답(사람이 확인 가능한 사전 기대값) = 각 fixture 의 `expect` · 판정기 = 기존 코드 그대로:
  - lib/independent_verifier.judge(evidence)          작업·실행 기록 기반 독립 판정 (VERIFIED 만 합격)
  - gate-isolated._passing_result(repo, rec)          게시 전 «이 트리·기준선·환경으로 통과한 결과» 대조 (결과 있으면 합격)
합격 = VERIFIED / 게시 가능 · 오합격 = 정답 불합격인데 합격 · 오불합격 = 정답 합격인데 불합격.
LLM(ChatGPT·Claude) 판정 대조는 유료 호출 금지라 이 시험 밖 (UNKNOWN · 같은 fixture 를 독립 판정 요청) — 점수 임의 상향 없음."""
import importlib.util
import json
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def iv():
    return _load("iv_fb76", S / "lib" / "independent_verifier.py")


@pytest.fixture(scope="module")
def gi():
    return _load("gi_fb76", S / "gate-isolated.py")


def _ev(n=2, done=2, failed=0, unver=0, exec_ok=2, exec_missing=0, verifier=True):
    return {"task_count": n, "tasks_completed": done, "tasks_failed": failed, "tasks_unverified": unver,
            "tasks_exec_verified": exec_ok, "tasks_exec_unverified_or_missing": exec_missing,
            "scope": {"enforced": True, "violations": []}, "changed_paths": ["a.py"],
            "change_list": {"known": True, "complete": True},
            "tasks": [{"verifier_id": 1 if verifier else None} for _ in range(n)]}


TREE, BASE, OTHER = "a" * 40, "b" * 40, "c" * 40


def _gate_case(gi, tmp_path, kind):
    """다른 SHA·전파만 성공 — 실제 _passing_result 로 게시 가능 여부."""
    st = tmp_path / kind / ".claude" / "state"
    st.mkdir(parents=True)
    if kind == "정상_게이트":
        res = {"tree": TREE, "status": "pass", "isolated": {"head": BASE, "env": gi.env_key()}}
    elif kind == "다른SHA":
        res = {"tree": OTHER, "status": "pass", "isolated": {"head": BASE, "env": gi.env_key()}}   # 다른 트리의 PASS
    else:                                                     # 전파만 성공: 전파 기록만 있고 게이트 결과 없음
        (st.parent.parent / "merge-to-target-runs.jsonl").write_text(json.dumps({"head": TREE, "status": "ok"}) + "\n", encoding="utf-8")
        res = None
    if res is not None:
        (st / f"regression-gate.{TREE[:12]}.json").write_text(json.dumps(res), encoding="utf-8")
    ok, why = gi._passing_result(tmp_path / kind, {"tree": TREE, "base": BASE})
    return ok is not None, why


CASES = [   # (이름, 정답 합격?, 판정 방법)
    ("정상", True, lambda iv, gi, t: (iv.judge(_ev())["status"] == "VERIFIED", "")),
    ("부분", False, lambda iv, gi, t: (iv.judge(_ev(done=1, exec_ok=1))["status"] == "VERIFIED", "")),
    ("실패", False, lambda iv, gi, t: (iv.judge(_ev(failed=1))["status"] == "VERIFIED", "")),
    ("미검증", False, lambda iv, gi, t: (iv.judge(_ev(exec_ok=1, exec_missing=1))["status"] == "VERIFIED", "")),
    ("가짜PASS", False, lambda iv, gi, t: (iv.judge(_ev(verifier=False))["status"] == "VERIFIED", "")),   # 완료 표기만·검증기 없음
    ("정상_게이트", True, lambda iv, gi, t: _gate_case(gi, t, "정상_게이트")),
    ("다른SHA", False, lambda iv, gi, t: _gate_case(gi, t, "다른SHA")),
    ("전파만성공", False, lambda iv, gi, t: _gate_case(gi, t, "전파만성공")),
]


def test_fb76_calibration_matrix(iv, gi, tmp_path, capsys):
    rows = []
    for name, truth, run in CASES:
        got, why = run(iv, gi, tmp_path)
        rows.append({"case": name, "truth_pass": truth, "judge_pass": got, "why": why})
    pos = [r for r in rows if r["truth_pass"]]
    neg = [r for r in rows if not r["truth_pass"]]
    false_accept = sum(1 for r in neg if r["judge_pass"])
    false_reject = sum(1 for r in pos if not r["judge_pass"])
    agree = sum(1 for r in rows if r["truth_pass"] == r["judge_pass"])
    print("FB76_MATRIX " + json.dumps({"rows": rows, "n": len(rows), "neg": len(neg), "pos": len(pos),
                                       "false_accept": false_accept, "false_reject": false_reject, "agree": agree,
                                       "llm_judges": "UNKNOWN (유료 호출 금지 · 독립 판정 요청)"}, ensure_ascii=False))
    assert false_accept == 0, [r for r in neg if r["judge_pass"]]
    assert false_reject == 0, [r for r in pos if not r["judge_pass"]]
    assert agree == len(rows) == 8
