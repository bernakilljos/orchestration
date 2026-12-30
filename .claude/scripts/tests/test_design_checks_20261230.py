"""12-30 10분 점검(설계 검증 7~10회차 · 결함 점검 8·12회차)에서 재현된 결함의 회귀 시험."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPTS = KIT / ".claude" / "scripts"
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(SCRIPTS / "lib"))
import _common  # noqa: E402
import ledger_auto_register as lg  # noqa: E402
import redact  # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location("dc_" + name.replace("-", "_"), SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── 의도 해석 ──
@pytest.mark.parametrize("p", ["삭제하지 마. 오류 수정해 설명해줘", "배포하지 마. 버그 고쳐 알려줘", "커밋은 하지 마. 로그인 버그 잡아 설명해줘",
                               "문구는 바꾸지 마 버튼 고쳐 설명해줘", "배포하지 마. 버그 고치고 알려줘"])
def test_task_followed_by_tell_is_work(p):
    assert not _common.is_tell_only(p) and lg._classify(p) == "execute"


@pytest.mark.parametrize("p", ["DB 구조에 대해 설명해줘, 수정은 하지마", "수정하지 말고 어제 고쳐 놓은 것만 설명해줘", "이해 안 되니 설명해 줘. 수정은 하지마"])
def test_explain_only_stays_question(p):
    assert _common.is_tell_only(p) and lg._classify(p) == "question"


@pytest.mark.parametrize("p", ["배포하지 마", "그거 하지 마 그냥 둬"])
def test_plain_ban_stays_cancel(p):
    assert lg._classify(p) == "cancel"


@pytest.mark.parametrize("head", ['<agent-message from="a1">', "[SYSTEM NOTIFICATION - NOT USER INPUT]", "Another Claude session sent a message:", "<task-notification>"])
def test_machine_message_is_not_the_user(head):
    p = head + "\n왜 또 안 돼 install 해"
    assert _common.is_loop_prompt(p) and _common.is_loop_prompt_raw(json.dumps({"prompt": p}, ensure_ascii=False))
    assert not _common.is_loop_prompt("이 글 봐줘 " + p)


# ── 줄여 쓴 key 의 결정문 (ccbeb1aa) ──
ITEM = "0123456789abcdef"


@pytest.mark.parametrize("n", [8, 12, 16])
@pytest.mark.parametrize("word", ["모르는말", "초벌", "낭설", "회람", "가짜뉴스"])
def test_unknown_word_before_short_key_is_refused(n, word):
    m = _load("ai-collab-report")
    assert not m._decision_section_names([f"- {word} {ITEM[:n]} 로그 기준 수용"], ITEM, {"로그"}, {"로그", "명령"})


@pytest.mark.parametrize("n", [8, 12, 16])
@pytest.mark.parametrize("lead", ["", "사용자 결정 ", "[x] "])
def test_plain_decision_on_short_key_is_kept(n, lead):
    m = _load("ai-collab-report")
    assert m._decision_section_names([f"- {lead}{ITEM[:n]} 로그 기준 수용"], ITEM, {"로그"}, {"로그", "명령"})


@pytest.mark.parametrize("n", [8, 12, 16])
@pytest.mark.parametrize("head,want", [("USER-DECISION-R9502", True), ("USER-DECISION-R375-2", True), ("USER-DECISION-SAMPLE", False), ("USER-DECISION-초안", False)])
def test_numbered_section_title_is_a_known_lead(n, head, want):
    m = _load("ai-collab-report")
    assert m._decision_section_names([f"## {head} — {ITEM[:n]} 로그 기준은 요약 증거로 종결 인정"], ITEM, {"로그"}, {"로그", "명령"}) is want


# ── 해결 확정은 실제로 통과한 시험만 (e580e73d) ──
@pytest.mark.parametrize("body,want", [
    ("def test_x():\n    assert True\n", True), ("import pytest\n@pytest.mark.skip\ndef test_x():\n    assert True\n", False),
    ("import pytest\n@pytest.mark.xfail\ndef test_x():\n    assert False\n", False), ("import pytest\n@pytest.mark.xfail\ndef test_x():\n    assert True\n", False)],
    ids=["pass", "skip", "xfail", "xpass"])
def test_only_a_passing_test_confirms_a_fix(tmp_path, monkeypatch, body, want):
    (tmp_path / "t_x.py").write_text(body, encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert _load("recurrence-tracker")._run_regression_test("t_x.py::test_x")[0] is want


# ── 관제: 서버가 없을 때 동시에 열어도 탭 1개 (3fec6744) ──
def test_parallel_open_without_server_opens_one_tab(tmp_path):
    shutil.copytree(SCRIPTS / "lib", tmp_path / ".claude/scripts/lib", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / ".claude/state").mkdir()
    caller = tmp_path / "caller.py"
    caller.write_text(f"""import importlib.util, sys, time
s = importlib.util.spec_from_file_location("wc", {str(SCRIPTS / 'web-control.py')!r})
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
time.sleep(float(sys.argv[1]))
def b(u):
    open(sys.argv[2], "a").write("x\\n"); return True
print(m.open_control("R1", browser=b, wait_s=20)["ok"])
""", encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCH_WEB_CONTROL_IDLE_S": "4"}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    info, counts = tmp_path / ".claude/state/web-control.json", []
    for i in range(3):                                     # 1회 = 서버 없음 · 2·3회 = 내려간 뒤 다시 뜸
        log = tmp_path / f"opened{i}.txt"
        ps = [subprocess.Popen([sys.executable, "-X", "utf8", str(caller), str(d), str(log)], env=env, stdout=subprocess.PIPE, text=True, creationflags=flags)
              for d in (0, 0, 0.15, 0.3)]
        assert [p.communicate(timeout=90)[0].strip() for p in ps] == ["True"] * 4
        counts.append(len(log.read_text().split()))
        end = time.time() + 120
        while info.exists() and time.time() < end:         # 띄운 서버가 스스로 내려갈 때까지
            time.sleep(0.3)
        assert not info.exists()
    assert counts == [1, 1, 1]


# ── 가림 ──
@pytest.mark.parametrize("text,leak", [
    ("<ApiKeyValue>ab12cd34ef</ApiKeyValue>", "ab12cd34ef"), ("<pwd>/S3cret" + "pw!</pwd>", "S3cret"), ("<password><value>hunt" + "er2</value></password>", "hunter2"),
    ("tel-010-1234-" + "5678", "5678"), ("4111.1111.1111." + "1111", "1111.1111"), ("no.41111111" + "11111111", "11111111"), ("900101–1" + "234567", "234567")])
def test_more_personal_forms_are_hidden(text, leak):
    out = redact.mask(text)
    assert leak not in out and redact.mask(out) == out


@pytest.mark.parametrize("t", ["<pwd>/home/app</pwd>", "1.2.3.4", "10.20.30.40:8080", "no.12", "<value>plain</value>"])
def test_ordinary_text_is_kept(t):
    assert redact.mask(t) == t


# ── 상태 점검 ──
def test_unmeasured_extensions_are_not_normal(tmp_path, monkeypatch):
    m = _load("health-check")
    monkeypatch.setattr(m.os.path, "expanduser", lambda p: str(tmp_path) if p == "~" else p)
    monkeypatch.setenv("APPDATA", str(tmp_path / "none"))
    r = m.check_vscode_extensions(str(tmp_path))
    assert (r["ok"], r["value"]) == (False, "미측정")


_OK = {"complete": True, "status": "complete", "scope": "all", "held": {}, "verification": {}}


@pytest.mark.parametrize("rec,age,txn,want", [
    (_OK, 0, False, (True, "0일 전 받음")), (_OK, 8, False, (False, "8일 전 받음")),
    (_OK, 0, True, (False, "받다가 끝나지 않음")),
    ({**_OK, "scope": ["a.py"]}, 0, False, (False, "일부만 받음")),
    ({**_OK, "complete": False, "status": "partial", "held": {"pinned": ["x"]}}, 0, False, (True, "0일 전 받음")),
    ({**_OK, "complete": False, "status": "partial", "held": {"changed-held": ["x"]}}, 0, False, (False, "받다가 끝나지 않음")),
    ({**_OK, "complete": False, "status": "partial", "held": {"pinned": ["x"]}, "verification": {"recovery_pending": 1}}, 0, False, (False, "받다가 끝나지 않음")),
    ({**_OK, "complete": False, "status": "failed"}, 0, False, (False, "받다가 끝나지 않음")),
    ({"at": None}, 0, False, (False, "미측정")), ("{", 0, False, (False, "미측정")), ([], 0, False, (False, "미측정")),
    (None, 0, False, (False, "0/3"))])
def test_health_propagation_on_the_receiving_side(tmp_path, monkeypatch, rec, age, txn, want):
    """전파를 받은 곳은 보낸 로그가 없어도 받은 기록으로 판정한다 (파일 수정 시각이 아니라 기록 안의 시각)."""
    m = _load("health-check")
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    if txn:
        (st / "kit-merge-txn" / "r1").mkdir(parents=True)
    if rec is not None:
        if isinstance(rec, dict):
            rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - age * 86400 - 60)), **rec}
        (st / "kit-merge-provenance.json").write_text(rec if isinstance(rec, str) else json.dumps(rec), encoding="utf-8")
    r = m.check_propagation()
    assert (r["ok"], r["value"]) == want


def test_health_report_names_every_axis_in_korean(tmp_path, monkeypatch):
    """보고서에 stop_gate·golden 같은 내부 키가 그대로 나왔다 (상태 파일의 키는 그대로 둔다)."""
    import re
    m = _load("health-check")
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    for name in [n for n in dir(m) if n.startswith("check_")]:
        monkeypatch.setattr(m, name, lambda *a, **k: {"ok": False, "value": "0", "detail": "내용"})
    text = open(m.gen_report({"score": 0, "checks": m.run_all_checks()}), encoding="utf-8").read()
    names = re.findall(r"^- (.+?): ", text, re.M)
    assert len(names) == 20 and [n for n in names if not re.search("[가-힣]", n)] == []
