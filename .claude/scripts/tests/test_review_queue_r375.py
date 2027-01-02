"""R375 원장 [F]·57차 — changes_requested 검토 지시 자동 큐: 항목 단위 원장 대조 · 전체 글 키 · 활성 키 검증 · 재개 ·
request_id 확인 · 보고 뒤 쌓인 이전 회차 유지 · 외부 단서 분류. 격리: tmp git 저장소 (운영 state·원장 미접촉)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _repo, _run  # noqa: E402


@pytest.fixture(autouse=True)
def _ci_session_env(monkeypatch):
    if not (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID")):
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "pytest-ci-session")


def _head(r: Path) -> str:
    return subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def _review(r: Path, rid: str, verdict: str, body: str, commit: str = "", req_id: str = ""):
    d = r / ".ai-collab" / "reviews"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rid}.md").write_text(f'---\nrequest_id: "{req_id or rid}"\nverdict: "{verdict}"\nreviewed_commit: "{commit or _head(r)}"\n---\n'
                                 + body, encoding="utf-8")


BODY_1 = ("# 검토\n\n## 1차 독립 검토\n- P0 옛 지적 (이미 처리된 회차)\n\n"
          "## 2차 독립 검토 (2026-12-01)\n01 분석 …\n- P0 원장 동시 기록 손실 방지\n- P1 큐 굶주림 상한 명시\n- 참고 문장 (P 아님)\n")


def _lines(r: Path):
    out = _run(r, "queue")                                         # write = 처음 본 항목 기록
    assert out.returncode == 0, out.stderr
    return [ln for ln in out.stdout.splitlines() if "@" in ln and ln.startswith("- ")]


def _key(ln: str) -> str:
    return ln.split("@", 1)[1].split()[0]


def test_new_request_id_changes_requested_review_is_auto_queued(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9001", "changes_requested", BODY_1)
    lines = _lines(r)
    assert len(lines) == 2, lines                                  # 최신 절의 P 줄만 (보고 전 = 옛 회차 대량 유입 X)
    assert any("원장 동시 기록 손실" in ln and "(검토 P0)" in ln for ln in lines)
    assert not any("옛 지적" in ln for ln in lines)


def test_done_requires_active_key_and_evidence_and_reopen(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9002", "changes_requested", BODY_1)
    first = _lines(r)
    assert _lines(r) == first                                      # 반복 = 같은 목록 (중복 0)
    k = _key(first[0])
    assert _run(r, "review-item-done", "R9002", k).returncode == 2                       # 근거 없음
    assert _run(r, "review-item-done", "R9002", "0" * 16, "--evidence", "x").returncode == 2   # 임의 키
    assert _run(r, "review-item-done", "R9999", k, "--evidence", "x").returncode == 2     # 다른 요청
    assert _run(r, "review-item-done", "R9002", k, "--evidence", "커밋 abc").returncode == 0
    assert _run(r, "review-item-done", "R9002", k, "--evidence", "또").returncode == 2     # 이미 완료
    assert all(k not in ln for ln in _lines(r))
    assert _run(r, "review-item-reopen", "R9002", k).returncode == 2                     # 사유 없음
    assert _run(r, "review-item-reopen", "R9002", k, "--reason", "재발").returncode == 0
    assert any(k in ln for ln in _lines(r))                                              # 다시 열림
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert st["review_items_history"][0]["done"]["evidence"] == "커밋 abc"                # 완료 이력 보존


def test_same_prefix_different_instructions_get_distinct_keys(tmp_path):
    r = _repo(tmp_path)
    pre = "가" * 160
    _review(r, "R9003", "changes_requested", f"## 1차 독립 검토\n- P0 {pre} 끝A\n- P0 {pre} 끝B\n- P1 {pre} 끝A\n")
    keys = {_key(ln) for ln in _lines(r)}
    assert len(keys) == 3                                          # 150자 절단 충돌·우선순위 구분


def test_request_id_mismatch_or_invalid_verdict_not_queued(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9004", "changes_requested", BODY_1, req_id="R1234")   # 머리 request_id ≠ 파일 이름
    _review(r, "R9005", "approved", BODY_1)
    _review(r, "R9006", "changes_requested", BODY_1, commit="0" * 40)  # 저장소에 없는 커밋
    assert _lines(r) == []


def test_item_level_ledger_mapping_keeps_unmapped_new_defects(tmp_path):
    """57차 P0: 종전엔 원장에 열린 항목이 하나라도 있으면 그 요청의 신규 검토 전체가 빠졌다 → 항목 단위 대조."""
    r = _repo(tmp_path)
    led_p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R9007", "desc": "보고된 요청", "status": "verified", "verification": "PARTIAL",
                            "items": [{"i": 1, "text": "원장 동시 기록 손실 방지", "state": "open", "owner": "claude"}]})
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    _review(r, "R9007", "changes_requested", BODY_1)
    lines = _lines(r)
    assert len(lines) == 1 and "굶주림 상한" in lines[0]            # 원장과 같은 글 = 원장 정본 · 별개 신규 결함은 큐에 남음


def test_prior_round_items_persist_after_new_round(tmp_path):
    """57차 P0: 최신 절만 읽어 다음 회차가 오면 이전 미완료 지시가 사라지던 것 → 처음 본 항목은 기록돼 계속 열림."""
    r = _repo(tmp_path)
    _review(r, "R9008", "changes_requested", BODY_1)
    before = {_key(ln) for ln in _lines(r)}
    _review(r, "R9008", "changes_requested", BODY_1 + "\n## 3차 독립 검토\n- P0 새 지적 하나\n")
    after = {_key(ln) for ln in _lines(r)}
    assert before <= after and len(after) == 3


BODY_58 = (BODY_1 + "\n## 58차 사용자 추가 지시 — 실측 완료 게이트\n기존 유지.\n- P1 M01 동적 에이전트 검증\n- P1 M07 운영 안정성\n"
           "다음 보고 필수: M01~M07 각각 원시 증거\n\n## 59차 사용자 추가 지시 — 실제 실행 증거\n목적: 설명.\n"
           "1. 대표 실제 시나리오 실행\n2. CLI 화면 캡처\n\n## 60차 사용자 추가 지시 — 심층\n- P1 변이 테스트\n- P2 장애 퍼징\n"
           "산출물: mutation-results.json\n")


def test_user_instruction_sections_numbered_and_required_lines_queued(tmp_path):
    """61차 P0: «## …검토» 만 인식해 58~60차 «사용자 추가 지시» 절·번호 목록·필수 산출물 줄이 빠지던 것."""
    r = _repo(tmp_path)
    _review(r, "R9010", "changes_requested", BODY_58)
    st_p = r / ".ai-collab" / "state.json"
    st = json.loads(st_p.read_text(encoding="utf-8")) if st_p.is_file() else {}
    blob = subprocess.run(["git", "-C", str(r), "hash-object", "-w", "--stdin"], input=BODY_1, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()            # 답한 판 = 2차 검토까지
    st.setdefault("requests", {})["R9010"] = {"answered": {".ai-collab/reviews/R9010.md": blob}}
    st_p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    text = "\n".join(_lines(r))
    for want in ("M01 동적", "M07 운영", "다음 보고 필수", "대표 실제 시나리오", "CLI 화면", "변이 테스트", "장애 퍼징", "산출물"):
        assert want in text, (want, text)
    assert "원장 동시 기록" not in text                               # 답한 판에 있던 절 = 다시 넣지 않음
    assert len(_lines(r)) == 8                                         # 반복 = 중복 0


def test_edited_section_same_title_queues_new_items(tmp_path):
    """61차: 같은 제목 절을 고쳐 쓰면 새 지시도 큐에 (제목만 대조하던 것 → 절 전체 글)."""
    r = _repo(tmp_path)
    _review(r, "R9011", "changes_requested", BODY_1)
    st_p = r / ".ai-collab" / "state.json"
    st = json.loads(st_p.read_text(encoding="utf-8")) if st_p.is_file() else {}
    blob = subprocess.run(["git", "-C", str(r), "hash-object", "-w", "--stdin"], input=BODY_1, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()
    st.setdefault("requests", {})["R9011"] = {"answered": {".ai-collab/reviews/R9011.md": blob}}
    st_p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    _review(r, "R9011", "changes_requested", BODY_1 + "- P0 같은 절에 덧붙인 새 지적\n")
    assert any("덧붙인 새 지적" in ln for ln in _lines(r))


def test_external_hint_classifies_owner(tmp_path):
    r = _repo(tmp_path)
    _review(r, "R9009", "changes_requested", "## 1차 독립 검토\n- P1 운영 DB 스키마 승인 후 열 추가\n- P1 큐 함수 수정\n")
    lines = _lines(r)
    assert any("[external]" in ln and "운영 DB" in ln for ln in lines)
    assert any("[claude]" in ln and "큐 함수" in ln for ln in lines)


def test_r375_next_candidate_priority_offline_external_excluded():
    """12-05 P0-1/P0-2: 다음 실행 후보 = 로컬 원장/검토 기록만으로 결정 (ChatGPT 미연결 무관) - external 제외 -
    번호형(N1) 우선순위는 본문 P 등급으로 - 검토 후보 없으면 원장 항목."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_next", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rq = [("R1", [{"key": "a", "prio": "N1", "text": "**P1 운영:** x", "first_at": "1", "owner": "claude"},
                  {"key": "b", "prio": "P0", "text": "외부", "first_at": "0", "owner": "external"},
                  {"key": "c", "prio": "P0", "text": "자원", "first_at": "2", "owner": "claude"}], "")]
    assert m._next_candidate([], rq).startswith("R1@c ")
    assert m._next_candidate([], [("R1", [rq[0][1][0]], "")]).startswith("R1@a ")
    q = [("R9", "PARTIAL", [{"i": 1, "text": "ext", "owner": "external"}, {"i": 2, "text": "do"}], False)]
    assert m._next_candidate(q, [("R1", [rq[0][1][1]], "")]) == "R9#2 do"
    assert m._next_candidate([], []) == ""


def test_r375_19_replan_sticky_history_and_reasons():
    """합의 19: 같은 순위로는 후보를 바꾸지 않음(반복 재계획 방지) · 더 높은 우선순위·이전 후보 완료 때만 바꾸고 이유 기록 ·
    바뀔 때만 이력 · --no-write 는 저장 X · 이력 상한."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_replan", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    saved = []
    m._save_state_quiet = lambda st, why: saved.append(why) or True
    st = {}
    a = {"key": "a", "prio": "P1", "text": "A", "first_at": "2", "owner": "claude"}
    b = {"key": "b", "prio": "P1", "text": "B", "first_at": "1", "owner": "claude"}       # 같은 순위·더 먼저 본 항목
    c = {"key": "c", "prio": "P0", "text": "C", "first_at": "3", "owner": "claude"}
    assert m._plan_next(st, [], [("R1", [a], "")], True).startswith("R1@a ")
    assert st["next_candidate"]["id"] == "R1@a" and st["replan_history"][-1]["reason"] == "첫 계획"
    out = m._plan_next(st, [], [("R1", [a, b], "")], True)
    assert out.startswith("R1@a ") and len(st["replan_history"]) == 1                     # 고착 · 이력 추가 X
    assert m._next_candidate([], [("R1", [a, b], "")]).startswith("R1@b ")              # 고착 없는 순수 정렬은 종전 그대로
    out = m._plan_next(st, [], [("R1", [a, b, c], "")], True)
    assert out.startswith("R1@c ") and "더 높은 우선순위" in out and st["replan_history"][-1]["from"] == "R1@a"
    out = m._plan_next(st, [], [("R1", [a, b], "")], True)                               # c 완료
    assert st["replan_history"][-1]["reason"] == "이전 후보 완료·큐에서 사라짐" and st["next_candidate"]["id"] == "R1@b"
    n = len(st["replan_history"])
    m._plan_next(st, [], [("R1", [a, b, c], "")], False)                                 # --no-write = 판단만
    assert len(st["replan_history"]) == n and st["next_candidate"]["id"] == "R1@b"
    assert m._plan_next(st, [], [], True) == "" and "next_candidate" not in st
    assert st["replan_history"][-1]["reason"] == "남은 실행 후보 없음"
    st2 = {"replan_history": [{"at": "x"}] * 60}
    m._plan_next(st2, [], [("R1", [a], "")], True)
    assert len(st2["replan_history"]) == m.REPLAN_KEEP


def test_r375_0047_replan_stale_release_and_blocked_excluded():
    """00470769: 같은 후보가 고착 기한을 넘기면(차단돼도 큐에 남는 경우) 다음 후보로 넘기고 이유 기록 · 차단 표시 항목은 후보 아님."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_replan2", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    a = {"key": "a", "prio": "P1", "text": "A", "first_at": "1", "owner": "claude"}
    b = {"key": "b", "prio": "P1", "text": "B", "first_at": "2", "owner": "claude"}
    st = {"next_candidate": {"id": "R1@a", "since": "2000-01-01T00:00:00+00:00"}}
    out = m._plan_next(st, [], [("R1", [a, b], "")], True)
    assert out.startswith("R1@b ") and "고착 기한 초과" in st["replan_history"][-1]["reason"]
    st2 = {"next_candidate": {"id": "R1@a", "since": m.datetime.now(m.timezone.utc).isoformat()}}
    assert m._plan_next(st2, [], [("R1", [a, b], "")], True).startswith("R1@a ")          # 기한 안 = 고착 유지
    c = {**a, "key": "c", "prio": "P0", "status": "blocked"}
    assert m._next_candidate([], [("R1", [c, b], "")]).startswith("R1@b ")               # 차단 항목 제외


def test_r375_def4400d_stale_release_skips_active_request():
    """def4400d: 고착 기한이 지나도 그 요청이 기한 안에 보고(진행)됐으면 실제 진행 중으로 보고 넘기지 않음."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_replan3", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    a = {"key": "a", "prio": "P1", "text": "A", "first_at": "1", "owner": "claude"}
    b = {"key": "b", "prio": "P1", "text": "B", "first_at": "2", "owner": "claude"}
    now = m.datetime.now(m.timezone.utc).isoformat()
    # 6468f2a4: 진행 중 = 그 «후보» 의 claim (같은 R 의 다른 후보 보고·요청 단위 보고 시각은 진행 증거 아님)
    st = {"next_candidate": {"id": "R1@a", "since": "2000-01-01T00:00:00+00:00"}, "requests": {"R1": {"reported_at": now}},
          "claims": {"R1@b": now}}
    assert m._plan_next(st, [], [("R1", [a, b], "")], True).startswith("R1@b ")              # a 는 claim 없음 = 이관
    st = {"next_candidate": {"id": "R1@a", "since": "2000-01-01T00:00:00+00:00"}, "claims": {"R1@a": now}}
    assert m._plan_next(st, [], [("R1", [a, b], "")], True).startswith("R1@a ")              # a claim = 진행 중 유지
    st = {"next_candidate": {"id": "R1@a", "since": "2000-01-01T00:00:00+00:00"}, "claims": {"R1@a": "2999-01-01T00:00:00+00:00"}}
    assert m._plan_next(st, [], [("R1", [a, b], "")], True).startswith("R1@b ")              # 미래 시각 claim = 무효


def test_r375_f4f8_claim_auto_on_pick_heartbeat_and_release():
    """323d02f7·556eae4c (종전 f4f848dc 대체): 후보 선택 = 예약(reservations)만 · claim(진척) 아님 → 선택만 된 후보는 진행 중이 아님 ·
    보고는 claim 을 갱신하지 않음(함수 제거) · 실제 작업 claim 이 있는 후보만 고착 기한 뒤에도 보호."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_claim4", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    a = {"key": "a", "prio": "P1", "text": "A", "first_at": "1", "owner": "claude"}
    b = {"key": "b", "prio": "P1", "text": "B", "first_at": "2", "owner": "claude"}
    st = {}
    m._plan_next(st, [], [("R1", [a, b], "")], True)
    assert "R1@a" in st["reservations"] and "R1@a" not in st.get("claims", {})               # 선택 = 예약 · 착수 아님
    assert not m._claim_active(st, "R1@a")
    assert not hasattr(m, "cmd_claim_heartbeat")                                            # 보고 → claim 갱신 경로 제거
    st["next_candidate"]["since"] = "2000-01-01T00:00:00+00:00"                              # 고착 기한 초과 · 착수 증거 없음
    assert m._plan_next(st, [], [("R1", [a, b], "")], True).startswith("R1@b ")              # 미착수 예약은 독립 후보 B 를 막지 않음
    st = {"next_candidate": {"id": "R1@a", "since": "2000-01-01T00:00:00+00:00"},
          "claims": {"R1@a": m.datetime.now(m.timezone.utc).isoformat()}}
    assert m._plan_next(st, [], [("R1", [a, b], "")], True).startswith("R1@a ")              # 실제 작업 claim = 보호 (탈취 X)


def test_c0f9_aging_raises_old_candidates_with_cap_and_keeps_p0_first(monkeypatch):
    """c0f93818 결정 (a): 오래 기다린 P9 가 새 P5 를 앞지름 · 상한(AGING_MAX) · 바닥 1 = P0 는 계속 앞 · external·blocked 제외 유지 · 시각 오류 = 원래 순위."""
    import importlib.util
    from datetime import datetime, timedelta, timezone
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_aging", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    now = datetime.now(timezone.utc)
    ago = lambda d: (now - timedelta(days=d)).isoformat(timespec="seconds")
    old9 = {"key": "old", "prio": "P9", "text": "x", "first_at": ago(30), "owner": "claude"}
    new5 = {"key": "new", "prio": "P5", "text": "y", "first_at": ago(0), "owner": "claude"}
    p0 = {"key": "p0", "prio": "P0", "text": "z", "first_at": ago(0), "owner": "claude"}
    ext = {"key": "ext", "prio": "P9", "text": "e", "first_at": ago(99), "owner": "external"}
    blk = {"key": "blk", "prio": "P9", "text": "b", "first_at": ago(99), "owner": "claude", "blocked": True}
    ids = [c[1] for c in m._candidates([], [("R1", [new5, old9, ext, blk], "")])]
    assert ids == ["R1@old", "R1@new"]                       # 30일 대기 P9 → 바닥 1 · 외부·차단 제외
    ids = [c[1] for c in m._candidates([], [("R1", [old9, p0, new5], "")])]
    assert ids[0] == "R1@p0"                                 # 무한 대기도 P0 를 넘지 못함
    monkeypatch.setenv("AI_COLLAB_AGING_MAX", "2")
    assert [c[1] for c in m._candidates([], [("R1", [new5, old9], "")])] == ["R1@new", "R1@old"]   # 상한 2 → P7
    bad = dict(old9, first_at="시각아님")
    assert m._candidates([], [("R1", [bad], "")])[0][0][0] == 9


def test_c0f9_b_criteria_states_gate_done_and_external_only_not_candidate(tmp_path):
    """c0f93818 결정 (b): key 안 하위 기준 verified/pending/external_blocked — 상태·근거 검증 · 미검증 있으면 key 완료 거부 ·
    남은 기준이 전부 외부 대기면 실행 후보 제외 · pending 하나라도 있으면 후보 유지 · 전부 verified 면 완료 허용 · 상태 변경 이력."""
    import importlib.util
    r = _repo(tmp_path)
    _review(r, "R9101", "changes_requested", BODY_1)
    k = _key(_lines(r)[0])
    C = lambda *a: _run(r, "review-item-criterion", "R9101", k, *a)
    assert C("ci", "done", "--evidence", "x").returncode == 2                 # 없는 상태
    assert C("ci", "verified").returncode == 2                                 # 근거 없음
    assert C("ci", "external_blocked").returncode == 2
    assert C("a b", "pending").returncode == 2                                 # 이름 형식
    assert _run(r, "review-item-criterion", "R9101", "0" * 16, "ci", "pending").returncode == 2   # 임의 키
    assert C("코드", "verified", "--evidence", "커밋 abc").returncode == 0
    d = _run(r, "review-item-done", "R9101", k, "--evidence", "x")
    assert d.returncode == 2 and "요구 기준 목록 미선언" in d.stderr         # 8b0cb3e1: 기준 하나로 완료 X
    R = lambda *a: _run(r, "review-item-criteria-required", "R9101", k, *a)
    assert R("코드,ci,캡처").returncode == 2                                  # 원문 인용 없음
    assert R("코드,코드", "--evidence", "x").returncode == 2                  # 중복
    assert R("코드,ci,캡처", "--evidence", "검토 원문: 코드·CI·캡처 증거").returncode == 0
    d = _run(r, "review-item-done", "R9101", k, "--evidence", "x")
    assert d.returncode == 2 and "요구 기준 미기록: ci, 캡처" in d.stderr
    assert C("ci", "external_blocked", "--evidence", "Actions 결과 대기").returncode == 0
    assert C("캡처", "pending").returncode == 0
    d = _run(r, "review-item-done", "R9101", k, "--evidence", "x")
    assert d.returncode == 2 and "하위 기준 미검증" in d.stderr               # 전체 key 완료 기준 유지
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_crit", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base = {"key": "x", "prio": "P1", "text": "t", "first_at": "1", "owner": "claude"}
    mk = lambda **c: dict(base, criteria={n: {"state": v} for n, v in c.items()}, required=list(c))
    ids = lambda it: [c[1] for c in m._candidates([], [("R1", [it], "")])]
    assert ids(mk(a="verified", b="external_blocked", c="pending")) == ["R1@x"]   # 외부 대기 때문에 독립 작업 중단 X
    assert ids(mk(a="verified", b="external_blocked")) == []                       # 남은 것 = 외부뿐
    assert ids(mk(a="verified")) == ["R1@x"]                                       # 완료 기록 대상
    assert ids(dict(mk(a="verified", b="external_blocked"), required=["a", "b", "c"])) == ["R1@x"]   # 요구 기준 c 미기록 = 제외 X
    assert ids(dict(mk(a="verified", b="external_blocked"), required=[])) == ["R1@x"]                # 요구 목록 미선언 = 제외 X
    assert C("캡처", "verified", "--evidence", "캡처 파일").returncode == 0
    assert C("ci", "verified", "--evidence", "Actions 성공").returncode == 0
    assert _run(r, "review-item-done", "R9101", k, "--evidence", "전부 verified").returncode == 0
    assert C("ci", "pending").returncode == 2                                  # 완료 뒤 변경 X (재개 후)
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert any(h.get("criterion") == "ci" and h["from"]["state"] == "external_blocked" for h in st["review_items_history"])


def test_c0f9_aging_does_not_preempt_active_claim_but_real_priority_does():
    """c0f93818 (a) 반례: 대기 가중만으로 올라온 후보는 claim 활성 후보를 빼앗지 않음 · 원래 등급이 더 높은 후보(P0)는 교체 ·
    claim 이 오래돼 비활성이면 가중 후보로 교체."""
    import importlib.util
    from datetime import datetime, timedelta, timezone
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_aging_claim", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    now = datetime.now(timezone.utc)
    iso = lambda d: (now - timedelta(days=d)).isoformat(timespec="seconds")
    cur = {"key": "cur", "prio": "P3", "text": "c", "first_at": iso(0), "owner": "claude"}
    aged = {"key": "old", "prio": "P9", "text": "o", "first_at": iso(30), "owner": "claude"}   # 가중 → 1
    p0 = {"key": "p0", "prio": "P0", "text": "z", "first_at": iso(0), "owner": "claude"}
    st = {"next_candidate": {"id": "R1@cur", "since": iso(0)}, "claims": {"R1@cur": now.isoformat(timespec="seconds")}}
    assert m._plan_next(st, [], [("R1", [cur, aged], "")], True).startswith("R1@cur")      # 활성 claim 유지
    assert m._plan_next(st, [], [("R1", [cur, aged, p0], "")], True).startswith("R1@p0")   # 실제 P0 = 교체
    st = {"next_candidate": {"id": "R1@cur", "since": iso(0)}, "claims": {"R1@cur": iso(2)}}
    assert m._plan_next(st, [], [("R1", [cur, aged], "")], True).startswith("R1@old")      # claim 비활성 = 가중 반영


def _acr(name):
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    return m


def test_282e_fair_slot_under_infinite_p0_supply_and_urgent_exempt(monkeypatch):
    """282e2cce P1: P0 가 끝없이 새로 들어와도 일반 P0 연속 N(기본 3)번 뒤 가장 오래 기다린 비-P0 1 슬롯 (_plan_next 실제 선택) ·
    긴급 P0 는 슬롯보다 앞 · 0 = 끔."""
    from datetime import datetime, timedelta, timezone
    m = _acr("acr_fair")
    now = datetime.now(timezone.utc)
    old = {"key": "old", "prio": "P9", "text": "오래된 일", "first_at": (now - timedelta(days=40)).isoformat(), "owner": "claude"}
    st, picks = {}, []
    for i in range(8):                                   # 매 회 이전 후보 완료 + 새 일반 P0 도착
        p0 = {"key": f"p{i}", "prio": "P0", "text": f"새 일 {i}", "first_at": now.isoformat(), "owner": "claude"}
        items = [p0] + ([old] if "R1@old" not in picks else [])
        picks.append(m._plan_next(st, [], [("R1", items, "")], True).split()[0])
    assert picks[:3] == ["R1@p0", "R1@p1", "R1@p2"] and picks[3] == "R1@old"     # 영구 기아 X
    assert picks[4] == "R1@p4"
    st = {"p0_streak": 5}
    urg = {"key": "u", "prio": "P0", "text": "운영 장애 긴급 대응", "first_at": now.isoformat(), "owner": "claude"}
    assert m._plan_next(st, [], [("R1", [urg, old], "")], True).startswith("R1@u")   # 긴급 P0 = 슬롯 예외
    monkeypatch.setenv("AI_COLLAB_FAIR_P0_STREAK", "0")
    st = {"p0_streak": 9}
    assert m._plan_next(st, [], [("R1", [dict(urg, key="g", text="일반"), old], "")], True).startswith("R1@g")


def test_282e_aging_env_validation_tz_and_future(monkeypatch):
    """282e2cce P1: AGING 설정 0/음수/NaN/Inf/비숫자 = 안전 기본값 · 시간대 없는 기록 = UTC · 미래 시각 = 가중 0."""
    from datetime import datetime, timedelta, timezone
    m = _acr("acr_env")
    for bad in ("0", "-1", "nan", "inf", "abc", "1e400"):
        monkeypatch.setenv("AI_COLLAB_AGING_DAYS", bad)
        assert m._aging_days() == 1.0, bad
    for bad in ("10", "-1", "nan", "inf", "abc", "1e400"):
        monkeypatch.setenv("AI_COLLAB_AGING_MAX", bad)
        assert m._aging_max() == 8, bad
    monkeypatch.setenv("AI_COLLAB_AGING_MAX", "0")
    assert m._aging_max() == 0                           # 0 = 가중 끔 (유효 값)
    monkeypatch.delenv("AI_COLLAB_AGING_DAYS")
    monkeypatch.delenv("AI_COLLAB_AGING_MAX")
    now = datetime.now(timezone.utc)
    naive = {"key": "n", "prio": "P9", "text": "t", "owner": "claude",
             "first_at": (now - timedelta(days=3)).replace(tzinfo=None).isoformat()}
    fut = {"key": "f", "prio": "P9", "text": "t", "owner": "claude", "first_at": (now + timedelta(days=30)).isoformat()}
    rank = lambda it: m._candidates([], [("R1", [it], "")])[0][0][0]
    assert rank(naive) == 6 and rank(fut) == 9



def _appr_env(tmp_path, item="항목 하나 승인 대상"):
    import importlib.util
    from test_r325_ai_collab import _origin
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    subprocess.run(["git", "-C", str(r), "remote", "set-head", "origin", "-a"], check=True, capture_output=True)
    assert _run(r, "report", "R1").returncode == 0
    spec = importlib.util.spec_from_file_location("acr_appr", Path(__file__).resolve().parents[1] / "ai-collab-report.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return r, other, _head(r), m.review_item_key("R1", "P1", item)


def _push_review(r, other, head, item, sig_jsons=(), reviewed=None, extra="", by=None):
    from test_r325_ai_collab import _push_file
    body = "# 검토\n\n## 2차 독립 검토\n- P1 " + item + "\n" + extra + "".join(
        "\n```ai-collab-approval\n" + sj + "\n```\n" for sj in sig_jsons)
    fm = f'---\nrequest_id: "R1"\nverdict: "changes_requested"\nreviewed_commit: "{reviewed or head}"\n---\n'
    who = by or other
    subprocess.run(["git", "-C", str(who), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)
    _push_file(who, ".ai-collab/reviews/R1.md", fm + body)
    if by is None:
        subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)


def _sig(key, head, **kw):
    base = {"request_id": "R1", "key": key, "evidence_sha": head, "verdict": "approved",
            "criteria": {"코드": {"verdict": "verified", "evidence": "diff"}, "캡처": {"verdict": "verified", "evidence": "png 해시"}}}
    return json.dumps({**base, **kw}, ensure_ascii=False)


def _st(r):
    return json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))


def test_c0f9_c_structured_approval_signal_trusted_remote_exact_sha(tmp_path, monkeypatch):
    """c0f93818 (c) + 8b0cb3e1: 원격 커밋판 승인 블록만 · verdict approved · evidence_sha = reviewed_commit = 마지막 보고 head ·
    요구 기준 선언·전부 verified · 자유 본문·일부 승인·오래된 SHA·작업본 위조·요구 목록 미선언 = 완료 X · 거부 = rc 3."""
    item = "항목 하나 승인 대상"
    r, other, head, key = _appr_env(tmp_path, item)
    _push_review(r, other, head, item, extra="자유 본문: 이 항목 승인합니다\n")
    assert _run(r, "queue").returncode == 0
    assert "승인 신호 없음" in _run(r, "review-approvals", "R1", "--apply").stdout          # 자유 본문 = 신호 아님
    full = {"코드": {"verdict": "verified", "evidence": "diff"}, "캡처": {"verdict": "verified", "evidence": "png 해시"}}
    _push_review(r, other, head, item, [_sig(key, head)])
    a = _run(r, "review-approvals", "R1", "--apply")
    assert a.returncode == 3 and "요구 기준 목록 미선언" in a.stdout                       # 원래 기준 완전성 확인 불가
    assert _run(r, "review-item-criteria-required", "R1", key, "코드,캡처,CI", "--evidence", "원문: 코드·캡처·CI").returncode == 0
    assert "기록된 하위 기준 누락: CI" in _run(r, "review-approvals", "R1").stdout          # 일부만 승인
    _push_review(r, other, head, item, [_sig(key, head, criteria={**full, "CI": {"verdict": "pending", "evidence": "x"}})])
    assert "기준 일부 미승인" in _run(r, "review-approvals", "R1").stdout
    full3 = {**full, "CI": {"verdict": "verified", "evidence": "run 링크"}}
    _push_review(r, other, head, item, [_sig(key, head, criteria=full3, verdict="partial")])
    assert "approved 아님" in _run(r, "review-approvals", "R1").stdout
    old = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD~1"], capture_output=True, text=True).stdout.strip()
    _push_review(r, other, head, item, [_sig(key, old, criteria=full3)], reviewed=old)
    assert "마지막 보고 head" in _run(r, "review-approvals", "R1").stdout                    # 오래된 SHA
    _push_review(r, other, head, item, [_sig(key, head, criteria=full3)])
    rp = r / ".ai-collab" / "reviews" / "R1.md"
    orig = rp.read_text(encoding="utf-8")
    rp.write_text(orig + "\n로컬 수정\n", encoding="utf-8")
    assert "원격 판과 다름" in _run(r, "review-approvals", "R1", "--apply").stdout            # 작업본 위조 X
    rp.write_text(orig, encoding="utf-8")
    assert key not in (_st(r).get("review_items_done") or {})
    # dc884016: 기본(신뢰 설정 없음) = 판정만 · 통과해도 자동 완료 X · rc 4 · 큐 갱신도 적용 X
    monkeypatch.delenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", raising=False)
    a = _run(r, "review-approvals", "R1", "--apply")
    assert a.returncode == 4 and "수동 독립 확인 필요" in a.stdout
    assert "완료 연결" not in _run(r, "queue").stdout and key not in (_st(r).get("review_items_done") or {})
    monkeypatch.setenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", "1")                               # 사용자가 신뢰를 켠 경우만
    a = _run(r, "queue")                                                                     # 큐 갱신(poll 연결) = 통과분 적용
    assert a.returncode == 0 and "1건 완료 연결" in a.stdout, a.stdout + a.stderr
    st = _st(r)
    assert st["review_items_done"][key]["evidence"].endswith(head)
    assert all(c["state"] == "verified" for c in st["review_items_criteria"][key].values())
    assert st["review_approvals"][-1]["commit"] and st["review_approvals"][-1]["ident"]
    a = _run(r, "review-approvals", "R1", "--apply")
    assert a.returncode == 3 and ("이미 사용된" in a.stdout or "이미 완료" in a.stdout)        # 같은 승인 재적용 X


def test_8b0c_self_published_duplicate_and_replay_after_reopen_rejected(tmp_path, monkeypatch):
    """8b0cb3e1 P0·P1: 이 작업본이 만든 커밋(같은 main 쓰기 권한 CLI)의 승인 = 자체 게시 거부 · 같은 key 블록 2개 = 전부 거부 ·
    재개 뒤 같은 승인 블록 재적용 X(세대·이전 기준 이력 보존) · 추적 ref 가 오래되면 거부."""
    item = "항목 둘 재생 대상"
    monkeypatch.setenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", "1")                               # 적용 경로 반례 시험
    r, other, head, key = _appr_env(tmp_path, item)
    _push_review(r, other, head, item)
    _run(r, "queue")
    assert _run(r, "review-item-criteria-required", "R1", key, "코드,캡처", "--evidence", "원문").returncode == 0
    _push_review(r, other, head, item, [_sig(key, head)], by=r)                              # 이 작업본이 직접 게시
    a = _run(r, "review-approvals", "R1", "--apply")
    assert a.returncode == 3 and "자체 게시" in a.stdout
    _push_review(r, other, head, item, [_sig(key, head), _sig(key, head, criteria={"코드": {"verdict": "verified", "evidence": "다른"},
                                                                                   "캡처": {"verdict": "verified", "evidence": "다른"}})])
    assert "중복·상충" in _run(r, "review-approvals", "R1", "--apply").stdout
    ok_sig = _sig(key, head, criteria={"코드": {"verdict": "verified", "evidence": "독립 diff 대조"},
                                       "캡처": {"verdict": "verified", "evidence": "png sha256"}})
    _push_review(r, other, head, item, [ok_sig])        # 같은 글을 이 작업본이 먼저 올렸다면 출처 = 자체 게시로 남음 → 다른 블록
    from test_r325_ai_collab import _push_file
    subprocess.run(["git", "-C", str(other), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)
    _push_file(other, "z.txt", "원격만 앞섬")                                                 # 추적 ref 오래됨 (fetch 전)
    assert "추적 ref 가 오래됨" in _run(r, "review-approvals", "R1", "--apply").stdout
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)
    assert "1건 완료 연결" in _run(r, "review-approvals", "R1", "--apply").stdout
    assert _run(r, "review-item-reopen", "R1", key, "--reason", "재발").returncode == 0
    st = _st(r)
    assert key not in (st.get("review_items_criteria") or {}) and st["review_items_gen"][key] == 1
    assert st["review_items_history"][-1]["criteria_before"]["코드"]["state"] == "verified"   # 이전 기준 이력 보존
    a = _run(r, "review-approvals", "R1", "--apply")
    assert a.returncode == 3 and "재생 X" in a.stdout and key not in (_st(r).get("review_items_done") or {})


def test_8b0c_independent_required_key_refuses_manual_done(tmp_path):
    """8b0cb3e1 P0: 지시 글에 «독립 승인·검증·판정·확인» = 독립 승인 필수 key → 근거 문자열만으로 수동 완료 거부 · 일반 key 는 종전대로."""
    r = _repo(tmp_path)
    _review(r, "R9201", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P0 독립 승인 신뢰 경로 확보\n- P1 일반 항목\n")
    lines = _lines(r)
    ki = _key(next(ln for ln in lines if "독립 승인 신뢰" in ln))
    kg = _key(next(ln for ln in lines if "일반 항목" in ln))
    d = _run(r, "review-item-done", "R9201", ki, "--evidence", "커밋 abc")
    assert d.returncode == 2 and "독립 승인 필수" in d.stderr
    assert _run(r, "review-item-done", "R9201", kg, "--evidence", "커밋 abc").returncode == 0


def test_a590_queue_display_marks_criteria_external_only(tmp_path):
    """a5903246 표시 결함: 요구 기준 선언·전부 기록 + 남은 기준 전부 external_blocked 인 key 는 queue 목록에도 external 로 표시 ·
    pending 이 하나라도 있으면 claude 그대로 (후보 제외와 같은 판정 _criteria_external_only)."""
    r = _repo(tmp_path)
    _review(r, "R9301", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 외부 대기 표시 대상\n")
    k = _key(_lines(r)[0])
    C = lambda *a: _run(r, "review-item-criterion", "R9301", k, *a)
    assert _run(r, "review-item-criteria-required", "R9301", k, "a,b", "--evidence", "원문").returncode == 0
    assert C("a", "verified", "--evidence", "x").returncode == 0
    assert C("b", "pending").returncode == 0
    assert any(f"@{k} [claude]" in ln for ln in _lines(r))
    assert C("b", "external_blocked", "--evidence", "사용자 세션 필요").returncode == 0
    ln = next(ln for ln in _lines(r) if f"@{k}" in ln)
    assert "[external·하위 기준]" in ln


def test_006b_owner_correction_with_evidence_and_history(tmp_path):
    """006183bb: 외부 판정 정규식이 지시 글 안의 «사용자 결정 필요» 언급에 걸려 external 로 기록된 Claude 항목 → 근거와 함께 정정 ·
    근거 없음·잘못된 값·임의 키 거부 · 이력 보존 · 정정 뒤 queue 표시 claude."""
    r = _repo(tmp_path)
    _review(r, "R9401", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 대상 PC 에서 확인 후 기록하되 실제 대상이 없으면 격리된 모의 환경으로 대신 확인한다\n")
    ln = _lines(r)[0]
    k = _key(ln)
    assert "[external]" in ln                                                     # 오분류 재현
    O = lambda *a: _run(r, "review-item-owner", "R9401", k, *a)
    assert O("claude").returncode == 2 and O("nobody", "--evidence", "x").returncode == 2
    assert _run(r, "review-item-owner", "R9401", "0" * 16, "claude", "--evidence", "x").returncode == 2
    ok = O("claude", "--evidence", "격리 모의 fixture 로 Claude 가 직접 수행 가능 — 실제 대상 PC 불필요")
    assert ok.returncode == 0 and "담당 external → claude" in ok.stdout
    assert any(f"@{k} [claude]" in x for x in _lines(r))
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert st["review_items_history"][-1]["owner_from"] == "external" and st["review_items_history"][-1]["owner_to"] == "claude"


def test_e117_external_hint_ignores_category_names_quotes_and_meta():
    """e11733db: 분류 이름·메타·인용 언급만으로 external 로 바꾸지 않음 · 실제 차단 조건 문장은 external 유지 (반례 포함)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("acr_hint", Path(__file__).resolve().parents[1] / "ai-collab-report.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    meta = ["모든 잔여 key를 A 미착수/B 개발 중/E 완료 조건 충족/F 외부 조건·사용자 승인 대기/G 중복 후보로 분류",   # 30b28b22 N2
            "ChatGPT 판단 필요 항목과 사용자 결정 필요 항목 분리",                                       # 30b28b22 N5
            "보고에 «사용자 승인 대기» 라는 문구를 쓰지 말 것",
            '표시 문구 "사용자 승인 필요" 를 상태 칸에 그대로 둔다']
    real = ["P1 운영 DB 스키마 승인 후 열 추가",
            "관리자 설치본 재설치는 사용자 승인 필요 — UAC",
            "IFRS 대상 PC 에서 확인 후 기록"]
    assert not any(m._external_hint(t) for t in meta), [t for t in meta if m._external_hint(t)]
    assert all(m._external_hint(t) for t in real), [t for t in real if not m._external_hint(t)]


def _commit_all(r: Path, msg: str) -> str:
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", msg], check=True, capture_output=True)
    return _head(r)


def test_user_accepted_criterion_needs_user_decision_commit_and_passes_gate(tmp_path):
    """8645a33d·3b071ca5 + de635b7d P0: user_accepted 근거 = 원격(ChatGPT 역할 clone)이 이 요청 검토 파일에 넣은 USER-DECISION 절 ·
    그 절에 이 key 와 기준 이름이 있어야 함 · 자유 문장·다른 key 절·이 작업본이 만든 로컬 커밋·원격에 없는 커밋 거부 ·
    보안/시험/독립 승인 기준 이름 거부 · 완료 게이트 통과 · pending 이력·출처 커밋 보존."""
    import subprocess as sp
    from test_r325_ai_collab import _origin
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _review(r, "R9501", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 상세 로그를 포함한 종결 증거 제출\n")
    k = _key(_lines(r)[0])
    rv = other / ".ai-collab" / "reviews" / "R9501.md"
    rv.parent.mkdir(parents=True, exist_ok=True)

    def remote_commit(body, msg):
        rv.write_text((rv.read_text(encoding="utf-8") if rv.exists() else "") + body, encoding="utf-8")
        sp.run(["git", "-C", str(other), "add", "-A"], check=True)
        sp.run(["git", "-C", str(other), "commit", "-qm", msg], check=True)
        sp.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
        sp.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
        return sp.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    plain = remote_commit("\n## 일반 절\n내용\n", "plain")
    other_key = remote_commit("\n## USER-DECISION-X\n다른 항목 ffffffff 로그 수용\n", "other key")
    dec = remote_commit(f"\n## USER-DECISION-R9501 — {k[:12]} 로그 기준은 요약 증거로 종결 인정\n", "user decision")
    mixed = remote_commit(f"\n## USER-DECISION-Y\n다른 항목 eeeeeeee 종결\n\n### 검토 메모\n{k[:12]} 로그 는 아직 미완\n", "mixed sections")
    quoted = remote_commit(f"\n## USER-DECISION-Z\n> {k[:12]} 로그 수용 이라고 적으면 안 됨\n", "quoted")
    longer = remote_commit(f"\n## USER-DECISION-W\n{k[:8]}ffffffffffff 로그 수용\n", "longer key")
    local = _commit_all(r, "local decision")                                       # 이 작업본이 만든 커밋 (위조 후보)
    C = lambda *a: _run(r, "review-item-criterion", "R9501", k, *a)
    assert _run(r, "review-item-criteria-required", "R9501", k, "명령,로그", "--evidence", "원문").returncode == 0
    assert C("명령", "verified", "--evidence", "커밋 확인").returncode == 0
    assert C("로그", "user_accepted", "--evidence", "사용자가 받아들임").returncode == 2        # SHA 없음
    assert C("로그", "user_accepted", "--evidence", f"결정 {plain[:8]}").returncode == 2       # USER-DECISION 없는 커밋
    assert C("로그", "user_accepted", "--evidence", f"결정 {other_key[:8]}").returncode == 2   # 다른 key 절 재사용
    assert C("로그", "user_accepted", "--evidence", f"결정 {local[:8]}").returncode == 2       # 로컬 커밋 (원격 출처 아님)
    for sha in (mixed, quoted, longer):                                                         # 52603ca4: 다른 절의 key·인용·더 긴 다른 key
        assert C("로그", "user_accepted", "--evidence", f"결정 {sha[:8]}").returncode == 2, sha
    assert C("로그", "pending").returncode == 0
    assert _run(r, "review-item-done", "R9501", k, "--evidence", "x").returncode == 2           # pending 남음
    for bad in ("표적시험", "보안검사", "독립승인"):                                             # 7f99667b: 수용으로 우회 불가 기준
        assert C(bad, "user_accepted", "--evidence", f"사용자 결정 {dec[:8]}").returncode == 2
    assert C("로그", "user_accepted", "--evidence", f"사용자 결정 {dec[:8]} · 상세 로그 미생성 한계").returncode == 0
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    rec = st["review_items_criteria"][k]["로그"]
    assert rec["decision"] == dec and rec["state"] == "user_accepted"                          # 출처 커밋 보존
    assert any(h.get("criterion") == "로그" and (h.get("from") or {}).get("state") == "pending"
               for h in st.get("review_items_history", []))                                      # pending 이력 보존
    assert f"R9501@{k}" in st.get("claims", {})                                                # 상태 변화(진척) = heartbeat
    assert _run(r, "review-item-done", "R9501", k, "--evidence", f"사용자 결정 {dec[:8]}").returncode == 0
    st = json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert f"R9501@{k}" not in st.get("claims", {})                                            # 완료 = heartbeat 해제


def test_de63_pending_or_repeated_criterion_does_not_refresh_claim(tmp_path):
    """de635b7d: pending 기록·같은 상태 반복 기록은 진척이 아니다 → claim 갱신 X · 상태 변화(verified)만 갱신."""
    r = _repo(tmp_path)
    _review(r, "R9503", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 기준 하나\n")
    k = _key(_lines(r)[0])
    st_p = r / ".ai-collab" / "state.json"
    C = lambda *a: _run(r, "review-item-criterion", "R9503", k, *a)
    assert C("구현", "pending").returncode == 0
    assert f"R9503@{k}" not in json.loads(st_p.read_text(encoding="utf-8")).get("claims", {})
    assert C("구현", "verified", "--evidence", "커밋 abc").returncode == 0
    t1 = json.loads(st_p.read_text(encoding="utf-8"))["claims"][f"R9503@{k}"]
    st = json.loads(st_p.read_text(encoding="utf-8"))
    st["claims"][f"R9503@{k}"] = "2000-01-01T00:00:00+00:00"
    st_p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    assert C("구현", "verified", "--evidence", "같은 상태 반복").returncode == 0
    assert json.loads(st_p.read_text(encoding="utf-8"))["claims"][f"R9503@{k}"] == "2000-01-01T00:00:00+00:00"
    assert t1


def test_review_item_group_records_representative_and_queue_tag(tmp_path):
    """af3ec81b: 대표 구현을 공유하는 기존 key 묶음 — 검토 커밋 근거 필수 · key 2개 이상·활성 key 만 · 다른 묶음 중복 거부 ·
    queue 에 묶음·대표 표시 · key 삭제·완료 X."""
    r = _repo(tmp_path)
    _review(r, "R9502", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 원장 반복 해제 세션 분리\n- P1 원장 손상 복구 소유권 판정\n- P2 별개 항목\n")
    ks = [_key(x) for x in _lines(r)]
    src = _commit_all(r, "review")
    G = lambda name, keys, ev: _run(r, "review-item-group", "R9502", name, keys, "--evidence", ev)
    assert G("원장", f"{ks[0][:8]},{ks[1][:8]}", "근거 없음").returncode == 2                   # 검토 커밋 SHA 없음
    assert G("원장", ks[0][:8], f"검토 {src[:8]}").returncode == 2                              # 1개
    assert G("원장", f"{ks[0][:8]},{'f' * 8}", f"검토 {src[:8]}").returncode == 2               # 없는 key
    ok = G("원장", f"{ks[0][:8]},{ks[1][:8]}", f"정합화 검토 {src[:8]}")
    assert ok.returncode == 0 and "대표" in ok.stdout
    assert G("다른", f"{ks[1][:8]},{ks[2][:8]}", f"검토 {src[:8]}").returncode == 2             # 이미 다른 묶음
    lines = _lines(r)
    assert any(f"@{ks[0]}" in x and "묶음 원장(대표)" in x for x in lines)
    assert any(f"@{ks[1]}" in x and f"묶음 원장(대표 {ks[0][:8]})" in x for x in lines)
    assert len(lines) == 3                                                                       # 삭제·완료 X


def test_85a5_wait_keeps_waiting_on_same_session_redelivery_and_exits_on_new(monkeypatch):
    """85a51e4d P0: 미ACK 같은 판이 같은 세션에 재전달 = 알림만 · 대기 계속(독립 작업 멈춤 방지) ·
    새 판(또는 다른 세션 재전달)이 섞이면 종전대로 0 으로 끝남 · BLOCKED(4) 즉시 끝남."""
    m = _acr("acr_85a5")
    seq = [[True], [True, True], [False], ]
    calls = {"n": 0}

    def fake_poll():
        kinds = seq[calls["n"]]
        calls["n"] += 1
        m._POLL_SAME_SESSION.extend(kinds)
        return 0
    monkeypatch.setattr(m, "cmd_poll", fake_poll)
    monkeypatch.setattr(m, "_hb_write", lambda *a: None)
    slept = []
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: slept.append(s))
    rc = m._wait_loop(1.0, 10 ** 6, _t.time(), "s")
    assert rc == 0 and calls["n"] == 3 and len(slept) == 2          # 재전달 2회는 대기 계속 · 새 판에서 끝남
    seq[:] = [[True, False]]
    calls["n"] = 0
    assert m._wait_loop(1.0, 10 ** 6, _t.time(), "s") == 0 and calls["n"] == 1   # 새 판 섞임 = 즉시 끝남
    monkeypatch.setattr(m, "cmd_poll", lambda: 4)
    assert m._wait_loop(1.0, 10 ** 6, _t.time(), "s") == 4                       # BLOCKED 그대로


def test_556e_wait_backs_off_on_remote_failures_instead_of_exiting(monkeypatch):
    """556eae4c P0: 원격 확인 실패(rc 2)가 연속돼도 끝내지 않고 간격 1→2→4→4 배로 계속 · 성공 전달(0)에서 끝남."""
    m = _acr("acr_556e")
    rcs = iter([2, 2, 2, 2, 0])
    monkeypatch.setattr(m, "cmd_poll", lambda: next(rcs))
    monkeypatch.setattr(m, "_hb_write", lambda *a: None)
    slept = []
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: slept.append(s))
    assert m._wait_loop(10.0, 10 ** 6, _t.time(), "s") == 0
    assert slept == [10.0, 20.0, 40.0, 40.0]


def test_0600_decision_pending_not_candidate_switches_to_independent_immediately():
    """06004195 반례: A = 독립 승인 필수·기준 전부 verified(판정 대기) 이고 claim 활성(방금 기록) · B = pending 기준(실행 가능) · 원격 새 커밋 없음 →
    A 고착 6시간을 기다리지 않고 즉시 B 선택(이유 = 이전 후보 사라짐) · A 는 후보·판정 재요청 대상 아님 · 외부 대기와 구분해 표시."""
    import importlib.util
    from datetime import datetime, timezone
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_decwait", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._save_state_quiet = lambda st, why: True
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    a = {"key": "a", "prio": "P0", "text": "A", "first_at": "1", "owner": "claude", "needs_independent": True, "required": ["구현", "시험"],
         "criteria": {"구현": {"state": "verified"}, "시험": {"state": "user_accepted"}}}
    b = {"key": "b", "prio": "P2", "text": "B", "first_at": "2", "owner": "claude", "required": ["측정"],
         "criteria": {"측정": {"state": "pending"}}}
    e = {"key": "e", "prio": "P1", "text": "E", "first_at": "0", "owner": "claude", "required": ["외부"],
         "criteria": {"외부": {"state": "external_blocked"}}}
    assert m._decision_pending(a) and not m._decision_pending(b) and not m._decision_pending(e)
    assert not m._decision_pending({"needs_independent": True, "required": ["x", "y"], "criteria": {"x": {"state": "verified"}}})   # 요구 기준 미기록 = 판정 대기 아님
    assert not m._decision_pending(dict(a, needs_independent=False))                     # 독립 승인 불필요 = 내가 닫을 완료 기록 대상(후보 유지)
    st = {"next_candidate": {"id": "R1@a", "since": now}, "claims": {"R1@a": now}}       # A 가 이전 후보·claim 활성
    out = m._plan_next(st, [], [("R1", [a, b, e], "")], True)
    assert out.startswith("R1@b ") and st["next_candidate"]["id"] == "R1@b"
    assert st["replan_history"][-1]["reason"] == "이전 후보 완료·큐에서 사라짐"           # 6시간 고착 만료 대기 아님
    ids = [c[1] for c in m._candidates([], [("R1", [a, b, e], "")])]
    assert ids == ["R1@b"]                                                               # A(판정 대기)·E(외부) 제외


def test_0600_key_level_scope_closure_accepts_mismatched_criterion_names(tmp_path):
    """06004195·23731629: 사용자 결정이 key 를 지목해 «종결»·«범위 제외» 를 한 줄에 적으면 기준 이름이 원장 표기와 달라도 수용 ·
    key 만 있고 종결 없음 · 다른 key 줄의 종결 · 다른 줄로 흩어진 key·종결 · 보안/시험 기준 이름은 거부."""
    import subprocess as sp
    from test_r325_ai_collab import _origin
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _review(r, "R9502", "changes_requested", "# 검토\n\n## 2차\n- P2 R340/R344 비용 실측과 HWPX 외부 검증\n")
    k = _key(_lines(r)[0])
    rv = other / ".ai-collab" / "reviews" / "R9502.md"
    rv.parent.mkdir(parents=True, exist_ok=True)

    def remote_commit(body, msg):
        rv.write_text((rv.read_text(encoding="utf-8") if rv.exists() else "") + body, encoding="utf-8")
        sp.run(["git", "-C", str(other), "add", "-A"], check=True)
        sp.run(["git", "-C", str(other), "commit", "-qm", msg], check=True)
        sp.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
        sp.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
        return sp.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    no_close = remote_commit(f"\n## USER-DECISION-A\n- N3 `{k}`: 성능 실측은 나중에\n", "no closure word")
    other_line = remote_commit(f"\n## USER-DECISION-B\n- N9 `ffffffffffffffff`: 범위 종결\n- N3 `{k}`: 나중에\n", "closure on other key")
    split = remote_commit(f"\n## USER-DECISION-C\n- `{k}` 검토\n- 위 항목 종결\n", "split lines")
    neg1 = remote_commit(f"\n## USER-DECISION-E\n- N3 `{k}`: 종결 금지\n", "negated 1")
    neg2 = remote_commit(f"\n## USER-DECISION-F\n- N3 `{k}`: 종결하지 말라\n", "negated 2")
    quote = remote_commit(f"\n## USER-DECISION-G\n> N3 `{k}`: 범위 종결 (다른 글 인용)\n", "quoted")
    other_sec = remote_commit(f"\n## USER-DECISION-H\n- 결정 요약\n## 일반 메모\n- N3 `{k}`: 범위 종결\n", "other section")
    prefix = remote_commit(f"\n## USER-DECISION-I\n- N3 `{k[:8]}`: 범위 종결\n", "prefix only")
    real = remote_commit(f"\n## USER-DECISION-R\n- N3 `{k}`: R340/R344 성능·비용 실측은 추후 별도 기존 큐에서 관리(미검증 유지). "
                         f"HWPX/외부 의존 검증은 R354 일반 개발 종결 조건에서 제외하며 기존 증거와 타 요청의 독립 상태는 보존한다. "
                         f"사용자 범위 조정으로 R354 잔여 종결 처리하되 기술 검증 PASS로 위장하지 말라.\n", "real 23731629 shape")
    longer = remote_commit(f"\n## USER-DECISION-L\n- N3 `{k}ab`: 범위 종결\n", "longer key collision")
    ok = remote_commit(f"\n## USER-DECISION-D\n- N3 `{k}`: 사용자 범위 조정으로 잔여 종결 처리 (기술 PASS 아님)\n", "key closure")
    C = lambda n, ev: _run(r, "review-item-criterion", "R9502", k, n, "user_accepted", "--evidence", ev).returncode
    assert C("R340R344비용", f"결정 {no_close[:8]}") == 2
    assert C("R340R344비용", f"결정 {other_line[:8]}") == 2
    assert C("R340R344비용", f"결정 {split[:8]}") == 2
    assert C("R347HWPX", f"결정 {real[:8]}") == 0                                          # 1a533778: 실제 결정 형태(설명 구절의 부정) = 수용
    for bad in (neg1, neg2, quote, other_sec, prefix, longer):                            # ca613eb9: 부정·인용·다른 절·앞자리만 · 더 긴 key
        assert C("R340R344비용", f"결정 {bad[:8]}") == 2, bad
    assert C("표적시험", f"결정 {ok[:8]}") == 2                                              # 시험 기준은 종결 문구로도 수용 불가
    assert C("R340R344비용", f"결정 {ok[:8]}") == 0
    assert C("외부BLOCKED관리", f"결정 {ok[:8]}") == 0


def test_1a53_scope_closure_clause_and_explicit_field():
    """1a533778: 부정은 «종결» 이 든 구절 안에서만 판정 · 명시 결정 필드 우선 (필드 값 부정 = 거부)."""
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_scope", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    f = m._scope_closure_affirmed
    assert f("사용자 범위 조정으로 R354 잔여 종결 처리하되 기술 검증 PASS로 위장하지 말라.")
    assert f("HWPX 검증은 종결 조건에서 제외하며 기존 증거는 보존한다.")
    assert not f("종결 금지") and not f("종결하지 말라") and not f("이 항목 종결 처리는 금지")
    assert not f("범위 제외 안 함") and not f("종결 보류")
    assert f("- 결정: 범위 종결 · 설명: 다른 것은 하지 말라") and not f("- 결정: 종결 보류 · 설명: 범위 종결")
    rx = m._key_token_rx("6d00d98d5ac69c19")
    assert rx.search("`6d00d98d5ac69c19`") and not rx.search("6d00d98d5ac69c19ab") and not rx.search("aa6d00d98d5ac69c19")


def test_ebd8_fair_slot_is_kept_until_stale_unless_urgent():
    """R375 ebd8c22f (12-10 운영 기록 replan_history 실측): 공정성 슬롯을 받은 P1 이 5분 뒤 원래 있던 P0 에 되뺏기던 우선순위 기아.
    슬롯 유지 · 긴급 P0 는 앞지름 · 고착 기한이 지나면 넘김 · 슬롯 아닌 P1 은 종전대로 P0 가 앞섬."""
    from datetime import datetime, timedelta, timezone
    m = _acr("acr_fair_hold")
    now = datetime.now(timezone.utc)
    iso = lambda **k: (now - timedelta(**k)).isoformat(timespec="seconds")
    a = {"key": "a", "prio": "P0", "text": "자원", "first_at": iso(days=7), "owner": "claude"}
    b = {"key": "b", "prio": "P0", "text": "경로", "first_at": iso(days=6), "owner": "claude"}
    c = {"key": "c", "prio": "P1", "text": "순서", "first_at": iso(days=9), "owner": "claude"}
    rq = [("R1", [a, b, c], "")]
    st = {"next_candidate": {"id": "R1@b", "since": iso(hours=7)}, "p0_streak": 3}
    assert m._plan_next(st, [], rq, True).startswith("R1@c") and st["next_candidate"]["fair"]
    n = len(st["replan_history"])
    for _ in range(3):                                                     # 다음 점검들
        assert m._plan_next(st, [], rq, True).startswith("R1@c")
    assert len(st["replan_history"]) == n                                  # 되돌아가는 기록 없음
    urgent = {"key": "u", "prio": "P0", "text": "긴급 운영 장애", "first_at": iso(days=0), "owner": "claude"}
    assert m._plan_next(json.loads(json.dumps(st)), [], [("R1", [a, b, c, urgent], "")], True).startswith("R1@u")
    old = json.loads(json.dumps(st))
    old["next_candidate"]["since"] = iso(hours=7)
    assert m._plan_next(old, [], rq, True).startswith("R1@a") and not old["next_candidate"].get("fair")
    plain = {"next_candidate": {"id": "R1@c", "since": iso(minutes=5)}}
    assert m._plan_next(plain, [], rq, True).startswith("R1@a")


def test_0ba3_claim_records_owner_and_real_start_and_refuses_second_session(tmp_path, monkeypatch):
    """0ba3b013·e76cb853: 착수 = 세션·시각·HEAD·실제 바뀐 파일로 기록 · 선언만이면 declared · 다른 세션의 같은 후보 착수 거부 ·
    다른 후보는 가능 · 기한(6시간) 지난 점유는 넘겨받음 · 없는 파일·저장소 밖 거부."""
    r = _repo(tmp_path)
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "a.py"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-qm", "a"], check=True)
    sp = r / ".ai-collab" / "state.json"
    st = lambda: json.loads(sp.read_text(encoding="utf-8"))
    A, B = "R9601@aaaaaaaaaaaaaaaa", "R9601@bbbbbbbbbbbbbbbb"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-one")
    assert _run(r, "claim", A, "--file", "a.py").returncode == 0
    assert st()["claim_owner"][A]["start"] == "declared"                       # 파일이 그대로 = 착수 증거 아님
    (r / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert _run(r, "claim", A, "--file", "a.py").returncode == 0
    o = st()["claim_owner"][A]
    assert (o["sid"], o["start"], o["file"]) == ("session-one", "changed", "a.py") and o["head"]
    C = "R9601@cccccccccccccccc"                                               # ccd5d06a: 잡기 전부터 있던 변경은 착수 증거가 아님
    assert _run(r, "claim", C, "--file", "a.py").returncode == 0 and st()["claim_owner"][C]["start"] == "declared"
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    D = "R9601@dddddddddddddddd"                                               # 세션을 모르는 수동 실행 = 기록은 되지만 소유자 모름으로 구분
    out = _run(r, "claim", D)
    assert out.returncode == 0 and "소유 세션 모름" in out.stdout and st()["claim_owner"][D]["owner"] == "unknown"
    assert _run(r, "claim", A).returncode == 3                                 # 소유자 모르는 실행이 남의 유효한 점유를 빼앗지 못함
    for bad in ("none.py", "../out.py"):
        assert _run(r, "claim", B, "--file", bad).returncode == 2
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-two")
    out = _run(r, "claim", A)
    assert out.returncode == 3 and "session-" in out.stderr and st()["claim_owner"][A]["sid"] == "session-one"
    assert _run(r, "claim", B).returncode == 0
    d = st()
    d["claims"][A] = "2000-01-01T00:00:00+00:00"
    sp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    assert _run(r, "claim", A).returncode == 0 and st()["claim_owner"][A]["sid"] == "session-two"


def test_e76c_real_edits_are_the_heartbeat_of_a_claimed_candidate(tmp_path, monkeypatch):
    """e76cb853: 점유 시각이 6시간을 넘어도 소유 세션이 그 파일을 실제로 고치고 있으면 진행 중 · 다른 세션·다른 파일·오래된 편집은 아님.
    선택기(ai-collab-report)와 «기다리는 동안 다음 작업» 안내(request-ledger)가 같은 근거를 쓴다."""
    import importlib.util
    import sqlite3
    from datetime import datetime, timedelta, timezone
    S = Path(__file__).resolve().parents[1]

    def load(name, f):
        spec = importlib.util.spec_from_file_location(name, S / f)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    m, rl = load("acr_e76", "ai-collab-report.py"), load("rl_e76", "request-ledger.py")
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    now = datetime.now(timezone.utc)
    ago = lambda h: now - timedelta(hours=h)
    cid = "R1@aaaaaaaaaaaaaaaa"
    st = {"claims": {cid: ago(9).isoformat(timespec="seconds")}, "claim_owner": {cid: {"sid": "one", "file": "src/a.py"}}}
    assert not m._claim_active(st, cid) and not rl._claimed_by_other(st, cid, "two")    # 편집 기록 없음 = 기한 지남
    db = sqlite3.connect(str(tmp_path / ".claude" / "state" / "orca.db"))
    db.execute("CREATE TABLE file_audit (ts TEXT, session_id TEXT, path TEXT)")

    def edit(sid, rel, h):
        db.execute("INSERT INTO file_audit VALUES (?,?,?)", (ago(h).strftime("%Y-%m-%d %H:%M:%S"), sid, str(tmp_path / rel)))
        db.commit()
    edit("two", "src/a.py", 0.1)
    edit("one", "src/b.py", 0.1)
    edit("one", "src/a.py", 8)
    assert not m._claim_active(st, cid) and not rl._claimed_by_other(st, cid, "two")
    edit("one", "src/a.py", 0.5)
    assert m._claim_active(st, cid) and rl._claimed_by_other(st, cid, "two")
    assert not rl._claimed_by_other(st, cid, "one")                                     # 자기 작업은 막지 않음
    # 2f8b24c0: 같은 세션이 다른 파일을 501번 더 고쳐도 소유 파일 heartbeat 를 놓치지 않는다 (최근 500행 선제한 결함 반례)
    db.executemany("INSERT INTO file_audit VALUES (?,?,?)",
                   [(ago(0.01).strftime("%Y-%m-%d %H:%M:%S"), "one", str(tmp_path / "src" / ("o%d.py" % i))) for i in range(501)])
    db.commit()
    assert m._claim_active(st, cid) and rl._claimed_by_other(st, cid, "two")
    db.close()


def test_1212_short_verdict_line_needs_section_criteria_and_rejects_conflict_and_self(tmp_path, monkeypatch):
    """12-12 «끝까지 반영»: 검토자가 원격에 커밋한 짧은 판정 줄 {"request_id","key","verdict"} — 바로 위 «### …key…» 절 본문에
    기록·요구 기준명이 전부 있어야 통과 · 같은 key 승인/수정요청 상충 = 거부 · 절 근거 없음 = 거부 · 자체 게시 = 거부 · 통과분만 완료."""
    item = "항목 짧은 줄 승인"
    monkeypatch.setenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", "1")
    r, other, head, key = _appr_env(tmp_path, item)
    _push_review(r, other, head, item)
    _run(r, "queue")
    assert _run(r, "review-item-criteria-required", "R1", key, "코드,캡처", "--evidence", "원문").returncode == 0
    line = '{"request_id":"R1","key":"%s","verdict":"%s"}'
    # ① 절 없음 → 거부
    _push_review(r, other, head, item, extra="\n" + line % (key, "approved") + "\n")
    assert "검토 절" in _run(r, "review-approvals", "R1").stdout
    # ② 절에 기준명 하나 빠짐 → 거부
    _push_review(r, other, head, item, extra=f"\n### FINAL-{key[:4]}\n코드: diff 대조함.\n\n" + line % (key, "approved") + "\n")
    assert "기준명 없음: 캡처" in _run(r, "review-approvals", "R1").stdout
    # ③ 같은 key 승인 + 수정 요청 상충 → 거부
    sec = f"\n### FINAL-{key[:4]}\n코드: diff 대조 · 캡처: png 해시 대조.\n\n"
    _push_review(r, other, head, item, extra=sec + line % (key, "approved") + "\n" + f"\n### LATER-{key[:4]}\n재검토\n\n"
                 + line % (key, "changes_requested") + "\n")
    assert "상충" in _run(r, "review-approvals", "R1").stdout
    # ④ 검토자의 상충 판정 중 수정 요청 줄을 이 작업본이 지우고 게시 → 거부 (출처는 검토자 커밋이어도 그 뒤 자체 편집)
    _push_review(r, other, head, item, extra=sec + line % (key, "approved") + "\n", by=r)
    assert "자체 편집" in _run(r, "review-approvals", "R1", "--apply").stdout
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)
    # ④-2 처음부터 이 작업본이 새 절·줄을 게시 → 자체 게시 거부
    own = f"\n### OWN-{key[:4]}\n코드: 자체 · 캡처: 자체.\n\n"
    _push_review(r, other, head, item, extra=own + line % (key, "approved") + " \n", by=r)
    assert "자체" in _run(r, "review-approvals", "R1", "--apply").stdout
    assert key not in (_st(r).get("review_items_done") or {})
    # ⑤ 검토자 게시 · 절에 기준 전부 → 완료 · evidence_sha = 그 줄을 넣은 원격 커밋 · 재적용 X
    _push_review(r, other, head, item, extra=sec.replace("대조.", "대조 (재게시).") + line % (key, "approved") + "\n")
    a = _run(r, "review-approvals", "R1", "--apply")
    assert "1건 완료 연결" in a.stdout, a.stdout + a.stderr
    st = _st(r)
    assert set(st["review_items_criteria"][key]) == {"코드", "캡처"}
    assert all(c["state"] == "verified" for c in st["review_items_criteria"][key].values())
    assert st["review_approvals"][-1]["evidence_sha"] != head
    o = _run(r, "review-approvals", "R1", "--apply").stdout
    assert "이미 완료" in o or "이미 사용된" in o                                              # 같은 승인 재적용 X


def test_20261215_same_rank_small_remaining_first(monkeypatch):
    """12-15 사용자 지시: 같은 순위면 잔여 작업량 S(남은 기준 ≤1)→M(2~3)→L(4+) 순 · 순위가 다르면 순위 우선 · 기준 기록 없음 = M."""
    m = _acr("acr_size")
    for v in ("ORCH_REVIEW_SIZE_S_MAX", "ORCH_REVIEW_SIZE_M_MAX"):
        monkeypatch.delenv(v, raising=False)
    from datetime import datetime, timezone
    t = datetime.now(timezone.utc).isoformat(timespec="seconds")
    pend = lambda n, ok=0: {f"c{i}": {"state": "pending"} for i in range(n)} | {f"v{i}": {"state": "verified"} for i in range(ok)}
    big = {"key": "big", "prio": "P1", "text": "L", "first_at": "2026-12-01T00:00:00+00:00", "owner": "claude", "criteria": pend(5)}
    mid = {"key": "mid", "prio": "P1", "text": "M", "first_at": "2026-12-02T00:00:00+00:00", "owner": "claude", "criteria": pend(2, 3)}
    small = {"key": "small", "prio": "P1", "text": "S", "first_at": t, "owner": "claude",
             "criteria": pend(1, 4), "required": ["v0", "c0"]}
    none = {"key": "none", "prio": "P1", "text": "?", "first_at": "2026-12-03T00:00:00+00:00", "owner": "claude"}
    p0 = {"key": "p0", "prio": "P0", "text": "L but P0", "first_at": t, "owner": "claude", "criteria": pend(6)}
    ids = [c[1] for c in m._candidates([], [("R1", [big, mid, small, none, p0], "")])]
    assert ids[0] == "R1@p0"                                   # 순위가 앞서면 크기 무관
    rest = ids[1:]
    assert rest.index("R1@small") < rest.index("R1@mid") < rest.index("R1@big")
    assert rest.index("R1@none") < rest.index("R1@big")        # 미기록 = M (L 보다 앞 · S 보다 뒤)
    assert rest.index("R1@small") < rest.index("R1@none")
    assert [m._remaining_size(x)[0] for x in (small, mid, big, none)] == ["S", "M", "L", "M"]
    monkeypatch.setenv("ORCH_REVIEW_SIZE_M_MAX", "5")
    assert m._remaining_size(big)[0] == "M"
    monkeypatch.setenv("ORCH_REVIEW_SIZE_S_MAX", "x")
    assert m._size_bounds()[0] == 1


@pytest.mark.parametrize("text,state,ok", [(f"구현: diff 대조.\n출처검증{s}", "pending", False) for s in (
    " 은 미인증.", ": UNKNOWN", " 은 인증하지 못했다.", " 은 미달.", ": FAIL", " 은 아직 안 됐다.", " 은 인증한 적이 없다.", " | 대기 |", " 도 보았다.",
    ": 통과하지 않았다", ": 불일치", ": 해시 불일치", ": 확인할 수 없다", ": 확인 안 돼", ": 확인 실패", ": 확인이 필요하다", ": 확인 전", ": 확인 예정", ": 확인 아님",
    ": not verified", ": did not pass", ": NOT MET, 대조만 함", ": 해시 대조. 둘 다 미인증.", " 확인",
    ": 해시 확인 · 서명 실패", " | 해시 대조 | 실패 |", ": 해시 대조\n서명 검증은 실패했다", ": 서명 없이 해시만 확인", ": 서명 없음. 해시 확인", ": 추후 확인", ": 나중에 확인", ": ❌ 확인", ": 해시 확인, 서명은 남음")] + [
    ("구현은 확인했고 출처검증 은 보지 않았다", "pending", False), ("구현: diff 대조 · 출처검증: 해시 확인", "external_blocked", False),
    ("구현: diff 대조 · 출처검증: 해시 확인.", "pending", True), ("- 구현: diff 대조함\n- `출처검증`: 서명 일치 (gpg)", "pending", True),
    ("| 구현 | diff 대조 |\n| 출처검증 | verified |", "pending", True)] + [
    (f"구현: diff 대조\n출처검증: {s}", "pending", False) for s in (
        "해시 부분 확인", "일부 확인", "절반만 확인", "서명 누락 확인", "서명 미적용 확인", "서명 거부됨, 해시 확인", "partial, 해시 확인",
        "UNVERIFIABLE 확인", "해시 확인\n서명 검증은 거절", "해시 확인 (partial)")] + [
    ("구현: diff 대조\n> 출처검증: 해시 확인\n위는 제출자 주장이며 반려한다", "pending", False),
    ("```\n구현: diff 대조\n출처검증: 해시 확인\n```\n전체 승인은 유보", "pending", False), ("구현: diff 대조", "pending", False)])
def test_short_verdict_does_not_turn_an_unmet_criterion_into_verified(tmp_path, monkeypatch, text, state, ok):
    """12-31 설계 검증: 짧은 승인 줄은 기준을 모두 verified 로 채워, 절에 «미인증» 이라고 적힌 기준까지 통과했다."""
    r = _short_signal(tmp_path, monkeypatch, text, state)
    assert r["ok"] is ok, r["why"]


_NEXT = '### ffff 검토\n\n독립판정: 로그 확인\n\n{"request_id":"R1","key":"ffff000011112222","verdict":"approved"}'


@pytest.mark.parametrize("kw,ok", [
    ({}, True), ({"title": "e94a 검토 — 미충족 · 전체 보류"}, False), ({"title": "PENDING-e94a"}, False),
    ({"tail": "위는 제출자 주장이며 반려한다"}, False), ({"head": "```", "tail": "```"}, False), ({"tail": "### ffff 검토\n\n본문"}, False), ({"tail": _NEXT}, True), ({"tail": _NEXT.replace("독립판정", "위 e94a 승인은 반려한다")}, False), ({"head": "```verdict``` 줄 안내"}, True), ({"tail": _NEXT + "\n위 두 승인은 반려한다"}, False),
    ({"tail": "### 20261231 정정\n위 e94a 승인은 반려한다"}, False), ({"tail": "### added: 위 승인 반려"}, False),
    ({"head": "<!--", "tail": "### ffff 검토 -->"}, False), ({"head": "<pre>", "tail": "</pre>"}, False), ({"head": "```\n    ```", "tail": "```"}, False),
    ({"head": "~~~\n```", "tail": "```\n~~~"}, False), ({"head": "````\n```", "tail": "```\n````"}, False), ({"head": "```\n예\n```"}, True),
    ({"tail": "#위는 반려"}, False), ({"tail": "### 정정\n위 승인은 반려한다"}, False), ({"tail": "### e94a 정정\n반려"}, False),
    ({"title": "e94a0000 검토"}, False), ({"title": "e94a469f 검토"}, True),
    ({"names": [], "text": "전체 미충족. 승인 보류."}, False), ({"names": [], "text": "독립판정: 확인"}, True)])
def test_short_verdict_section_is_a_closed_form(tmp_path, monkeypatch, kw, ok):
    """12-31 설계 검증 56회차: 제목의 «미충족», 인용·코드 블록 안의 판정, 요구 기준이 없는 항목의 «승인 보류» 가 통과했다."""
    r = _short_signal(tmp_path, monkeypatch, **{"text": "구현: diff 대조\n출처검증: 해시 확인", **kw})
    assert r["ok"] is ok, r["why"]


def test_short_verdict_origin_is_searched_with_its_key(tmp_path, monkeypatch):
    """본문은 key 마다 같을 수 있어(«구현: 확인») 본문만으로 찾으면 같은 본문을 먼저 쓴 옛 커밋이 출처로 잡힌다."""
    looked, = _short_signal(tmp_path, monkeypatch, "구현: diff 대조\n출처검증: 해시 확인")["looked"]
    assert "e94a469fed49cb54" in looked and "해시 확인" in looked
    looked, = _short_signal(tmp_path / "b", monkeypatch, "구현: 확인", head="앞 절의 글", names=("구현",))["looked"]
    assert "앞 절의 글" not in looked                        # 앞 절을 고친 커밋이 이 판정의 출처로 잡히지 않게


def _short_signal(tmp_path, monkeypatch, text, state="pending", title="e94a 검토", head="", tail="", names=("구현", "출처검증")):
    m = _acr("acr_short_unmet")
    looked = []
    k = "e94a469fed49cb54"
    body = f'# R1\n\n{head}\n### {title}\n\n{text}\n\n{{"request_id":"R1","key":"{k}","verdict":"approved"}}\n{tail}\n'
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R1.md").write_text(body, encoding="utf-8")

    def git(*a):
        if a[0] == "log":
            if "-S" in a:
                looked.append(a[a.index("-S") + 1])
                return "b" * 40 + "\x1fother@x"
            return ""
        return {"show": body, "rev-parse": "c" * 40, "ls-remote": "c" * 40 + "\tx", "config": "me@x"}.get(a[0], "")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "_git", git)
    monkeypatch.setattr(m, "_git_ok", lambda *a: True)
    monkeypatch.setattr(m, "_remote_ref", lambda: "origin/main")
    monkeypatch.setattr(m, "_local_commits", lambda: [("d" * 40, 0)])
    monkeypatch.setattr(m, "_active_review_item", lambda *a: {"needs_independent": True})
    st = {"requests": {"R1": {"head_commit": "a" * 40}}, "review_items_required": {k: {"names": list(names)}} if names else {},
          "review_items_criteria": {k: {n: {"state": state if n == "출처검증" else "verified"} for n in names}} if names else {}}
    r, = [x for x in m._approval_signals("R1", st) if x["key"] == k]
    return {**r, "looked": looked}


@pytest.mark.parametrize("fault", ["timeout", "rc128"])
def test_git_failure_is_not_cached_as_not_ancestor(tmp_path, monkeypatch, fault):
    """조상 확인이 시간 초과·git 오류(없는 커밋 등)로 끝나면 «조상 아님» 으로 저장하지 않고 다음에 다시 묻는다 (01-02 결함 점검 영역 3)."""
    m = _acr("acr_anc")
    monkeypatch.setattr(m, "GIT_CACHE", tmp_path / "gitcache.json")
    a, b = "a" * 40, "b" * 40
    answers = [fault, 0]

    def fake_run(cmd, **_k):
        ans = answers.pop(0)
        if ans == "timeout":
            raise subprocess.TimeoutExpired(cmd, 30)
        return subprocess.CompletedProcess(cmd, 128 if ans == "rc128" else ans, b"", b"")

    monkeypatch.setattr(m.subprocess, "run", fake_run)
    assert m._is_ancestor(a, b) is False
    assert m._is_ancestor(a, b) is True


def test_definite_not_ancestor_is_still_cached(tmp_path, monkeypatch):
    m = _acr("acr_anc")
    monkeypatch.setattr(m, "GIT_CACHE", tmp_path / "gitcache.json")
    calls = []
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **_k: calls.append(1) or subprocess.CompletedProcess(cmd, 1, b"", b""))
    assert [m._is_ancestor("a" * 40, "b" * 40) for _ in range(2)] == [False, False]
    assert len(calls) == 1
