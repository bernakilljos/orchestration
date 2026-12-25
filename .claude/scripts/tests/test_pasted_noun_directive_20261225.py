"""12-25 결함 점검 #1 — 붙여 넣은 검토자 지시가 명사형 종결(«~하기»·«~않기»·«쓰기»·«금지»)이면 보고로 분류돼
원장에 등록되지 않았다 (ledger-raw 21:40 «[전파 대상의 게이트 가볍게]» pasted_report/skipped_non_exec).

정본 = hooks/prompt/ledger_auto_register._pasted_kind. 약한 표지 규칙(평서 지시와 같음): 2줄 이상이고 보고 문장보다 많을 때만.
환경 변수 LAR_HOOK 로 옛 판 사본을 넣어 역검증한다.
"""
import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("LAR_HOOK") or ROOT / ".claude" / "hooks" / "prompt" / "ledger_auto_register.py")


def _mod():
    spec = importlib.util.spec_from_file_location("lar_noun_t", HOOK)
    m = importlib.util.module_from_spec(spec)
    import sys
    sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    spec.loader.exec_module(m)
    return m


REVIEWER = """[전파 대상의 게이트 가볍게 — 검토자]
1. 키트 판정 수정: 두 기준을
   공용 함수 하나로 만들어 같이 쓰기
2. 하위 폴더에 test_*.py 가 하나라도 있으면 설치하지 않기.
   이미 심어진 대상은 목록만 보고하고, 고치는 것은 사용자 승인 뒤
3. 결제·로그인 코드는 관련 시험 없으면 통과 금지
4. 키트에서 받은 파일만 바뀐 커밋은 대상에서 다시 시험하지 않기
순서: B10 다음"""


def test_noun_form_reviewer_directive_is_directive():
    assert _mod()._pasted_kind(REVIEWER) == "pasted_directive"


def test_report_with_single_noun_line_stays_report():
    rep = ("게이트를 돌렸습니다.\n실패는 0건입니다.\n전파도 끝났습니다.\n남은 것: 문서 쓰기")
    assert _mod()._pasted_kind(rep) == "pasted_report"


def test_noun_in_middle_of_sentence_not_counted():
    rep = ("메모리 크기가 커서 일기 기록이 늦었습니다.\n쓰기 속도는 정상입니다.")
    assert _mod()._pasted_kind(rep) == "pasted_report"


# ── 결함 점검 #2: 줄마다 따로 들어온 여러 줄 지시의 번호 항목 ──
import json as _json
import subprocess as _sp
import sys as _sys


def _reg(tmp, prompt, sid="s1"):
    (tmp / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp), "PYTHONUTF8": "1", "ORCH_WEB_CONTROL": "0"}
    _sp.run([_sys.executable, "-X", "utf8", str(HOOK)], input=_json.dumps({"prompt": prompt, "session_id": sid}),
            text=True, encoding="utf-8", env=env, capture_output=True, check=True, timeout=90)
    led = tmp / ".claude" / "state" / "request-ledger.json"
    return _json.loads(led.read_text(encoding="utf-8"))["requests"] if led.exists() else []


def test_numbered_line_in_burst_is_registered(tmp_path):
    _reg(tmp_path, "[전파는 모든 솔루션에 동적으로 — 확인]")
    r = _reg(tmp_path, "1. 앞서 준 «게이트 가볍게» 는 로또 전용이 아니라 등록된 모든 대상에 적용.")
    assert any("등록된 모든 대상에 적용" in (e.get("raw") or e.get("text") or _json.dumps(e, ensure_ascii=False)) for e in r), r


def test_numbered_line_alone_stays_deferred(tmp_path):
    """묶음이 아닌(직전 프롬프트 없음 · 다른 세션) 번호 줄은 종전대로 보류."""
    _reg(tmp_path, "[머리줄]", sid="other")
    assert _reg(tmp_path, "1. 등록된 모든 대상에 적용.") == []


# 12-25 설계 검증 #5·#6 반례 (옛 판 실패 → 새 판 통과)
def test_dv_report_with_gi_nouns_is_report():
    """#5 «크기»·«주기» 로 끝나는 보고 줄은 명사형 지시가 아니다."""
    lar = _mod()
    assert lar._pasted_kind("상태 점검 결과\n메모리 사용 크기\n게이트 실행 주기\n확인했습니다.\n") == "pasted_report"


def test_dv_burst_after_long_paste(tmp_path, monkeypatch):
    """#6 직전 프롬프트가 16KB 넘는 긴 붙여넣기여도 2초 뒤 번호 항목은 묶음."""
    import time
    lar = _mod()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    long_text = "".join(chr(0xAC00 + (i * 37) % 11172) for i in range(7000))   # 반복 글자는 가림에서 줄어들어 서로 다른 한글로 (UTF-8 21KB)
    lar._append_raw(long_text + "\n적용해 줘", "S1", "execute", "registered")
    assert (tmp_path / ".claude" / "logs" / "ledger-raw.jsonl").stat().st_size > 16384
    assert lar._in_paste_burst("S1", now=time.time() + 2) is True
