"""12-24 사용자 결정 «승인어 한 번이면 계속 · 결국 무조건 · 300000000시간» — 승인어 위임 모드.

완료 조건 (사용자 원문):
 (a) 승인어 입력 → 그 뒤에 생긴 삭제 요청이 다시 묻지 않고 실행된다 (훅 판정 None = 통과)
 (b) «위임 해제» 입력 뒤에는 다시 묻는다 (rc=2)
 (c) 자동 승인 건이 로그에 DELEGATED 로 남는다
 (d) 위임 전 요청·위임 후 요청·해제 후 요청 = 승인 / 자동 승인 / 대기
실제 승인어는 시험에 두지 않는다 (12-22 e108e6c0) — 합성 낱말의 해시로 대조.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_approval_gate_p0 import _tid, agd, gate, tmp_root  # noqa: F401,E402 — tmp_root 는 fixture

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import user_approval as ua  # noqa: E402

SID = "dddddddd-1111-2222-3333-444444444444"
OTHER = "eeeeeeee-1111-2222-3333-444444444444"
WORD = "합성" + "위임어" + "Z9"


@pytest.fixture(autouse=True)
def _synthetic_word(monkeypatch):
    monkeypatch.setenv("ORCH_APPROVAL_WORD_SHA256", hashlib.sha256(WORD.encode("utf-8")).hexdigest())


def _e(text, sid=SID, ago=0.0, kind="human"):
    ts = datetime.now(timezone.utc) - timedelta(seconds=ago)
    return {"type": "user", "origin": {"kind": kind}, "sessionId": sid, "timestamp": ts.isoformat(),
            "message": {"content": text}}


def _transcript(tmp_path: Path, entries) -> str:
    p = tmp_path / ("t_" + uuid.uuid4().hex[:6] + ".jsonl")
    p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in entries), encoding="utf-8")
    return str(p)


def _active(tmp_path, entries, sid=SID, now=None):
    return agd.delegation_active({"transcript_path": _transcript(tmp_path, entries), "session_id": sid}, now)


# ── 판정 함수 경계 ──
def test_no_word_is_not_delegated(tmp_path):
    assert _active(tmp_path, []) is False
    assert _active(tmp_path, [_e("이거 지워")]) is False


def test_word_typed_by_human_turns_on(tmp_path):
    assert _active(tmp_path, [_e(WORD, ago=60)]) is True


def test_release_after_word_turns_off_and_word_again_turns_on(tmp_path):
    assert _active(tmp_path, [_e(WORD, ago=60), _e("위임 해제", ago=30)]) is False
    assert _active(tmp_path, [_e(WORD, ago=90), _e("위임 해제", ago=60), _e(WORD, ago=10)]) is True


def test_not_human_or_other_session_or_mixed_text_is_ignored(tmp_path):
    assert _active(tmp_path, [_e(WORD, kind="agent")]) is False                  # 사람 입력 아님 (예약·하위 작업)
    assert _active(tmp_path, [_e(WORD, sid=OTHER)]) is False                     # 다른 세션
    assert _active(tmp_path, [_e(WORD + " 했자나")]) is False                    # 다른 글이 붙음
    assert _active(tmp_path, [_e(f"<pasted_content id='1'>{WORD}</pasted_content id='1'>")]) is False
    assert agd.delegation_active({"transcript_path": "", "session_id": SID}) is False      # 기록 없음 = 묻는 쪽
    assert agd.delegation_active({"transcript_path": _transcript(tmp_path, [_e(WORD)]), "session_id": ""}) is False


def test_ttl_is_300000000_hours(tmp_path):
    assert agd.DELEGATION_TTL_SEC == 300_000_000 * 3600
    t = _transcript(tmp_path, [_e(WORD)])
    far = time.time() + agd.DELEGATION_TTL_SEC + 120
    assert agd.delegation_active({"transcript_path": t, "session_id": SID}, now=far) is False
    assert agd.delegation_active({"transcript_path": t, "session_id": SID}, now=time.time() + 3600 * 24 * 365) is True


# ── 훅 전체 흐름 (d) ──
def _ctx(cmd, cwd, transcript):
    payload = {"tool_name": "PowerShell", "tool_input": {"command": cmd}, "cwd": cwd,
               "transcript_path": transcript, "session_id": SID}
    c = _common.Ctx(json.dumps(payload, ensure_ascii=False))
    c.project_dir = str(KIT)
    return c


def _rm(d: Path) -> str:
    return "python -c \"import shutil; shutil.rmtree(r'%s')\"" % d


def _dir(root: Path) -> Path:
    d = root / ("del_" + uuid.uuid4().hex[:8])
    d.mkdir()
    (d / "a.txt").write_text("x", encoding="utf-8")
    return d


def test_before_on_after_release_three_states(tmp_root, tmp_path):
    before, after, released = _dir(tmp_root), _dir(tmp_root), _dir(tmp_root)
    # 1) 위임 전: 요청이 생기고 묻는다 (대기)
    r = agd.run(_ctx(_rm(before), str(tmp_root), _transcript(tmp_path, [])))
    assert r is not None and r.rc == 2
    t_before = _tid(r)
    assert gate.status(t_before)["approval_state"] == "waiting"
    # 2) 승인어 입력 뒤 새 요청: 묻지 않고 통과 + DELEGATED 기록 + 승인자 user-delegated
    on = _transcript(tmp_path, [_e(WORD, ago=5)])
    assert agd.run(_ctx(_rm(after), str(tmp_root), on)) is None
    rows = [w for w in gate.list_waiting()]
    assert all(after.name not in (w.get("command_preview") or "") for w in rows)
    log = (tmp_root / ".claude" / "logs" / "approval-gate.log")
    logs = list((tmp_root / ".claude").rglob("approval-gate*.log"))
    text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in logs)
    assert "DELEGATED" in text and after.name in text, (log, [str(p) for p in logs])
    # 3) 위임 해제 뒤 새 요청: 다시 묻는다
    off = _transcript(tmp_path, [_e(WORD, ago=20), _e("위임 해제", ago=5)])
    r3 = agd.run(_ctx(_rm(released), str(tmp_root), off))
    assert r3 is not None and r3.rc == 2
    assert gate.status(_tid(r3))["approval_state"] == "waiting"
    assert before.exists() and after.exists() and released.exists()        # 훅은 판정만 · 파일은 그대로


def test_hard_denied_form_still_blocked_under_delegation(tmp_root, tmp_path):
    d = _dir(tmp_root)
    on = _transcript(tmp_path, [_e(WORD, ago=5)])
    r = agd.run(_ctx("Remove-Item -Recurse -Force -LiteralPath '%s'" % d, str(tmp_root), on))
    assert r is not None and r.rc == 2 and "고정 차단" in r.err


# ── 사용자 화면 문구 (4·6) ──
class _FakeCtx:
    def __init__(self, prompt, plugins=True):
        self._p, self._plug, self.project_dir = prompt, plugins, str(KIT)

    def has_plugins(self):
        return self._plug

    def field(self, *names):
        return self._p if ("prompt" in names or "user_prompt" in names) else ""


def test_release_word_message_and_not_kit_folder_notice():
    assert "위임 꺼짐" in (ua.run(_FakeCtx("위임 해제")) or "")
    assert ua.run(_FakeCtx(WORD, plugins=False)) == "[사용자 승인] 승인어 처리 불가: 키트 폴더 아님 (plugins/ 없음)"
    assert ua.run(_FakeCtx("아무 말", plugins=False)) is None


# ── 12-24 Opus 감사 보완 (#1 품질 · #2 · #8 · #9) ──
def test_audit2_line_without_session_id_is_not_evidence(tmp_path):
    e = _e(WORD, ago=5)
    e.pop("sessionId")
    assert _active(tmp_path, [e]) is False                     # 종전: 세션 id 없는 줄도 받아 위조 한 줄로 위임이 켜졌다


@pytest.mark.parametrize("off", ["위임 해제해", "위임 꺼줘", "위임모드 끄기", "위임 그만", "위임 해제하고 배포도 해줘"])
def test_audit8_release_variants_turn_off(tmp_path, off):
    assert _active(tmp_path, [_e(WORD, ago=30), _e(off, ago=5)]) is False


@pytest.mark.parametrize("not_off", ["위임 해제하지 마", "위임 해제?", "위임 중이야"])
def test_audit8_negation_or_question_does_not_turn_off(tmp_path, not_off):
    assert _active(tmp_path, [_e(WORD, ago=30), _e(not_off, ago=5)]) is True


def test_audit9_delegated_row_evidence_follows_delegation(tmp_root, tmp_path):
    tid = gate.new_request("x", "data_loss", "d", None, "base-a9", "scope-a9", session=SID)
    assert not gate.approve(tid, gate.DELEGATED_APPROVER).get("error")
    st = gate.status(tid)
    on = {"transcript_path": _transcript(tmp_path, [_e(WORD, ago=5)]), "session_id": SID}
    off = {"transcript_path": _transcript(tmp_path, [_e(WORD, ago=30), _e("위임 해제", ago=5)]), "session_id": SID}
    assert agd.human_approval_seen(on, tid, st) is True
    assert agd.human_approval_seen(off, tid, st) is False      # 종전: 위임 승인 행은 근거 없음으로 다시 물었다


def test_audit1_word_approves_request_made_before_it(tmp_root, tmp_path):
    d = _dir(tmp_root)
    r = agd.run(_ctx(_rm(d), str(tmp_root), _transcript(tmp_path, [])))
    tid = _tid(r)
    out = ua.run(_SessCtx(WORD, _transcript(tmp_path, [])))
    assert tid in (out or "") and gate.status(tid)["approval_state"] == "approved" and "위임 켜짐" in out


class _SessCtx(_FakeCtx):
    def field(self, *names):
        if "session_id" in names:
            return SID
        if "transcript_path" in names:
            return self._tr
        return super().field(*names)

    def __init__(self, prompt, tr):
        super().__init__(prompt)
        self._tr = tr


def test_audit2_transcript_write_is_hard_blocked(tmp_root, tmp_path):
    tr = _transcript(tmp_path, [])
    for cmd in ("echo x >> " + tr, "tee -a " + tr, "Add-Content -Path " + tr + " -Value x"):
        r = agd.run(_ctx(cmd, str(tmp_root), tr))
        assert r is not None and r.rc == 2 and "세션 기록 보호" in r.err, cmd
    assert agd.transcript_write_target("grep human " + tr, {"transcript_path": tr}) == ""   # 읽기는 통과
