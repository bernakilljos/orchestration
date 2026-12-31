"""R375 12-22 R995 (사용자 «왜 저절로 개발을 안 해 · 증명해»): 판정 대기 보류(--blocked)가 리뷰가 «미충족만 독립 개발» 이라 적은
key 까지 «개발 불가» 로 묶어 후보 0 → Stop «정상 대기» 통과. 수정: 리뷰 key 별 마지막 잔여 문장 분류(dev_residual) ·
판정 대기만인 --blocked 거부 · Claude 잔여가 있으면 보류 거부·기존 보류 해제 · lanes 종류별 집계. 운영 원장·state 는 tmp 로 주입."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
K_DEV, K_REV, K_MEAS, K_NONE = "a" * 16, "b" * 16, "c" * 16, "d" * 16
REVIEW = "\n".join([
    f"- {K_DEV}: 부분 인정. 운영 호출자 0곳은 잔여. 기존 운영 경로 재사용 가능성 확인 후 실제 연결 증거 제출.",
    f"- {K_REV}: 75/75 인정. 기존 247행 독립 대조는 잔여. 회복 증거 재제출 금지.",
    '{"request_id":"R375","verdict":"partial","key":"' + K_MEAS + '","criteria":{},"remaining":"동일 조건 A/B 최소 3회 조건 부족분만 보완."}',
    f"- {K_DEV} 이전 판정: 이 줄은 key 뒤 콜론이 없어 무시",
])
J = "판정 대기: 종결 요청 제출 · 개발 단계 완료: 재대조 / 불가: 판정 전 done·재제출 · 재평가: 이 key 판정 도착"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_r995", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R375.md").write_text(REVIEW + "\n", encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-r995")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    return m


def _seen(rl):
    p = rl._auto_file("sess-r995")
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def test_dev_residual_owner_classification(rl):
    r = rl.dev_residual("R375")
    assert r[K_DEV]["owner"] == "claude" and r[K_DEV]["src"] == "prose"
    assert r[K_REV]["owner"] == "reviewer"
    assert r[K_MEAS]["owner"] == "measure" and r[K_MEAS]["src"] == "json"
    assert K_NONE not in r


def test_dev_residual_missing_review_is_empty(rl):
    assert rl.dev_residual("R999") == {}


def test_judge_only_blocked_refused(rl):
    assert rl.cmd_hold_next(f"R375@{K_REV}", J, blocked=True) == 4
    assert f"R375@{K_REV}" not in (_seen(rl).get("held") or {})


def test_judge_only_hold_allowed_when_only_reviewer_residual(rl):
    assert rl.cmd_hold_next(f"R375@{K_REV}", J) == 0
    assert f"R375@{K_REV}" in rl._held_now(_seen(rl))


@pytest.mark.parametrize("key", [K_DEV, K_MEAS])
def test_judge_hold_refused_when_claude_residual(rl, key):
    assert rl.cmd_hold_next(f"R375@{key}", J) == 4


def test_judge_hold_allowed_after_residual_done(rl):
    cid = f"R375@{K_DEV}"
    assert rl.cmd_hold_next(cid, J + " · 잔여 처리: 커밋 1234abcd 증거 x.md") == 0
    assert cid in rl._held_now(_seen(rl))


def test_other_constraint_blocked_unchanged(rl):
    cid = f"R375@{K_DEV}"
    assert rl.cmd_hold_next(cid, "승인: 유료 모델 승인 전 사용 금지 · 판정 대기 · 개발 단계 완료", blocked=True) == 0
    assert cid in rl._held_now(_seen(rl))


def test_existing_blocked_judge_hold_released_by_held_now(rl):
    """수정 전에 기록된 판정 대기 --blocked 보류도 Claude 잔여가 있으면 후보로 돌아온다."""
    import time
    seen = {"held": {f"R375@{K_DEV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")},
                     f"R375@{K_REV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")}}}
    held = rl._held_now(seen)
    assert f"R375@{K_DEV}" not in held and f"R375@{K_REV}" in held


def test_hold_kind(rl):
    assert rl.hold_kind("승인: 유료") == "승인"
    assert rl.hold_kind("외부 PC 필요") == "외부"
    assert rl.hold_kind("실측 조건: 단독 CPU") == "실측"
    assert rl.hold_kind(J) == "판정대기"
    assert rl.hold_kind("그냥") == "기타"


def test_answered_when_report_later(rl, tmp_path):
    rev = "#### 2026-12-20 16:10 개별 판정\n" + f"- {K_DEV}: 실제 연결 증거 제출 필요.\n"
    rep = "### 추가 보고 — 2026-12-22 gate\n" + f"| {K_DEV[:8]} | 연결 증거 x | 종결해 주세요 |\n"
    r = rl.dev_residual("R375", text=rev, report_text=rep)
    assert r[K_DEV]["owner"] == "answered"


def test_not_answered_when_report_earlier_or_same_unknown(rl):
    rev = "#### 2026-12-22 개별 판정\n" + f"- {K_DEV}: 실제 연결 증거 제출 필요.\n"
    rep = "### 보고 — 2026-12-20\n" + f"| {K_DEV[:8]} | 예전 |\n"
    assert rl.dev_residual("R375", text=rev, report_text=rep)[K_DEV]["owner"] == "claude"
    rep2 = "### 보고 — 2026-12-22\n" + f"| {K_DEV[:8]} | 같은 날 |\n"
    assert rl.dev_residual("R375", text=rev, report_text=rep2)[K_DEV]["owner"] == "claude"


def test_storage_keeps_released_hold_record(rl):
    """보여 줄 때만 해제하고 저장 기록은 보존 (종전: 걸러진 목록을 다시 써 보류 기록이 지워짐)."""
    import time
    seen = {"held": {f"R375@{K_DEV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")}}}
    assert f"R375@{K_DEV}" not in rl._held_now(seen)
    assert f"R375@{K_DEV}" in rl._held_now(seen, view=False)
    rl._auto_file("sess-r995").write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    assert rl.cmd_hold_next(f"R375@{K_REV}", J) == 0
    stored = _seen(rl)["held"]
    assert f"R375@{K_DEV}" in stored and f"R375@{K_REV}" in stored


# --- R996: «개발할 게 없으면 다른 게 없는지» · 명시 일꾼 수가 동적 결정을 덮은 사실 기록 ---

def test_collab_pending_lines_fresh_stale_broken(rl, tmp_path):
    from datetime import datetime, timedelta, timezone
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    f = st / "ai-collab-pending.json"
    now = datetime.now(timezone.utc)
    f.write_text(json.dumps({"at": now.isoformat(), "ok": True,
                             "lines": ["- 리뷰 R354: 미처리 (`.ai-collab/reviews/R354.md`)", "기타 줄"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == ["리뷰 R354: 미처리 (`.ai-collab/reviews/R354.md`)"]
    f.write_text(json.dumps({"at": (now - timedelta(hours=7)).isoformat(), "ok": True, "lines": ["- 리뷰 R354: 미처리"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == []
    f.write_text(json.dumps({"at": now.isoformat(), "ok": False, "lines": ["- 리뷰 R354: 미처리"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == []
    f.write_text("{깨짐", encoding="utf-8")
    assert rl._collab_pending_lines() == []


def test_explicit_gate_workers_records_dynamic_budget(monkeypatch):
    import sys as _s
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in _s.path:
        _s.path.insert(0, lib)
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_WORKERS", "1")
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (5, "시험 동적"))
    assert iv._gate_workers(Path("."), ["tests"]) == 0
    why = iv._LAST_GATE_WORKERS["why"]
    assert "명시 ORCH_GATE_WORKERS=1" in why and "동적 CPU 예산이면 5" in why


def test_reviewer_owner_when_no_resubmit_required(rl):
    rev = f"{K_DEV}: 보완 응답 접수. 반례 수정 및 시험 제출 확인. 독립 승인 검토 우선 처리. 기존 보고 재제출 및 전체 게이트 재실행 요구 없음.\n"
    assert rl.dev_residual("R375", text=rev, report_text="")[K_DEV]["owner"] == "reviewer"


def test_reviewer_owned_hold_bypasses_starvation(rl, monkeypatch):
    monkeypatch.setattr(rl, "_starvation_hold_max", lambda: 1)
    for _k in ("usage", "memory", "cpu"):   # 12-22: 자원 주장은 실측 대조 → 실제로 높은 상황을 주입 (기대값 그대로)
        monkeypatch.setattr(rl, f"_hold_measure_{_k}", lambda _k=_k: {"state": "high", "text": f"{_k} high (주입)"})
    cid = f"R375@{K_REV}"
    assert rl.cmd_hold_next(cid, J) == 0
    assert rl.cmd_hold_next(cid, J) == 0            # 검토자 몫 판정 대기 = 리뷰 지문 보류 · 기아 상한 대상 아님
    assert rl.cmd_hold_next(f"R375@{K_NONE}", "자원: CPU 부하 · 개발 단계 완료") == 0
    assert rl.cmd_hold_next(f"R375@{K_NONE}", "자원: CPU 부하 · 개발 단계 완료") == 3   # 그 밖의 보류는 상한 그대로


def test_dynamic_gate_workers_reason_not_blank(monkeypatch):
    """동적 결정(명시값 없음) 정상 경로도 로그 근거가 «사유 미기록» 이 아님 — gate105 로그 실측 결함."""
    import sys as _s
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in _s.path:
        _s.path.insert(0, lib)
    import independent_verifier as iv
    iv._LAST_GATE_WORKERS.clear()
    iv._LAST_GATE_WORKERS.update(workers=4, why="", budget="CPU 예산 4 (시험)")
    assert iv._gate_workers_reason() == "CPU 예산 4 (시험)"
    iv._LAST_GATE_WORKERS.update(why="명시 2")
    assert iv._gate_workers_reason() == "명시 2"
    iv._LAST_GATE_WORKERS.clear()
    assert iv._gate_workers_reason() == "사유 미기록"


def test_r997_gate_split_matches_commit_hook_rule(tmp_path):
    """R997: 게이트 필요(코드·시험 정책·의존성) / 불필요(문서·보고·증거) 구분 = 커밋 훅 기준(_gate_input) 그대로."""
    import subprocess as sp, sys as _s
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in _s.path:
        _s.path.insert(0, lib)
    import independent_verifier as iv
    g = lambda *a: sp.run(["git", *a], cwd=tmp_path, capture_output=True, text=True, check=True)
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    for f in ("a.py", "doc.md", "pytest.ini", ".ai-collab/state.json", "guide.txt"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("0\n", encoding="utf-8")
    g("add", "-A"); g("commit", "-qm", "base")
    for f in ("a.py", "doc.md", "pytest.ini", ".ai-collab/state.json", "guide.txt"):
        (tmp_path / f).write_text("1\n", encoding="utf-8")
    (tmp_path / "new.py").write_text("x\n", encoding="utf-8")
    g("add", "a.py")
    r = iv.gate_split(tmp_path)
    assert r["gate"] == ["a.py", "pytest.ini"]
    assert r["no_gate"] == [".ai-collab/state.json", "doc.md", "guide.txt"]
    assert r["staged_gate"] == ["a.py"]
    assert r["untracked"] == ["new.py"]                       # 추적 안 된 파일은 자동 분류 X
    assert iv.gate_split(tmp_path, ["x.yml", "y.txt"])["gate"] == ["x.yml"]
    assert r["unknown"] == [] and "판정 불가" not in r["summary"]


def test_gate_split_git_failure_is_unknown_not_zero(tmp_path, monkeypatch):
    """12-29 결함 점검: git 조회가 실패하면 «게이트 묶음 필요 0» 으로 보여 코드를 문서처럼 올려도 되는 것으로 읽혔다."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "lib"))
    import independent_verifier as iv
    monkeypatch.setattr(iv, "_run_git_in", lambda *a, **k: None)
    r = iv.gate_split(tmp_path)
    assert r["unknown"] == ["바뀐 파일", "추적 안 된 파일", "인덱스"] and r["summary"].startswith("판정 불가")


def test_r999_same_day_answer_by_commit_time(rl):
    """R999: 같은 날 절은 그 줄을 넣은 커밋 시각으로 앞뒤 판정 — R354 e4955e51 → d1863b47 실측 (claude 잔여로 남아 기아 상한 거부)."""
    rev = "## 2026-12-22 R354 판정\n" + f"{K_DEV}: 기존 종결 절차로 처리.\n"
    rep = "### 2026-12-22 R354 대조\n" + f"| {K_DEV[:8]} | 종결해 주세요 |\n"
    later = lambda kind, ln: {"review": 100, "report": 200}[kind]
    earlier = lambda kind, ln: {"review": 200, "report": 100}[kind]
    unknown = lambda kind, ln: None
    r = rl.dev_residual("R354", text=rev, report_text=rep, line_time=later)[K_DEV]
    assert r["owner"] == "answered" and r["answered"]["by"] == "commit_time"
    assert rl.dev_residual("R354", text=rev, report_text=rep, line_time=earlier)[K_DEV]["owner"] == "claude"
    assert rl.dev_residual("R354", text=rev, report_text=rep, line_time=unknown)[K_DEV]["owner"] == "claude"   # 커밋 전·실패 = 보수
    assert rl.dev_residual("R354", text=rev, report_text=rep)[K_DEV]["owner"] == "claude"                    # 주입 본문 = 기존 계약 그대로


def test_r999_git_line_time_uncommitted_is_none(rl, monkeypatch, tmp_path):
    monkeypatch.setattr(rl, "ROOT", tmp_path)                     # git 저장소 아님 → blame 실패 = None
    assert rl._git_line_time("R354")("review", 1) is None


def test_r999_no_residual_sentence_judge_hold_bypasses_starvation(rl, monkeypatch):
    """R999: 리뷰에 잔여 문장이 없는 key(검토자 대조 몫) 판정 대기 보류 = 리뷰 지문 보류 · 기아 상한 대상 아님."""
    monkeypatch.setattr(rl, "_starvation_hold_max", lambda: 1)
    monkeypatch.setattr(rl, "dev_residual", lambda rid, *a, **k: {})
    cid = f"R375@{K_NONE}"
    assert rl.cmd_hold_next(cid, J) == 0
    assert rl.cmd_hold_next(cid, J) == 0


def test_r999_stale_writer_does_not_drop_new_hold(rl):
    """R999: 오래된 판을 읽은 쓰기(Stop 판정)가 그사이 들어온 보류를 지우지 않는다 (잠금 + 다시 읽어 병합)."""
    sid = "sess-r995"
    stale = rl._auto_read(sid)                                         # Stop 이 먼저 읽은 판 (보류 없음)
    assert rl.cmd_hold_next(f"R375@{K_REV}", J) == 0                  # 그사이 hold-next
    rl._auto_write(sid, {**stale, "mark": "m", "count": 1, "held": rl._held_now(stale, view=False)})
    assert f"R375@{K_REV}" in (rl._auto_read(sid).get("held") or {})


def test_r1001_dispatch_events_memo_sees_append(rl, tmp_path):
    """R1001: 배정 기록 재파싱 메모 — 같은 파일이면 재사용, 줄이 추가되면 새로 읽는다 (낡은 이력 반환 X)."""
    log = tmp_path / "dispatch-log.jsonl"
    log.write_text(json.dumps({"cid": "X1", "event": "start", "ts": 1}) + "\n", encoding="utf-8")
    assert [e["cid"] for e in rl._dispatch_events()] == ["X1"]
    assert [e["cid"] for e in rl._dispatch_events()] == ["X1"]
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"cid": "X2", "event": "start", "ts": 2}) + "\n" + "{깨진 줄\n")
    ev, bad = rl._dispatch_events(with_bad=True)
    assert [e["cid"] for e in ev] == ["X1", "X2"] and bad == 1


def test_r1001_blame_table_reused_until_file_changes(rl, tmp_path, monkeypatch):
    """R1001: blame 표는 (HEAD·파일 내용)이 같으면 디스크 표 재사용 (blame 0회) · 파일이 바뀌면 다시 blame."""
    import subprocess
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    g = ["git", "-C", str(tmp_path)]
    subprocess.run(g + ["init", "-q"], check=True)
    subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t", "add", ".ai-collab/reviews/R375.md"], check=True)
    subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "r"], check=True)
    real, calls = subprocess.run, []

    def spy(cmd, *a, **k):
        if "blame" in cmd:
            calls.append(cmd)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", spy)
    t1 = rl._git_line_time("R375")("review", 1)
    t2 = rl._git_line_time("R375")("review", 1)
    assert t1 and t1 == t2 and len(calls) == 1
    p = tmp_path / ".ai-collab" / "reviews" / "R375.md"
    p.write_text(p.read_text(encoding="utf-8") + "추가 줄\n", encoding="utf-8")
    assert rl._git_line_time("R375")("review", 1) == t1 and len(calls) == 2


def test_1521_blame_table_survives_unrelated_commit(rl, tmp_path, monkeypatch):
    """12-23 R375 1521b7a7 실측: 열쇠가 HEAD 라 리뷰와 무관한 문서 커밋마다 blame 을 다시 해 Stop 8초 초과 6건 →
    무관 커밋 뒤에는 재사용(blame 0회 추가) · 리뷰 파일을 바꾼 커밋 뒤에는 다시 blame (새 줄 시각 반영 · 낡은 표 X)."""
    import subprocess
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    g = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(g + ["init", "-q"], check=True)
    subprocess.run(g + ["add", ".ai-collab/reviews/R375.md"], check=True)
    subprocess.run(g + ["commit", "-q", "-m", "r"], check=True)
    real, calls = subprocess.run, []

    def spy(cmd, *a, **k):
        if "blame" in cmd:
            calls.append(cmd)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", spy)
    t1 = rl._git_line_time("R375")("review", 1)
    assert t1 and len(calls) == 1
    (tmp_path / "other.md").write_text("문서\n", encoding="utf-8")                      # 무관한 문서 커밋 → HEAD 만 바뀜
    real(g + ["add", "other.md"], check=True)
    real(g + ["commit", "-q", "-m", "doc"], check=True)
    assert rl._git_line_time("R375")("review", 1) == t1 and len(calls) == 1
    p = tmp_path / ".ai-collab" / "reviews" / "R375.md"
    p.write_text(p.read_text(encoding="utf-8") + "새 판정\n", encoding="utf-8")
    real(g + ["commit", "-q", "-am", "review"], check=True)                            # 리뷰 파일 커밋 → 다시 blame
    n = sum(1 for _ in p.read_text(encoding="utf-8").splitlines())
    assert rl._git_line_time("R375")("review", n) and len(calls) == 2


# 12-29 실측: 판정·보고 커밋마다 전체 blame → Stop 25초 초과 2회 → 지난 표 뒤의 커밋만 blame. 결과는 전체 blame 과 항상 같아야 한다.
class _Repo:
    def __init__(self, rl, tmp_path, monkeypatch):
        import subprocess
        self.rl, self.root, self.real, self.full, self.inc, self.at = rl, tmp_path, subprocess.run, 0, 0, 1_700_000_000
        (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
        self.p = tmp_path / ".ai-collab" / "reviews" / "R375.md"
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")

        def spy(cmd, *a, **k):
            if "blame" in cmd:
                if any(str(x).startswith("^") for x in cmd):
                    self.inc += 1
                else:
                    self.full += 1
            return self.real(cmd, *a, **k)
        monkeypatch.setattr(subprocess, "run", spy)

    def git(self, *a):
        self.at += 100
        when = f"{self.at} +0000"
        env = dict(os.environ, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when)
        self.real(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, env=env, capture_output=True)

    def put(self, lines, commit=True):
        self.p.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        if commit:
            self.git("add", ".ai-collab/reviews/R375.md")
            self.git("commit", "-q", "-m", "r")

    def check(self):
        """(전체 blame 횟수, 증분 횟수) · 줄마다 시각이 전체 blame 과 같은지 확인."""
        self.full = self.inc = 0
        f, n = self.rl._git_line_time("R375"), len(self.p.read_bytes().splitlines())
        got, used = [f("review", i) for i in range(1, n + 1)], (self.full, self.inc)
        want = self.rl._blame_parse(".ai-collab/reviews/R375.md")[0]
        assert got == [want[i][0] if i in want else None for i in range(1, n + 1)]
        return used, got


@pytest.fixture
def blame_repo(rl, tmp_path, monkeypatch):
    r = _Repo(rl, tmp_path, monkeypatch)
    r.put([f"줄{i}" for i in range(20)])
    assert r.check()[0] == (1, 0)
    return r


@pytest.mark.parametrize("change", [
    lambda b: b + ["새1", "새2"], lambda b: b[:5] + ["중간"] + b[5:], lambda b: b[3:], lambda b: b[:7] + ["고침"] + b[8:],
    lambda b: b[10:] + b[:10]], ids=["append", "insert", "delete", "edit", "move"])
def test_blame_after_commit_reads_only_new_commits(blame_repo, change):
    base = [f"줄{i}" for i in range(20)]
    blame_repo.put(change(base))
    assert blame_repo.check()[0] == (0, 1)
    blame_repo.put(change(base) + ["한 번 더"])
    assert blame_repo.check()[0] == (0, 1)


def test_blame_uncommitted_lines_stay_unknown_and_keep_the_last_base(blame_repo):
    base = [f"줄{i}" for i in range(20)]
    blame_repo.put(base[:4] + ["미커밋"] + base[4:], commit=False)
    used, got = blame_repo.check()
    assert (used, got[4]) == ((0, 1), None)
    blame_repo.put(["둘째"] + base[:4] + ["미커밋"] + base[4:], commit=False)
    assert blame_repo.check()[0] == (0, 1)
    blame_repo.put(base[:4] + ["미커밋"] + base[4:] + ["끝"])        # 보고 작성 → Stop → 커밋 → Stop: 마지막으로 커밋과 같던 표가 기준으로 남아 있음
    used, got = blame_repo.check()
    assert (used, None in got) == ((0, 1), False)


def test_blame_merge_of_older_branch_matches_full(blame_repo):
    base = [f"줄{i}" for i in range(20)]
    blame_repo.git("checkout", "-q", "-b", "side")
    blame_repo.put(base + ["옆 가지"])
    blame_repo.git("checkout", "-q", "main")
    blame_repo.put(["앞줄"] + base)                                    # 기준 = 이 커밋 · 옆 가지는 이보다 옛 판에서 갈라짐
    blame_repo.check()
    blame_repo.git("merge", "-q", "--no-edit", "side")
    blame_repo.check()


def _drop_and_restore(repo):
    """줄 5 를 지웠다가 되돌린다 · 끝난 판은 처음과 내용이 같지만 줄 5 의 시각은 다르다."""
    base = [f"줄{i}" for i in range(20)]
    repo.put(base[:5] + base[6:])
    repo.put(base)
    repo.check()                                                       # 기준 = 되돌린 커밋
    return base


def test_blame_merge_with_same_content_from_older_branch_matches_full(blame_repo):
    """12-29 설계 검증 반례: 옛 갈래의 내용이 기준과 똑같아도 줄 시각은 다르다 → 지난 표를 쓰면 안 된다."""
    blame_repo.git("branch", "side")
    base = _drop_and_restore(blame_repo)
    blame_repo.git("checkout", "-q", "side")
    blame_repo.put(base + ["옆 가지"])
    blame_repo.git("merge", "-q", "--no-edit", "main")
    blame_repo.check()


def test_blame_reset_to_same_content_matches_full(blame_repo):
    base = _drop_and_restore(blame_repo)
    blame_repo.git("reset", "-q", "--hard", "HEAD~2")
    blame_repo.put(base + ["끝"])
    blame_repo.check()


def test_blame_other_file_renamed_into_place_matches_full(blame_repo):
    """12-29 두 번째 설계 검증: 이름이 바뀐 다른 파일의 줄 번호를 이 파일의 지난 표에서 찾으면 안 된다."""
    other = blame_repo.p.with_name("o.md")
    other.write_bytes("".join(f"다른{i}\n" for i in range(20)).encode("utf-8"))
    blame_repo.git("add", ".")
    blame_repo.git("commit", "-q", "-m", "o")
    blame_repo.put([f"줄{i}" for i in range(20)] + ["끝"])
    blame_repo.check()                                                 # 기준 = 두 파일이 다 있는 커밋
    blame_repo.git("rm", "-q", ".ai-collab/reviews/R375.md")
    blame_repo.git("commit", "-q", "-m", "rm")
    blame_repo.git("mv", ".ai-collab/reviews/o.md", ".ai-collab/reviews/R375.md")
    blame_repo.git("commit", "-q", "-m", "mv")
    blame_repo.check()


def test_blame_first_table_on_uncommitted_file_still_leaves_a_base(blame_repo):
    """기준 없이 시작했는데 볼 때마다 커밋 전 줄이 있어도 전체 blame 은 처음 한 번뿐이다."""
    base = [f"줄{i}" for i in range(20)]
    blame_repo.rl._blame_cache_file("R375", "review").unlink()
    used = []
    for i in range(3):
        blame_repo.put(base + [f"미커밋{i}"], commit=False)
        used.append(blame_repo.check()[0][0])
        base = base + [f"커밋{i}"]
        blame_repo.put(base)
    assert used == [1, 0, 0]


def test_blame_shallow_clone_leaves_no_table(blame_repo):
    """얕은 복제의 시각은 잘린 이력의 값 → 저장하면 전체 이력을 받은 뒤에도 틀린 값이 남는다."""
    blame_repo.rl._blame_cache_file("R375", "review").unlink()
    (blame_repo.root / ".git" / "shallow").write_text("", encoding="utf-8")
    blame_repo.check()
    assert not blame_repo.rl._blame_cache_file("R375", "review").exists()


def test_blame_after_history_rewrite_matches_full(blame_repo):
    blame_repo.put([f"줄{i}" for i in range(20)] + ["버릴 줄"])
    blame_repo.check()
    blame_repo.git("reset", "-q", "--hard", "HEAD~1")
    blame_repo.put(["다른 역사"] + [f"줄{i}" for i in range(20)])
    blame_repo.check()


@pytest.mark.parametrize("body", ["{깨짐", "[]", '{"key": "x", "tab": {"1": 5}}', '{"key": "x", "base": "zz", "tab": {}}'],
                         ids=["broken", "list", "old_format", "bad_base"])
def test_blame_unusable_cache_is_rebuilt_once(blame_repo, body):
    blame_repo.rl._blame_cache_file("R375", "review").write_text(body, encoding="utf-8")
    assert [blame_repo.check()[0], blame_repo.check()[0]] == [(1, 0), (0, 0)]


# 12-22 사용자 «개발을 왜 멈춰 · 동적이라구»: 판정 대기 key 를 선택기도 동적으로 건너뜀 (review_wait_keys · 요청 ID 무관)
K_NEW = "e" * 16


def test_review_wait_keys_dynamic_classification(rl):
    rev = "\n".join(["#### 2026-12-20 16:10 개별 판정",
                     f"- {K_DEV}: 실제 연결 증거 제출 필요.",            # 잔여 · 보고가 나중에 답함 → 판정 대기
                     f"- {K_MEAS}: 동일 조건 실측 부족분 보완.",          # 잔여 · 보고 없음 → 개발 대상
                     f"| {K_NONE} | 설치 | 증거 대조 대기 |",              # 잔여 문장 없음 · 보고가 나중 → 판정 대기
                     "#### 2026-12-23 09:00 새 지시",
                     f"| {K_NEW} | 새 보완 범위 |"])                       # 보고보다 나중 언급 = 새 지시 → 개발 대상 (숨기지 않음)
    rep = "### 보고 — 2026-12-22 13:00\n" + f"| {K_DEV[:8]} | 증거 | 종결해 주세요 |\n| {K_NONE[:8]} | 부분 종결해 주세요 |\n| {K_NEW[:8]} | 예전 답 |\n"
    w = rl.review_wait_keys("R354", text=rev, report_text=rep)
    assert K_DEV in w and K_NONE in w
    assert K_MEAS not in w and K_NEW not in w


def test_review_wait_keys_unreadable_is_empty(rl):
    assert rl.review_wait_keys("R999") == set()                         # 리뷰 파일 없음 = 종전 선택 유지
    assert rl.review_wait_keys("R375", text=f"- {K_DEV}: 잔여.", report_text="") == set()   # 보고 없음 = 판정 안 함


def test_review_wait_keys_mention_without_closure_request_stays_dev(rl):
    """197f1da1 재현 반례: 보고가 나중에 key 를 «언급» 만 했거나(미착수·증거 없음) «종결 요청 아님» 이면 개발 대상 유지."""
    rev = "#### 2026-12-20 16:10 판정\n" + f"- {K_DEV}: 실제 연결 증거 제출 필요.\n" + f"| {K_NONE} | 설치 대조 |\n" + f"| {K_NEW} | 설치 대조 |\n"
    rep = ("### 보고 — 2026-12-22 13:00\n" + f"| {K_DEV[:8]} | 미착수 · 증거 없음 |\n"
           + f"| {K_NONE[:8]} | 4 추가 검증 · 종결 요청 아님 |\n" + f"| {K_NEW[:8]} | 증거 | 종결해 주세요 |\n")
    w = rl.review_wait_keys("R908", text=rev, report_text=rep)
    assert K_DEV not in w and K_NONE not in w and K_NEW in w


# 12-22 197f1da1: 생산자(_candidates)·소비자(_candidate_open) 적격 판정 일치
@pytest.mark.parametrize("states,indep,expect", [
    ({"a": "verified"}, False, True),                         # 독립 승인 불필요 · 전부 verified = 완료 기록 대상 (열림 · 종전 False = 역방향 결함)
    ({"a": "verified"}, True, False),                         # 독립 승인 필수 · 전부 verified = 판정 대기
    ({"a": "verified", "b": "external_blocked"}, False, False),  # 남은 것 전부 외부 대기
    ({"a": "pending", "b": "external_blocked"}, False, True),    # pending 하나라도 = 실행 가능
    ({"a": "verified"}, None, True),                          # 요구 기준 일부 미기록(b 없음) = 열림
])
def test_candidate_open_matches_producer(rl, states, indep, expect):
    req = ["a", "b"] if indep is None else list(states)
    st = {"review_items_criteria": {K_DEV: {n: {"state": s} for n, s in states.items()}},
          "review_items_required": {K_DEV: {"names": req}},
          "review_items_seen": {K_DEV: {"needs_independent": bool(indep)}}}
    assert rl._candidate_open(st, f"R5099@{K_DEV}") is expect


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("n,expect", [(1, False), (2, False), (3, True), (9, True)])
def test_numbered_candidate_closes_with_its_ledger_item(rl, monkeypatch, linked, n, expect):
    """01-01 실측: 원장에서 닫은 R796#4 가 queue 를 다시 돌릴 때까지 «실행 가능» 후보로 남았다. 없는 항목(9)은 숨기지 않는다."""
    items = [{"i": 1, "state": "done"}, {"i": 2, "state": "na"}, {"i": 3, "state": "open"}]
    other = {"id": "R5099", "desc": "[R5098] 같은 번호의 다른 일", "items": [{"i": k, "state": "open"} for k in (1, 2, 3)]}
    monkeypatch.setattr(rl, "_load", lambda: {"requests": [other, {"id": "R6001", "desc": "[R5099] 협업", "items": items}]})
    st = {"requests": {"R5098": {}, "R5099": {"linked": {"ledger_id": "R6001"}} if linked else {}}}
    assert rl._candidate_open(st, f"R5099#{n}") is expect


def test_numbered_candidate_stays_open_when_any_row_of_that_number_is_open(rl, monkeypatch):
    """01-01 점검: 생산자는 머리 [R…] 행과 같은 번호의 원장 행을 둘 다 후보로 낸다 — 한쪽만 닫혔으면 남은 일이다."""
    rows = [{"id": "R5099", "desc": "머리 없음", "items": [{"i": 1, "state": "open"}]}, {"id": "R6001", "desc": "[R5099] 협업", "items": [{"i": 1, "state": "done"}]}]
    monkeypatch.setattr(rl, "_load", lambda: {"requests": rows})
    assert rl._candidate_open({"requests": {"R5099": {}}}, "R5099#1") is True


def test_numbered_candidate_stays_open_when_the_ledger_is_unreadable(rl, monkeypatch):
    def broken():
        raise ValueError
    monkeypatch.setattr(rl, "_load", broken)
    assert rl._candidate_open({}, "R5099#1") is True


def test_resource_hold_measured_low_refused_contrast(rl, monkeypatch):
    """대조 (12-22): 같은 «자원: CPU 부하 · 개발 단계 완료» 라도 실측이 낮으면 보류 거부 (rc 4)."""
    for _k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(rl, f"_hold_measure_{_k}", lambda _k=_k: {"state": "low", "text": f"{_k} low (주입)"})
    assert rl.cmd_hold_next(f"R375@{K_NONE}", "자원: CPU 부하 · 개발 단계 완료") == 4
