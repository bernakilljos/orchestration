"""R375 개선 2 (2026-12-01): compact 뒤 진행 중 요청의 원문·금지·완료조건·증거 재주입 (request-ledger compact-brief + PostCompact 훅).
격리: CLAUDE_PROJECT_DIR = tmp_path (운영 원장 미접촉)."""
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
HOOK = SCRIPTS.parent / "hooks" / "pre-compact-rules-reminder.sh"
BASH = shutil.which("bash")


def _load():
    spec = importlib.util.spec_from_file_location("ledger_cb", SCRIPTS / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


REQS = [
    {"id": "R1", "desc": "끝난 일", "status": "completed", "session_id": "S1"},
    {"id": "R2", "desc": "상태줄 고쳐\n디자인 임의 변경 금지\n끝나면 push", "status": "pending", "session_id": "S1",
     "items": [{"i": 1, "text": "레이아웃 유지", "state": "open"}, {"i": 2, "text": "시험", "state": "done", "evidence": "pytest 3 passed"}],
     "report_mode": "final_once"},
    {"id": "R3", "desc": "다른 세션 일", "status": "pending", "session_id": "S2"},
]


def test_brief_has_original_forbids_open_items_and_evidence():
    out = _load().compact_brief(REQS, "S1")
    assert "R2" in out and "R3" not in out and "R1" not in out                    # 이 세션 · 미완료만
    assert "디자인 임의 변경 금지" in out                                           # 금지 문장 원문 그대로
    assert "#1 레이아웃 유지" in out and "열린 항목 1/2" in out                     # 완료조건
    assert "끝난 항목 1 (근거 있는 것 1)" in out and "final_once" in out


def test_brief_falls_back_to_recent_and_caps_length():
    m = _load()
    out = m.compact_brief(REQS, "없는세션")
    assert "세션 일치 없음" in out and "R3" in out
    long = [{"id": "R9", "desc": "가" * 5000, "status": "pending", "session_id": "S"}]
    assert m.compact_brief(long, "S", max_chars=100).endswith("…생략(상한 초과)")
    assert m.compact_brief([], "S") == "[원장] 진행 중 요청 없음"


@pytest.mark.skipif(BASH is None, reason="bash 없음")
def test_hook_appends_brief_only_on_post_compact(tmp_path):
    proj = tmp_path / "proj"
    (proj / "plugins").mkdir(parents=True)
    (proj / ".claude" / "scripts").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir(parents=True)
    shutil.copy2(SCRIPTS / "request-ledger.py", proj / ".claude" / "scripts" / "request-ledger.py")
    (proj / ".claude" / "state" / "request-ledger.json").write_text(json.dumps({"requests": REQS}, ensure_ascii=False),
                                                                     encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "CLAUDE_CODE_SESSION_ID": "S1"}

    def run(event):
        return subprocess.run([BASH, str(HOOK)], input=json.dumps({"hook_event_name": event}), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env, timeout=60).stdout
    post, pre = run("PostCompact"), run("PreCompact")
    assert "COMPACT 직전 규칙" in post and "원장 재주입" in post and "디자인 임의 변경 금지" in post
    assert "COMPACT 직전 규칙" in pre and "원장 재주입" not in pre


@pytest.mark.skipif(BASH is None, reason="bash 없음")
@pytest.mark.parametrize("kit", [True, False])
def test_kit_rules_only_in_the_kit_repo(tmp_path, kit):
    """12-30 R799: 전파 대상(plugins 있음 · setup/modules 없음 · 전파 기록 있음)에는 키트 커밋 규칙을 내지 않고 요청 요약은 그대로 낸다."""
    proj = tmp_path / "proj"
    for d in ("plugins/exec_orch", ".claude/scripts/lib", ".claude/state", ".claude-plugin"):
        (proj / d).mkdir(parents=True)
    (proj / ".claude-plugin/plugin.json").write_text("{}", encoding="utf-8")
    shutil.copytree(SCRIPTS / "lib", proj / ".claude/scripts/lib", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(SCRIPTS / "request-ledger.py", proj / ".claude/scripts/request-ledger.py")
    (proj / ".claude/state/request-ledger.json").write_text(json.dumps({"requests": REQS}, ensure_ascii=False), encoding="utf-8")
    if kit:
        (proj / "setup/modules").mkdir(parents=True)
    else:
        (proj / ".claude/state/kit-merge-manifest.json").write_text("{}", encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "CLAUDE_CODE_SESSION_ID": "S1"}
    r = subprocess.run([BASH, os.environ.get("KIT_PCR_SRC") or str(HOOK)], input=json.dumps({"hook_event_name": "PostCompact"}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60)
    assert r.returncode == 0 and "원장 재주입" in r.stdout
    assert ("COMPACT 직전 규칙" in r.stdout) is kit


# ---- R375 개선 3: 요구사항 ↔ 변경 파일 자동 대조 ([추정] 후보) ----


def test_scope_check_flags_missing_items_and_out_of_scope_files():
    m = _load()
    req = {"id": "R5", "desc": "statusline 정본 선택 고쳐 · merge-to-target 원장도", "items": [
        {"i": 1, "text": "상태줄 시험", "state": "done", "evidence": "pytest 2 passed"},
        {"i": 2, "text": "원장 시험", "state": "done"},                       # 근거 없는 done = 누락 후보
        {"i": 3, "text": "보고", "state": "open"}]}
    res = m.scope_check(req, [".claude/scripts/statusline_context.py", ".claude/scripts/merge-to-target.py",
                              "docs/unrelated.md"], [])
    assert res["missing"] == ["#2 원장 시험", "#3 보고"]
    assert "docs/unrelated.md" in res["out_of_scope"]
    assert ".claude/scripts/statusline_context.py" in res["matched"] and ".claude/scripts/merge-to-target.py" in res["matched"]
    assert res["basis"].startswith("[추정]")


def test_scope_check_respects_scope_globs():
    m = _load()
    req = {"id": "R6", "desc": "고쳐줘", "items": []}
    res = m.scope_check(req, ["src/a.py", "docs/b.md"], ["src/*"])
    assert res["matched"] == ["src/a.py"] and res["out_of_scope"] == ["docs/b.md"]


# ---- R375 개선 6: 작업 단위 재개 요약 (읽기 전용) ----


def test_resume_text_restores_items_evidence_commits_and_approval():
    m = _load()
    req = {"id": "R8", "status": "approval_required", "ts": "2026-12-01T00:00:00", "desc": "배포 스크립트 고쳐",
           "items": [{"i": 1, "text": "수정", "state": "done", "evidence": "pytest 5 passed",
                      "commits": [{"sha": "abcdef1234567890"}]},
                     {"i": 2, "text": "배포", "state": "open"}]}
    out = m.resume_text(req, {"head": "1234567", "branch": "main", "dirty": ["a.py"], "commits": ["abcdef1 fix(R8): 수정"]})
    assert "#1 [완료] 수정 · 근거: pytest 5 passed · 커밋 abcdef12" in out
    assert "#2 [열림] 배포 · 근거 없음" in out
    assert "사용자 승인 필요" in out and "HEAD 1234567" in out and "미커밋 1개" in out
    assert "fix(R8)" in out and "다시 실행하지 않음" in out


@pytest.mark.parametrize("ts,want", [(None, []), ("", []), ("2027-01-01T07:30:00", ["--since=2027-01-01T07:30:00"])])
def test_git_context_since_only_with_registered_time(monkeypatch, ts, want):
    """R796 제보: 등록 시각이 없으면 --since 를 붙이지 않는다 (날짜만 주면 git 이 지금 시각을 붙여 KST 00~09시에 음수 시각)."""
    m, calls = _load(), []
    monkeypatch.setattr(subprocess, "run", lambda a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    m._git_context({"id": "R1", "ts": ts})
    log = next(a for a in calls if "log" in a)
    assert [x for x in log if x.startswith("--since")] == want


@pytest.mark.parametrize("tz, ts, want", [
    ("KST-9", "2027-01-02T00:20:00", ["R1 09:30", "R1 00:30"]),      # 자정 직후(KST 00~09시)에 등록 — UTC 로는 아직 전날
    ("UTC0", "2027-01-02T00:20:00", ["R1 09:30"]),                   # 같은 글자라도 그 PC 의 지역 시각으로 읽는다
    ("KST-9", None, ["R1 09:30", "R1 00:30", "R1 00:10"]),           # 등록 시각이 없으면 빠뜨리지 않는다
])
def test_git_context_since_boundary_with_real_git(tmp_path, monkeypatch, tz, ts, want):
    """R796: 실제 git 으로 본 KST 경계 — 등록 직전 커밋은 빼고 직후 커밋은 넣는다."""
    m = _load()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setenv("TZ", tz)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=none"]
    subprocess.run([*git, "init", "-q"], check=True, timeout=30)
    for hm in ("00:10", "00:30", "09:30"):
        at = f"2027-01-02T{hm}:00 +0900"
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", f"R1 {hm}"], check=True, timeout=30,
                       env={**os.environ, "GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at})
    assert [c.split(" ", 1)[1] for c in m._git_context({"id": "R1", "ts": ts})["commits"]] == want


def test_git_context_matches_request_id_exactly():
    m = _load()
    ctx = m._git_context({"id": "R1", "ts": "2026-01-01T00:00:00"})
    assert all(not __import__("re").search(r"R1\d", c.split(" ", 1)[1]) or "R1 " in c or "R1)" in c for c in ctx["commits"])
