"""request-ledger CLI 문자열 인자 CR·공백 정규화 (12-23 · 반복 실패 실기록 4bcf3257:2657).

결함 [확인]: Windows 파이썬이 쓴 후보 목록(CRLF)을 줄 단위로 넘기면 ID 끝에 \\r → hold-next 54건 전부
«후보 ID(R<n>@<key>) 형식» 거부 (종료 코드는 반복문이 모으지 않아 0). 같은 입력 경로가 모든 하위 명령에 있다.
"""
import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"


def _mod():
    spec = importlib.util.spec_from_file_location("rl_args_crlf", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_hold_next_id_with_cr_is_normalized(monkeypatch):
    m = _mod()
    got = {}
    monkeypatch.setattr(m, "cmd_hold_next", lambda cid, reason, blocked=False: got.update(cid=cid, reason=reason) or 0)
    monkeypatch.setattr(sys, "argv", ["request-ledger.py", "hold-next", "R375@abcdef0123456789\r",
                                      "--reason", "개발 단계 완료: 측정 코드 작성\r"])
    try:
        m.main()
    except SystemExit:
        pass
    assert got["cid"] == "R375@abcdef0123456789"
    assert got["reason"] == "개발 단계 완료: 측정 코드 작성"
