"""12-27 설계 검증 85·86차 원장 반례 — RL_PATH 로 옛 판 역검증 (기본 = 운영 판) (운영 state 쓰기 없음 · ROOT/DISPATCH_LOG = tmp_path)."""
import importlib.util
import os
from pathlib import Path

import pytest

P = Path(os.environ.get("RL_PATH") or Path(__file__).resolve().parents[1] / "request-ledger.py")
KA = "a1b2c3d4" + "e" * 8
KB = "b2c3d4e5" + "f" * 8
H = f"### 12-27 {KA} — 절"


@pytest.fixture()
def m(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_v85", P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reports").mkdir(parents=True)
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-v85")
    return mod


def _rep(m, text, rid="R9"):
    (m.ROOT / ".ai-collab" / "reports" / f"{rid}.md").write_text(text, encoding="utf-8")


# ---------- (a) 요청서 항목 판정 대기 ----------
def test_a1_prefix_collision_5_vs_50(m):
    _rep(m, "판정 요청: R9#50 부분 인정해 주세요\n- R9#5 진행 중\n")
    assert m._item_judge_requested("R9", "R9#5") is False
    assert m._item_judge_requested("R9", "R9#50") is True


def test_a2_withdrawn_request_is_not_wait(m):
    _rep(m, "판정 요청: R9#5 부분 인정해 주세요\n- R9#5 판정 요청 철회 — 재측정 필요\n")
    assert m._item_judge_requested("R9", "R9#5") is False


def test_a3_negated_request_is_not_wait(m):
    _rep(m, "- R9#5 판정 요청 아님 (측정 중)\n")
    assert m._item_judge_requested("R9", "R9#5") is False


def test_a4_code_fence_example_is_not_request(m):
    _rep(m, "- R9#5 미착수\n```text\n예: 판정 요청: R9#5 = 부분 인정해 주세요\n```\n")
    assert m._item_judge_requested("R9", "R9#5") is False


def test_a5_later_cross_reference_drops_wait(m):
    # 실데이터 R375.md:6695(R375#1 판정 요청) 뒤 6709(다른 key 줄이 R375#1 을 사례로 언급) 형태
    _rep(m, "- 판정 요청: R9#1 → 2 부분 인정\n  - bb4971bffc5180cc → 1 종결 승인 (오늘 R9#1 보고 [확인] 분리 사례)\n")
    assert m._item_judge_requested("R9", "R9#1") is True


def test_a6_status_table_after_request(m):
    # 실데이터 R375.md:8578(R375#4 종결해 주세요) 뒤 8672 «| R375#4 | 이미 보강 · 재제출 없음 |»
    _rep(m, "| R9#4 | CI 복구 | 충족 | 1 종결 승인 요청 · 종결해 주세요 |\n| R9#4 | 이미 보강 · 재제출 없음 | — |\n")
    assert m._item_judge_requested("R9", "R9#4") is True


# ---------- (b) _closure_state_lines ----------
def test_b1_unclosed_fence_hides_later_request(m):
    st = m._closure_state_lines([H, "```bash", "echo x", f"### 12-27 {KB} — 다음 절", "요청: 종결해 주세요"])
    assert st.get(KB[:8]) == (5, True)


def test_b2_heading_level_skip(m):
    # ## key 절 → (### 건너뛰고) ##### 근거 → #### 정정(key 없음 · 더 깊음) → 요청
    st = m._closure_state_lines([f"## 12-27 {KA} 절", "##### 근거", "#### 정정 — 다른 항목", "요청: 종결해 주세요"])
    assert st.get(KA[:8]) == (4, True)  # 설계상 상위 key 에 묶임 (하위 제목은 절을 끊지 않음)


def test_b3_keyless_ack_request_word_variants(m):
    # «인정 요청»·«종결 요청»(해 주세요 없음) key 없는 줄 — 82차 이전엔 제목 key 에 묶였음
    assert m._closure_state_lines([H, "요청: 부분 인정 요청 (유형 2)"]).get(KA[:8]) == (2, True)
    assert m._closure_state_lines([H, "요청: 종결 요청 (유형 1)"]).get(KA[:8]) == (2, True)


@pytest.mark.xfail(strict=True, reason="85차 #10 기존 하 결함: key 있는 본문 표 줄이 앞 요청을 덮음 (후보)")
def test_b4_keyed_table_row_in_body_overrides(m):
    st = m._closure_state_lines([H, "요청: 종결해 주세요", f"| {KA[:8]} | 다른 시험 진행 중 |"])
    assert st.get(KA[:8]) == (2, True)


def test_b5_tilde_fence(m):
    st = m._closure_state_lines([H, "~~~", "# 주석", "~~~", "요청: 종결해 주세요"])
    assert st.get(KA[:8]) == (5, True)


# ---------- (c) record_closure_submitted 지문 ----------
def test_c1_new_round_under_same_keyless_subheading(m):
    r1 = f"### 1차 {KA} 절\n#### 요청\n요청: 종결해 주세요\n"
    assert m.record_closure_submitted("R1", r1, "ev1", [KA]) == [f"R1@{KA}"]
    r2 = r1 + f"### 2차 {KA} 보완\n#### 요청\n요청: 종결해 주세요\n"
    assert m.record_closure_submitted("R1", r2, "ev2", [KA]) == [f"R1@{KA}"]


def test_c2_code_comment_heading_in_fingerprint(m):
    r1 = f"### 1차 {KA} 절\n```bash\n# 재현\n```\n요청: 종결해 주세요\n"
    assert m.record_closure_submitted("R1", r1, "ev1", [KA]) == [f"R1@{KA}"]
    r2 = r1 + f"### 2차 {KA} 보완\n```bash\n# 재현\n```\n요청: 종결해 주세요\n"
    assert m.record_closure_submitted("R1", r2, "ev2", [KA]) == [f"R1@{KA}"]


def test_c3_partial_write_start_without_end_rerecords(m):
    r1 = f"### 1차 {KA} 절\n요청: 종결해 주세요\n"
    orig = m._dispatch_append
    calls = {"n": 0}

    def flaky(ev):
        calls["n"] += 1
        if ev.get("event") == "end":
            raise KeyboardInterrupt  # 강제 종료 모사 (start 만 남음)
        return orig(ev)
    m._dispatch_append = flaky
    with pytest.raises(KeyboardInterrupt):
        m.record_closure_submitted("R1", r1, "ev1", [KA])
    m._dispatch_append = orig
    evs = m._dispatch_events()
    assert [e["event"] for e in evs] == ["start"]
    assert m.record_closure_submitted("R1", r1, "ev1", [KA]) == [f"R1@{KA}"]
    assert [e["event"] for e in m._dispatch_events()] == ["start", "start", "end"]


# ---------- (e) extract_items ----------
def test_e1_long_continuation_truncated_150(m):
    t = "1. " + "가" * 100 + "\n   " + "나" * 100 + "\n2. 다"
    its = m.extract_items(t)
    assert len(its) == 2 and len(its[0]["text"]) == 150 and its[1]["text"] == "다"


def test_e2_continuation_after_limit_not_glued_to_last(m):
    t = "1. 가\n2. 나\n   이어짐\n3. 다\n   셋째 이어짐"
    its = m.extract_items(t, limit=2)
    assert [x["text"] for x in its] == ["가", "나 이어짐"]


def test_e3_numbered_sublist_inside_item(m):
    t = "1. 상위\n   1) 하위 하나\n2. 둘"
    assert [x["text"] for x in m.extract_items(t)] == ["상위 1) 하위 하나", "둘"] or \
           [x["text"] for x in m.extract_items(t)] == ["상위", "하위 하나", "둘"]


def test_e4_tab_indent_continuation(m):
    t = "1. 가\n\t이어짐\n2. 나"
    assert [x["text"] for x in m.extract_items(t)] == ["가 이어짐", "나"]


def test_e5_indented_item_then_less_indented_text(m):
    t = "   1. 가\n  덜 들여 쓴 설명\n2. 나"
    assert [x["text"] for x in m.extract_items(t)] == ["가", "나"]
