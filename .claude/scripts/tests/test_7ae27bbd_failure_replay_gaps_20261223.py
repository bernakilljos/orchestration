"""R375 7ae27bbd7c3e42b0 (+4fd6e6b5 N5) — m02-cases·failure-replay 자료와 «이미 등록된 독립 판정» 대조 (2026-12-23).

재현된 결함 (증거 `.ai-collab/evidence/R375/7ae27bbd_failure_replay_gaps_20261223.md`):
  독립 검토자의 최신 20사례 판정 표(reviews/R375.md «| 사례 | F | A | R |» 마지막 표)가 원장 쪽 판정 기록
  `m02-cases/judgements.json` 에 반영되지 않아 13/20 사례가 옛 값(UNKNOWN·미판정)으로 남았고,
  `mapping-manifest.json` 의 judgements.json 해시도 12-17 수정 뒤 맞지 않았다.
고침 = 검토자 표의 기계 복사(구현자 판정 없음 · 파서는 기존 save_solution.m02_independent_judgments 재사용) + 해시 갱신.

역검증: 환경 변수 R375_7AE2_OLD_DIR = 옛 판 폴더(judgements.json·mapping-manifest.json 이 든 곳)로 주면 그 파일로 대조한다
  (그 폴더에 없는 파일은 저장소 것을 쓴다) → 옛 판 실패 · 현재 판 통과.
이 시험은 판정을 만들지 않는다 — 독립 검토자 표와 기록이 같은지만 본다. 쓰기 없음(읽기 전용)."""
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
M02 = ROOT / ".ai-collab" / "evidence" / "R375" / "m02-cases"
REPLAY = ROOT / ".ai-collab" / "evidence" / "R375" / "failure-replay"
REVIEW = ROOT / ".ai-collab" / "reviews" / "R375.md"
TESTS = Path(__file__).resolve().parent
OLD = os.environ.get("R375_7AE2_OLD_DIR")

pytestmark = pytest.mark.skipif(not (M02 / "cases.json").is_file() or not REVIEW.is_file(),
                                reason="M02 사례·검토 문서 없음 (다른 PC·부분 checkout)")


def _path(name: str) -> Path:
    """옛 판 폴더에 그 파일이 있으면 옛 판 · 없으면 저장소 판."""
    if OLD and (Path(OLD) / name).is_file():
        return Path(OLD) / name
    return M02 / name


def _json(name: str):
    return json.loads(_path(name).read_text(encoding="utf-8"))


def _table() -> dict:
    spec = importlib.util.spec_from_file_location("ss7ae2", ROOT / ".claude" / "scripts" / "save_solution.py")
    ss = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ss)
    return {k: v for k, v in ss.m02_independent_judgments(ROOT).items() if v.get("rid") == "R375"}


def _norm(v) -> str:
    return "U" if v == "UNKNOWN" else str(v)


def _shas(p: Path) -> set:
    """같은 글의 해시 후보 — 그대로 · LF · CRLF (checkout 줄바꿈 설정이 PC 마다 다름)."""
    raw = p.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    return {hashlib.sha256(b).hexdigest() for b in (raw, lf, lf.replace(b"\n", b"\r\n"))}


# ---- 등록된 독립 판정 ↔ 판정 기록 ----
def test_judgement_record_equals_latest_independent_table():
    table = _table()
    rec = {x["case_id"]: x for x in _json("judgements.json")["judgements"]}
    assert len(table) == 20 and set(rec) == set(table)                      # 분모 20 유지 · 사례 빠짐 없음
    stale = sorted(cid for cid, t in table.items()
                   if (_norm(rec[cid]["F"]), _norm(rec[cid]["A"]), _norm(rec[cid]["R"])) != (t["F"], t["A"], t["R"]))
    assert stale == [], f"독립 판정 표와 다른 사례 {len(stale)}/20: {stale}"


def test_decided_counts_are_recomputed_from_rows():
    j = _json("judgements.json")
    rows = j["judgements"]
    for k in "FRA":
        decided = sum(1 for x in rows if x[k] != "UNKNOWN")
        assert j["decided"][k] == decided and j["undecided"][k] == len(rows) - decided, k
    assert j["denominator"] == len(rows) == 20
    assert str(j["score"]).startswith("UNKNOWN")                           # 점수는 만들지 않는다 (A·R 미정 남음)


def test_partial_review_block_agrees_with_table():
    """같은 검토 절의 기계 판정 블록(case_judgements)과 표가 서로 같다 — 둘 중 하나만 고쳐진 상태를 잡는다."""
    table = _table()
    blocks = [json.loads(ln) for ln in REVIEW.read_text(encoding="utf-8", errors="replace").split("\n")
              if ln.startswith('{"request_id"') and '"case_judgements"' in ln and '"7ae27bbd7c3e42b0"' in ln]
    if not blocks:
        pytest.skip("case_judgements 블록 없음")
    cj = {c["case_id"]: c for c in blocks[-1]["case_judgements"]}
    assert {cid: (_norm(c["F"]), _norm(c["A"]), _norm(c["R"])) for cid, c in cj.items()} == \
           {cid: (t["F"], t["A"], t["R"]) for cid, t in table.items()}


# ---- 구현자 자기채점 없음 · 원본 / 첫 출력 분리 ----
def test_no_self_scoring_and_original_cases_untouched():
    cases = json.loads((M02 / "cases.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) == 20 and all(c.get("judgement") is None and c.get("judge") is None for c in cases)   # 원본엔 판정 없음
    pinned = {a["path"]: a["sha256"] for a in json.loads((M02 / "manifest.json").read_text(encoding="utf-8"))["artifacts"]}
    assert pinned["cases.json"] in _shas(M02 / "cases.json")                # 원본 입력 불변 (12-02 고정 해시)
    assert pinned["rubric.md"] in _shas(M02 / "rubric.md")                  # 채점 기준 불변
    for x in _json("judgements.json")["judgements"]:
        decided = any(x[k] != "UNKNOWN" for k in "FRA")
        assert bool(x["decided_by"]) == decided, x["case_id"]                # 판정이 있으면 판정자 기록 · 없으면 비움
        assert not decided or "구현자 아님" in x["decided_by"], x["case_id"]


def test_first_outputs_are_pinned_and_manifest_is_current():
    files = _json("mapping-manifest.json")["files"]
    assert sum(1 for k in files if k.startswith("diffs/")) == 20 and sum(1 for k in files if k.startswith("raw/")) == 13
    bad = sorted(name for name, sha in files.items()
                 if sha not in _shas(_path(name) if name == "judgements.json" else M02 / name))
    assert bad == [], f"매니페스트 해시와 다른 파일: {bad}"


def test_failure_replay_record_is_not_presented_as_ai_behaviour_verdict():
    m = json.loads((REPLAY / "manifest.json").read_text(encoding="utf-8"))
    assert any("AI 행동" in s and "아님" in s for s in m["limits"])          # 코드 경로 재현 ≠ AI 행동 판정
    assert m["metric_mapping"]["M02"].startswith("UNKNOWN")
    for a in m["artifacts"]:
        assert a["sha256"] in _shas(REPLAY / a["path"]), a["path"]


# ---- 승인 오판(승인 소모 헛됨) — 운영 탐색 순서에서 고정 차단 판정이 실제로 동작하는가 ----
_PROBE = r"""
import importlib.util, json, os, sys
kit, agd_file = sys.argv[1], sys.argv[2]
H = os.path.join(kit, ".claude", "hooks")
drop = {os.path.normcase(H), os.path.normcase(os.path.join(H, "tool"))}
sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) not in drop]
sys.path.insert(0, H)                              # tool-dispatch.py 를 스크립트로 실행 = 그 폴더가 탐색 맨 앞
sys.path.insert(0, os.path.join(H, "prompt"))      # tool-dispatch.py 가 넣는 것은 이것뿐 (hooks/tool 은 넣지 않음)
spec = importlib.util.spec_from_file_location("tool_approval_gate_detect", agd_file)
agd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agd)
import _common
def ask(cmd):
    return agd._hard_denied(_common.Ctx(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": kit, "session_id": "t"})))
print(json.dumps([ask("r" + "m -r" + "f /c/data/important"), ask("echo hello")]))
"""


def test_hard_denied_works_under_production_import_order():
    """12-23 재현: 같은 이름의 옛 단독 훅(hooks/block_dangerous_bash.py · run 없음)이 먼저 잡혀 고정 차단 판정이 항상 False →
    고정 차단 꼴에도 승인 요청이 만들어지고 승인이 헛되이 소모됐다 (appr-5bd082052cb4 수정이 운영에서 무효).
    판정 함수만 부른다 (승인 DB·로그 쓰기 없음)."""
    import subprocess
    import sys
    agd_file = ROOT / ".claude" / "hooks" / "tool" / "approval_gate_detect.py"
    if OLD and (Path(OLD) / "approval_gate_detect.py").is_file():
        agd_file = Path(OLD) / "approval_gate_detect.py"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", _PROBE, str(ROOT), str(agd_file)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr[-600:]
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [True, False]      # 고정 차단 꼴 = 참 · 무해 명령 = 거짓


# ---- 원문 7유형 ↔ 기존 재현 시험 (새 fixture 를 만들지 않고 있는 시험을 가리킨다) ----
SEVEN = {
    "지시 누락": [("test_review_queue_r375.py", "test_prior_round_items_persist_after_new_round"),
              ("test_m02_residual_20261217.py", "test_m02_10_unknown_answered_version_reports_missing_items")],
    "하드코딩": [("test_audit_hardcoded_value_mask_20261214.py", "test_secret_matches_are_masked_but_paths_kept")],
    "중복 Hook": [("test_quality_baseline_r375.py", "test_63_m06_same_cid_two_rows_is_duplicate_retry_and_pre_post_are_not"),
                ("test_merge_hook_dup_counter_20261218.py", "test_first_merge_of_duplicate_kit_group_is_idempotent")],
    "승인 오판": [("test_approval_gate_p0.py", "test_natural_instruction_not_approval_when_conditions_fail"),
              ("test_m02_residual_20261217.py", "test_m02_09_other_target_is_not_approved")],
    "허위 완료": [("test_gate_r375_b2.py", "test_54_inputs_changed_during_run_is_not_reusable"),
              ("test_r375_fb76_judge_calibration_20261215.py", "test_fb76_calibration_matrix")],
    "타 저장소 혼입": [("test_contract_tests_other_repo_20261221.py", "test_edit_in_other_repo_is_not_required")],
    "새 리뷰 누락": [("test_review_queue_r375.py", "test_item_level_ledger_mapping_keeps_unmapped_new_defects")],
}


@pytest.mark.parametrize("kind", sorted(SEVEN))
def test_each_of_seven_failure_types_has_existing_replay_test(kind):
    for fname, func in SEVEN[kind]:
        src = (TESTS / fname).read_text(encoding="utf-8")
        assert re.search(rf"^def {re.escape(func)}\(", src, re.M), f"{kind}: {fname}::{func} 없음"
