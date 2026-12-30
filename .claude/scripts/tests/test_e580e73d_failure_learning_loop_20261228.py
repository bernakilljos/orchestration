"""R375 e580e73d (197db9a0 완료 조건) — 시험용 실패 1건으로 원인 기록 → 해결 기록 → 다음 작업에서 조회 → 재발 기록까지 끊기지 않는다.
끊긴 곳이던 것: recurrence-tracker 의 확정 해결(recurrence_improvements)을 다음 프롬프트의 경험 조회 훅이 읽지 않았다.
실제 CLI·훅 모듈을 임시 DB 로 실행한다. «효과가 있다» 는 주장이 아니라 연결 확인이다. 각 시험의 기대값은 하나.
역검증: IE_SRC=<옛 inject_experience.py>."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks" / "prompt"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import RT, _cli  # noqa: E402

ASK = "배포 설정파일 누락 문제가 있는지 확인하고 고쳐줘"


def _ie(tmp, monkeypatch):
    spec = importlib.util.spec_from_file_location("ie_e580", os.environ.get("IE_SRC") or str(HOOKS / "inject_experience.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "DB", tmp / ".claude" / "state" / "orca.db")
    monkeypatch.setenv("ORCH_IMPROVEMENT_RAG", "0")
    return m


def _next_prompt(tmp, monkeypatch, text=ASK):
    return _ie(tmp, monkeypatch).run(SimpleNamespace(payload={"prompt": text}, project_dir=str(tmp))) or ""


def _fail(tmp):
    return str(json.loads(_cli(tmp, RT, "record", "미반영", "dev", "배포했는데 설정파일이 빠졌잖아").stdout)["event_id"])


def _cause(tmp, ev, status="confirmed"):
    return _cli(tmp, RT, "root-cause", ev, "--cause", "배포 목록에 설정파일 누락", "--evidence", "deploy.list 12행에 config 없음", "--status", status)


def _fix(tmp, ev, test="t_fix.py::test_ok"):
    (tmp / "t_fix.py").write_text("def test_ok():\n    assert True\n\ndef test_bad():\n    assert False\n", encoding="utf-8")
    return _cli(tmp, RT, "fix-result", ev, "passed", "--evidence", "배포 목록에 config 경로 추가", "--test", test)


def _status(tmp):
    with sqlite3.connect(tmp / ".claude" / "state" / "orca.db") as c:
        return c.execute("SELECT status FROM recurrence_improvements").fetchall()


def test_loop_from_failure_to_next_task_and_recurrence(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    seen = _next_prompt(tmp_path, monkeypatch)
    ev2 = _fail(tmp_path)
    _cause(tmp_path, ev2)
    assert ("배포 목록에 설정파일 누락" in seen, "config 경로 추가" in seen, _status(tmp_path)) == (True, True, [("REOPENED",)])


@pytest.mark.parametrize("stage", ["기록만", "원인만", "시험 실패"])
def test_unproven_fix_is_not_shown(tmp_path, monkeypatch, stage):
    ev = _fail(tmp_path)
    if stage != "기록만":
        _cause(tmp_path, ev)
    if stage == "시험 실패":
        _fix(tmp_path, ev, "t_fix.py::test_bad")
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch)


def test_reopened_fix_is_not_shown(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    _cause(tmp_path, _fail(tmp_path))
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch)


@pytest.mark.parametrize("ask", ["회의록 문서에서 설정 메뉴 목록 정리해줘", "배포 일정표를 엑셀로 만들어줘", "사용자 목록 화면에 검색 설정 추가해줘"])
def test_prompt_sharing_only_common_words_gets_nothing(tmp_path, monkeypatch, ask):
    """«설정»·«목록»·«배포» 같은 흔한 낱말 일부만 겹치는 다른 일에는 붙지 않는다."""
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch, ask)


def test_unrelated_prompt_gets_nothing(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert _next_prompt(tmp_path, monkeypatch, "회의록 요약본을 영어로 번역해줘") == ""


def test_other_project_does_not_read_this_db(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    m = _ie(tmp_path, monkeypatch)
    out = m.run(SimpleNamespace(payload={"prompt": ASK}, project_dir=str(tmp_path / "other"))) or ""
    assert "배포 목록에 설정파일 누락" not in out


def test_missing_table_is_silent(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db").close()
    assert _next_prompt(tmp_path, monkeypatch) == ""


# ── 12-29 독립 설계 검증의 반례 ──
def _verified(tmp):
    ev = _fail(tmp)
    _cause(tmp, ev)
    _fix(tmp, ev)
    return ev


def test_recurrence_without_cause_is_visible(tmp_path, monkeypatch):
    """원인을 아직 적지 않은 재발도 다음 작업에서 드러난다 (종전: 재발했는데 «해결» 만 계속 보임)."""
    _verified(tmp_path)
    _fail(tmp_path)
    assert "그 뒤 같은 유형 재발 1건" in _next_prompt(tmp_path, monkeypatch)


def test_recurrence_recorded_with_another_cause_is_visible(tmp_path, monkeypatch):
    """같은 원인을 조금 다르게 적으면 새 원인으로 남는다 — 그래도 옛 해결에 재발이 드러나야 한다."""
    _verified(tmp_path)
    _cli(tmp_path, RT, "root-cause", _fail(tmp_path), "--cause", "배포 목록 설정파일 누락", "--evidence", "deploy.list 12행에 config 없음", "--status", "confirmed")
    assert "그 뒤 다른 원인으로 적힌 같은 유형 재발 1건" in _next_prompt(tmp_path, monkeypatch)


def test_secret_in_cause_and_fix_is_masked(tmp_path):
    pw, U = "Zq9" + "Secret77", "-u"      # 나눠 쓰기 = 비밀값 검사기가 가짜 값을 진짜로 읽지 않게
    _cli(tmp_path, RT, "root-cause", _fail(tmp_path), "--cause", f"호출 curl {U} admin:{pw} http://h 실패", "--fix", f"curl {U} api-user:{pw} http://h 로 바꿈",
         "--evidence", "deploy.log 12행 401 응답", "--status", "confirmed")
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        saved = repr(c.execute("SELECT * FROM recurrence_improvements").fetchall() + c.execute("SELECT * FROM recurrence_events").fetchall())
    assert ("호출 curl" in saved, pw in saved) == (True, False)


def test_no_recurrence_note_when_none(tmp_path, monkeypatch):
    _verified(tmp_path)
    assert "그 뒤 같은 유형 재발" not in _next_prompt(tmp_path, monkeypatch)


def test_failed_attempt_is_not_shown_as_fix(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _cli(tmp_path, RT, "fix-result", ev, "failed", "--evidence", "틀린시도 " * 40)
    _fix(tmp_path, ev)
    out = _next_prompt(tmp_path, monkeypatch)
    assert ("틀린시도" in out, "config 경로 추가" in out) == (False, True)


def test_count_only_verdict_is_not_shown(tmp_path, monkeypatch):
    """건수 비교로만 VERIFIED 가 된 행 = 회귀 시험을 통과한 해결이 아님."""
    _verified(tmp_path)
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        c.execute("UPDATE recurrence_improvements SET improvement_plan='Supervisor REPAIR workflow 등록'")
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch)


def test_found_by_symptom_sentence(tmp_path, monkeypatch):
    _verified(tmp_path)
    assert "config 경로 추가" in _next_prompt(tmp_path, monkeypatch, "배포했는데 설정파일이 빠졌잖아 고쳐줘")


def test_label_words_do_not_match(tmp_path, monkeypatch):
    _verified(tmp_path)
    assert "배포 목록에 설정파일 누락" not in _next_prompt(tmp_path, monkeypatch, "이 보고서 근거 확인 부탁")


def _cause_text(tmp, ev, cause, status="confirmed"):
    return _cli(tmp, RT, "root-cause", ev, "--cause", cause, "--evidence", "deploy.list 12행에 config 없음", "--status", status)


@pytest.mark.parametrize("cause,status,want", [
    ("배포  목록에 설정파일 누락.", "confirmed", [("REOPENED",)]),                # 띄어쓰기·마침표만 다른 같은 원인
    ("설정파일이 배포 목록에 누락됨", "confirmed", [("OBSERVING",), ("VERIFIED",)]),   # 다르게 적으면 새 원인 (확정 해결을 잘못 풀지 않음)
    ("누락", "confirmed", [("OBSERVING",), ("VERIFIED",)]),                       # 짧은 낱말은 다른 원인
    ("배포 목록에 설정파일 누락", "suspected", [("VERIFIED",)]),                  # 추정만으로 확정 해결을 풀지 않음
])
def test_same_cause_decision(tmp_path, cause, status, want):
    _verified(tmp_path)
    _cause_text(tmp_path, _fail(tmp_path), cause, status)
    assert sorted(_status(tmp_path)) == want


# ── 12-29 04:1x 두 번째 독립 설계 검증의 반례 ──
def _rt(monkeypatch, tmp):
    spec = importlib.util.spec_from_file_location("rt_e580", RT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "DB", tmp / ".claude" / "state" / "orca.db")
    return m


@pytest.mark.parametrize("a,b,want", [
    ("Deploy  목록 누락.", "deploy 목록 누락", True),
    ("개발 DB에서 운영 DB로 복사", "운영 DB에서 개발 DB로 복사", False),
    ("타임아웃 1.5초", "타임아웃 5.1초", False),
    ("값 -1 처리", "값 1 처리", False),
    ("크기 > 상한", "크기 < 상한", False),
    ("lock before read", "read before lock", False),
    ("API를 DB가 덮음", "DB를 API가 덮음", False),
    ("정확도 계산 오류", "정확 계산 오류", False),
    ("배포 목록에 설정파일 포함됨", "배포 목록에 설정파일 누락", False),
    ("배포 전 목록 확인 안 함", "배포 전 목록 확인 함", False),
    ("deploy.list 99행 설정 누락", "deploy.list 12행 설정 누락", False),
    ("배포 스크립트에 설정파일 누락", "배포 목록에 설정파일 누락", False),
    ("새 판이 옛 판을 덮음", "옛 판이 새 판을 덮음", False),
    ("누락", "배포 목록에 설정파일 누락", False),
    ("[MASKED]", "[MASKED]", False),
    ("[MASKED] 를 로그에 남김", "[MASKED] 를 로그에 남김", True),
])
def test_same_cause_words(tmp_path, monkeypatch, a, b, want):
    assert _rt(monkeypatch, tmp_path)._same_cause(a, f"[확인] {b} · 근거: x") is want


def test_suspected_event_is_not_linked_to_verified_fix(tmp_path):
    """연결되면 supervisor 가 새 재발을 시험 없이 «해결됨» 으로 판정한다."""
    _verified(tmp_path)
    ev = _fail(tmp_path)
    _cause(tmp_path, ev, "suspected")
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        assert c.execute("SELECT improvement_id FROM recurrence_events WHERE id=?", (ev,)).fetchone() == (None,)


def test_suspected_does_not_overwrite_verified_event(tmp_path):
    ev = _verified(tmp_path)
    _cause_text(tmp_path, ev, "전혀 다른 추정", "suspected")
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        assert c.execute("SELECT auto_fix_status FROM recurrence_events WHERE id=?", (ev,)).fetchone() == ("verified",)


def test_recurrence_before_fix_is_not_counted(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fail(tmp_path)
    _fix(tmp_path, ev)
    out = _next_prompt(tmp_path, monkeypatch)
    assert ("config 경로 추가" in out, "그 뒤 같은 유형 재발" in out) == (True, False)


def test_polite_words_alone_do_not_match_symptom(tmp_path, monkeypatch):
    ev = str(json.loads(_cli(tmp_path, RT, "record", "미반영", "dev", "이거 아직도 안 되어 있잖아 다시 확인해서 고쳐줘").stdout)["event_id"])
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert "config 경로 추가" not in _next_prompt(tmp_path, monkeypatch, "로그인 화면 다시 확인해서 고쳐줘")


def test_separator_in_evidence_does_not_hide_fix(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    (tmp_path / "t_fix.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    _cli(tmp_path, RT, "fix-result", ev, "passed", "--evidence", "config 경로 추가 | failed: 옛 출력 인용", "--test", "t_fix.py::test_ok")
    assert "옛 출력 인용" in _next_prompt(tmp_path, monkeypatch)


def test_recurrence_during_fix_test_is_not_overwritten(tmp_path, monkeypatch):
    ev = _verified(tmp_path)
    m = _rt(monkeypatch, tmp_path)

    def _run(_node):
        _cause(tmp_path, _fail(tmp_path))
        return True, "rc=0"
    monkeypatch.setattr(m, "_run_regression_test", _run)
    with pytest.raises(ValueError):
        m.set_fix_result(ev, "passed", "배포 목록에 config 경로 추가", "t_fix.py::test_ok")
    assert _status(tmp_path) == [("REOPENED",)]


def test_record_failure_releases_lock(tmp_path, monkeypatch):
    _fail(tmp_path)
    m = _rt(monkeypatch, tmp_path)
    monkeypatch.setattr(m, "_check_promotion", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError) as held:
        m.record("미반영", "dev", "x")
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db", timeout=0.2) as c:
        c.execute("BEGIN IMMEDIATE")
        assert (held.type, c.execute("SELECT total_occurrences FROM recurrence_rules").fetchone()) == (ZeroDivisionError, (1,))


def test_parallel_records_are_all_counted(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    _fail(tmp_path)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda _i: _fail(tmp_path), range(6)))
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        assert c.execute("SELECT total_occurrences FROM recurrence_rules WHERE rule_id='미반영'").fetchone() == (7,)


# ── 12-29 e580e73d (리뷰 «실패→원인 기록, 개선 전후 판정, 재사용 지표 연결») ──
VI = Path(os.environ.get("VI_SRC") or ROOT / ".claude" / "scripts" / "verify-improvement.py")
MA = Path(os.environ.get("MA_SRC") or ROOT / ".claude" / "scripts" / "mark-applied.py")


def _db(tmp):
    return tmp / ".claude" / "state" / "orca.db"


def _solved(tmp, days_ago=8, before=0, after=0):
    """해결까지 실제 CLI 로 기록한 뒤, 관찰 기간이 지난 것처럼 기준 시각을 옮기고 전후 재발을 넣는다."""
    ev = _fail(tmp)
    _cause(tmp, ev)
    _fix(tmp, ev)
    t0 = datetime.now() - timedelta(days=days_ago)
    utc = t0.astimezone(timezone.utc)
    with sqlite3.connect(_db(tmp)) as c:
        c.execute("UPDATE recurrence_improvements SET pre_measured_at=? WHERE pre_measured_at IS NOT NULL", (t0.isoformat(timespec="seconds"),))
        c.execute("DELETE FROM recurrence_events WHERE id<>?", (int(ev),))
        c.execute("UPDATE recurrence_events SET detected_at='2020-01-01 00:00:00'")
        for n, d in ((before, -1), (after, 1)):
            for _ in range(n):
                c.execute("INSERT INTO recurrence_events(rule_id, detected_at) VALUES ('미반영', ?)",
                          ((utc + timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S"),))
    return ev


def _row(tmp, cols="status, verified, pre_metric, post_metric"):
    with sqlite3.connect(_db(tmp)) as c:
        return c.execute(f"SELECT {cols} FROM recurrence_improvements").fetchone()


def _mark(tmp, *a):
    return _cli(tmp, MA, *a).returncode


@pytest.mark.parametrize("before,after,word", [(6, 2, "감소"), (2, 6, "증가"), (6, 6, None)])
def test_before_after_counts_written_without_changing_verdict(tmp_path, monkeypatch, before, after, word):
    _solved(tmp_path, before=before, after=after)
    _cli(tmp_path, VI, "observe", "--days", "7")
    want = (float(before), float(after)) if word else (None, None)        # 차이 작음 = 구간을 늘려 다시 볼 때까지 적지 않음
    shown = f"재발 {before}→{after}건({word})" in _next_prompt(tmp_path, monkeypatch)
    assert (_row(tmp_path), shown) == (("VERIFIED", 1) + want, bool(word))


def test_small_sample_ends_as_undecided(tmp_path, monkeypatch):
    _solved(tmp_path, days_ago=29, before=1, after=0)
    _cli(tmp_path, VI, "observe", "--days", "7")
    assert "해결 전후 28일 같은 유형 재발 1→0건(판정 보류)" in _next_prompt(tmp_path, monkeypatch)


def test_not_measured_before_window_ends(tmp_path, monkeypatch):
    _solved(tmp_path, days_ago=3, before=9, after=0)
    _cli(tmp_path, VI, "observe", "--days", "7")
    assert "해결 전후" not in _next_prompt(tmp_path, monkeypatch)


def test_repass_starts_a_new_measurement(tmp_path):
    ev = _solved(tmp_path, before=6, after=2)
    _cli(tmp_path, VI, "observe", "--days", "7")
    _fix(tmp_path, ev)
    assert _row(tmp_path, "pre_metric, post_metric, post_measured_at") == (None, None, None)


def test_failed_fix_has_no_baseline(tmp_path):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev, "t_fix.py::test_bad")
    assert _row(tmp_path, "status, pre_measured_at") == ("FIX_FAILED", None)


def test_two_sessions_measure_once(tmp_path):
    _solved(tmp_path, before=6, after=2)
    code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('v',sys.argv[1]);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);print(len(m.observe(days=7,db=sys.argv[2],busy_timeout=20)))")
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(VI), str(_db(tmp_path))], stdout=subprocess.PIPE, text=True) for _ in range(4)]
    assert sum(int(p.communicate(timeout=120)[0]) for p in ps) == 1


def test_reuse_results_reach_next_prompt(tmp_path, monkeypatch):
    _solved(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "other")
    _mark(tmp_path, "rec:1", "--result", "success", "--evidence", "t_a.py::x 통과")
    _mark(tmp_path, "rec:1", "--result", "fail", "--evidence", "t_b.py::y 실패")
    with (_db(tmp_path).parent / "experience-outcomes.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"id": "rec:1", "resu')                  # 기록 중 강제 종료된 반쪽 줄
    assert "다른 세션 재사용 성공 1·실패 1" in _next_prompt(tmp_path, monkeypatch)


def test_old_reuse_result_not_inherited_after_new_fix(tmp_path, monkeypatch):
    ev = _solved(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "other")
    _mark(tmp_path, "rec:1", "--result", "success", "--evidence", "t_a.py::x 통과")
    before = "재사용 성공 1" in _next_prompt(tmp_path, monkeypatch)
    _fix(tmp_path, ev)
    assert (before, "재사용 성공" in _next_prompt(tmp_path, monkeypatch)) == (True, False)


@pytest.mark.parametrize("args", [("rec:1",), ("rec:1", "--result", "success"), ("rec:99", "--result", "fail", "--evidence", "근거")])
def test_reuse_result_needs_record_and_evidence(tmp_path, args):
    _solved(tmp_path)
    assert (_mark(tmp_path, *args), (_db(tmp_path).parent / "experience-outcomes.jsonl").exists()) == (2, False)


def test_reopened_record_cannot_claim_reuse_success(tmp_path):
    _solved(tmp_path)
    _cause(tmp_path, _fail(tmp_path))
    assert _mark(tmp_path, "rec:1", "--result", "success", "--evidence", "t_a.py::x 통과") == 2


def test_reopened_during_observe_is_not_overwritten(tmp_path, monkeypatch):
    """세는 도중(판정과 기록 사이)에 재발이 확정되면 수치도 적지 않는다."""
    _solved(tmp_path, before=6, after=2)
    spec = importlib.util.spec_from_file_location("vi_e580", VI)
    vi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vi)
    real, once = vi._count_verdict, []

    def _verdict(pre, post):
        if not once:
            once.append(1)
            _cause(tmp_path, _fail(tmp_path))
        return real(pre, post)
    monkeypatch.setattr(vi, "_count_verdict", _verdict)
    vi.observe(days=7, db=str(_db(tmp_path)))
    assert _row(tmp_path) == ("REOPENED", 0, None, None)


# ── 12-29 세 번째 독립 설계 검증의 반례 ──
@pytest.mark.parametrize("cause,ask", [
    ("확인서 출력 오류", "확인서 출력 오류 고쳐줘"), ("수정일 갱신 오류", "수정일 갱신 오류 다시 고쳐줘"),
    ("문제은행 업로드 오류", "문제은행 업로드 오류 확인해줘"), ("다시보기 재생 오류", "다시보기 재생 오류 고쳐줘")])
def test_nouns_that_start_like_ask_words_are_found(tmp_path, monkeypatch, cause, ask):
    ev = _fail(tmp_path)
    _cause_text(tmp_path, ev, cause)
    _fix(tmp_path, ev)
    assert cause in _next_prompt(tmp_path, monkeypatch, ask)


def test_double_separator_in_evidence(tmp_path, monkeypatch):
    ev = _verified(tmp_path)
    _cli(tmp_path, RT, "fix-result", ev, "passed", "--evidence", "config 경로 추가 | | failed: 옛 출력", "--test", "t_fix.py::test_ok")
    assert "옛 출력" in _next_prompt(tmp_path, monkeypatch)


def _pass_while_recording(tmp, monkeypatch, target):
    m = _rt(monkeypatch, tmp)

    def _run(_node):
        _fail(tmp)
        return True, "rc=0"
    monkeypatch.setattr(m, "_run_regression_test", _run)
    return m.set_fix_result(target, "passed", "배포 목록에 config 경로 추가", "t_fix.py::test_ok")


def test_rule_name_target_stays_on_the_tested_event(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    out = _pass_while_recording(tmp_path, monkeypatch, "미반영")
    assert (out["event_id"], _status(tmp_path)) == (int(ev), [("VERIFIED",)])


def test_recurrence_while_testing_is_counted(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cause(tmp_path, ev)
    _pass_while_recording(tmp_path, monkeypatch, ev)
    assert "그 뒤 같은 유형 재발 1건" in _next_prompt(tmp_path, monkeypatch)


def test_old_row_without_baseline_shows_no_count(tmp_path, monkeypatch):
    ev = _verified(tmp_path)
    _fail(tmp_path)
    with sqlite3.connect(_db(tmp_path)) as c:
        c.execute("UPDATE recurrence_improvements SET improvement_plan=' | passed: config 경로 추가'")
        c.execute("UPDATE recurrence_events SET improvement_id=NULL, auto_fix_status='open' WHERE id=?", (ev,))
    out = _next_prompt(tmp_path, monkeypatch)
    assert ("config 경로 추가" in out, "그 뒤 같은 유형 재발" in out) == (True, False)


def test_pass_without_confirmed_cause_says_so(tmp_path):
    ev = _fail(tmp_path)
    assert "note" in json.loads(_fix(tmp_path, ev).stdout)


@pytest.mark.parametrize("first", [None, "suspected"])
def test_following_that_note_records_the_fix(tmp_path, monkeypatch, first):
    """안내한 순서(원인 확정 → 다시 실행)대로 하면 실제로 남는다 — 종전엔 «해결이 확인됨» 으로 거부돼 막다른 길이었다."""
    ev = _fail(tmp_path)
    if first:
        _cause(tmp_path, ev, first)
    _fix(tmp_path, ev)
    _cause(tmp_path, ev)
    _fix(tmp_path, ev)
    assert "config 경로 추가" in _next_prompt(tmp_path, monkeypatch)


@pytest.mark.parametrize("ask", ["어제 하던 작업 이어서 진행하는데 배포했는데 설정파일이 빠졌잖아", "지난번 화면 정리 끝나고 서버 올리다가 배포 목록에 설정파일 누락 났어"])
def test_problem_after_a_long_lead_in_is_found(tmp_path, monkeypatch, ask):
    _verified(tmp_path)
    assert "config 경로 추가" in _next_prompt(tmp_path, monkeypatch, ask)


def test_long_unrelated_prompt_gets_nothing(tmp_path, monkeypatch):
    _verified(tmp_path)
    ask = "사용자 관리 화면에서 목록 조회 조건을 추가하고 엑셀 내려받기 단추를 넣은 다음 배포 일정까지 문서로 정리해서 팀에 공유할 수 있게 만들어줘"
    assert "재발기록" not in _next_prompt(tmp_path, monkeypatch, ask)


def _second_fix(tmp, days_after):
    """같은 규칙의 다른 원인을 실제 CLI 로 해결하고, 첫 행 기준 days_after 일 뒤 일로 옮긴다."""
    with sqlite3.connect(_db(tmp)) as c:
        iid, t0 = c.execute("SELECT improvement_id, pre_measured_at FROM recurrence_improvements ORDER BY improvement_id").fetchone()
    ev = _fail(tmp)
    _cause_text(tmp, ev, "캐시 서버 주소가 옛 값")
    _fix(tmp, ev)
    at = (datetime.fromisoformat(t0) + timedelta(days=days_after)).isoformat(timespec="seconds")
    with sqlite3.connect(_db(tmp)) as c:
        c.execute("UPDATE recurrence_improvements SET pre_measured_at=? WHERE improvement_id<>?", (at, iid))
        c.execute("DELETE FROM recurrence_events WHERE id=?", (int(ev),))
    return iid


def test_other_fix_does_not_end_a_running_observation(tmp_path):
    """관찰 중인 개선이 있는데 같은 규칙의 다른 원인을 해결 — 관찰 판정은 그대로 나온다."""
    _solved(tmp_path, before=10, after=1)
    with sqlite3.connect(_db(tmp_path)) as c:                  # verify-improvement start 가 만든 행과 같은 꼴
        c.execute("UPDATE recurrence_improvements SET status='OBSERVING', verified=0, problem_summary='metric=재발률|direction=descending'")
    iid = _second_fix(tmp_path, 1)
    _cli(tmp_path, VI, "observe", "--days", "7")
    with sqlite3.connect(_db(tmp_path)) as c:
        assert c.execute("SELECT status, verified FROM recurrence_improvements WHERE improvement_id=?", (iid,)).fetchone() == ("VERIFIED", 1)


def test_overlapping_fixes_keep_counts_without_a_trend(tmp_path):
    _solved(tmp_path, before=10, after=1)
    iid = _second_fix(tmp_path, 0.001)
    _cli(tmp_path, VI, "observe", "--days", "7")
    with sqlite3.connect(_db(tmp_path)) as c:
        pre, post, s = c.execute("SELECT pre_metric, post_metric, problem_summary FROM recurrence_improvements WHERE improvement_id=?", (iid,)).fetchone()
    assert (pre, post, "window=7일|전후=판정 보류|판정 보류=다른 해결과 겹침" in s) == (10, 1, True)


@pytest.mark.parametrize("where", ["fix-result", "root-cause", "mark-applied"])
def test_password_in_evidence_is_not_stored(tmp_path, where):
    pw = "hunter2" + "pass"
    ev = _verified(tmp_path) if where == "mark-applied" else _fail(tmp_path)
    proof = f"배포 확인 https://admin:{pw}@h/x 응답 200"
    if where == "root-cause":
        _cli(tmp_path, RT, "root-cause", ev, "--cause", "배포 목록에 설정파일 누락", "--evidence", proof, "--status", "confirmed")
    elif where == "fix-result":
        _cause(tmp_path, ev)
        _cli(tmp_path, RT, "fix-result", ev, "failed", "--evidence", proof)
    else:
        _mark(tmp_path, "rec:1", "--result", "success", "--evidence", proof)
    if where == "mark-applied":
        text = _jsonl(tmp_path).read_text(encoding="utf-8")
    else:
        with sqlite3.connect(_db(tmp_path)) as c:
            text = str(c.execute("SELECT * FROM recurrence_improvements").fetchall() + c.execute("SELECT * FROM recurrence_events").fetchall())
    assert ("[MASKED]" in text, pw in text) == (True, False)


def test_fix_text_is_shown_with_its_check(tmp_path, monkeypatch):
    ev = _fail(tmp_path)
    _cli(tmp_path, RT, "root-cause", ev, "--cause", "배포 목록에 설정파일 누락", "--evidence", "deploy.list 12행에 config 없음",
         "--status", "confirmed", "--fix", "목록 생성기를 고침")
    _fix(tmp_path, ev)
    assert "해결: 목록 생성기를 고침 / 확인: 배포 목록에 config 경로 추가" in _next_prompt(tmp_path, monkeypatch)


def test_rewriting_solved_cause_is_not_a_recurrence(tmp_path):
    ev = _verified(tmp_path)
    _cause(tmp_path, ev)
    assert _status(tmp_path) == [("VERIFIED",)]


def test_reworded_cause_lists_existing_fix(tmp_path):
    _verified(tmp_path)
    out = json.loads(_cause_text(tmp_path, _fail(tmp_path), "설정파일이 배포 목록에 누락됨").stdout)
    assert "배포 목록에 설정파일 누락" in out["same_rule_fixes"]["list"][0]


# ── 12-29 네 번째 독립 설계 검증의 반례 ──
def _jsonl(tmp):
    return _db(tmp).parent / "experience-outcomes.jsonl"


def test_record_after_a_half_written_line_is_readable(tmp_path, monkeypatch):
    _solved(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "other")
    _jsonl(tmp_path).write_text('{"id": "rec:1", "resu', encoding="utf-8")
    _mark(tmp_path, "rec:1", "--result", "success", "--evidence", "t_a.py::x 통과")
    assert "다른 세션 재사용 성공 1" in _next_prompt(tmp_path, monkeypatch)


@pytest.mark.parametrize("sessions,want", [(["b", "b", "b"], 1), (["b", "c"], 2), (["solver"], 0), ([""], 0)])
def test_reuse_is_counted_once_per_other_session(tmp_path, monkeypatch, sessions, want):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "solver")
    _solved(tmp_path)
    for s in sessions:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", s)
        assert _mark(tmp_path, "rec:1", "--result", "success", "--evidence", "t_a.py::x 통과") == 0
    assert (f"재사용 성공 {want}" in _next_prompt(tmp_path, monkeypatch)) is bool(want)


@pytest.mark.parametrize("ask", ["아직도 이거 다시 확인해서 고쳐줘 배포 설정파일 누락", "다시 확인 부탁해 고쳐줘 배포 설정파일 누락됐어"])
def test_leading_ask_words_do_not_push_out_the_problem(tmp_path, monkeypatch, ask):
    _verified(tmp_path)
    assert "배포 목록에 설정파일 누락" in _next_prompt(tmp_path, monkeypatch, ask)


def test_cut_window_shows_the_compared_length(tmp_path, monkeypatch):
    _solved(tmp_path, before=6, after=0)
    with sqlite3.connect(_db(tmp_path)) as c:
        t0 = datetime.fromisoformat(c.execute("SELECT pre_measured_at FROM recurrence_improvements").fetchone()[0])
        c.execute("INSERT INTO recurrence_improvements(rule_id, problem_summary, pre_measured_at, status) VALUES ('미반영', 'x', ?, 'REJECTED')",
                  ((t0 + timedelta(days=2)).isoformat(timespec="seconds"),))
    _cli(tmp_path, VI, "observe", "--days", "7")
    assert "해결 전후 2일" in _next_prompt(tmp_path, monkeypatch)


def test_solved_event_keeps_its_cause(tmp_path, monkeypatch):
    ev = _verified(tmp_path)
    _cause_text(tmp_path, ev, "전혀 다른 확정 원인")
    assert "config 경로 추가" in _next_prompt(tmp_path, monkeypatch, "배포했는데 설정파일이 빠졌잖아 고쳐줘")


def test_promotion_list_with_unmeasured_fix(tmp_path, monkeypatch):
    _verified(tmp_path)
    with sqlite3.connect(_db(tmp_path)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS problem_solutions (id INTEGER PRIMARY KEY, problem TEXT, solution TEXT, reusable_score INTEGER, "
                  "hit_count INTEGER, verified INTEGER, files_modified TEXT, commands_run TEXT, apply_count INTEGER, experience_type TEXT, "
                  "session_id TEXT, category TEXT, ts TEXT)")
    monkeypatch.setenv("PYTHONPATH", str(HOOKS))              # 임시 프로젝트에는 훅 폴더가 없음
    r = _cli(tmp_path, ROOT / ".claude" / "scripts" / "promote-experience.py", "list")
    assert "pre=미측정→post=미측정" in r.stdout, r.stderr[-600:]


def test_old_table_without_measure_columns(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    with sqlite3.connect(_db(tmp_path)) as c:
        c.execute("CREATE TABLE recurrence_improvements (improvement_id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id TEXT NOT NULL, category TEXT, "
                  "problem_summary TEXT, root_cause TEXT, improvement_plan TEXT, verified INTEGER DEFAULT 0, status TEXT, ts_created TEXT, ts_updated TEXT)")
    _verified(tmp_path)
    assert _status(tmp_path) == [("VERIFIED",)]


_DIE = """
import importlib.util, os, sqlite3, sys
real = sqlite3.connect
class C(sqlite3.Connection):
    armed = False
    def commit(self):
        if C.armed: os._exit(9)
        super().commit()
    def __exit__(self, *a):
        if C.armed: os._exit(9)
        return super().__exit__(*a)
sqlite3.connect = lambda *a, **k: real(*a, **{**k, 'factory': C})
sp = importlib.util.spec_from_file_location('m', sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
if hasattr(m, 'ensure_schema'):
    m.ensure_schema(); m.ensure_schema = lambda: None
    m._run_regression_test = lambda n: (True, 'rc=0')
C.armed = True
exec(sys.argv[2])
"""


@pytest.mark.parametrize("step", ["record", "root-cause", "fix-result", "observe"])
def test_killed_before_commit_leaves_the_previous_state(tmp_path, step):
    """기록 직전 강제 종료 = 앞 상태 그대로 · 잠금도 남지 않아 같은 명령을 다시 하면 된다."""
    if step == "observe":
        ev = _solved(tmp_path, before=6, after=2)
    else:
        ev = _fail(tmp_path)
    if step == "fix-result":
        _cause(tmp_path, ev)
    call = {"record": "m.record('미반영', 'dev', 'x')", "root-cause": f"m.set_root_cause('{ev}', '원인', 'deploy.list 12행 확인함', 'confirmed')",
            "fix-result": f"m.set_fix_result('{ev}', 'passed', '배포 목록에 config 추가', 't_fix.py::test_ok')",
            "observe": f"m.observe(days=7, db={str(_db(tmp_path))!r})"}[step]

    def dump():
        with sqlite3.connect(_db(tmp_path), timeout=1) as c:
            c.execute("BEGIN IMMEDIATE")
            return [c.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("recurrence_rules", "recurrence_events", "recurrence_improvements")]
    before = dump()
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", _DIE, str(VI if step == "observe" else RT), call], capture_output=True, timeout=120,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}, cwd=str(tmp_path))
    assert (r.returncode, dump()) == (9, before), r.stderr[-600:]


def test_unwritable_result_file_is_an_error(tmp_path):
    _solved(tmp_path)
    _jsonl(tmp_path).mkdir()                                  # 쓸 수 없는 자리
    assert _mark(tmp_path, "rec:1", "--result", "fail", "--evidence", "t_b.py::y 실패") != 0
