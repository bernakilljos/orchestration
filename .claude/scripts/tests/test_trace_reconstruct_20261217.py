"""자가 재구성(trace.py reconstruct) — 읽기 전용 · 등급·출처 · 반례 (격리 임시 폴더 · 운영 파일에 쓰지 않음).

설계: .ai-collab/design/self-reconstruction-20261217.md A안 §3.1~3.5 (§3.5-2 기존 판정기 수정은 범위 밖).
"""
import hashlib
import importlib.util
import inspect
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TRACE_PY = ROOT / ".claude" / "scripts" / "lib" / "trace.py"
GRADES = ("[관측]", "[유도]", "[추정-글자]", "[추정-시간]", "[UNKNOWN]")
REVIEW_ITEM = "1234567890abcdef"
E1, E2, E3, E4, E5 = "aaaaaaaaaaaaaaa1", "aaaaaaaaaaaaaaa2", "aaaaaaaaaaaaaaa3", "aaaaaaaaaaaaaaa4", "aaaaaaaaaaaaaaa5"
SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
T0 = 1000000000


def _load():
    spec = importlib.util.spec_from_file_location("trace_reconstruct_under_test", str(TRACE_PY))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _git(cwd, *args, when=None):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{when} +0000"
    p = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false"] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _hashes(base: Path) -> dict:
    out = {}
    for p in sorted(base.rglob("*")):
        if p.is_file():
            out[p.relative_to(base).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _other(sha: str) -> str:
    """앞 8자는 같고 9번째 글자가 다른 12자 토큰 (같은 앞자리·다른 SHA 반례)."""
    return sha[:8] + ("0" if sha[8] != "0" else "1") + sha[9:12]


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    base = tmp_path_factory.mktemp("rc_world")
    st, logs, rv = base / ".claude" / "state", base / ".claude" / "logs", base / ".ai-collab" / "reviews"
    for d in (st, logs, rv):
        d.mkdir(parents=True)
    _git(base, "init", "-q")
    (base / "a.txt").write_text("1", encoding="utf-8")
    _git(base, "add", "a.txt")
    _git(base, "commit", "-q", "-m", "c1", when=T0 + 100)
    (base / "a.txt").write_text("2", encoding="utf-8")
    _git(base, "add", "a.txt")
    _git(base, "commit", "-q", "-m", "c2", when=T0 + 500)
    c2, c1 = _git(base, "log", "--format=%H").split()
    tree2 = _git(base, "log", "-1", "--format=%T", c2)
    (base / ".gitignore").write_text(".claude/\n.ai-collab/\n", encoding="utf-8")   # 커밋 안 함 (작업본에만)

    def req(rid, eid, sid, ts, **kw):
        d = {"id": rid, "desc": "본문", "status": "pending", "session_id": sid, "ts_epoch": ts}
        if eid:
            d["event_id"] = eid
        d.update(kw)
        return d
    reqs = [
        req("R1", E1, "S1", T0, status="verified", verification="PARTIAL",
            evidence=f"커밋 {c2[:8]} 반영 · 날짜 20261214", items=[{"i": 1, "state": "open"}, {"i": 2, "state": "done"}]),
        req("R2", E2, "S1", T0 + 400),
        req("R3", E3, "S1", T0 + 900),
        req("R4", E4, "S2", T0 + 450),                       # 다른 세션이 같은 시각대 = 세션 혼합
        req("R5", E5, "S2", T0 + 950),
        req("R6", "", "unknown", T0 + 10),                   # event_id·세션 없음
        req("R7", "bbbbbbbbbbbbbbb1", "S3", T0 + 20),        # R 번호 재사용
        req("R7", "bbbbbbbbbbbbbbb2", "S4", T0 + 30),
        req("R8", "ccccccccccccccc1", str(Path.home() / "work"), T0 + 40, status="token " + SECRET),
        req("R9", "ccccccccccccccc2", "S5", T0 + 50, evidence=f"다른 값 {_other(c2)}"),
        req("R10", "ccccccccccccccc3", "S1", T0 + 1500),
        req("R11", "ccccccccccccccc4", "C:\\Users\\secretuser\\proj", T0 + 60),
    ]
    (st / "request-ledger.json").write_text(json.dumps({"session_id": "S1", "requests": reqs}, ensure_ascii=False), encoding="utf-8")

    def ev(tid, ts, kind="tool", step="Bash", status="success", **kw):
        return json.dumps(dict({"trace_id": tid, "ts": ts, "kind": kind, "step": step, "status": status}, **kw), ensure_ascii=False)
    lines = [
        ev(E1, T0 + 1, kind="request", step="R1", status="start"),
        ev(E1, T0 + 5, detail=json.dumps({"input": f"git show {c1[:8]} # 20261214"})),
        ev(E1, T0 + 6, status="fail", error="exit 1", evidence="transcript:tu_1"),
        ev(E1, T0 + 7),
        ev(E1, T0 + 7),                                       # 완전 중복
        ev(E1, T0 + 8, kind="test", step="regression-gate", status="success", evidence=".claude/state/regression-gate.json"),
        ev(E1, T0 + 800, detail=json.dumps({"input": "구간 밖 작업"})),   # 요청 구간(T0~T0+400) 밖
        '{"trace_id": "' + E1 + '", "ts": 10000',            # 손상 줄
        ev(E3, T0 + 920),
        ev(E3, T0 + 910),                                     # 파일 순서 시간 역전
        ev(E2, T0 + 410, detail=json.dumps({"input": f"key {REVIEW_ITEM} 확인 · git log {c2[:10]}"})),
    ]
    (logs / "trace-events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    state = {
        "review_items_seen": {REVIEW_ITEM: {"rid": "R1", "prio": "P0", "text": "비공개 본문"}},
        "review_items_required": {REVIEW_ITEM: {"names": ["구현", "표적시험"]}},
        "review_items_criteria": {REVIEW_ITEM: {"구현": {"state": "verified", "evidence": f"작업 커밋 {c1[:8]} · test_missing_case.py · 20261214"},
                                        "추가기준": {"state": "pending", "evidence": ""}}},
        "review_items_history": [{"key": REVIEW_ITEM, "rid": "R1", "at": "2001-09-09T00:00:00+00:00"}],
        "review_approvals": [],
        "requests": {"R1": {"head_commit": c2, "status": "PARTIAL"}},
        "claim_owner": {"R1@x": {"sid": "S1", "head": c2[:12], "at": "2001-09-09T00:00:00+00:00"}},
    }
    (base / ".ai-collab" / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    block = {"request_id": "R1", "verdict": "approved", "key": REVIEW_ITEM, "evidence_sha": c2,
             "criteria": {"구현": {"verdict": "verified", "evidence": "작업 커밋"}}}
    (rv / "R1.md").write_text("# 검토\n```ai-collab-approval\n" + json.dumps(block, ensure_ascii=False) + "\n```\n"
                              "```ai-collab-approval\n{\"key\": \"" + REVIEW_ITEM + "\", 손상\n```\n", encoding="utf-8")

    def gate(name, **kw):
        (st / f"regression-gate.{name}.json").write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")
    gate(tree2[:12], tree=tree2, status="pass", at=T0 + 480, isolated={"head": c1},
         node_sets={"planned": 3, "executed": 3, "reused": 0, "missing": []})
    gate("eeeeeeeeeeee", tree="e" * 40, status="pass", at=T0 + 600, isolated={"head": c2})          # head 는 같으나 다른 tree
    gate("dddddddddddd", tree="d" * 40, status="pass", at=T0 + 300, isolated={"head": "9" * 40})    # 부모~커밋 사이 · 다른 tree
    gate("cccccccccccc", tree="c" * 40, status="pass", at=T0 + 5000, isolated={"head": "8" * 40})   # 무관
    (st / "regression-gate.bbbbbbbbbbbb.json").write_text("{ 손상", encoding="utf-8")

    c = sqlite3.connect(str(st / "sessions.db"))
    c.executescript("CREATE TABLE sessions(session_id TEXT PRIMARY KEY, started_at TEXT, ended_at TEXT, n_turns INTEGER);"
                    "CREATE TABLE tool_calls(id INTEGER PRIMARY KEY, session_id TEXT, tool_use_id TEXT UNIQUE, input_brief TEXT);")
    c.execute("INSERT INTO sessions VALUES('S1','2001-09-09T01:46:40Z','2001-09-09T02:30:00Z',9)")
    c.execute("INSERT INTO tool_calls(session_id,tool_use_id,input_brief) VALUES('S1','tu_1',?)", (f"git show {c2[:8]}",))
    c.execute("INSERT INTO tool_calls(session_id,tool_use_id,input_brief) VALUES('S9','tu_2',?)", (f"git show {_other(c2)}",))
    c.commit()
    c.close()
    return {"base": base, "c1": c1, "c2": c2, "tree2": tree2}


@pytest.fixture
def tm(world, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world["base"]))
    return _load()


def _out(tm, ref):
    r = tm.reconstruct(ref)
    return r, "\n".join(r["lines"])


def _has(text, *parts):
    """한 줄 안에 parts 가 모두 있는 줄이 있는가."""
    return any(all(p in ln for p in parts) for ln in text.splitlines())


ALL_REFS = ["R1", "R2", "R3", "R6", "R7", "R8", "R9", "R11", "R999", E1, REVIEW_ITEM, "20261214", "nope", ""]


def test_every_line_has_grade_and_source_and_header(tm, world):
    for ref in ALL_REFS + [world["c1"][:8], world["c2"]]:
        r, text = _out(tm, ref)
        assert r["lines"][0].startswith("재구성 결과 · 증거 아님"), ref
        for ln in r["lines"]:
            assert any(g in ln for g in GRADES) and "(출처:" in ln, (ref, ln)
        for ln in r["lines"][1:]:
            assert ln.startswith(GRADES), (ref, ln)


def test_no_own_verdict_words_outside_recorded_values(tm, world):
    """판정 낱말은 «기록값:» 뒤(기록에서 옮긴 값)에만 — 자기 문장에는 없다."""
    bad = re.compile(r"verified|approved|PASS|완료|승인|통과", re.I)
    for ref in ALL_REFS + [world["c2"][:8]]:
        for ln in tm.reconstruct(ref)["lines"]:
            own = ln.split(" 기록값:")[0]
            assert not bad.search(own), (ref, own)
    _r, text = _out(tm, REVIEW_ITEM)
    assert _has(text, "판정 블록", "기록값:", "verdict=approved")     # 기록값은 그대로 옮긴다


def test_commit_gate_same_tree_linked_other_tree_rejected(tm, world):
    c2, tree2 = world["c2"], world["tree2"]
    r, text = _out(tm, c2[:8])
    assert _has(text, "[유도]", f"regression-gate.{tree2[:12]}.json", "게이트 tree = 커밋 tree", "기록값: status=pass")
    assert _has(text, "[관측]", "regression-gate.eeeeeeeeeeee.json", "isolated.head 가 이 커밋", "잇지 않음(거부)")
    assert _has(text, "[추정-시간]", "regression-gate.dddddddddddd.json", "부모 커밋 시각", "잇지 않음(거부)")
    assert "regression-gate.cccccccccccc.json" not in text                       # 무관한 게이트는 언급하지 않음
    assert _has(text, "[UNKNOWN]", "regression-gate.bbbbbbbbbbbb.json", "손상된 JSON")
    assert not any("eeeeeeeeeeee" in ln and "게이트 tree = 커밋 tree" in ln for ln in r["lines"])
    assert r["rejected"] >= 2 and r["linked"] >= 1
    # 식별자 일치(관측): 협업 state 의 head_commit · claim_owner.head
    assert _has(text, "[관측]", "requests.head_commit 일치") and _has(text, "[관측]", "claim_owner.head 일치", "S1")
    # 커밋에 세션·추적번호 필드가 없다는 사실은 UNKNOWN
    assert _has(text, "[UNKNOWN]", "만든 세션·추적번호")


def test_commit_without_gate_is_unknown_not_borrowed(tm, world):
    """c1 의 tree 를 시험한 게이트가 없다 — c2 tree 의 게이트(isolated.head=c1)를 c1 의 근거로 잇지 않는다."""
    r, text = _out(tm, world["c1"][:8])
    assert _has(text, "[UNKNOWN]", "같은 tree 의 게이트 기록 없음")
    assert _has(text, f"regression-gate.{world['tree2'][:12]}.json", "isolated.head 가 이 커밋", "잇지 않음(거부)")
    assert "게이트 tree = 커밋 tree" not in text


def test_session_mix_time_candidates_are_all_ambiguous(tm, world):
    """c2 시각이 S1 의 R2 구간과 S2 의 R4 구간에 모두 들어감 → 하나를 고르지 않는다."""
    _r, text = _out(tm, world["c2"][:8])
    amb = [ln for ln in text.splitlines() if ln.startswith("[추정-시간] 모호(후보 2개)") and "↔ 요청" in ln]
    assert len(amb) == 2 and any("R2(" in ln for ln in amb) and any("R4(" in ln for ln in amb)
    # c1 시각은 R1 구간에만 → 후보 1개 (세션이 기록된 닫힌 구간만 후보)
    _r, text1 = _out(tm, world["c1"][:8])
    one = [ln for ln in text1.splitlines() if ln.startswith("[추정-시간]") and "↔ 요청" in ln]
    assert len(one) == 1 and "R1(" in one[0] and "모호" not in one[0]


def test_same_prefix_other_sha_is_rejected_not_linked(tm, world):
    c2 = world["c2"]
    _r, text = _out(tm, c2[:8])
    assert _has(text, "[추정-글자]", "↔ 요청 R1(", "원장 evidence 글자에 SHA 있음")
    assert not any("↔ 요청 R9(" in ln for ln in text.splitlines())
    assert _has(text, "[유도]", _other(c2), "다른 SHA 이므로 잇지 않음(거부)")
    assert not any("↔ 세션 S9" in ln for ln in text.splitlines()) and _has(text, "[추정-글자]", "↔ 세션 S1")


def test_date_is_not_taken_as_sha(tm, world):
    r, text = _out(tm, "20261214")
    assert _has(text, "[유도]", "입력 20261214", "커밋으로 실재하지 않음", "거부") and _has(text, "[UNKNOWN]", "어느 기록과도 일치하지 않음")
    assert r["linked"] == 0 and "커밋 20261214" not in text
    for ref in ("R1", REVIEW_ITEM):                                         # 근거 글자 속 날짜도 커밋으로 잇지 않는다
        _r, t = _out(tm, ref)
        assert not any("↔ 커밋 20261214" in ln for ln in t.splitlines())
        assert _has(t, "[유도]", "커밋으로 잇지 않음(거부)", "20261214")


def test_request_links_trace_session_tool_and_marks_gaps(tm, world):
    c1, c2 = world["c1"], world["c2"]
    r, text = _out(tm, "R1")
    assert _has(text, "[관측]", "요청 R1(event_id " + E1, "기록값: status=verified · verification=PARTIAL")
    assert _has(text, "[관측]", "하위 항목 2개", "state=done 1개")
    assert _has(text, "[관측]", "요청 R1 ↔ trace " + E1, "이벤트 6건")           # 중복 1건 접힘 · 손상 줄 제외
    assert _has(text, "[관측]", "중복 1건을 1건으로 접음")
    assert _has(text, "[관측]", "손상 줄 1개는 건너뜀")
    assert _has(text, "[관측]", "요청 R1 ↔ 세션 S1", "세션 DB 에 같은 session_id")
    assert _has(text, "[관측]", "tool_use_id 1개 중 세션 DB 와 일치 1개")
    assert _has(text, "[관측]", "실패 기록 뒤 이어진 기록이 있는 단계 1개", "원인 단정 아님")
    assert _has(text, "[UNKNOWN]", "시험(게이트) 이벤트 1건", "어느 실행인지 기록 없음")
    assert _has(text, "[관측]", "이벤트 1건의 시각이 요청 구간", "세션 혼합")
    # 글자: trace 의 c1 + 원장 근거의 c2 → 후보 2개 모두 모호
    assert _has(text, "[추정-글자] 모호(후보 2개)", "↔ 커밋 " + c1[:12]) and _has(text, "[추정-글자] 모호(후보 2개)", "↔ 커밋 " + c2[:12])
    # 시간: R1 구간(T0 ~ R2 시작) 안의 커밋 = c1 뿐
    tl = [ln for ln in text.splitlines() if ln.startswith("[추정-시간]")]
    assert len(tl) == 1 and c1[:12] in tl[0] and "같은 세션의 다음 요청 시작" in tl[0]
    assert r["weakest"] == "추정-시간"


def test_time_inversion_blocks_time_estimates(tm):
    _r, text = _out(tm, "R3")
    assert _has(text, "[관측]", "시간 역전 1건")
    assert _has(text, "[UNKNOWN]", "요청 R3 ↔ 커밋(시간)", "시각 불신")
    assert not any(ln.startswith("[추정-시간]") for ln in text.splitlines())


def test_missing_ids_and_reused_r_number(tm):
    r, text = _out(tm, "R6")
    assert _has(text, "[UNKNOWN]", "원장에 event_id 가 없음") and not _has(text, "↔ trace", "[관측]", "이벤트")
    _r, text = _out(tm, "R7")
    amb = [ln for ln in text.splitlines() if "모호(후보 2개)" in ln and "R 번호 R7" in ln]
    assert len(amb) == 2 and any("bbbbbbbbbbbbbbb1" in ln for ln in amb) and any("bbbbbbbbbbbbbbb2" in ln for ln in amb)
    r, text = _out(tm, "R999")
    assert r["linked"] == 0 and _has(text, "[UNKNOWN]", "R999", "기록 없음")
    r, text = _out(tm, "nope")
    assert r["linked"] == 0 and _has(text, "[UNKNOWN]", "어느 기록과도 일치하지 않음")
    # 마지막 요청은 같은 세션의 다음 요청이 없다 → 구간 끝을 꾸미지 않는다
    _r, text = _out(tm, "R9")
    assert _has(text, "[UNKNOWN]", "구간 끝 기록 없음")


def test_event_id_input_resolves_same_as_r_number(tm):
    a, b = tm.reconstruct("R2"), tm.reconstruct(E2)
    assert a["lines"][1:] == b["lines"][1:]


def test_review_key_conflict_blocks_and_unconsumed(tm, world):
    c1, c2, tree2 = world["c1"], world["c2"], world["tree2"]
    r, text = _out(tm, REVIEW_ITEM)
    assert _has(text, "[관측]", "요구 기준 2개") and _has(text, "[관측]", "기준별 기록 2개", "구현: state=verified")
    assert _has(text, "[관측]", "요구 기준 이름과 기록된 기준 이름이 갈라짐", "충돌", "요구에만: 표적시험", "기록에만: 추가기준")
    assert _has(text, "[관측]", "검토 원문 R1.md", "verdict=approved", "evidence_sha=" + c2[:12])
    assert _has(text, "[UNKNOWN]", "판정 블록 1개가 손상된 JSON")
    assert _has(text, "[UNKNOWN]", "판정 블록을 처리한 기록 없음")
    assert _has(text, "[유도]", "evidence_sha " + c2[:12], "커밋으로 실재")
    assert _has(text, "[유도]", f"regression-gate.{tree2[:12]}.json", "게이트 tree = 커밋 tree")
    assert _has(text, "[추정-글자]", "기준 근거 ↔ 커밋 " + c1[:12])
    assert _has(text, "[UNKNOWN]", "test_missing_case.py", "파일 기록 없음")
    assert _has(text, "[UNKNOWN]", "시험 실행(nodeid)")
    assert _has(text, "[추정-글자]", "↔ trace " + E2, "R2(")
    assert "비공개 본문" not in text                                   # 검토 본문은 옮기지 않는다
    assert r["weakest"] == "추정-글자"


def test_home_path_and_secret_are_masked(tm):
    for ref in ("R8", "R11"):
        _r, text = _out(tm, ref)
        assert SECRET not in text and "secretuser" not in text and str(Path.home()) not in text
        assert Path.home().as_posix() not in text
    assert "<HOME>" in _out(tm, "R11")[1]


def test_read_only_file_hashes_unchanged_and_cli(tm, world):
    base = world["base"]
    before = _hashes(base)
    for ref in ALL_REFS + [world["c1"][:8], world["c2"], world["c2"][:8]]:
        tm.reconstruct(ref)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(base), PYTHONIOENCODING="utf-8")
    for ref in ("R1", world["c2"][:8], REVIEW_ITEM):
        p = subprocess.run([sys.executable, "-X", "utf8", str(TRACE_PY), "reconstruct", ref], capture_output=True, text=True,
                           encoding="utf-8", env=env, timeout=120)
        assert p.returncode == 0 and p.stdout.startswith("재구성 결과 · 증거 아님"), p.stderr[-300:]
    p = subprocess.run([sys.executable, "-X", "utf8", str(TRACE_PY), "reconstruct"], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=120)
    assert p.returncode == 64
    assert _hashes(base) == before                                   # 원장·state·trace·DB·게이트·.git 전부 그대로
    assert not (base / ".claude" / "state" / "current-trace.json").exists()


def test_source_has_no_write_calls(tm):
    """재구성 코드가 쓰기 함수·git 쓰기 명령을 부르지 않음을 소스에서 고정."""
    src = inspect.getsource(tm.reconstruct) + inspect.getsource(tm._rc_git) + inspect.getsource(tm._rc_mem_hold)
    for banned in ("emit(", "set_current(", "write_text(", "write_bytes(", ".write(", "open(", "mkdir(", "unlink(",
                   "executescript(", "INSERT", "UPDATE ", "DELETE", ".commit("):
        assert banned not in src, banned
    assert "mode=ro" in src
    assert set(tm._RC_GIT_READ) == {"rev-parse", "cat-file", "log"}
    for cmd in (["commit", "-m", "x"], ["push"], ["add", "."], ["reset", "--hard"], ["checkout", "."], []):
        assert tm._rc_git(cmd) is None


def test_resource_hold_skips_heavy_reads_as_unknown(tm, world, monkeypatch):
    monkeypatch.setattr(tm, "_rc_mem_hold", lambda: "시험용 보류")
    r, text = _out(tm, world["c2"][:8])
    assert _has(text, "[UNKNOWN]", "게이트 기록: 자원 보류(시험용 보류)") and _has(text, "[UNKNOWN]", "세션 DB 조회: 자원 보류")
    assert "게이트 tree = 커밋 tree" not in text and "↔ 세션 S1" not in text


def test_empty_folder_no_git_no_ledger_is_unknown_without_exception(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    m = _load()
    for ref in ("R1", "abcdef12", "1234567890abcdef", "tid-x", "", "20261214"):
        r = m.reconstruct(ref)
        assert r["linked"] == 0 and r["broken"] >= 1, ref
        assert r["lines"][0].startswith("재구성 결과 · 증거 아님")
        assert all(ln.startswith(GRADES) for ln in r["lines"][1:])
    assert list(tmp_path.iterdir()) == []                             # 아무것도 만들지 않음


def test_corrupt_ledger_state_trace_db_are_read_failures(tmp_path, monkeypatch):
    st, logs = tmp_path / ".claude" / "state", tmp_path / ".claude" / "logs"
    st.mkdir(parents=True)
    logs.mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (st / "request-ledger.json").write_text("{ 손상", encoding="utf-8")
    (tmp_path / ".ai-collab" / "state.json").write_text("[1, 2]", encoding="utf-8")     # 객체가 아닌 JSON
    (logs / "trace-events.jsonl").write_text('손상 줄\n{"trace_id": "tid-x", "ts": 5, "kind": "tool", "step": "Bash", "status": "fail",'
                                             ' "evidence": "transcript:tu_9"}\n[1]\n', encoding="utf-8")
    (st / "sessions.db").write_bytes(b"not a database")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    m = _load()
    before = _hashes(tmp_path)
    r = m.reconstruct("tid-x")
    text = "\n".join(r["lines"])
    assert _has(text, "[UNKNOWN]", "요청 원장: 읽기 실패")
    assert _has(text, "[관측]", "trace tid-x: 이벤트 1건") and _has(text, "[관측]", "손상 줄 2개는 건너뜀")
    assert _has(text, "[UNKNOWN]", "세션 DB: 읽기 실패")
    assert _has(text, "[UNKNOWN]", "실패 기록 뒤 같은 단계의 뒤 기록이 없는 단계 1개")
    assert _has(text, "[UNKNOWN]", "원장에 이 추적번호의 요청이 없어")
    assert m.reconstruct("R1")["linked"] == 0
    assert _hashes(tmp_path) == before


def test_existing_read_functions_unchanged(tm):
    """기존 조회(events·chains·_resolve)는 그대로 — 재구성은 그 결과를 읽기만 한다."""
    assert tm._resolve("R1") == E1 and tm._resolve("r2") == E2 and tm._resolve("tid-z") == "tid-z"
    evs = tm.events("R1")
    assert len(evs) == 7 and [e["ts"] for e in evs] == sorted(e["ts"] for e in evs)   # 중복 포함 원본 그대로
    ch = tm.chains(evs)
    assert len(ch) == 1 and ch[0]["success"]["status"] == "success" and len(ch[0]["failures"]) == 1
