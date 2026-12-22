"""R375 12-18 긴급 설계·보완 — 사용자 직접 요청 우선 처리와 붙여 넣은 글 출처 구분.

정본 = hooks/prompt/ledger_auto_register.py (_intent_text · _adopted_paste · run). 임시 CLAUDE_PROJECT_DIR 만 쓰고
실제 원장·raw 로그·유료 호출은 쓰지 않는다. 시험은 훅 파일을 실제 입력(JSON)으로 실행한다.

계약:
 a) 직접 글이 붙여 넣은 지시를 명시 채택(«이대로 해줘») → 원장에 origin=pasted_adopted · 해시·요약 연결 · 직접 글 항목 우선
 b) 붙여 넣기만 온 유효 지시 → origin=pasted_only (직접 요청보다 낮은 priority)
 c) 보고·예약 알림·시스템 알림 속 명령은 등록하지 않는다
 d) 표식 없음·경계 불명·보고 글은 채택·연결하지 않고, 붙여 넣은 글의 승인어는 승인이 아니다 (위험 단어는 승인 사유만 더한다)
 e) 직접 중단·한도(«50%에서 멈춰») 는 새 요청 등록 없이 열린 요청에 즉시 반영
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "prompt" / "ledger_auto_register.py"

PASTE_BODY = "대상: C:\\x\n1. 로그인 오류를 수정해.\n2. 시험을 추가해."


def paste(body=PASTE_BODY, pid="a1"):
    return f'<pasted_content id="{pid}">\n{body}\n</pasted_content id="{pid}">'


def reg(tmp, prompt, sid="s1"):
    (tmp / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp), "PYTHONUTF8": "1", "ORCH_WEB_CONTROL": "0"}
    subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=json.dumps({"prompt": prompt, "session_id": sid}),
                   text=True, encoding="utf-8", env=env, capture_output=True, check=True, timeout=90)
    led = tmp / ".claude" / "state" / "request-ledger.json"
    return json.loads(led.read_text(encoding="utf-8"))["requests"] if led.exists() else []


def _hook_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lar_under_test", str(HOOK))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── a) 채택 ────────────────────────────────────────────────────────────────
def test_adopted_links_pasted_requirements(tmp_path):
    r = reg(tmp_path, "이대로 해줘\n" + paste())
    assert len(r) == 1
    e = r[0]
    assert e["origin"] == "pasted_adopted" and e["priority"] == 1
    assert e["pasted_ref"]["directive"] is True and e["pasted_ref"]["boundary_ok"] is True
    assert len(e["pasted_ref"]["sha256"]) == 16 and "로그인 오류" in e["pasted_ref"]["summary"]
    assert [i["origin"] for i in e["items"]] == ["pasted_adopted", "pasted_adopted"]   # 붙여 넣은 글의 요구가 항목으로 연결


def test_adopted_own_items_win_origin(tmp_path):
    """직접 글에 같은 번호 항목이 있으면 직접 글 항목(origin=own)이 우선 — 붙여 넣은 글 항목은 pasted_adopted."""
    r = reg(tmp_path, "위 내용대로 하되\n1. 로그인 오류를 수정해.\n" + paste())
    e = r[0]
    assert e["origin"] == "pasted_adopted"
    origins = {i["text"]: i["origin"] for i in e["items"]}
    assert origins["로그인 오류를 수정해."] == "own"
    assert origins["시험을 추가해."] == "pasted_adopted"


def test_order_reversed_paste_first(tmp_path):
    r = reg(tmp_path, paste() + "\n\n이대로 해줘")
    assert len(r) == 1 and r[0]["origin"] == "pasted_adopted"


# ── b) 붙여 넣기만 ────────────────────────────────────────────────────────────
def test_pasted_only_directive_lower_priority(tmp_path):
    r = reg(tmp_path, "\n\n" + paste())
    assert len(r) == 1
    assert r[0]["origin"] == "pasted_only" and r[0]["priority"] == 2
    assert r[0]["pasted_ref"]["directive"] is True


# ── 직접 요청은 origin 표시 없음 (기존 계약 유지) ─────────────────────────────────
def test_unmarked_same_text_is_plain_own(tmp_path):
    r = reg(tmp_path, "이대로 해줘\n" + PASTE_BODY)
    assert len(r) == 1 and "origin" not in r[0] and "pasted_ref" not in r[0]


def test_direct_instruction_without_adoption_not_linked(tmp_path):
    r = reg(tmp_path, "로그인 화면 오류를 수정해줘\n" + paste())
    assert len(r) == 1 and "origin" not in r[0]   # 직접 글만 분류 (붙여 넣은 글은 참고 자료)


# ── e) 직접 중단·한도 즉시 반영 ───────────────────────────────────────────────
def test_direct_limit_applies_without_registering(tmp_path):
    reg(tmp_path, "로그인 화면 오류를 수정해줘")
    r = reg(tmp_path, "50%에서 멈춰\n" + paste())
    assert len(r) == 1                       # 새 요청 없음 (붙여 넣은 지시는 채택 표현이 없으니 연결 안 함)
    assert r[0].get("report_mode") == "stop"   # 기존 _apply_mode_only 경로로 즉시 반영


# ── c) 등록하지 않는 입력 ─────────────────────────────────────────────────────
def test_long_question_with_paste_not_registered(tmp_path):
    q = ("이대로 해줘도 되는지 궁금한데, 이 지시문이 지금 구조와 충돌하지 않는지 먼저 따져 보고 싶어서 "
         "물어보는 건데 어떻게 생각해?\n" + paste())
    assert reg(tmp_path, q) == []


def test_cancel_with_paste_not_registered(tmp_path):
    assert reg(tmp_path, "이거 취소해\n" + paste()) == []


def test_agent_notification_with_adoption_words_not_registered(tmp_path):
    n = "<task-notification>\n<status>completed</status>\n이대로 해줘 반영해\n" + paste() + "\n</task-notification>"
    assert reg(tmp_path, n) == []


def test_pasted_report_not_adopted(tmp_path):
    rep = paste("이번 작업은 완료됐습니다.\n시험 640건이 통과했습니다.\n전파도 끝났습니다.", "r1")
    r = reg(tmp_path, "이대로 해줘\n" + rep)
    assert all("origin" not in e for e in r)   # 보고는 지시가 아니다 — 연결·채택 없음


# ── d) 위조·경계 불명·승인어 ────────────────────────────────────────────────────
def test_unclosed_marker_is_not_adopted(tmp_path):
    prompt = '이대로 해줘\n<pasted_content id="x">\n' + PASTE_BODY   # 닫는 표식 없음 = 경계 불명
    r = reg(tmp_path, prompt)
    assert all(e.get("origin") != "pasted_adopted" for e in r)


def test_pasted_risk_words_add_approval_never_relax(tmp_path):
    r = reg(tmp_path, "이대로 해줘\n" + paste("대상: C:\\x\n운영 DB 를 삭제해.\n"))
    assert r[0]["origin"] == "pasted_adopted" and r[0]["status"] == "approval_required"
    assert "운영" in r[0]["approval_reasons"] or "운영 db" in r[0]["approval_reasons"]


def test_pasted_negation_does_not_relax_own_risk(tmp_path):
    r = reg(tmp_path, "운영 db 삭제해줘 이대로\n" + paste("대상: C:\\x\n삭제는 금지한다.\n1. 점검해.\n"))
    assert r[0]["status"] == "approval_required"   # 붙여 넣은 글의 «금지» 가 직접 글의 위험 판정을 풀지 않는다


def test_approval_word_inside_paste_is_not_approval(monkeypatch):
    """원문에 승인어가 있어도 붙여 넣은 글·채택 문장은 승인이 아니다 (승인어는 글 전체가 단독일 때만)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ua_under_test", str(ROOT / ".claude" / "hooks" / "prompt" / "user_approval.py"))
    ua = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ua)
    import hashlib
    syn = "가짜" + "승인어" + "Q7"   # 합성 승인어 (e108e6c0)
    monkeypatch.setenv("ORCH_APPROVAL_WORD_SHA256", hashlib.sha256(syn.encode("utf-8")).hexdigest())
    assert ua.is_approval_word(syn) is True
    assert ua.is_approval_word("이대로 해줘\n" + paste(syn)) is False
    assert ua.is_approval_word(paste(syn)) is False


# ── 판정 함수 단위 (격리 · 파일 쓰기 없음) ───────────────────────────────────────
def test_intent_text_contract_unchanged():
    m = _hook_module()
    assert m._intent_text(paste())[1] == "pasted_directive"          # 1) 붙여 넣기만 + 지시 표지
    assert m._intent_text("50%에서 멈춰\n" + paste()) == ("50%에서 멈춰", "own")   # 2) 직접 글만
    assert m._intent_text("이대로 해줘\n" + paste()) == ("이대로 해줘", "own")      # 3) 분류는 직접 글 (연결은 _adopted_paste)
    assert m._intent_text("이대로 해줘\n" + PASTE_BODY)[1] == "own"                 # 4) 표식 없음
    assert m._adopted_paste("이대로 해줘\n" + paste())[0] == "pasted_adopted"
    assert m._adopted_paste("50%에서 멈춰\n" + paste()) is None
    assert m._adopted_paste("이대로 해줘\n" + PASTE_BODY) is None
