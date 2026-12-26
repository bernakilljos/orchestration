"""R375 12-22 e108e6c0 (사용자 긴급 «승인 비밀 문구 출력 금지»).

승인어 원문을 안내·오류·재시도 문구와 소스·시험에 두지 않는다 — 판정은 sha256 대조만.
실제 승인어는 이 시험에도 없다: 합성 승인어로 판정 경로를 확인하고, 실제 값 누출은
«출력의 모든 부분 문자열 해시 ≠ 기본 해시» 로 확인한다 (값을 몰라도 검사 가능).
"""
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
UA_PATH = ROOT / ".claude" / "hooks" / "prompt" / "user_approval.py"
SYN = "가짜" + "승인어" + "Q7"


def _load():
    spec = importlib.util.spec_from_file_location("ua_secret_free", str(UA_PATH))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _real_hash():
    """실제 승인어 해시 — 12-23 부터 소스에 없고 PC별 로컬 파일에만 (환경 변수 덮어쓰기와 무관하게 파일을 직접 읽음). 없으면 None."""
    f = ROOT / ".claude" / "state" / "approval-word.sha256"
    try:
        v = f.read_text(encoding="utf-8").strip().lower()
    except (OSError, ValueError):
        return None
    return v if re.fullmatch(r"[0-9a-f]{64}", v) else None


def _leaks_default(ua, text):
    """출력 안에 실제 승인어와 해시가 같은 부분 문자열이 있으면 True (실제 해시가 없는 PC·CI 는 검사 불가 = False · 아래 전용 시험이 skip 으로 드러냄)."""
    real = _real_hash()
    if not real:
        return False
    t = text or ""
    for i in range(len(t)):
        for j in range(i + 1, min(len(t), i + 12) + 1):
            if _sha(t[i:j]) == real:
                return True
    return False


def test_real_hash_available_for_leak_scan():
    """누출 검사가 실제로 돌았는지 드러냄 — 로컬 해시 없는 PC·CI 에서는 skip(통과 아님)."""
    if not _real_hash():
        pytest.skip("로컬 승인어 해시 없음 — 실제 승인어 누출 검사 불가 (set-word 뒤 가능)")


class _Ctx:
    def __init__(self, prompt, sid="s-secret"):
        self._d = {"user_prompt": prompt, "session_id": sid, "transcript_path": ""}
        self.project_dir = str(ROOT)

    def field(self, *names):
        for n in names:
            if self._d.get(n):
                return self._d[n]
        return None

    def has_plugins(self):
        return True


class _Gate:
    USER_APPROVER = "user"
    APPROVAL_TTL_SEC = 1800

    def __init__(self, waiting=None, fail=False, raise_list=False):
        self.waiting, self.fail, self.raise_list, self.approved = waiting or [], fail, raise_list, []

    def list_waiting(self):
        if self.raise_list:
            raise RuntimeError("db locked")
        return self.waiting

    def approve(self, tid, who):
        self.approved.append(tid)
        return {"error": "consumed"} if self.fail else {"ok": True}


@pytest.fixture()
def ua(monkeypatch):
    monkeypatch.setenv("ORCH_APPROVAL_WORD_SHA256", _sha(SYN))
    m = _load()
    monkeypatch.setattr(m, "scheduled_by_agent", lambda *a, **k: False)
    return m


def test_source_has_no_plain_word_constant():
    src = UA_PATH.read_text(encoding="utf-8")
    assert "APPROVAL_WORD =" not in src                       # 원문 상수 제거
    assert not re.search(r"[0-9a-f]{64}", src)               # 12-23: 해시도 소스에 두지 않음 (공개 저장소 사전 대입 역산 방지)
    assert _load()._DEFAULT_WORD_SHA256 == ""


@pytest.mark.parametrize("gate_kw", [
    {"waiting": [{"session": "s-secret", "age_sec": 5, "task_id": "appr-aaaa"}]},              # 정상 승인
    {"waiting": [{"session": "s-secret", "age_sec": 5, "task_id": "appr-aaaa"}], "fail": True},  # 처리 실패(재입력 안내)
    {"waiting": []},                                                                        # 대기 없음
    {"raise_list": True},                                                                   # 목록 오류
])
def test_messages_never_echo_word(ua, monkeypatch, gate_kw):
    g = _Gate(**gate_kw)
    monkeypatch.setattr(ua, "_gate", lambda ctx: g)
    out = ua.run(_Ctx(f"  {SYN}. "))
    assert out and out.startswith("[사용자 승인]")
    assert SYN not in out                                    # 합성 값도 안내에 안 나옴
    assert not _leaks_default(ua, out)                       # 실제 값도 안 나옴
    if gate_kw.get("waiting") and not gate_kw.get("fail"):
        assert g.approved == ["appr-aaaa"]                   # 승인 동작은 그대로


def test_judgement_unchanged_for_forms(ua):
    assert ua.is_approval_word(SYN) and ua.is_approval_word(f"\t{SYN}!~ ")
    for bad in (f"{SYN}?", f"{SYN} 맞아", f"{SYN}\n{SYN}", f"{SYN}{SYN}", "", "   ", f"«{SYN}»"):
        assert ua.is_approval_word(bad) is False, repr(bad)


def test_malformed_override_fails_closed(monkeypatch):
    monkeypatch.setenv("ORCH_APPROVAL_WORD_SHA256", "not-a-hash")
    m = _load()
    assert m.is_approval_word(SYN) is False
    assert m._word_sha256() == ""


def test_local_file_override_and_default(monkeypatch, tmp_path):
    monkeypatch.delenv("ORCH_APPROVAL_WORD_SHA256", raising=False)
    m = _load()
    monkeypatch.setattr(m, "_WORD_FILE", str(tmp_path / "missing.sha256"))
    assert m._word_sha256() == ""                            # 12-23: 덮어쓰기·로컬 파일 없으면 승인어 없음 (fail closed · 소스 기본 해시 제거)
    assert m.is_approval_word(SYN) is False
    f = tmp_path / "approval-word.sha256"
    f.write_text(_sha(SYN) + "\n", encoding="utf-8")
    monkeypatch.setattr(m, "_WORD_FILE", str(f))
    assert m.is_approval_word(SYN) is True                   # 사용자 교체 반영


def test_set_word_cli_stores_hash_only(monkeypatch, tmp_path, capsys):
    m = _load()
    f = tmp_path / "state" / "approval-word.sha256"
    monkeypatch.setattr(m, "_WORD_FILE", str(f))
    import getpass
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": SYN)
    assert m._set_word() == 0
    body = f.read_text(encoding="utf-8")
    out = capsys.readouterr().out
    assert SYN not in body and SYN not in out                # 값은 저장·출력 안 함
    assert body.strip() == _sha(SYN)


def test_docs_and_commands_do_not_contain_word():
    """사용자 안내 정본(명령·skill·룰·guide)에 실제 승인어가 없다 (해시 대조로 검사)."""
    real = _real_hash()
    if not real:
        pytest.skip("로컬 승인어 해시 없음 — 문서 누출 검사 불가")
    paths = [ROOT / ".claude" / "commands" / "approve.md", ROOT / ".claude" / "commands" / "approvals.md",
             ROOT / ".claude" / "rules" / "approval-gate-rules.md", ROOT / ".claude" / "rules" / "approval-gate-rules-kit.md",
             ROOT / "guide.txt"]
    paths += list((ROOT / "plugins").rglob("*approval*.md")) + list((ROOT / ".claude" / "skills").rglob("*approval*.md"))
    for p in paths:
        if p.is_file():
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                for tok in re.findall(r"[가-힣]{2,8}", line):
                    for i in range(len(tok)):
                        for j in range(i + 2, len(tok) + 1):
                            assert _sha(tok[i:j]) != real, f"{p.name}: 승인어 원문 포함"


def test_unreadable_word_file_fails_closed_not_default(monkeypatch, tmp_path):
    """e108e6c0 보완(ca24e814): 파일 있음 + 못 읽음(폴더·인코딩 손상) = 승인어 없음 · 파일 없음만 기본 해시."""
    monkeypatch.delenv("ORCH_APPROVAL_WORD_SHA256", raising=False)
    m = _load()
    d = tmp_path / "approval-word.sha256"
    d.mkdir()                                                 # 같은 이름의 폴더 = open 실패(IsADirectory/PermissionError)
    monkeypatch.setattr(m, "_WORD_FILE", str(d))
    assert m._word_sha256() == ""
    assert m.is_approval_word(SYN) is False
    bad = tmp_path / "broken.sha256"
    bad.write_bytes(b"\xff\xfe\xfa not utf8")                # 인코딩 손상 = 종전 훅 예외
    monkeypatch.setattr(m, "_WORD_FILE", str(bad))
    assert m._word_sha256() == ""
    monkeypatch.setattr(m, "_WORD_FILE", str(tmp_path / "missing.sha256"))
    assert m._word_sha256() == ""                             # 부재 = 승인어 없음 (12-23 · 소스 기본 해시 제거)
