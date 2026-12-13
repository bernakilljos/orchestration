"""R375 544b050e «반례fixture» — 프롬프트 문맥 주입(중복 제거·경험 검색) 반례 고정 시험.

반례 축 (검토 원문): compact / 재개 / 동시 프로젝트 / 한국어·영어 / 긴 요구 / 오래된 경험 · 필수 근거 누락과 선택 참고 생략 구분.
compact 는 test_r258_own_cleanup.py::test_compact_resets_prompt_inject_dedupe_for_that_session_only 가 이미 고정 (중복 작성 X).
격리 임시 폴더·임시 DB 만 사용 (운영 .claude/state 미사용).
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import inject_experience as ie  # noqa: E402


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, KIT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ctx(sid):
    return types.SimpleNamespace(raw=json.dumps({"session_id": sid}))


@pytest.fixture
def pd(tmp_path, monkeypatch):
    m = _load("pd_544b", ".claude/hooks/prompt-dispatch.py")
    monkeypatch.setattr(m, "ROOT", str(tmp_path / "projA"))
    return m


REQ = "[대상 확정 REQUIRED]\n대상: <path> — 바로 진행"


# ── 재개: 세션이 바뀌면(재개·새 세션) 필수 문단이 처음처럼 다시 실린다 ──
def test_resume_new_session_reinjects(pd):
    assert pd._dedupe_session(REQ, _ctx("sess-old-1")) == REQ
    assert pd._dedupe_session(REQ, _ctx("sess-old-1")) == ""            # 같은 세션 20분 안 = 선택 참고 생략
    assert pd._dedupe_session(REQ, _ctx("sess-new-2")) == REQ           # 재개 뒤 새 세션 = 다시 실림


# ── 동시 프로젝트: 같은 세션 ID 라도 다른 프로젝트의 중복 기록이 이쪽 주입을 지우지 않는다 ──
def test_concurrent_projects_isolated(pd, tmp_path, monkeypatch):
    assert pd._dedupe_session(REQ, _ctx("sess-shared")) == REQ
    monkeypatch.setattr(pd, "ROOT", str(tmp_path / "projB"))
    assert pd._dedupe_session(REQ, _ctx("sess-shared")) == REQ


# ── 긴 요구: 한 줄만 바뀐 긴 요구 문단은 «같은 문단» 으로 지우지 않는다 (필수 내용 손실 방지) ──
def test_long_requirement_changed_line_kept(pd):
    long_req = "\n".join(f"요구 {i}: 항목 {i} 의 기준을 지킨다" for i in range(400))      # 약 10KB 한 문단
    assert pd._dedupe_session(long_req, _ctx("sess-long-1")) == long_req
    changed = long_req.replace("요구 399: 항목 399", "요구 399: 항목 399(수정)")
    assert pd._dedupe_session(changed, _ctx("sess-long-1")) == changed
    assert pd._dedupe_session(long_req + "\n\n새 문단", _ctx("sess-long-1")) == "새 문단"  # 그대로 반복한 문단만 빠짐


# ── 필수 근거 누락 vs 선택 참고 생략: 필수 훅 실패 표시는 20분 안 반복이어도 지우지 않는다 ──
def _run_dispatch(tmp_path, sid, fail_required):
    """격리 프로젝트에서 디스패처를 하위 프로세스로 실행 · 필수 훅(user-approval)을 강제로 실패시킨다."""
    drv = tmp_path / "drv.py"
    drv.write_text(
        "import sys, runpy, importlib\n"
        f"sys.path.insert(0, {str(KIT / '.claude' / 'hooks' / 'prompt')!r})\n"
        f"sys.path.insert(0, {str(KIT / '.claude' / 'hooks')!r})\n"
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('pdx', {str(KIT / '.claude' / 'hooks' / 'prompt-dispatch.py')!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        f"m.ROOT = {str(tmp_path / 'proj')!r}\n"
        "m.HOOKS = [h for h in m.HOOKS if h[0] in m.REQUIRED_HOOKS]\n"
        "real = m._run_one\n"
        "def fake(ctx, name, modname, box):\n"
        f"    if {fail_required!r} and name == 'user-approval':\n"
        "        box['err'] = 'RuntimeError: 강제 실패'\n"
        "        return\n"
        "    box['out'] = None\n"
        "m._run_one = fake\n"
        "m._write_log = lambda lines: None\n"
        "sys.exit(m.main([]))\n", encoding="utf-8")
    payload = json.dumps({"session_id": sid, "prompt": "반례 시험 프롬프트 입니다", "cwd": str(tmp_path / "proj")})
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path / "proj"))   # 12-13 장애 분석: 상속된 실제 kit 경로로 추적 로그(trace-events)에 가짜 «강제 실패» 가 기록됐다
    r = subprocess.run([sys.executable, "-X", "utf8", str(drv)], input=payload.encode("utf-8"),
                       capture_output=True, timeout=60, env=env)
    out = r.stdout.decode("utf-8", "replace")
    return json.loads(out) if out.strip() else {}


def test_required_hook_failure_not_deduped(tmp_path):
    (tmp_path / "proj" / ".claude" / "state").mkdir(parents=True)
    first = _run_dispatch(tmp_path, "sess-req-1", True)
    second = _run_dispatch(tmp_path, "sess-req-1", True)
    ctx1 = first.get("hookSpecificOutput", {}).get("additionalContext", "")
    ctx2 = second.get("hookSpecificOutput", {}).get("additionalContext", "")
    assert "[필수 훅 실패 · user-approval]" in ctx1
    assert "[필수 훅 실패 · user-approval]" in ctx2      # 반복 실패도 매번 보여야 함 (종전: 두 번째는 중복으로 사라짐)


# ── 한국어·영어: 대문자로 시작한 영어 불용어가 키워드가 되어 무관한 경험을 통과시키지 않는다 ──
def test_english_stopwords_case_insensitive():
    kws = ie._extract_keywords("The hook timeout and The dispatcher With the budget for the hook")
    assert "the" not in kws and "with" not in kws
    assert "hook" in kws and "timeout" in kws


def test_korean_english_mixed_keywords():
    kws = ie._extract_keywords("훅 타임아웃 디스패처 예산 hook timeout")
    assert {"타임아웃", "디스패처", "hook", "timeout"} <= set(kws)


COLS = ("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, session_id TEXT, "
        "problem TEXT, category TEXT, keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, "
        "verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5, problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, "
        "last_hit_ts TEXT, experience_type TEXT, apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)")


@pytest.fixture
def iso(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    st = proj / ".claude" / "state"
    st.mkdir(parents=True)
    db = st / "orca.db"
    c = sqlite3.connect(db)
    c.execute(COLS)
    c.commit()
    c.close()
    monkeypatch.setattr(_common, "ROOT", proj)
    monkeypatch.setattr(ie, "DB", db)
    return proj, db


def _add(db, **kw):
    c = sqlite3.connect(db)
    cols = ",".join(kw)
    c.execute(f"INSERT INTO problem_solutions ({cols}) VALUES ({','.join('?' * len(kw))})", tuple(kw.values()))
    c.commit()
    c.close()


def test_english_prompt_does_not_match_unrelated_by_stopwords(iso):
    proj, db = iso
    _add(db, session_id="s-1", problem="The report With the chart colors and the legend", solution="palette fix in chart.py",
         files_modified="chart.py", commands_run="pytest chart", category="ui")
    got = ie._find_experiences(ie._extract_keywords("The hook timeout With the dispatcher budget"), current_project=str(proj))
    assert got == []                                   # 공통 낱말은 불용어(the·with)뿐 = 무관


# ── 오래된 경험: STALE·ARCHIVED 는 관련 낱말이 겹쳐도 주입하지 않는다 ──
def test_stale_and_archived_excluded(iso):
    proj, db = iso
    for t in ("STALE", "ARCHIVED", None):
        _add(db, session_id="s-1", problem=f"dispatcher hook timeout budget {t}", solution="raise total budget in dispatcher",
             files_modified="prompt-dispatch.py", commands_run="pytest", category="hook", experience_type=t,
             problem_hash=f"h-{t}")
    got = ie._find_experiences(ie._extract_keywords("dispatcher hook timeout budget"), current_project=str(proj))
    assert [r[8] for r in got] == [None]
