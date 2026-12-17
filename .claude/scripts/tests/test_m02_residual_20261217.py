"""M02 독립 채점에서 F=0 이던 사례 중 현재 코드에도 남아 있던 결함 5건 (판정 5ec74d3b · 8f06b91e · 7ae27bbd).

각 시험은 고치기 전 코드에서 실패한다 (역검증은 .ai-collab/evidence/R375/7ae27bbd_m02_residual_20261217.md).
"""
import importlib.util
import json
import marshal
import os
import py_compile
import sys
import threading
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for _p in ("hooks", "hooks/tool", "hooks/prompt", "scripts", "scripts/lib"):
    if str(ROOT / ".claude" / _p) not in sys.path:
        sys.path.insert(0, str(ROOT / ".claude" / _p))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / ".claude" / rel))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# ── M02-09: 자연어 삭제 지시의 대상 = 대기 명령의 대상 전체와 정확히 ──────────────────────
@pytest.fixture(scope="module")
def ua():
    return _load("m02_user_approval", "hooks/prompt/user_approval.py")


def _ask(ua, says, cmd, **kw):
    w = dict(session="s", category="data_loss", age_sec=5, command_preview=cmd, task_id="appr-x", **kw)
    return ua.natural_approval_target(says, [w], "s")


@pytest.mark.parametrize("says,cmd", [
    ("build.log 삭제해", "CMD tmp/build.log"),
    ("tmp/build.log 삭제해", "CMD -f tmp/build.log"),
    ("tmp/build.log 삭제해", "CMD ./tmp/build.log/"),
    ("build.log를 삭제해", "CMD tmp/build.log"),               # 조사가 붙은 이름
    ("tmp/a tmp/b 삭제해", "CMD tmp/b tmp/a"),                  # 여러 대상 = 순서 무관 전부
    ("tmpdir 지워", "CMD tmpdir"),                              # 경로 모양이 아닌 이름은 종전 동작 그대로
    ("삭제해", "CMD tmp/a tmp/b"),                              # 대상을 말하지 않음 = 하나뿐인 요청 전체 (종전 계약)
])
def test_m02_09_exact_target_is_approved(ua, says, cmd):
    assert _ask(ua, says, cmd) == "appr-x"


@pytest.mark.parametrize("says,cmd,extra", [
    ("build.log 삭제해", "CMD tmp/old-build.log.bak", {}),      # 이름이 일부만 같음
    ("build.log 삭제해", "CMD tmp/my-build.log", {}),
    ("tmp/a 삭제해", "CMD tmp/abc", {}),                        # 접두사만 같음
    ("tmp/a 삭제해", "CMD tmp/a/b", {}),                        # 상위 폴더를 말함
    ("tmp/a 삭제해", "CMD tmp/a C:/data/b", {}),                # 말하지 않은 대상이 더 있음
    ("tmp/a tmp/b 삭제해", "CMD tmp/a", {}),                    # 지시가 더 넓음
    ("report.md를 삭제해", "CMD tmpdir", {}),                   # 조사 때문에 «대상 안 말함» 으로 보던 것
    ("tmp/a 삭제해", "CMD tmp/a && CMD data", {}),              # 이어 붙인 명령 = 대상 확정 불가
    ("tmp/a 삭제해", "CMD tmp/a*", {}),
    ("tmp/a 삭제해", "CMD tmp/a", {"command_truncated": True}),  # 잘린 명령 = 뒤에 더 있을 수 있음
])
def test_m02_09_other_target_is_not_approved(ua, says, cmd, extra):
    assert _ask(ua, says, cmd, **extra) is None


def test_m02_09_waiting_list_tells_when_command_is_cut(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    import sqlite3
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, status TEXT NOT NULL, created_at INTEGER NOT NULL, "
                  "completed_at INTEGER, approval_state TEXT DEFAULT 'not_required', risk_category TEXT, risk_detail TEXT, approved_at INTEGER, "
                  "approved_by TEXT)")
    g = _load("m02_gate", "scripts/approval-gate.py")
    assert str(g.get_db_path()).startswith(str(tmp_path))
    g.request_approval("appr-00000000aa01", "CMD " + "x" * 200, "data_loss", "d", session="s")
    g.request_approval("appr-00000000aa02", "CMD y", "data_loss", "d", session="s")
    cut = {w["task_id"]: w["command_truncated"] for w in g.list_waiting()}
    assert cut == {"appr-00000000aa01": True, "appr-00000000aa02": False}


# ── M02-10: 답한 검토 판을 모를 때 이전 절 지시가 조용히 빠지지 않음 ─────────────────────────
_SHA = "a" * 40
_REVIEW = ("---\nrequest_id: R1\nreviewed_commit: " + _SHA + "\nverdict: changes_requested\n---\n"
           "## 1차 검토\n- P0 첫 지시 내용입니다\n## 2차 검토\n- P1 둘째 지시 내용입니다\n")


@pytest.fixture
def collab(tmp_path, monkeypatch):
    c = _load("m02_collab", "scripts/ai-collab-report.py")
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R1.md").write_text(_REVIEW, encoding="utf-8")
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.setattr(c, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(c, "_full_commit", lambda x: x.lower())
    monkeypatch.setattr(c, "_git", lambda *a, **k: "")
    return c


def test_m02_10_unknown_answered_version_reports_missing_items(collab):
    (rid, items, note), = collab._review_queue({"requests": {}})
    assert rid == "R1" and [i["text"] for i in items] == ["둘째 지시 내용입니다"]     # 종전 계약: 최신 절만 큐
    assert "이전 절 지시 1건" in note


def test_m02_10_still_reported_when_latest_items_are_done(collab):
    done = {collab.review_item_key("R1", "P1", "둘째 지시 내용입니다"): {}}
    (rid, items, note), = collab._review_queue({"requests": {}, "review_items_done": done})
    assert rid == "R1" and items == [] and "이전 절 지시 1건" in note


def test_m02_10_falls_back_to_version_in_report_commit(collab, monkeypatch):
    first = _REVIEW.split("## 2차")[0]
    monkeypatch.setattr(collab, "_git", lambda *a, **k: first if a[0] == "show" else "")
    (_, items, note), = collab._review_queue({"requests": {"R1": {"head_commit": _SHA}}})
    assert [i["text"] for i in items] == ["둘째 지시 내용입니다"] and "이전 절" not in note


def test_m02_10_seen_items_are_not_counted_as_missing(collab):
    k = collab.review_item_key("R1", "P0", "첫 지시 내용입니다")
    st = {"requests": {}, "review_items_seen": {k: {"rid": "R1", "prio": "P0", "text": "첫 지시 내용입니다"}}}
    (_, items, note), = collab._review_queue(st)
    assert len(items) == 2 and "이전 절" not in note


# ── M02-11: 원장이 비어 있어도 실제로 일하는 다른 세션이 있으면 예약 실패 때 보류 ───────────────
@pytest.fixture
def guard(tmp_path, monkeypatch):
    g = _load("m02_guard", "hooks/tool/session_write_guard.py")
    monkeypatch.setattr(g, "_ROOT", tmp_path)
    monkeypatch.setattr(g, "_STORE", tmp_path / "session-writes.json")
    monkeypatch.setattr(g, "_diag", lambda *a, **k: None)
    return g


class _NoLock:
    held = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _pre(g, tmp, sid, out):
    raw = json.dumps({"session_id": sid, "transcript_path": str(tmp / f"{sid}.jsonl"), "tool_input": {"file_path": str(tmp / "x.py")}})
    out[sid] = g.run_action(types.SimpleNamespace(raw=raw), "pre")


@pytest.mark.parametrize("fault", ["lock", "save"])
def test_m02_11_empty_store_two_active_sessions_never_both_pass(guard, tmp_path, monkeypatch, fault):
    if fault == "lock":
        monkeypatch.setattr(guard, "_Locked", _NoLock)
    else:
        monkeypatch.setattr(guard, "_LOCK", tmp_path / "l.lock")
        monkeypatch.setattr(guard, "_save", lambda d: False)
    for s in ("A", "B"):
        (tmp_path / f"{s}.jsonl").write_text("{}", encoding="utf-8")
    out = {}
    ts = [threading.Thread(target=_pre, args=(guard, tmp_path, s, out)) for s in ("A", "B")]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert all(r is not None and r.rc == 2 for r in out.values()) and len(out) == 2


def test_m02_11_single_user_with_closed_old_session_is_not_blocked(guard, tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "_Locked", _NoLock)
    (tmp_path / "A.jsonl").write_text("{}", encoding="utf-8")
    old = tmp_path / "OLD.jsonl"
    old.write_text("{}", encoding="utf-8")
    os.utime(old, (time.time() - 600, time.time() - 600))      # 10분 전에 멈춘 세션
    out = {}
    _pre(guard, tmp_path, "A", out)
    assert out["A"] is None


# ── M02-13: 캐시 본문은 해석하지 않고 «원본을 다시 컴파일한 바이트» 와 대조 ─────────────────────
@pytest.fixture(scope="module")
def oc():
    return _load("m02_cleanup", "scripts/own-cleanup.py")


def _pyc(src: Path, opt: int = 0) -> Path:
    tag = sys.implementation.cache_tag + (f".opt-{opt}" if opt else "")
    out = src.with_name(f"{src.stem}.{tag}.pyc")
    py_compile.compile(str(src), cfile=str(out), doraise=True, optimize=opt)
    return out


@pytest.mark.parametrize("opt", [0, 1, 2])
def test_m02_13_real_cache_matches_source(oc, tmp_path, opt):
    src = tmp_path / "m.py"
    src.write_text('"""설명"""\nassert 1\ndef f(x):\n    """doc"""\n    return [x, "한글"]\n', encoding="utf-8")
    assert oc._pyc_pairs_source(str(_pyc(src, opt)), str(src)) is True


def test_m02_13_body_from_other_source_is_kept(oc, tmp_path):
    """머리(시각·크기)는 이 원본 것인데 본문은 다른 코드 — 종전에는 풀리기만 하면 캐시로 인정했다."""
    src = tmp_path / "m.py"
    src.write_text("M = 1\n", encoding="utf-8")
    good = _pyc(src)
    forged = marshal.dumps(compile("M = 2\n", str(src), "exec"))
    good.write_bytes(good.read_bytes()[:16] + forged)
    assert oc._pyc_pairs_source(str(good), str(src)) is False


def test_m02_13_untrusted_body_is_never_unmarshalled(oc, tmp_path, monkeypatch):
    src = tmp_path / "m.py"
    src.write_text("M = 1\n", encoding="utf-8")
    good = _pyc(src)

    def boom(*a, **k):
        raise AssertionError("신뢰할 수 없는 본문을 해석함")
    monkeypatch.setattr(marshal, "loads", boom)
    assert oc._pyc_pairs_source(str(good), str(src)) is True
    raw = good.read_bytes()
    good.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    assert oc._pyc_pairs_source(str(good), str(src)) is False


# ── M02-16: import 간선 = 실제로 찾아지는 파일만 · 확정 못 하면 추정으로 구분 ───────────────────
def test_m02_16_import_edges_resolve_like_python():
    import ast
    qb = _load("m02_baseline", "scripts/quality-baseline.py")
    S = ".claude/scripts"
    paths = {f"{S}/route.py", f"{S}/lib/router.py", f"{S}/lib/trace.py", f"{S}/lib/logx.py", f"{S}/a/util.py",
             f"{S}/util.py", f"{S}/lib/util.py", f"{S}/json.py"}

    def t(code, at):
        return dict(qb._import_targets(ast.parse(code).body[0], at, paths))
    assert t("from router import route", f"{S}/t.py") == {f"{S}/lib/router.py": True}        # 함수 이름 ≠ 같은 이름 파일
    assert t("from os import path", f"{S}/t.py") == {}
    assert t("import os.json", f"{S}/t.py") == {}                                             # 점 이름 끝 낱말만 맞추지 않음
    assert t("from lib import trace", f"{S}/t.py") == {f"{S}/lib/trace.py": True}
    assert t("from . import logx", f"{S}/lib/trace.py") == {f"{S}/lib/logx.py": True}         # 종전에 빠지던 상대 import
    assert t("import util", f"{S}/a/x.py") == {f"{S}/a/util.py": True}                        # 같은 폴더가 먼저
    assert t("import util", ".claude/hooks/h.py") == {f"{S}/util.py": False, f"{S}/lib/util.py": False}   # 둘 다 후보 = 추정
