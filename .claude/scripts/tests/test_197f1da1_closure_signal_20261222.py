"""R375 12-22 197f1da1②: 보고서 «종결해 주세요» key → 배정 기록(start read + end done) 구조화 신호.
생산자 record_closure_submitted · 공용 판정 _closure_state_lines · 소비자 _dispatch_review_wait 연결 시험.
운영 dispatch-log·state 는 쓰지 않는다 (DISPATCH_LOG = tmp · ROOT = tmp · _guard_operational 이 운영 경로 쓰기를 실패로 드러냄).
ORCH_TEST_RL_SRC = 다른 판(예: git HEAD 사본) request-ledger.py 로 같은 시험을 돌릴 때 (역검증용)."""
import importlib.util
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py")
KA, KB, KC = "1a2b3c4d" + "e" * 8, "5f6a7b8c" + "d" * 8, "9e8d7c6b" + "a" * 8
KEYS = [KA, KB, KC]


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_197f1da1", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-197f1da1")
    return m


def _pairs(rl, cid=None):
    ev = [e for e in rl._dispatch_events() if cid is None or e.get("cid") == cid]
    return [(e["event"], e.get("lane"), e.get("result"), e.get("evidence")) for e in ev]


def test_closure_line_records_start_end(rl):
    rep = f"## 2026-12-22 보고\n- {KA}: 수정 완료 · 증거 x.md · 종결해 주세요\n"
    got = rl.record_closure_submitted("R375", rep, "report R375 blob aaaaaaaaaaaa", KEYS)
    assert got == [f"R375@{KA}"]
    assert _pairs(rl) == [("start", "read", None, None), ("end", None, "done", "report R375 blob aaaaaaaaaaaa")]
    s, e = rl._dispatch_events()
    assert s["gen"] == e["gen"] and s["agent"] == "closure-report"


@pytest.mark.parametrize("phrase", ["부분 종결해 주세요", "종결 승인 요청"])
def test_other_closure_phrases(rl, phrase):
    got = rl.record_closure_submitted("R375", f"- {KB[:8]}: 처리 · {phrase}\n", "ev1", KEYS)
    assert got == [f"R375@{KB}"]


@pytest.mark.parametrize("line", [
    f"- {KA}: 종결 요청 아님 · 측정 대기",
    f"- {KA}: 미착수",
    f"- {KA}: 진행 중 · 종결해 주세요",          # 같은 줄 부정 = 종결 아님
])
def test_negated_line_records_nothing(rl, line):
    assert rl.record_closure_submitted("R375", line + "\n", "ev", KEYS) == []
    assert _pairs(rl) == []


def test_later_negation_cancels_earlier_closure(rl):
    rep = f"- {KA}: 종결해 주세요\n...\n- {KA}: 재검토 결과 진행 중\n- {KB}: 종결해 주세요\n"
    got = rl.record_closure_submitted("R375", rep, "ev", KEYS)
    assert got == [f"R375@{KB}"]
    assert _pairs(rl, f"R375@{KA}") == []


def test_mention_without_state_does_not_override_closure(rl):
    rep = f"- {KA}: 종결해 주세요\n| 요약 | {KA[:8]} | 3건 |\n"
    assert rl.record_closure_submitted("R375", rep, "ev", KEYS) == [f"R375@{KA}"]


def test_idempotent_same_line_new_blob_no_new_pair_changed_line_new_pair(rl):
    """#4·#6: 멱등 기준 = 종결 요청 줄 내용 (보고 blob 이 바뀌어도 줄이 같으면 다시 쓰지 않음 · 줄이 바뀌면 새 쌍)."""
    rep = f"- {KA}: 종결해 주세요\n"
    assert rl.record_closure_submitted("R375", rep, "ev-1", KEYS) == [f"R375@{KA}"]
    assert rl.record_closure_submitted("R375", rep, "ev-1", KEYS) == []
    assert rl.record_closure_submitted("R375", rep + "## 새 절\n- 무관한 진척\n", "ev-2", KEYS) == []
    assert len(_pairs(rl)) == 2
    rep2 = f"- {KA}: 보완 증거 y.md 추가 · 종결해 주세요\n"
    assert rl.record_closure_submitted("R375", rep2, "ev-3", KEYS) == [f"R375@{KA}"]
    assert [p[0] for p in _pairs(rl)] == ["start", "end", "start", "end"]
    assert _pairs(rl)[-1][3] == "ev-3"


def test_idempotent_with_long_evidence(rl):
    """기록은 근거를 400자로 자른다 → 멱등 비교도 같은 기준이어야 같은 근거 재호출이 중복을 만들지 않는다."""
    rep = f"- {KA}: 종결해 주세요\n"
    ev = "report R375 blob " + "x" * 600
    assert rl.record_closure_submitted("R375", rep, ev, KEYS) == [f"R375@{KA}"]
    assert rl.record_closure_submitted("R375", rep, ev, KEYS) == []
    assert len(_pairs(rl)) == 2


def test_ambiguous_and_unknown_prefix_skipped(rl):
    k1, k2 = "abcdef01" + "1" * 8, "abcdef01" + "2" * 8
    rep = f"- abcdef01: 종결해 주세요\n- 0badc0de: 종결해 주세요\n- {KC[:8]}: 종결해 주세요\n"
    got = rl.record_closure_submitted("R375", rep, "ev", [k1, k2, KC])
    assert got == [f"R375@{KC}"]
    cids = {e["cid"] for e in rl._dispatch_events()}
    assert cids == {f"R375@{KC}"}


def test_consumer_hides_until_review_changes(rl, monkeypatch):
    rl.record_closure_submitted("R375", f"- {KA}: 종결해 주세요\n", "ev", KEYS)
    cid = f"R375@{KA}"
    now = datetime.now(timezone.utc).timestamp()
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": now - 3600)      # 검토가 보고보다 이전
    assert cid in rl._dispatch_review_wait(rl._dispatch_events())
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": now + 3600)      # 검토가 그 뒤 바뀜 → 다시 후보
    assert cid not in rl._dispatch_review_wait(rl._dispatch_events())


def test_closure_state_lines_shared_with_review_wait_keys(rl):
    """review_wait_keys 가 같은 판정(_closure_state_lines)을 쓴다 — 마지막 상태 표현 기준."""
    rep = [f"- {KA}: 종결해 주세요", f"- {KB}: 종결해 주세요", f"- {KB}: 미착수"]
    st = rl._closure_state_lines(rep)
    assert st[KA[:8]] == (1, True) and st[KB[:8]] == (3, False)


def test_guard_blocks_operational_dispatch_log(rl, monkeypatch, tmp_path):
    """운영 경로(TEMP 밖)로 돌리면 기록이 막힌다 — 시험 격리가 실제로 작동하는지 역확인 (파일은 만들지 않는다)."""
    outside = Path(__file__).resolve().parents[2] / "state" / "dispatch-log.jsonl"
    if rl._under_tmp(outside):
        # 12-23 gate117 실측: 게이트 격리 트리는 TEMP 아래(orch-gate-*)라 «kit 상태 폴더 = TEMP 밖» 가정이 깨져 실패 →
        #   TEMP 밖이 확실한 없는 폴더로 (보호가 뚫려도 폴더가 없어 open 이 실패할 뿐 파일은 생기지 않음)
        outside = Path.home() / ".orch-guard-probe-absent-197f1da1" / "dispatch-log.jsonl"
    assert not rl._under_tmp(outside)
    monkeypatch.setattr(rl, "DISPATCH_LOG", outside)
    before = outside.stat().st_size if outside.exists() else None
    with pytest.raises(rl.LedgerError):
        rl._dispatch_append({"event": "start", "cid": "R375@" + KA})
    assert (outside.stat().st_size if outside.exists() else None) == before


def test_prewarm_review_ts_fills_each_recorded_key_outside_stop(rl, monkeypatch):
    """12-22 실측: closure-submitted 로 83건 기록 직후 Stop 원장 검사 39.9초 TIMEOUT (캐시 없는 key 마다 git log -G) →
    기록 시점에 같은 함수로 미리 계산 · 한 번 도는 동안 공유 memo 를 켜고 끝나면 되돌린다."""
    seen, memo_on = [], []

    def fake(rid, key=""):
        seen.append((rid, key))
        memo_on.append(rl._REVIEW_TS_MEMO is not None)
        return -1.0 if key == "bad0000000000000" else 1.0
    monkeypatch.setattr(rl, "_review_commit_ts", fake)
    n = rl.prewarm_review_ts("R9", ["R9@aaaa000000000000", "R9@bad0000000000000", "R9@cccc000000000000"])
    assert n == 2 and [k for _, k in seen] == ["aaaa000000000000", "bad0000000000000", "cccc000000000000"]
    assert all(memo_on) and rl._REVIEW_TS_MEMO is None


# ── 197f1da1② 결함 찾기 #4·#5·#6 (defect_hunt_collab_20261222.md 재현 E·D·C) ─────────────────────────
A1, B2, C1, D1 = "aaaaaaaa11111111", "bbbbbbbb22222222", "cccccccc33333333", "dddddddd44444444"


def test_6_closure_keys_only_own_request_and_open(rl):
    st = {"review_items_seen": {A1: {"rid": "R1"}, B2: {"rid": "R2"}, C1: {"rid": "R1"}, D1: {"rid": "R1"}},
          "review_items_done": {C1: {"rid": "R1"}}}
    assert sorted(rl.closure_keys("R1", st)) == [A1, D1]


def test_6_repro_c_four_lines_records_a_and_d_only(rl):
    """재현 C: a 열림 · b 다른 요청 · c 이미 종결 · d «진행 중이던» 낱말 → a·d 2건만 · 같은 본문 새 근거 = 추가 0."""
    st = {"review_items_seen": {A1: {"rid": "R1"}, B2: {"rid": "R2"}, C1: {"rid": "R1"}, D1: {"rid": "R1"}},
          "review_items_done": {C1: {"rid": "R1"}}}
    rep = ("# R1 작업 보고\n\n## 1차\n- aaaaaaaa 증거 첨부 — 종결해 주세요\n- bbbbbbbb (R2 것 참고 언급) 종결해 주세요\n"
           "- cccccccc 이미 닫힌 것 재언급 — 종결해 주세요\n- dddddddd 어제 진행 중이던 시험 끝남 — 종결해 주세요\n")
    got = rl.record_closure_submitted("R1", rep, "report R1 blob 111111111111", rl.closure_keys("R1", st))
    assert sorted(got) == [f"R1@{A1}", f"R1@{D1}"]
    assert rl.record_closure_submitted("R1", rep, "report R1 blob 222222222222", rl.closure_keys("R1", st)) == []
    assert len(rl._dispatch_events()) == 4


def test_6_progress_status_still_negates(rl):
    """«진행 중» 상태(꾸밈말 아님)는 그대로 부정 — 이번 보완이 부정 판정을 넓게 풀지 않았는지."""
    assert rl.record_closure_submitted("R1", f"- {A1[:8]} 시험 진행 중 — 종결해 주세요\n", "ev", [A1]) == []
    assert rl.record_closure_submitted("R1", f"- {A1[:8]} 진행 중이었던 시험 끝남 — 종결해 주세요\n", "ev", [A1]) == [f"R1@{A1}"]


@pytest.mark.parametrize("line_t,expect", [(100.0, False), (300.0, True), (None, True)])
def test_4_review_verdict_newer_than_closure_line_skips(rl, monkeypatch, line_t, expect):
    """검토 판정 커밋(200) ≥ 종결 요청 줄 커밋 → 기록 X · 줄이 더 나중(300)·미커밋(None) → 기록."""
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": 200.0)
    monkeypatch.setattr(rl, "_git_line_time", lambda rid: (lambda kind, ln: line_t))
    got = rl.record_closure_submitted("R1", f"- {A1[:8]} 종결해 주세요\n", "ev", [A1])
    assert got == ([f"R1@{A1}"] if expect else [])


def test_4_legacy_event_without_fp_uses_evidence(rl):
    """closure_fp 없는 옛 기록 = 종전 기준(근거 같으면 건너뜀) — 배포 직후 중복 1회 방지."""
    rl._dispatch_append({"event": "start", "cid": f"R1@{A1}", "agent": "closure-report", "lane": "read", "gen": "g"})
    rl._dispatch_append({"event": "end", "cid": f"R1@{A1}", "gen": "g", "result": "done", "evidence": "ev-old"})
    assert rl.record_closure_submitted("R1", f"- {A1[:8]} 종결해 주세요\n", "ev-old", [A1]) == []


def _git(repo, *a, when=None):
    import subprocess
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    if when is not None:
        env.update(GIT_AUTHOR_DATE=f"@{int(when)} +0000", GIT_COMMITTER_DATE=f"@{int(when)} +0000")
    r = subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false", "-c", "core.hooksPath=", *a],
                       capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_4_repro_e_republish_does_not_rehide_changes_requested(rl, tmp_path):
    """재현 E (실제 git): 종결 요청 기록 → 검토자 changes_requested 커밋 → 보고에 무관한 절만 추가해 재게시 →
    다시 기록하지 않아야 하고 판정 대기 집합에서 빠진 채로 남아야 한다."""
    import time
    now = time.time()
    _git(tmp_path, "init", "-q")
    rep = tmp_path / ".ai-collab" / "reports" / "R1.md"
    rev = tmp_path / ".ai-collab" / "reviews" / "R1.md"
    rep.parent.mkdir(parents=True)
    rev.parent.mkdir(parents=True)
    rep.write_text("# R1 작업 보고\n\n## 1차\n- aaaaaaaa 증거 첨부 — 종결해 주세요\n", encoding="utf-8")
    rev.write_text("# R1 검토\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "report 1", when=now - 1000)
    cid = f"R1@{A1}"
    assert rl.record_closure_submitted("R1", rep.read_text(encoding="utf-8"), "report R1 blob 111111111111", [A1]) == [cid]
    rev.write_text("# R1 검토\n- aaaaaaaa11111111 changes_requested: 증거 부족 - 보완 요청\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "review changes requested", when=now + 1000)   # 검토가 기록 뒤 (미래 시각 = 기록 시각보다 나중)
    assert cid not in rl.dispatch_review_wait(rl._dispatch_events())
    with open(rep, "a", encoding="utf-8") as f:
        f.write("\n## 2차\n- 다른 일 진척 보고 (aaaaaaaa 와 무관한 새 절)\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "report 2", when=now + 2000)
    n0 = len(rl._dispatch_events())
    assert rl.record_closure_submitted("R1", rep.read_text(encoding="utf-8"), "report R1 blob 222222222222", [A1]) == []
    assert len(rl._dispatch_events()) == n0
    assert cid not in rl.dispatch_review_wait(rl._dispatch_events())


def test_83_keyless_request_line_new_round_records_again(rl):
    """83차 #8: 절 제목에 key · key 없는 상투 문구 «요청: 종결해 주세요» — 새 회차 절의 같은 문구가 지문이 같아 «이미 기록» 으로 건너뛰던 것."""
    r1 = f"### 1차 {KA} 절\n요청: 종결해 주세요\n"
    assert rl.record_closure_submitted("R1", r1, "ev1", KEYS) == [f"R1@{KA}"]
    assert rl.record_closure_submitted("R1", r1, "ev1b", KEYS) == []                 # 같은 회차 재게시 = 멱등 그대로
    r2 = r1 + f"### 2차 {KA} 보완\n요청: 종결해 주세요\n"
    assert rl.record_closure_submitted("R1", r2, "ev2", KEYS) == [f"R1@{KA}"]        # 새 회차 = 새 기록

