"""R325·R326 .ai-collab 보고서 — 중복 생성 X · 새 커밋이면 갱신 · 검토 끝난 PASS 만 정리 · 요청 검증만(실행 X) · 공백·한글 경로."""
import json
import os

import pytest
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests._gitkit
from tests._gitkit import _rmtree, init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".claude" / "scripts" / "ai-collab-report.py"


_REPO_TPL: dict = {}




@pytest.fixture(autouse=True)
def _ci_session_env(monkeypatch):
    """R375 개선 26 (2026-12-01): 독립 CI(Windows)에는 Claude Code 세션 식별자가 없어 read 거부·대기 rc 6 으로 4건 실패했다
    (로컬은 실제 세션 환경이 있어 통과 — 환경 의존 시험) → 세션 변수가 없을 때만 기본값. «세션 없음» 을 시험하는 경우는
    각 시험이 delenv 로 지우므로 그대로 (실제 세션 환경이 있으면 건드리지 않음)."""
    if not (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID")):
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "pytest-ci-session")

def _repo(tmp: Path) -> Path:
    """R375 개선 17 (2026-12-01): 이 파일 49개 시험이 같은 내용 저장소를 git 6회 호출로 매번 새로 만들었다(1회 약 1.4초 실측) →
    한 번 만든 원본을 복사(약 0.12초) · 내용·커밋·원장 파일은 그대로 같음 (각 시험은 독립 사본)."""
    import shutil
    import tempfile
    tpl = _REPO_TPL.get("p")
    if tpl is None or not tpl.exists():
        base = Path(tempfile.mkdtemp(prefix="r325-tpl-"))
        tpl = _repo_build(base / "작업 폴더")
        _REPO_TPL["p"] = tpl
        import atexit
        atexit.register(_rmtree, base)          # 12-25: Windows 읽기 전용 .git 객체까지 지움 · 12-31: 3.12 미만에서 onexc 인자 오류로 안 지워지던 것
    r = tmp / "작업 폴더"                              # 공백·한글 경로
    shutil.copytree(tpl, r)
    return r


def _repo_build(r: Path) -> Path:
    (r / ".claude" / "state").mkdir(parents=True)
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(r), *a], check=True)
    _commit(r, "a.txt", "1")
    _commit(r, "a.txt", "2")
    led = {"requests": [{"id": "R1", "desc": "시험 요청", "status": "completed", "verification": "PASS", "evidence": "시험 통과"},
                        {"id": "R2", "desc": "부분", "status": "verified", "verification": "PARTIAL",
                         "items": [{"i": 1, "text": "남은 것", "state": "open"}]}]}
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    return r


def _commit(r: Path, name: str, body: str):
    (r / name).write_text(body, encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", name], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", f"{body} (R1)"], check=True)   # 제목에 요청 ID


def _run(r: Path, *args):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), *args], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60)


def _state(r):
    return json.loads((r / ".ai-collab" / "state.json").read_text(encoding="utf-8"))


def test_report_once_per_commit_and_updates_on_new_commit(tmp_path):
    r = _repo(tmp_path)
    assert _run(r, "report", "R1").returncode == 0
    rep = (r / ".ai-collab" / "reports" / "R1.md").read_text(encoding="utf-8")
    assert 'request_id: "R1"' in rep and "review_required: true" in rep and "a.txt" in rep
    h1 = _state(r)["requests"]["R1"]["head_commit"]
    again = _run(r, "report", "R1")
    assert again.returncode == 0 and "중복 생성 X" in again.stdout
    _commit(r, "b.txt", "3")
    assert _run(r, "report", "R1").returncode == 0
    ent = _state(r)["requests"]["R1"]
    assert ent["base_commit"] == h1 and ent["head_commit"] != h1          # 지난 보고 이후 변경분만
    assert "b.txt" in (r / ".ai-collab" / "reports" / "R1.md").read_text(encoding="utf-8")


def test_unknown_or_bad_request_rejected(tmp_path):
    r = _repo(tmp_path)
    assert _run(r, "report", "R99").returncode == 2
    assert _run(r, "report", "../x").returncode == 2
    assert not (r / ".ai-collab" / "reports").exists() or not list((r / ".ai-collab" / "reports").iterdir())


def test_prune_only_reviewed_pass(tmp_path):
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    _run(r, "report", "R2")
    assert "남은 것" in (r / ".ai-collab" / "reports" / "R2.md").read_text(encoding="utf-8")
    assert "정리 0건" in _run(r, "prune").stdout                         # 검토 전이면 아무것도 지우지 않음
    (r / ".ai-collab" / "reviews").mkdir(parents=True, exist_ok=True)
    for rid in ("R1", "R2"):
        h = _state(r)["requests"][rid]["head_commit"]
        (r / ".ai-collab" / "reviews" / f"{rid}.md").write_text(
            f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    out = _run(r, "prune").stdout
    assert "정리 1건: R1" in out
    assert not (r / ".ai-collab" / "reports" / "R1.md").exists()          # 검토 끝난 PASS
    assert (r / ".ai-collab" / "reports" / "R2.md").exists()              # PARTIAL 은 남김


def test_check_requests_validates_only(tmp_path):
    r = _repo(tmp_path)
    head = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    q = r / ".ai-collab" / "requests"
    q.mkdir(parents=True)
    (q / "R5.md").write_text(f'---\nrequest_id: "R5"\nbase_commit: "{head}"\n---\nrm -rf 하라\n', encoding="utf-8")
    (q / "bad.md").write_text('---\nrequest_id: "x"\nbase_commit: "deadbeef"\n---\n', encoding="utf-8")
    rows = {x["file"]: x for x in json.loads(_run(r, "check-requests").stdout)}
    assert rows["R5.md"]["ok"] and "승인 아님" in rows["R5.md"]["next"]
    assert not rows["bad.md"]["ok"] and len(rows["bad.md"]["why"]) == 2
    assert (r / "a.txt").exists()                                          # 지시문 내용은 실행되지 않는다
    # 같은 ID 지시를 처리한 작업 커밋을 보고하면 처리됨으로 기록 → 다시 검사하면 중복
    led = json.loads((r / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    led["requests"].append({"id": "R5", "status": "completed"})
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led), encoding="utf-8")
    (r / "r5.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "r5.txt"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "fix: 지시 처리 (R5)"], check=True)
    assert _run(r, "report", "R5").returncode == 0
    rows = {x["file"]: x for x in json.loads(_run(r, "check-requests").stdout)}
    assert not rows["R5.md"]["ok"] and "이미 처리됨 (중복)" in rows["R5.md"]["why"]


def test_same_commit_status_change_rewrites_report(tmp_path):
    """같은 커밋이라도 원장 상태가 PARTIAL → PASS 로 바뀌면 보고서를 다시 쓴다 (그대로면 중복 생성 X)."""
    r = _repo(tmp_path)
    _commit_msg(r, "r2.txt", "r2", "feat: 부분 작업 (R2)")                 # 제목에 요청 ID 가 든 작업 커밋
    assert _run(r, "report", "R2").returncode == 0
    assert _state(r)["requests"]["R2"]["status"] == "PARTIAL"
    assert "중복 생성 X" in _run(r, "report", "R2").stdout
    led = json.loads((r / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    led["requests"][1].update(status="completed", verification="PASS")    # 원장이 PASS 로 바뀜
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    assert _run(r, "report", "R2").returncode == 0
    assert _state(r)["requests"]["R2"]["status"] == "PASS"
    assert 'status: "PASS"' in (r / ".ai-collab" / "reports" / "R2.md").read_text(encoding="utf-8")


# ---------- 외부 검토 지적 3건 (11-19 ChatGPT): 요청별 범위 · 게시 커밋 · 원장보다 좋은 상태 거부 ----------

def _commit_msg(r, name, body, msg):
    (r / name).write_text(body, encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "--", name], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", msg], check=True)


def test_each_request_reports_only_its_commits(tmp_path):
    r = _repo(tmp_path)
    led = json.loads((r / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    led["requests"] += [{"id": "R10", "status": "completed"}, {"id": "R11", "status": "completed"}, {"id": "R1", "status": "completed"}]
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led), encoding="utf-8")
    base = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _commit_msg(r, "both.txt", "x", "feat: 공통 (R10·R11)")
    _commit_msg(r, "only10.txt", "y", "fix: R10 만")
    _commit_msg(r, "r100.txt", "z", "fix: R100 은 다른 요청")
    _commit_msg(r, "body.txt", "b", "fix: 정리 (R10)\n\n본문 설명: R11 과 같은 범위였던 문제")   # 본문 언급은 R11 커밋 아님
    for rid in ("R10", "R11"):
        assert _run(r, "report", rid, "--base", base).returncode == 0
    r10 = (r / ".ai-collab" / "reports" / "R10.md").read_text(encoding="utf-8")
    r11 = (r / ".ai-collab" / "reports" / "R11.md").read_text(encoding="utf-8")
    assert "only10.txt" in r10 and "both.txt" in r10 and "r100.txt" not in r10
    assert "both.txt" in r11 and "only10.txt" not in r11 and "r100.txt" not in r11 and "body.txt" not in r11


def test_publication_commit_is_not_work_head(tmp_path):
    r = _repo(tmp_path)
    _commit_msg(r, "w.txt", "w", "feat: 작업 R1")
    work = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert _run(r, "report", "R1").returncode == 0
    subprocess.run(["git", "-C", str(r), "add", ".ai-collab"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "docs: 보고서 게시 R1"], check=True)   # .ai-collab 만
    assert _state(r)["last_head"] == work
    again = _run(r, "report", "R1")
    assert "중복 생성 X" in again.stdout                                  # 게시 커밋 때문에 다시 만들지 않는다


def test_status_cannot_exceed_ledger(tmp_path):
    r = _repo(tmp_path)
    bad = _run(r, "report", "R2", "--status", "PASS")                    # 원장 R2 = PARTIAL
    assert bad.returncode == 2 and "상태 거부" in bad.stderr
    assert _run(r, "report", "R1", "--status", "PARTIAL").returncode == 0  # 낮게 적는 것은 허용


def test_no_linked_commit_is_unverified_not_whole_range(tmp_path):
    """R328 (외부 검토): 제목에 요청 ID 가 든 커밋이 없으면 범위 전체를 추측해 적지 않고 «검증 불가» · 상태는 PARTIAL 이하."""
    r = _repo(tmp_path)
    led = json.loads((r / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    led["requests"].append({"id": "R9", "status": "completed", "verification": "PASS"})
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led), encoding="utf-8")
    assert _run(r, "report", "R9").returncode == 0
    rep = (r / ".ai-collab" / "reports" / "R9.md").read_text(encoding="utf-8")
    assert 'commit_link: "unverified"' in rep and "검증 불가" in rep
    assert "a.txt" not in rep                                            # 다른 작업(R1) 변경이 섞이지 않는다
    assert 'status: "PARTIAL"' in rep and _state(r)["requests"]["R9"]["status"] == "PARTIAL"
    ok = (r / ".ai-collab" / "reports").glob("R9.md")
    assert list(ok)


def test_prune_needs_explicit_approval_of_same_commit(tmp_path):
    """R329 (외부 검토): 검토 파일이 있기만 하면 지우던 것 — 수정 요청·형식 없음·이전 커밋 승인은 보고서 유지."""
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    h = _state(r)["requests"]["R1"]["head_commit"]
    rev = r / ".ai-collab" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    rep = r / ".ai-collab" / "reports" / "R1.md"
    for body in ("ok",                                                                      # 형식 없음
                 f'---\nverdict: "changes_requested"\nreviewed_commit: "{h}"\n---\n',      # 수정 요청
                 '---\nverdict: "approved"\nreviewed_commit: "0123456789abcdef"\n---\n',    # 다른(이전) 커밋
                 '---\nverdict: "approved"\n---\n'):                                      # 커밋 없음
        (rev / "R1.md").write_text(body, encoding="utf-8")
        assert "정리 0건" in _run(r, "prune").stdout and rep.exists(), body
    for body in (f'---\nverdict: "approved"\nreviewed_commit: "{h[:8]}"\n---\n',             # 짧은 SHA = 정확 일치 아님
                 f'---\nverdict: "PENDING"\nreviewed_commit: "{h}"\n---\n'):              # 검토 대기
        (rev / "R1.md").write_text(body, encoding="utf-8")
        assert "정리 0건" in _run(r, "prune").stdout and rep.exists(), body
    (rev / "R1.md").write_text(f'---\nverdict: "APPROVED"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    assert "정리 1건: R1" in _run(r, "prune").stdout and not rep.exists()                # 같은 커밋 명시 승인만
    assert "정리 0건" in _run(r, "prune").stdout                                          # 중복 정리 X


def test_prune_never_leaves_reports_folder(tmp_path):
    """R329 요구 5: state.json 의 보고서 경로가 reports/ 밖이면 승인돼도 지우지 않는다 (경로 이탈 방지)."""
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    st = _state(r)
    h = st["requests"]["R1"]["head_commit"]
    victim = r / "a.txt"
    st["requests"]["R1"]["report"] = "../a.txt"
    (r / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    (r / ".ai-collab" / "reviews").mkdir(parents=True, exist_ok=True)
    (r / ".ai-collab" / "reviews" / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    _run(r, "prune")
    assert victim.exists()


def test_poll_reports_only_unread_requests(tmp_path):
    """R330 5분 주기 확인 1회분: 원격에 새 요청이 있으면 0 + 내용 · 다시 확인하면 3 (이미 읽음) · 내용이 바뀌면 다시 0."""
    r = _repo(tmp_path)
    bare = tmp_path / "origin.git"
    init_repo(bare, bare=True, branch="main", user=None)
    subprocess.run(["git", "-C", str(r), "remote", "add", "origin", str(bare)], check=True)
    subprocess.run(["git", "-C", str(r), "push", "-q", "origin", "main"], check=True)
    assert _run(r, "poll").returncode == 3                                  # 아직 아무 요청 없음
    other = tmp_path / "chatgpt"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
    for a in (["config", "user.email", "g@g"], ["config", "user.name", "g"]):
        subprocess.run(["git", "-C", str(other), *a], check=True)
    q = other / ".ai-collab" / "requests"
    q.mkdir(parents=True)
    (q / "R7.md").write_text('---\nrequest_id: "R7"\n---\n개선 지시\n', encoding="utf-8")
    (q / ".gitkeep").write_text("", encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "add", "."], check=True)
    subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "req"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
    hit = _run(r, "poll")
    assert hit.returncode == 0 and "개선 지시" in hit.stdout and ".gitkeep" not in hit.stdout
    assert _run(r, "poll").returncode == 3                                  # 읽은 것은 다시 알리지 않음
    (q / "R7.md").write_text('---\nrequest_id: "R7"\n---\n수정된 지시\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "commit", "-qam", "req2"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
    again = _run(r, "poll")
    assert again.returncode == 0 and "수정된 지시" in again.stdout


# ---------- R332 (외부 검토) P0 알림(inflight)과 처리 확정(seen) 분리 · P1 승인은 YAML 머리에서만 ----------

def _origin(tmp_path, r):
    """r 에 origin(bare) 을 붙이고 ChatGPT 역할 clone 을 돌려준다."""
    bare = tmp_path / "origin.git"
    init_repo(bare, bare=True, branch="main", user=None)
    subprocess.run(["git", "-C", str(r), "remote", "add", "origin", str(bare)], check=True)
    subprocess.run(["git", "-C", str(r), "push", "-q", "origin", "main"], check=True)
    other = tmp_path / "chatgpt"
    subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
    for a in (["config", "user.email", "g@g"], ["config", "user.name", "g"]):
        subprocess.run(["git", "-C", str(other), *a], check=True)
    return other


def _push_file(other, rel, body):
    p = other / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "add", "."], check=True)
    subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "upd"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)


def _age_inflight(r, sec=3600):
    st = _state(r)
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(seconds=sec)).isoformat(timespec="seconds")
    for v in st.get("inflight", {}).values():
        v["at"] = old
    (r / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")


def test_poll_redelivers_after_interrupted_processing(tmp_path):
    """알림 직후 처리 실패·세션 중단 → 임대 시간 안에는 겹쳐 받지 않고(중복 방지), 지나면 다시 전달(복구)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R7.md", '---\nrequest_id: "R7"\n---\n개선 지시\n')
    assert _run(r, "poll").returncode == 0
    busy = _run(r, "poll")
    assert busy.returncode == 3 and "처리 중 1건" in busy.stdout             # 같은 요청 동시 실행 X
    assert ".ai-collab/requests/R7.md" not in _state(r).get("seen", {})     # 알림 ≠ 처리 확정
    _age_inflight(r)                                                       # 세션이 끊기고 임대 시간이 지남
    again = _run(r, "poll")
    assert again.returncode == 0 and "개선 지시" in again.stdout and '"redelivery": true' in again.stdout


def test_ack_and_report_confirm_processing(tmp_path):
    """처리 확정은 ack 또는 연결 커밋이 있는 report 뒤에만 · 확정 뒤에는 임대가 끝나도 다시 알리지 않음."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R7.md", '---\nrequest_id: "R7"\n---\nA\n')
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\nB\n')
    assert _run(r, "poll").returncode == 0
    _merge_origin(r, work=False)                        # 12-13 6ca33c6e: 확정 = 받은 판이 로컬에 병합된 뒤 (ACK-05 와 같은 기준)
    assert _run(r, "ack", "R7").returncode == 2                             # R333: 처리 증거(제목에 R7 인 작업 커밋) 없음 → 거부
    assert ".ai-collab/requests/R7.md" in _state(r)["inflight"]             # 거부돼도 처리 중 유지 (재시도 가능)
    _commit(r, "c.txt", "R7 처리")                                          # 제목 "R7 처리 (R1)"
    assert _run(r, "ack", "R7").returncode == 0                             # 증거 생긴 뒤 명시 확정
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True)
    assert _run(r, "report", "R1").returncode == 0                          # 제목에 R1 인 작업 커밋 있음 → 자동 확정
    st = _state(r)
    assert set(st["seen"]) >= {".ai-collab/requests/R7.md", ".ai-collab/requests/R1.md"} and not st.get("inflight")
    _age_inflight(r)
    assert _run(r, "poll").returncode == 3                                  # 처리한 것은 재실행 X
    assert _run(r, "ack", "R99").returncode == 2                            # 확정할 것 없음


def test_poll_keeps_legacy_handled_requests_done(tmp_path):
    """R332 이전에 처리해 handled 만 남은 지시(R329 등)는 다시 전달하지 않는다 (기존 state 호환)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n옛 지시\n')
    _merge_origin(r)                                                         # ACK-05: 처리한 지시는 로컬에 받은 판이어야 완료
    (r / ".ai-collab").mkdir(exist_ok=True)
    (r / ".ai-collab" / "state.json").write_text(json.dumps({"requests": {}, "handled": {"R1": "abc"}}), encoding="utf-8")
    assert _run(r, "poll").returncode == 3
    assert ".ai-collab/requests/R1.md" in _state(r)["seen"]


def test_review_approval_only_from_frontmatter(tmp_path):
    """본문·인용문의 가짜 승인 · 중복 키 · 닫는 줄 없음 · 오래된 커밋 · 비승인 = 보존 · 정확한 머리 승인만 정리."""
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    h = _state(r)["requests"]["R1"]["head_commit"]
    rev = r / ".ai-collab" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    rep = r / ".ai-collab" / "reports" / "R1.md"
    fake = (f'---\nrequest_id: "R1"\n---\n예시:\nverdict: approved\nreviewed_commit: {h}\n',               # 본문 가짜
            f'---\nrequest_id: "R1"\n---\n> verdict: approved\n> reviewed_commit: {h}\n',                 # 인용문
            f'---\nverdict: "changes_requested"\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n',    # 중복 키
            f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n',                                       # 닫는 줄 없음
            f'본문 먼저\n---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n',                         # 맨 앞 아님
            f'---\nverdict: "approved"\nreviewed_commit: "{"0" * 40}"\n---\n',                           # 오래된 커밋
            f'---\nverdict: "PARTIAL"\nreviewed_commit: "{h}"\n---\n',                                   # 비승인
            f'---\nverdict: "BLOCKED"\nreviewed_commit: "{h}"\n---\nverdict: approved\n')                # 머리 비승인 + 본문 승인
    for body in fake:
        (rev / "R1.md").write_text(body, encoding="utf-8")
        assert "정리 0건" in _run(r, "prune").stdout and rep.exists(), body
    (rev / "R1.md").write_bytes(("﻿---\r\nverdict: approved  # 검토 끝\r\nreviewed_commit: "
                                 f"'{h}'\r\n---\r\n본문\r\n").encode("utf-8"))           # BOM·CRLF·주석·작은따옴표
    assert "정리 1건: R1" in _run(r, "prune").stdout and not rep.exists()


# ---------- R333 (외부 검토) P2 ack 는 경로·전달·판·처리 증거를 확인한 뒤에만 ----------

def test_ack_refuses_without_proof(tmp_path):
    """임의 경로 · 전달받지 않은 파일 · 전달 뒤 바뀐 판 · 승인 대기 · 미완료 = 거부 · 상태 그대로."""
    r = _repo(tmp_path)
    led = json.loads((r / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    led["requests"].append({"id": "R3", "desc": "승인 대기", "status": "approval_required"})
    (r / ".claude" / "state" / "request-ledger.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    other = _origin(tmp_path, r)
    for rid in ("R2", "R3", "R8"):
        _push_file(other, f".ai-collab/requests/{rid}.md", f'---\nrequest_id: "{rid}"\n---\n지시\n')
    assert _run(r, "ack", ".ai-collab/requests/R8.md").returncode == 2          # 아직 전달 안 받음
    assert _run(r, "poll").returncode == 0
    for c in ("R2", "R3"):                                                       # 커밋 제목에 넣어도
        _commit(r, f"{c}.txt", f"{c} 작업")
    before = _state(r)
    for bad in ("../a.txt", ".ai-collab/state.json", ".ai-collab/reports/R1.md",  # 임의 경로
                "R2",                                                            # 원장 PARTIAL (미완료)
                "R3",                                                            # 원장 승인 대기
                "R8", "R99"):                                                    # 증거 없음 · 처리 중 아님
        assert _run(r, "ack", bad).returncode == 2, bad
    _push_file(other, ".ai-collab/requests/R8.md", '---\nrequest_id: "R8"\n---\n바뀐 지시\n')
    subprocess.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
    _commit(r, "r8.txt", "R8 처리")
    assert _run(r, "ack", "R8").returncode == 2                                  # 전달 뒤 판이 바뀜 → 옛 처리로 새 판 확정 X
    after = _state(r)
    assert after.get("seen", {}) == before.get("seen", {}) and set(after["inflight"]) == set(before["inflight"])
    again = _run(r, "poll")
    assert again.returncode == 0 and "바뀐 지시" in again.stdout                 # 새 판은 다시 전달
    assert _run(r, "ack", "R8").returncode == 2                                  # 12-13 6ca33c6e: 새 판 병합 전 확정 X
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True)   # 로컬 작업 커밋 위로 받기
    assert _run(r, "ack", "R8").returncode == 0                                  # 새 판을 받은 뒤 증거와 함께 확정


def test_wait_returns_only_when_new_file_arrives(tmp_path):
    """R333: 셸이 poll 을 반복하다 새 파일이 생기면 0 으로 끝남 · 끝까지 없으면 3 (대기 중 모델 턴 0)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    quiet = _run(r, "wait", "--interval", "1", "--max-sec", "2")
    assert quiet.returncode == 3 and "대기 시간 끝" in quiet.stdout
    import threading
    import time
    threading.Thread(target=lambda: (time.sleep(2), _push_file(other, ".ai-collab/requests/R9.md",
                                                                '---\nrequest_id: "R9"\n---\n새 지시\n'))).start()
    hit = _run(r, "wait", "--interval", "1", "--max-sec", "40")
    assert hit.returncode == 0 and "새 지시" in hit.stdout
    assert _run(r, "wait", "--interval", "x").returncode == 2


def test_ack_reads_the_linked_ledger_row(tmp_path):
    """01-01 실측: 협업 R792 의 원장은 R973(desc 머리 [R792])이라 번호로만 찾으면 PARTIAL 인데도 확정됐다 (7건)."""
    r = _repo(tmp_path)
    p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R973", "desc": "[R7] 협업 요청", "status": "verified", "verification": "PARTIAL"})
    p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R7.md", '---\nrequest_id: "R7"\n---\nA\n')
    assert _run(r, "poll").returncode == 0
    _merge_origin(r, work=False)
    _commit(r, "c.txt", "R7 처리")
    assert _run(r, "ack", "R7").returncode == 2


def test_ack_review_needs_explicit_verdict(tmp_path):
    """검토 파일은 머리의 명시 판정(approved·changes_requested + 저장소에 있는 40자 커밋)일 때만 확정."""
    r = _repo(tmp_path)
    h = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R5.md", f'---\nrequest_id: "R5"\n---\nverdict: approved\nreviewed_commit: {h}\n')
    assert _run(r, "poll").returncode == 0
    assert _run(r, "ack", "R5").returncode == 2                                  # 본문의 판정 = 증거 아님
    _push_file(other, ".ai-collab/reviews/R6.md", f'---\nverdict: "changes_requested"\nreviewed_commit: "{h}"\n---\n수정 필요\n')
    assert _run(r, "poll").returncode == 0
    _merge_origin(r, work=False)                        # 12-13 6ca33c6e: 확정 = 받은 판이 로컬에 병합된 뒤 (ACK-05 와 같은 기준)
    assert _run(r, "ack", ".ai-collab/reviews/R6.md").returncode == 0           # 명시 판정
    assert ".ai-collab/reviews/R6.md" in _state(r)["seen"] and ".ai-collab/reviews/R5.md" not in _state(r)["seen"]


def test_poll_does_not_redeliver_reported_partial_until_request_changes(tmp_path):
    """R346 후속 9: PARTIAL 보고서를 올린(연결 커밋 없어 처리 확정 안 된) 요청이 임대가 끝날 때마다 영원히 다시 전달되던 것
    (R347~R349 · 20분마다 대기가 깨어나 할 일 없이 모델 호출) → 요청의 마지막 변경 뒤 보고서가 있으면 다시 알리지 않음.
    열린 상태(확정 X)는 유지 · 요청이 바뀌면 다시 전달 · 보고서 없는 중단은 종전대로 복구 전달."""
    import time as _t
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n지시 A\n')
    _t.sleep(1.1)
    assert _run(r, "poll").returncode == 0
    _merge_origin(r)                                    # 실제 흐름: 받은 지시를 병합한 뒤 작업·보고 (R375 8차: 보고 head = 지시 커밋의 후손)
    assert _run(r, "report", "R1", "--status", "PARTIAL", "--base", "HEAD~1").returncode == 0   # 연결 작업 커밋 0건
    assert ".ai-collab/requests/R1.md" not in _state(r).get("seen", {})       # PARTIAL·연결 커밋 없음 = 확정 X (종전 계약)
    _age_inflight(r)
    quiet = _run(r, "poll")
    assert quiet.returncode == 3 and "보고됨·미확정 1건" in quiet.stdout, quiet.stdout   # 임대가 끝나도 다시 안 깨움
    _t.sleep(1.1)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n지시 A 보완\n')
    again = _run(r, "poll")
    assert again.returncode == 0 and "지시 A 보완" in again.stdout             # 요청이 바뀌면 다시 전달


def _merge_origin(r, work=True):
    """받은 지시를 병합하고 그 뒤 작업 커밋 1개 (제목에 요청 ID 없음 = 연결 작업 커밋 0건 · 처리 확정 X)."""
    subprocess.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
    subprocess.run(["git", "-C", str(r), "merge", "-q", "--ff-only", "origin/main"], check=True)
    if work:
        (r / "w.txt").write_text("work", encoding="utf-8")
        subprocess.run(["git", "-C", str(r), "add", "w.txt"], check=True)
        subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "work"], check=True)


def test_r375h_state_report_not_linked_to_request_commit_is_redelivered(tmp_path):
    """R375 8차 검토 P0: state 기록(PARTIAL 보고)이 blob 만 같으면 «답함» 이던 것 — 받은 지시 커밋을 포함하지 않는 head
    (지시를 병합하지 않은 채 이전 커밋으로 보고 = 그 지시에 대한 작업 증거 없음) 는 임대가 끝나면 다시 전달한다."""
    import time as _t
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n지시 A\n')
    _t.sleep(1.1)
    assert _run(r, "poll").returncode == 0
    assert _run(r, "report", "R1", "--status", "PARTIAL").returncode == 0   # 병합 없이 보고 (head = 지시 이전 커밋)
    assert not _state(r)["requests"]["R1"].get("answered")                   # ACK-05: 받지 않은 판은 answered 로 안 적음
    _age_inflight(r)
    again = _run(r, "poll")
    assert again.returncode == 0 and "지시 A" in again.stdout, again.stdout   # 연결 커밋이 없으니 다시 전달


def test_r375h_legacy_state_record_needs_commit_link(tmp_path):
    """R375 8차 검토 P0: answered 가 없는 옛 기록은 보고 시각(reported_at)만으로 답함 → 연결 계약(지시 커밋의 후손)도 요구.
    연결된 옛 기록은 종전대로 답함 (한꺼번에 재전달 X) · 연결 안 된 옛 기록은 다시 알림."""
    import time as _t
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n지시 A\n')
    _t.sleep(1.1)
    assert _run(r, "poll").returncode == 0
    _merge_origin(r)
    assert _run(r, "report", "R1", "--status", "PARTIAL", "--base", "HEAD~1").returncode == 0
    st = _state(r)
    st["requests"]["R1"].pop("answered", None)                               # R375 7차 이전 형식으로
    old_head = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD~2"], capture_output=True, text=True).stdout.strip()
    stp = r / ".ai-collab" / "state.json"
    stp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    _age_inflight(r)
    assert _run(r, "poll").returncode == 3                                   # 연결된 옛 기록 = 답함 유지
    st = _state(r)
    st["requests"]["R1"]["head_commit"] = old_head                           # 지시 이전 커밋을 가리키는 옛 기록
    stp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    _age_inflight(r)
    # R375 36차: 전달 뒤 작업 커밋(_merge_origin 의 w.txt)이 있어 첫 만료는 임대 갱신(세션 살아 있음) → 새 커밋 없이 다시 만료되면 재전달
    # R375 37차: 위 w.txt 커밋은 제목에 R1 이 없어 이 요청의 생존 증거가 아니다 → 임대 갱신 없이 첫 만료에서 바로 재전달
    again = _run(r, "poll")
    assert again.returncode == 0 and "지시 A" in again.stdout, again.stdout   # 시각만으로는 답함 X


def test_r375h_state_record_unknown_source_commit_is_not_answered():
    """R375 8차: 지시·리뷰 파일의 마지막 커밋을 모르면(오프라인·기록 없음) state 기록만으로 답함 처리하지 않는다."""
    mod = _load_module()
    mod._LAST_CT.clear()
    mod._LAST_CT["h"] = {}
    mod._full_commit = lambda h: "a" * 40 if h else ""
    mod._is_ancestor = lambda a, b: True
    st = {"requests": {"R9": {"head_commit": "a" * 40, "answered": {".ai-collab/requests/R9.md": "b1"}}}}
    assert mod._answered_state(st, "R9", ".ai-collab/requests/R9.md", "b1") is False
    mod._LAST_CT["h"] = {".ai-collab/requests/R9.md": "c" * 40}
    assert mod._answered_state(st, "R9", ".ai-collab/requests/R9.md", "b1") is True     # 연결 + 같은 판 = 같은 PARTIAL 재전달 X
    assert mod._answered_state(st, "R9", ".ai-collab/requests/R9.md", "b2") is False    # 판이 바뀌면 다시 전달
    mod._is_ancestor = lambda a, b: False
    assert mod._answered_state(st, "R9", ".ai-collab/requests/R9.md", "b1") is False    # 무관한 갈래


def _load_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ai_collab_report_mod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wait_survives_transient_git_timeout(monkeypatch, tmp_path):
    """R355: git 조회가 한 번 시간 초과(TimeoutExpired)로 예외를 던지면 대기 전체가 죽던 것 (11-23 실측 · log origin/main 30초) →
    일시 실패로 세고 다음 주기에 다시 확인 · 556eae4c: 연속 실패도 끝내지 않고 상한(max_sec)까지 간격 늘리기 → 3."""
    mod = _load_module()
    # R375 41차: 실제 kit 의 생존 표시·재대기 기록을 건드리지 않게 격리 (종전은 실제 WAIT_DIR 에 표시를 썼고,
    #   41차 중복 루프 검사가 실제로 돌고 있는 같은 세션 루프를 보고 rc 5 를 냄)
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / ".claude" / "state" / "ai-collab-wait.d")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "일시실패-시험-세션")      # 43차: 세션 없음 = rc 6 보류
    calls = iter([subprocess.TimeoutExpired(["git"], 30), OSError("일시"), 0])

    def poll():
        v = next(calls)
        if isinstance(v, BaseException):
            raise v
        return v
    monkeypatch.setattr(mod, "cmd_poll", poll)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0                     # 예외 2번 뒤 새 파일 → 0 (죽지 않음)

    def always():
        raise subprocess.TimeoutExpired(["git"], 30)
    monkeypatch.setattr(mod, "cmd_poll", always)
    # 556eae4c P0 계약 변경: 연속 실패 = 끝내지 않고 간격 늘리기 → 상한(max_sec)에서 3 (종전: 연속 3회 = 2 로 끝나 호출자 재시작 의존)
    import time as _tm
    clock = {"t": 0.0}
    monkeypatch.setattr(_tm, "time", lambda: clock["t"])
    monkeypatch.setattr(_tm, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    assert mod.cmd_wait(interval=1.0, max_sec=60) == 3


def test_git_helper_timeout_returns_empty(monkeypatch):
    """R355: _git 이 시간 초과 예외를 그대로 던지던 것 → 실패(반환 코드≠0)와 같게 빈 문자열."""
    mod = _load_module()

    def boom(*a, **k):
        raise subprocess.TimeoutExpired(a[0], 30)
    monkeypatch.setattr(mod.subprocess, "run", boom)
    assert mod._git("log", "-1") == ""


def test_r364_redelivery_backs_off_when_content_unchanged(tmp_path):
    """R364: 내용이 그대로인 요청은 재전달마다 임대 간격이 2배 (20분 → 40분 → 80분 …) — 무기한 20분 재전달 방지 · 내용이 바뀌면 즉시."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R8.md", '---\nrequest_id: "R8"\n---\n지시 A\n')
    assert _run(r, "poll").returncode == 0                                  # 첫 전달 (n=0)
    _age_inflight(r, 1500)                                                  # 25분 > 20분
    assert _run(r, "poll").returncode == 0                                  # 1차 재전달 (n=1)
    _age_inflight(r, 1500)                                                  # 25분 < 40분
    assert _run(r, "poll").returncode == 3                                  # 대기 (백오프)
    _age_inflight(r, 2500)                                                  # 41분 > 40분
    assert _run(r, "poll").returncode == 0                                  # 2차 재전달 (n=2)
    _age_inflight(r, 2500)                                                  # 41분 < 80분
    assert _run(r, "poll").returncode == 3
    _push_file(other, ".ai-collab/requests/R8.md", '---\nrequest_id: "R8"\n---\n지시 B (바뀜)\n')
    out = _run(r, "poll")
    assert out.returncode == 0 and "지시 B" in out.stdout                   # 내용 변경 = 백오프 초기화 · 즉시 전달


def _report_link_kit(tmp_path):
    """작업 커밋 → 보고 → 게시 커밋까지 만든 저장소 · (저장소, 작업 SHA, 옆 가지 시작점)."""
    r = _repo(tmp_path)
    fork = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _commit_msg(r, "w.txt", "w", "feat: 작업 R1")
    work = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert _run(r, "report", "R1").returncode == 0
    subprocess.run(["git", "-C", str(r), "add", ".ai-collab"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "docs: 보고서 게시 R1"], check=True)
    return r, work, fork


def _set_r1_partial(r):
    p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(p.read_text(encoding="utf-8"))
    led["requests"][0].update(status="verified", verification="PARTIAL", evidence="다른 근거")   # 지문이 바뀌어 재보고
    p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")


def test_r375_report_after_merge_keeps_work_head(tmp_path):
    """R375 32차 후속 P0: 보고 뒤 다른 PC 커밋을 병합(병합 커밋)하고 다시 보고해도 head 가 병합 커밋이 아니라 실제 작업 커밋 ·
    commit_link verified (31차 보충: head=병합 50e87875 · unverified 였던 결함)."""
    r, work, fork = _report_link_kit(tmp_path)
    g = lambda *a: subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True)
    g("checkout", "-q", "-b", "other", fork)
    _commit_msg(r, "o.txt", "o", "fix: 다른 PC 작업")
    g("checkout", "-q", "main")
    g("merge", "-q", "--no-ff", "-m", "Merge other", "other")
    _set_r1_partial(r)
    assert _run(r, "report", "R1").returncode == 0
    ent = _state(r)["requests"]["R1"]
    rep = (r / ".ai-collab" / "reports" / "R1.md").read_text(encoding="utf-8")
    assert ent["head_commit"] == work and 'commit_link: "verified"' in rep and "o.txt" not in rep


def test_r375_report_after_fast_forward_other_pc_keeps_work_head(tmp_path):
    """같은 상황에서 다른 PC 커밋이 병합 커밋 없이(fast-forward·rebase) 위에 쌓여도 이전 보고 범위에서 작업 커밋을 다시 찾는다 ·
    다른 PC 변경은 섞이지 않는다."""
    r, work, _ = _report_link_kit(tmp_path)
    _commit_msg(r, "o.txt", "o", "fix: 다른 PC 작업")
    _set_r1_partial(r)
    assert _run(r, "report", "R1").returncode == 0
    ent = _state(r)["requests"]["R1"]
    rep = (r / ".ai-collab" / "reports" / "R1.md").read_text(encoding="utf-8")
    assert ent["head_commit"] == work and 'commit_link: "verified"' in rep and "o.txt" not in rep


def test_r375_new_blob_is_not_marked_redelivery(tmp_path):
    """R375 34차 검토 P0: 같은 경로의 예전 판 기록이 있어도 새 판은 즉시 전달 · redelivery=false (같은 판 재전달만 true)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 A\n')
    assert _run(r, "poll").returncode == 0
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 B\n')
    out = _run(r, "poll")
    assert out.returncode == 0 and "판 B" in out.stdout and '"redelivery": false' in out.stdout


def _review_then_report(tmp_path, merge_first):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n고쳐\n')
    assert _run(r, "poll").returncode == 0
    g = lambda *a: subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True)
    if merge_first:
        g("merge", "-q", "--no-edit", "origin/main")
        _commit_msg(r, "w.txt", "w", "fix: 리뷰 반영 R1")
    else:
        _commit_msg(r, "w.txt", "w", "fix: 리뷰 전 작업 R1")
        g("merge", "-q", "--no-edit", "origin/main")
    return _run(r, "report", "R1")


def test_r375_report_warns_when_head_predates_review(tmp_path):
    """리뷰를 받기 전 작업 커밋으로 보고하면 경고(응답 계약 미충족 → 재전달 예정) · 기록·보고 자체는 진행."""
    out = _review_then_report(tmp_path, merge_first=False)
    assert out.returncode == 0 and "받기 전 커밋" in out.stderr


def test_r375_report_no_warning_after_merging_review(tmp_path):
    out = _review_then_report(tmp_path, merge_first=True)
    assert out.returncode == 0 and "받기 전 커밋" not in out.stderr


def test_r375_long_review_delivers_latest_section_not_head(tmp_path):
    """R375 36차 검토 P0: poll 이 본문 앞 4000자만 넘겨 긴 리뷰 맨 끝의 새 지시가 잘렸다 →
    처음 판 = 머리말 + 마지막 절 · 다음 판 = 이전 판 대비 추가분 · 잘렸으면 전체 글자 수·blob·전체 읽기 명령을 표시."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    head = '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n'
    body = "".join(f"## {i}차 검토\n" + ("옛 내용 " * 120) + "\n\n" for i in range(1, 12))
    _push_file(other, ".ai-collab/reviews/R1.md", head + body + "## 12차 실행 지시\n마지막절고유표식 A\n")
    first = _run(r, "poll")
    assert first.returncode == 0 and "마지막절고유표식 A" in first.stdout and "cat-file -p" in first.stdout
    subprocess.run(["git", "-C", str(r), "merge", "-q", "--no-edit", "origin/main"], check=True, capture_output=True)
    _push_file(other, ".ai-collab/reviews/R1.md",
               head.replace('"R1"', '"R1"\nreviewed_commit: "x"') + body + "## 12차 실행 지시\n마지막절고유표식 A\n"
               + "## 13차 실행 지시\n새지시고유표식 B\n")
    second = _run(r, "poll")
    assert second.returncode == 0 and "새지시고유표식 B" in second.stdout and "추가" in second.stdout
    assert "옛 내용 옛 내용 옛 내용" not in second.stdout                   # 전체 장문을 매번 넘기지 않음


def test_r375_short_review_delivered_whole(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n짧은 전체\n')
    out = _run(r, "poll")
    assert out.returncode == 0 and "짧은 전체" in out.stdout and "cat-file -p" not in out.stdout


def _set_inflight(r, **kv):
    st = _state(r)
    from datetime import datetime, timedelta, timezone
    for v in st.get("inflight", {}).values():
        for k, sec in kv.items():
            v[k] = (datetime.now(timezone.utc) - timedelta(seconds=sec)).isoformat(timespec="seconds")
    (r / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")


def _lease_kit(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 A\n')
    assert _run(r, "poll").returncode == 0
    return r, other


def test_r375_lease_renewed_while_work_commits_progress(tmp_path, monkeypatch):
    """R375 36차 검토 P0: 임대가 끝나도 전달 뒤 새 작업 커밋이 있으면(세션 살아 있음) 같은 판 재전달 X · 임대만 갱신."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "같은-세션")       # 39차: 세션 태그 양쪽 일치가 생존 조건
    r, _ = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    _commit_msg(r, "w.txt", "w", "fix: 처리 중 R1")
    out = _run(r, "poll")
    assert out.returncode == 3 and "판 A" not in out.stdout
    ent = _state(r)["inflight"][".ai-collab/reviews/R1.md"]
    assert ent.get("n", 0) == 0                                          # 재전달 횟수 증가 X (백오프와 별개)


def test_r375_lease_redelivers_dead_session_and_after_hold_cap(tmp_path):
    """새 작업 커밋 없음 = 죽은 세션 → 재전달 · 커밋이 있어도 첫 전달부터 상한(기본 임대 6배) 넘으면 재전달 (무한 임대 X)."""
    r, _ = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    dead = _run(r, "poll")
    assert dead.returncode == 0 and '"redelivery": true' in dead.stdout
    _set_inflight(r, at=3600 * 4, first=3600 * 3)
    _commit_msg(r, "w.txt", "w", "fix: 오래 처리 R1")
    capped = _run(r, "poll")
    assert capped.returncode == 0 and '"redelivery": true' in capped.stdout


def test_r375_new_blob_delivered_during_renewed_lease(tmp_path):
    r, other = _lease_kit(tmp_path)
    _commit_msg(r, "w.txt", "w", "fix: 처리 중 R1")
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 B\n')
    out = _run(r, "poll")
    assert out.returncode == 0 and "판 B" in out.stdout and '"redelivery": false' in out.stdout


def test_r375_37_lease_not_renewed_by_other_request_commit(tmp_path):
    """R375 37차 검토 P0: 아무 새 커밋 = 생존 증거 X — 다른 요청(R2) 작업 커밋으로는 R1 임대를 갱신하지 않는다."""
    r, _ = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    _commit_msg(r, "w.txt", "w", "fix: 다른 요청 R2 작업")
    out = _run(r, "poll")
    assert out.returncode == 0 and '"redelivery": true' in out.stdout


def test_r375_37_unreadable_blob_not_delivered_or_recorded(tmp_path, monkeypatch):
    """R375 37차 검토 P0: 원문 읽기 실패·해시 불일치 = 빈 본문을 정상 전달하던 것 → None · poll 은 수신 기록 없이 2."""
    mod = _load_module()
    assert mod._read_blob("") is None and mod._read_blob("z" * 40) is None
    assert mod._read_blob("0" * 40) is None                                   # 없는 객체
    assert mod._delivery_text({}, ".ai-collab/reviews/R1.md", "0" * 40) is None
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 A\n')
    env_obj = r / ".git" / "objects"
    # 원격 판 blob 객체를 손상시켜 읽기 실패를 만든다 (격리 저장소 안에서만)
    blob = subprocess.run(["git", "-C", str(other), "rev-parse", "HEAD:.ai-collab/reviews/R1.md"],
                          capture_output=True, text=True).stdout.strip()
    # R375 38차 검토 P0: 종전 `if op.exists():` 는 객체가 pack 으로 받아지면 핵심 단언을 통째로 건너뛰었다 →
    #   받을 때 항상 낱개 객체로 풀게 설정하고 존재를 단언 (결정적 시험)
    subprocess.run(["git", "-C", str(r), "config", "fetch.unpackLimit", "1000000"], check=True)
    subprocess.run(["git", "-C", str(r), "config", "transfer.unpackLimit", "1000000"], check=True)
    subprocess.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
    op = env_obj / blob[:2] / blob[2:]
    assert op.exists(), "원격 판 blob 이 낱개 객체로 받아져야 손상 시험이 성립"
    import os as _os
    _os.chmod(op, 0o666)
    op.write_bytes(b"broken")
    out = _run(r, "poll")
    assert out.returncode == 2 and "읽기 실패" in out.stderr, (out.stdout, out.stderr)
    stp = r / ".ai-collab" / "state.json"
    st = json.loads(stp.read_text(encoding="utf-8")) if stp.exists() else {}
    assert ".ai-collab/reviews/R1.md" not in (st.get("inflight") or {})


def test_r375_37_delivery_shows_deleted_lines(tmp_path):
    """R375 37차 검토 P0: 이전 판 대비 삭제만 있는 변경 = 추가 줄 0 → 빈 전달 · 삭제된 제약을 놓쳤다 → '- ' 줄로 전달."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    head = '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n'
    body = "".join(f"## {i}차\n" + ("내용 " * 150) + "\n" for i in range(1, 10))
    _push_file(other, ".ai-collab/reviews/R1.md", head + body + "삭제될제약고유표식 X\n## 끝\n마지막\n")
    assert _run(r, "poll").returncode == 0
    subprocess.run(["git", "-C", str(r), "merge", "-q", "--no-edit", "origin/main"], check=True, capture_output=True)
    _push_file(other, ".ai-collab/reviews/R1.md", head + body + "## 끝\n마지막\n")
    out = _run(r, "poll")
    assert out.returncode == 0 and "- 삭제될제약고유표식 X" in out.stdout, out.stdout


def test_r375_37_state_lock_serializes_two_processes(tmp_path):
    """R375 37차 검토 P0: state.json 읽기→수정→쓰기 경합 — 두 프로세스가 동시에 서로 다른 키를 더해도 둘 다 남는다
    (잠금 없으면 늦게 쓴 쪽이 먼저 쓴 쪽 기록을 지움 · 프로세스별 임시 파일)."""
    code = (
        "import importlib.util, sys, time\n"
        f"spec = importlib.util.spec_from_file_location('m', r'{SCRIPT}')\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "m._repo_slug = lambda: 'x'\n"
        "@m._locked\n"
        "def f(k):\n"
        "    st = m._state(); time.sleep(0.6); st.setdefault('seen', {})[k] = '1'; m._save_state(st); return 0\n"
        "sys.exit(f(sys.argv[1]))\n")
    import os as _os
    env = {**_os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, k], env=env) for k in ("a", "b")]
    assert [p.wait(60) for p in ps] == [0, 0]
    st = json.loads((tmp_path / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    assert st["seen"] == {"a": "1", "b": "1"}
    assert not list((tmp_path / ".ai-collab").glob("state.json.*"))          # 잠금·임시 파일 남지 않음
    # R375 38차: 잠금은 OS 잠금(파일 삭제 없음) · 로컬 .claude/state/ 에만 남음 (공유 폴더 .ai-collab 에는 없음)
    assert (tmp_path / ".claude" / "state" / "ai-collab-state.lock").exists()


# ---- R375 38차 검토 P0 ----

_PROBE_HEAD = ("import importlib.util, sys\n"
               "spec = importlib.util.spec_from_file_location('m', sys.argv[1])\n"
               "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
               "m._repo_slug = lambda: 'x'\n")
_LOCK_HOLDER = _PROBE_HEAD + ("@m._locked\n"
                              "def f():\n"
                              "    open(sys.argv[2], 'w').close(); time.sleep(float(sys.argv[3])); return 0\n"
                              "import time\n"
                              "sys.exit(f())\n")
_LOCK_TRY = _PROBE_HEAD + "sys.exit(m._locked(lambda: 0)())\n"


def _lock_env(tmp_path, wait="0.3"):
    import os as _os
    return {**_os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "AI_COLLAB_LOCK_WAIT": wait}


def _start_holder(tmp_path, sec):
    import time
    flag = tmp_path / "held.flag"
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", _LOCK_HOLDER, str(SCRIPT), str(flag), str(sec)],
                         env=_lock_env(tmp_path, "30"))
    t0 = time.monotonic()
    while not flag.exists():
        assert time.monotonic() - t0 < 30 and p.poll() is None, "잠금 보유 프로세스 기동 실패"
        time.sleep(0.05)
    return p


def test_r375_38_live_owner_lock_not_reclaimed_by_forged_or_old_record(tmp_path):
    """R375 38차 검토 P0: 예전 잠금은 파일 내용(pid·시각)으로 끊김을 판정해, 살아 있는 소유자의 잠금도 기록이 오래됐거나
    죽은 pid 로 보이면 회수(삭제)했다 → 두 프로세스가 동시에 state 를 썼다. OS 잠금은 파일 내용과 무관하게 소유자가 살아 있는 동안 유지."""
    import os as _os
    p = _start_holder(tmp_path, 3)
    for lp in (tmp_path / ".claude" / "state" / "ai-collab-state.lock", tmp_path / ".ai-collab" / "state.json.lock"):
        if lp.exists():
            try:
                with open(lp, "r+b") as f:          # 죽은 pid · 아주 오래된 시각 (pid 재사용·기록 손상 흉내)
                    f.seek(8)
                    f.write(b"999999 0")
                _os.utime(lp, (0, 0))
            except OSError:
                pass                                # OS 잠금 영역 쓰기가 막힐 수 있음 = 그 자체로 보호
    rc = subprocess.run([sys.executable, "-X", "utf8", "-c", _LOCK_TRY, str(SCRIPT)], env=_lock_env(tmp_path),
                        capture_output=True, text=True, encoding="utf-8", errors="replace")   # cp949 디코딩 실패 = stderr None
    assert rc.returncode == 2 and "잠금 대기 시간 초과" in rc.stderr, (rc.returncode, rc.stderr)
    assert p.wait(30) == 0


def test_r375_38_lock_released_when_owner_killed_and_file_kept(tmp_path):
    """소유자가 강제 종료되면 OS 가 잠금을 푼다 (회수 판정 불필요) · 잠금 파일은 지우지 않고 공유 폴더(.ai-collab)에는 만들지 않는다."""
    p = _start_holder(tmp_path, 60)
    p.kill()
    p.wait(30)
    rc = subprocess.run([sys.executable, "-X", "utf8", "-c", _LOCK_TRY, str(SCRIPT)], env=_lock_env(tmp_path, "5"),
                        capture_output=True, text=True)
    assert rc.returncode == 0, rc.stderr
    assert (tmp_path / ".claude" / "state" / "ai-collab-state.lock").exists()
    assert not list((tmp_path / ".ai-collab").glob("*.lock"))


def test_r375_38_blob_size_limit_and_strict_decoding(tmp_path, monkeypatch):
    """R375 38차 검토 P0: 크기 상한 없이 전체 적재 · errors=replace 로 깨진 바이트를 조용히 바꿈 → 상한 초과·잘못된 UTF-8 = None."""
    r = _repo(tmp_path)
    mod = _load_module()
    monkeypatch.setattr(mod, "ROOT", r)

    def blob_of(data: bytes) -> str:
        return subprocess.run(["git", "-C", str(r), "hash-object", "-w", "--stdin"], input=data,
                              capture_output=True).stdout.decode().strip()
    ok = blob_of("정상 원문\n".encode("utf-8"))
    bad = blob_of(b"\xff\xfe broken \x80\n")
    big = blob_of(b"a" * 5000)
    assert mod._read_blob(ok) == "정상 원문\n"
    assert mod._read_blob(bad) is None
    assert mod._read_blob(big) == "a" * 5000
    monkeypatch.setenv("AI_COLLAB_BLOB_MAX", "4096")
    assert mod._read_blob(big) is None and mod._read_blob(ok) == "정상 원문\n"


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_r375_38_line_diff_repeated_long_text_is_linear():
    """R375 38차 검토 P0: 반복 줄이 많은 장문에서 순서 비교 비용 → 상한 초과는 개수 기반 선형 비교 · 삭제·추가 줄은 그대로 보임."""
    import time
    mod = _load_module()
    a = ["같은 줄"] * 30000 + ["지워질 제약"] + ["반복 " + str(i % 7) for i in range(30000)]
    b = ["같은 줄"] * 30000 + ["반복 " + str(i % 7) for i in range(30000)] + ["새 지시"]
    t0 = time.monotonic()
    out = mod._line_diff(a, b)
    assert time.monotonic() - t0 < 5
    assert out == ["- 지워질 제약", "+ 새 지시"]
    assert mod._line_diff(["가", "나", "다"], ["가", "다", "라"]) == ["- 나", "+ 라"]


def _head_probe(r):
    import os as _os
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _PROBE_HEAD + "print(m._work_head())\n", str(SCRIPT)],
                          capture_output=True, text=True, env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r)}).stdout.strip()


def _rev(r, ref="HEAD"):
    return subprocess.run(["git", "-C", str(r), "rev-parse", ref], capture_output=True, text=True).stdout.strip()


def _ff_from_origin(r):
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--ff-only", "origin", "main"], check=True, capture_output=True)


def test_r375_38_work_head_ignores_fast_forwarded_other_pc_commit(tmp_path):
    """R375 38차 검토 P0 (34차 잔여): first-parent 는 다른 PC 커밋이 fast-forward 로 들어오면 그것을 작업 커밋으로 잡았다 →
    이 작업본에서 직접 만든 커밋(reflog commit)이 정본."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _ff_from_origin(r)
    _commit_msg(r, "w.txt", "w", "feat: 작업 R1")
    work = _rev(r)
    subprocess.run(["git", "-C", str(r), "push", "-q", "origin", "HEAD:main"], check=True, capture_output=True)
    _ff_from_origin(other)
    _push_file(other, "o.txt", "다른 PC 작업")
    _ff_from_origin(r)
    assert _rev(r) != work
    assert _head_probe(r) == work


def test_r375_38_work_head_finds_local_side_branch_commit_beyond_50(tmp_path):
    """곁가지에서 만든 작업 커밋을 병합한 뒤, 그 위에 다른 PC 커밋 60개가 fast-forward 로 쌓여도 작업 커밋을 찾는다 (50개 상한 X)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _ff_from_origin(r)
    g = lambda *a: subprocess.run(["git", "-C", str(r), *a], check=True, capture_output=True)
    g("checkout", "-q", "-b", "side")
    _commit_msg(r, "s.txt", "s", "feat: 곁가지 작업 R1")
    side = _rev(r)
    g("checkout", "-q", "main")
    g("merge", "-q", "--no-ff", "-m", "Merge side", "side")
    g("push", "-q", "origin", "HEAD:main")
    _ff_from_origin(other)
    for i in range(60):
        (other / f"o{i}.txt").write_text(str(i), encoding="utf-8")
        subprocess.run(["git", "-C", str(other), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", f"다른 PC {i}"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "HEAD:main"], check=True, capture_output=True)
    _ff_from_origin(r)
    assert _head_probe(r) == side


def test_r375_38_lease_not_renewed_by_same_request_commit_from_other_pc(tmp_path):
    """R375 38차 검토 P0: 같은 요청 ID(R1) 라도 다른 PC 의 커밋은 이 세션의 생존 증거가 아니다 → 재전달."""
    r, other = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    (other / "o.txt").write_text("다른 PC", encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "fix: 다른 PC 의 R1 작업"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "HEAD:main"], check=True, capture_output=True)
    _ff_from_origin(r)
    out = _run(r, "poll")
    assert out.returncode == 0 and '"redelivery": true' in out.stdout, (out.stdout, out.stderr)


def test_r375_38_lease_not_renewed_for_other_session(tmp_path, monkeypatch):
    """전달을 받은 세션과 지금 확인하는 세션이 다르면 이 작업본의 R1 커밋이 있어도 갱신 X.
    R375 39차 검토 P0: 다른 세션이 poll 했다는 사실만으로 받은 세션 사망 확정 X → 상한 전에는 재전달도 하지 않고
    처리 중(rc 3 · 임대 시각 그대로) · 상한(첫 전달부터) 지나면 재전달."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "받은-세션")
    r, _ = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    _commit_msg(r, "w.txt", "w", "fix: 처리 중 R1")
    at0 = _state(r)["inflight"][".ai-collab/reviews/R1.md"]["at"]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "지금-세션")
    held = _run(r, "poll")
    assert held.returncode == 3 and "판 A" not in held.stdout, (held.stdout, held.stderr)
    assert _state(r)["inflight"][".ai-collab/reviews/R1.md"]["at"] == at0      # 갱신 X
    _set_inflight(r, at=3600 * 4, first=3600 * 3)
    out = _run(r, "poll")
    assert out.returncode == 0 and '"redelivery": true' in out.stdout, (out.stdout, out.stderr)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "지금-세션")      # 같은 세션이면 갱신 (대조군)
    _set_inflight(r, at=3600, first=60)                               # 재전달로 이 세션이 받은 뒤 (상한 안)
    _commit_msg(r, "w2.txt", "w2", "fix: 계속 처리 R1")
    same = _run(r, "poll")
    assert same.returncode == 3, (same.stdout, same.stderr)


# ---- R375 39차 검토 P0 ----


def test_r375_39_work_head_no_first_parent_guess_when_local_commits_not_ancestor(tmp_path):
    """R375 39차 검토 P0: 로컬 커밋 기록이 있는데 HEAD 조상인 것이 없으면(작업이 버려지고 다른 PC 판으로 맞춤)
    종전은 first-parent 로 넘어가 다른 PC 커밋을 작업 커밋으로 잡았다 → "" (판정 불가)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _ff_from_origin(r)
    # 이 작업본의 예전 로컬 기록(최초 커밋 등)을 비워 «버려진 작업 하나만 있는» 조건으로 (초기 커밋도 로컬 commit 기록이라 후보가 됨)
    subprocess.run(["git", "-C", str(r), "reflog", "expire", "--expire=now", "--all"], check=True)
    _commit_msg(r, "w.txt", "w", "feat: 버려질 작업 R1")
    _ff_from_origin(other)
    _push_file(other, "o.txt", "다른 PC 작업")
    subprocess.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
    subprocess.run(["git", "-C", str(r), "reset", "-q", "--hard", "origin/main"], check=True)
    assert _head_probe(r) == ""


def test_r375_39_work_head_reflog_cost_cap_is_unknown_not_guess(tmp_path):
    """reflog 를 무제한으로 읽지 않는다 — 상한(AI_COLLAB_REFLOG_MAX)까지 읽고 못 찾으면 "" (UNKNOWN · first-parent 추측 X)."""
    import os as _os
    r = _repo(tmp_path)
    _commit_msg(r, "w.txt", "w", "feat: 작업 R1")
    work = _rev(r)
    for _ in range(60):
        subprocess.run(["git", "-C", str(r), "reset", "-q", "HEAD"], check=True)
    probe = _PROBE_HEAD + "print(m._work_head())\n"
    env = {**_os.environ, "CLAUDE_PROJECT_DIR": str(r)}
    full = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, str(SCRIPT)], capture_output=True, text=True, env=env)
    assert full.stdout.strip() == work
    capped = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, str(SCRIPT)], capture_output=True, text=True,
                            env={**env, "AI_COLLAB_REFLOG_MAX": "50"})
    assert capped.stdout.strip() == ""


def test_r375_39_work_head_rebased_local_commit_counts(tmp_path):
    """pull --rebase 로 다시 만든 내 커밋도 이 작업본의 작업 (reflog «pull --rebase (pick)»)."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _ff_from_origin(r)
    _ff_from_origin(other)
    _commit_msg(r, "w.txt", "w", "feat: 내 작업 R1")
    _push_file(other, "o.txt", "다른 PC 작업")
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--rebase", "origin", "main"], check=True, capture_output=True)
    mine = subprocess.run(["git", "-C", str(r), "log", "-1", "--format=%H", "--grep", "내 작업 R1"],
                          capture_output=True, text=True).stdout.strip()
    assert mine and _head_probe(r) == mine


def test_r375_39_lease_not_renewed_when_session_tag_missing_one_side(tmp_path, monkeypatch):
    """R375 39차 검토 P0: 세션 태그가 한쪽에만 있으면(옛 기록·세션 밖 실행) 생존 확정 X → 갱신 X · 재전달."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    r, _ = _lease_kit(tmp_path)                           # 세션 밖에서 받음 = sid ""
    assert _state(r)["inflight"][".ai-collab/reviews/R1.md"].get("sid", "") == ""
    _set_inflight(r, at=3600)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "지금-세션")
    _commit_msg(r, "w.txt", "w", "fix: 처리 중 R1")
    out = _run(r, "poll")
    assert out.returncode == 0 and '"redelivery": true' in out.stdout, (out.stdout, out.stderr)


def test_r375_39_long_work_without_commit_is_redelivered_not_completed(tmp_path, monkeypatch):
    """커밋 없는 장시간 작업 = 생존 증거 없음 → 같은 판 재전달 표시(redelivery) · 처리 확정(seen)으로 바꾸지 않음."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "같은-세션")
    r, _ = _lease_kit(tmp_path)
    _set_inflight(r, at=3600)
    out = _run(r, "poll")
    assert out.returncode == 0 and '"redelivery": true' in out.stdout
    assert ".ai-collab/reviews/R1.md" not in (_state(r).get("seen") or {})


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_r375_39_line_diff_long_reorder_with_addition_is_flagged():
    """R375 39차 검토 P0: 4000줄 넘는 가운데 구간에서 제약 위치 이동 + 추가가 함께 있으면 종전 개수 비교는 추가만 전달 →
    순서 변경 표시(_REORDER_MARK)를 맨 앞에 · 추가 줄도 그대로 · 시간 상한 유지."""
    import time
    mod = _load_module()
    filler = ["본문 " + str(i) for i in range(5000)]
    a = ["제약: 운영 DB 쓰기 금지"] + filler + ["예외: 시험 DB 는 허용"]
    b = ["예외: 시험 DB 는 허용"] + filler + ["제약: 운영 DB 쓰기 금지", "새 지시"]
    t0 = time.monotonic()
    out = mod._line_diff(a, b)
    assert time.monotonic() - t0 < 5
    assert out[0] == mod._REORDER_MARK and "+ 새 지시" in out
    # 순서만 바뀐 경우도 빈 차이로 사라지지 않음
    assert mod._line_diff(a, ["예외: 시험 DB 는 허용"] + filler + ["제약: 운영 DB 쓰기 금지"])[0] == mod._REORDER_MARK


def test_r375_39_line_diff_long_text_small_middle_keeps_exact_order():
    """긴 판이라도 바뀐 곳이 좁으면(공통 앞·뒤 제거 뒤 상한 이하) 순서 비교로 정확한 위치 이동을 보인다 (표시 없음)."""
    mod = _load_module()
    head, tail = ["같은 줄"] * 30000, ["꼬리 " + str(i) for i in range(3000)]
    a = head + ["가", "나", "다"] + tail
    b = head + ["나", "다", "가", "라"] + tail
    out = mod._line_diff(a, b)
    assert mod._REORDER_MARK not in out
    assert out == ["- 가", "+ 가", "+ 라"]


def test_r375_39_delivery_marks_full_read_required(tmp_path, monkeypatch):
    """순서를 보존하지 못한 차이 전달은 머리줄에 [전체판 검증 필요] (전달 ≠ 읽음 · 실제 확인은 전체판)."""
    mod = _load_module()
    filler = ["본문 " + str(i) for i in range(5000)]
    old = "\n".join(["제약 A"] + filler + ["예외 B"])
    new = "\n".join(["예외 B"] + filler + ["제약 A", "새 지시"])
    blobs = {"b" * 40: new, "a" * 40: old}
    monkeypatch.setattr(mod, "_read_blob", lambda b: blobs.get(b))
    st = {"seen": {".ai-collab/reviews/R1.md": "a" * 40}}
    text = mod._delivery_text(st, ".ai-collab/reviews/R1.md", "b" * 40)
    first = text.split("\n", 1)[0]
    assert "[전체판 검증 필요]" in first and "+ 새 지시" in text


# ---- R375 40차 검토 P0·P1 ----

_PROBE_STATUS = _PROBE_HEAD + "w = m._work_head(); print(repr(w), m._PCACHE.get('lc_status'))\n"


def _status_probe(r):
    import os as _os
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", _PROBE_STATUS, str(SCRIPT)], capture_output=True,
                         text=True, env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r)}).stdout.strip()
    w, _, s = out.rpartition(" ")
    return eval(w), s


def test_r375_40_pull_only_clone_is_unknown_not_first_parent(tmp_path):
    """R375 40차 검토 P0: clone·pull 만 있는 작업본(로컬 commit 0) = 종전 first-parent 로 다른 PC 커밋을 작업으로 잡음 → "" · no_local."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    c3 = tmp_path / "세번째"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(c3)], check=True)
    _push_file(other, "o.txt", "다른 PC 작업")
    _ff_from_origin(c3)
    assert _status_probe(c3) == ("", "no_local")


def test_r375_40_empty_reflog_is_unknown(tmp_path):
    """reflog 가 비면(만료·새 clone 일부 CI) 종전은 first-parent 추측 → "" (작업 소유 증거 아님)."""
    r = _repo(tmp_path)
    subprocess.run(["git", "-C", str(r), "reflog", "expire", "--expire=now", "--all"], check=True)
    assert _status_probe(r) == ("", "no_local")


def test_r375_40_git_failure_is_error_not_fresh_clone(tmp_path):
    """git 조회 실패(저장소 아님)와 빈 reflog 를 구별 — lc_status error · report 는 이유와 함께 rc 2."""
    d = tmp_path / "저장소 아님"
    (d / ".claude" / "state").mkdir(parents=True)
    assert _status_probe(d) == ("", "error")


def test_r375_40_report_names_unknown_reason(tmp_path):
    r = _repo(tmp_path)
    subprocess.run(["git", "-C", str(r), "reflog", "expire", "--expire=now", "--all"], check=True)
    out = _run(r, "report", "R1")
    assert out.returncode == 2 and "UNKNOWN" in out.stderr and "HEAD 조상 작업 커밋 없음" in out.stderr


def test_r375_40_poll_cache_revalidated_when_head_moves(tmp_path):
    """R375 40차 검토 P0: poll 이 잠금 밖에서 미리 계산한 작업 커밋을 잠금 안에서 쓸 때 그 사이 commit 으로 HEAD 가 바뀌면 다시 계산."""
    r = _repo(tmp_path)
    probe = _PROBE_HEAD + (
        "import subprocess, pathlib\n"
        "m._PCACHE.clear(); m._PCACHE['on'] = True\n"
        "w1 = m._work_head()\n"
        "p = pathlib.Path(sys.argv[2]); (p / 'n.txt').write_text('x', encoding='utf-8')\n"
        "subprocess.run(['git', '-C', str(p), 'add', 'n.txt'], check=True)\n"
        "subprocess.run(['git', '-C', str(p), 'commit', '-q', '-m', 'new R1'], check=True)\n"
        "w2 = m._work_head()\n"
        "head = subprocess.run(['git', '-C', str(p), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()\n"
        "print(w1 != w2, w2 == head, m._PCACHE.get('stale'))\n")
    import os as _os
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, str(SCRIPT), str(r)], capture_output=True, text=True,
                         env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r)})
    assert out.stdout.strip() == "True True 1", (out.stdout, out.stderr)


def _mark_frr(r):
    st = _state(r)
    for v in st["inflight"].values():
        v["frr"] = True
    (r / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")


def test_r375_40_ack_refused_without_full_read_then_allowed_after_read(tmp_path):
    """R375 40차 검토 P1: [전체판 검증 필요] 로 전달된 판은 전체판을 받은 기록(read) 없이 처리 확정 X."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/reviews/R1.md",          # ack 근거 = 명시 판정 + 저장소에 있는 reviewed_commit
               f'---\nrequest_id: "R1"\nverdict: "changes_requested"\nreviewed_commit: "{_rev(r)}"\n---\n판 A\n')
    assert _run(r, "poll").returncode == 0
    _merge_origin(r, work=False)                        # 12-13 6ca33c6e: 확정 = 병합 뒤 (이 시험은 전체판 기준만 봄)
    _mark_frr(r)
    refused = _run(r, "ack", "R1")
    assert refused.returncode == 2 and "전체판" in refused.stderr
    assert ".ai-collab/reviews/R1.md" not in (_state(r).get("seen") or {})
    rd = _run(r, "read", ".ai-collab/reviews/R1.md")
    assert rd.returncode == 0 and "판 A" in rd.stdout and "전체판 받음 기록" in rd.stderr
    ok = _run(r, "ack", "R1")
    assert ok.returncode == 0, (ok.stdout, ok.stderr)
    assert ".ai-collab/reviews/R1.md" in _state(r)["seen"]


def test_r375_40_read_record_not_carried_to_new_blob(tmp_path):
    """전체판 읽기 기록은 그 blob 에만 — 새 판이 오면 다시 read 해야 함."""
    r, other = _lease_kit(tmp_path)
    _mark_frr(r)
    assert _run(r, "read", ".ai-collab/reviews/R1.md").returncode == 0
    _push_file(other, ".ai-collab/reviews/R1.md", '---\nrequest_id: "R1"\nverdict: "changes_requested"\n---\n판 B\n')
    assert _run(r, "poll").returncode == 0
    ent = _state(r)["inflight"][".ai-collab/reviews/R1.md"]
    assert "read_blob" not in ent


def test_r375_40_cut_diff_delivery_marks_full_read_required(tmp_path, monkeypatch):
    """바뀐 줄 자체가 잘린 전달도 [전체판 검증 필요] (종전은 순서 변경일 때만)."""
    mod = _load_module()
    old = "\n".join("줄 " + str(i) for i in range(20000))
    new = "\n".join("바뀐 줄 " + str(i) for i in range(20000))
    blobs = {"b" * 40: new, "a" * 40: old}
    monkeypatch.setattr(mod, "_read_blob", lambda b: blobs.get(b))
    text = mod._delivery_text({"seen": {".ai-collab/reviews/R1.md": "a" * 40}}, ".ai-collab/reviews/R1.md", "b" * 40)
    first = text.split("\n", 1)[0]
    assert "잘림" in first and "[전체판 검증 필요]" in first


# ---- R375 41차 검토 P0 ----


def _long_review_kit(tmp_path, monkeypatch, session="받은-세션"):
    """이전 판 없이 긴 리뷰(가운데 본문 통째로 빠짐 · 마지막 절은 짧음)를 실제 poll 경로로 받음."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    body = "\n".join("중간 지시 " + str(i) for i in range(6000))
    _push_file(other, ".ai-collab/reviews/R1.md",
               f'---\nrequest_id: "R1"\nverdict: "changes_requested"\nreviewed_commit: "{_rev(r)}"\n---\n'
               f"# 리뷰\n{body}\n\n## 마지막 절\n짧음\n")
    out = _run(r, "poll")
    assert out.returncode == 0, (out.stdout, out.stderr)
    return r, out


def test_r375_41_head_and_last_section_fallback_always_requires_full_read(tmp_path, monkeypatch):
    """R375 41차 검토 P0: 머리말+마지막 절 대체 전달은 마지막 절이 짧아도 본문이 빠졌다 → 항상 [전체판 검증 필요] (실제 전달 경로)."""
    r, out = _long_review_kit(tmp_path, monkeypatch)
    assert '"full_read_required": true' in out.stdout and "[전체판 검증 필요]" in out.stdout
    assert _state(r)["inflight"][".ai-collab/reviews/R1.md"].get("frr") is True


def test_r375_41_real_path_ack_needs_read_by_receiving_session(tmp_path, monkeypatch):
    """실제 전달 경로: frr 판은 read 전 ack 거부 · 전달받은 세션이 read 하면 ack 허용 (수동 _mark_frr 없이)."""
    r, _ = _long_review_kit(tmp_path, monkeypatch)
    _merge_origin(r, work=False)                        # 12-13 6ca33c6e: 확정 = 병합 뒤 (이 시험은 read 기준만 봄)
    assert _run(r, "ack", "R1").returncode == 2
    rd = _run(r, "read", ".ai-collab/reviews/R1.md")
    assert rd.returncode == 0 and "중간 지시 5999" in rd.stdout
    ok = _run(r, "ack", "R1")
    assert ok.returncode == 0, (ok.stdout, ok.stderr)


def test_r375_41_other_session_cannot_read_on_behalf(tmp_path, monkeypatch):
    """다른 세션의 읽기는 전달받은 세션의 증거가 아니다 — read 거부 · 기록 없음 · ack 계속 거부."""
    r, _ = _long_review_kit(tmp_path, monkeypatch, session="받은-세션")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "다른-세션")
    rd = _run(r, "read", ".ai-collab/reviews/R1.md")
    assert rd.returncode == 2 and "다른 세션" in rd.stderr
    assert "read_blob" not in _state(r)["inflight"][".ai-collab/reviews/R1.md"]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "받은-세션")
    assert _run(r, "ack", "R1").returncode == 2


def test_r375_41_read_output_failure_records_nothing(tmp_path, monkeypatch):
    """전체판 출력이 실패하면(파이프 끊김) 읽기 기록 안 함."""
    import os as _os
    r, _ = _long_review_kit(tmp_path, monkeypatch)
    probe = _PROBE_HEAD + (
        "class Broken:\n"
        "    def write(self, s): raise BrokenPipeError(32, 'pipe')\n"
        "    def flush(self): raise BrokenPipeError(32, 'pipe')\n"
        "sys.stdout = Broken()\n"
        "rc = m.cmd_read('.ai-collab/reviews/R1.md')\n"
        "sys.stderr.write('RC=' + str(rc))\n")
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, str(SCRIPT)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r)})
    assert "RC=2" in out.stderr and "출력 실패" in out.stderr, out.stderr
    assert "read_blob" not in _state(r)["inflight"][".ai-collab/reviews/R1.md"]


def test_r375_41_wait_restart_gap_is_measured_and_appended(tmp_path):
    """R375 41차 검토 P0: 재대기 지연을 운영 메모리 대신 실제로 잼 — 직전 루프 종료 시각 → 재시작까지 공백 append · 요약.
    42차: 종료 기록은 세션별 파일 (다른 세션 기록은 소비하지 않음)."""
    import os as _os
    from datetime import datetime, timedelta, timezone
    r = _repo(tmp_path)
    mod = _load_module()
    env = {**_os.environ, "CLAUDE_PROJECT_DIR": str(r), "CLAUDE_CODE_SESSION_ID": "계측-세션"}
    tag = __import__("hashlib").sha1("계측-세션".encode("utf-8")).hexdigest()[:12]
    st = r / ".claude" / "state"
    ex = st / f"ai-collab-wait-exit.{tag}.json"
    other = st / "ai-collab-wait-exit.다른세션태그.json"
    for p in (ex, other):
        p.write_text(json.dumps({"at": (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat(timespec="seconds"),
                                 "rc": 0}), encoding="utf-8")
    probe = _PROBE_HEAD + "m._wait_gap_record(m._session_tag())\n"
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", probe, str(SCRIPT)], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=env)
    assert "재대기 공백" in out.stderr, out.stderr
    rows = (r / ".claude" / "logs" / "ai-collab-wait-gaps.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1 and 85 <= json.loads(rows[0])["gap_sec"] <= 150
    assert not ex.exists()                                   # 한 번만 계측 (중복 기록 X)
    assert other.exists()                                    # 다른 세션의 종료 기록은 건드리지 않음 (42차)
    s = _run(r, "wait-gaps")
    assert s.returncode == 0 and "표본 1" in s.stdout


def test_r375_41_wait_gaps_empty_is_unmeasured_not_zero(tmp_path):
    r = _repo(tmp_path)
    s = _run(r, "wait-gaps")
    assert s.returncode == 3 and "미측정" in s.stdout


def test_r375_41_same_session_duplicate_wait_is_refused(tmp_path, monkeypatch):
    """같은 세션의 대기 루프가 실행권(세션별 OS 잠금)을 쥐고 있으면 겹쳐 실행하지 않음 (rc 5) — 중복 전달 방지.
    42차: 생존 표시 파일이 아니라 OS 잠금이 정본 (표시만 있고 잠금이 없으면 = 죽은 루프 → 실행)."""
    import os as _os
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "같은-세션")
    r = _repo(tmp_path)
    tag = __import__("hashlib").sha1("같은-세션".encode("utf-8")).hexdigest()[:12]
    lock = r / ".claude" / "state" / "ai-collab-wait.d" / f"session-{tag}.lock"
    holder = subprocess.Popen([sys.executable, "-c", (
        "import sys, time, importlib.util\n"
        "s = importlib.util.spec_from_file_location('pl', sys.argv[1]); pl = importlib.util.module_from_spec(s)\n"
        "s.loader.exec_module(pl)\n"
        "fd = pl.try_lock(sys.argv[2]); print('OK' if fd is not None else 'NO', flush=True); time.sleep(30)\n"),
        str(ROOT / ".claude" / "scripts" / "lib" / "proc_lock.py"), str(lock)], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "OK"
        out = _run(r, "wait", "--interval", "1", "--max-sec", "3")
        assert out.returncode == 5 and "이미 돌고 있음" in out.stderr, (out.stdout, out.stderr)
    finally:
        holder.kill()
        holder.wait()
    # 잠금 주인이 죽으면 OS 가 해제 → 같은 세션이 다시 실행권을 얻음 (PID 재사용·표시 파일 잔여와 무관)
    again = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "wait", "--interval", "1", "--max-sec", "3"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60,
                           env={**_os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"})
    assert again.returncode != 5, again.stderr


def test_r375_42_two_simultaneous_waits_only_one_runs(tmp_path, monkeypatch):
    """R375 42차 검토 P0: 같은 세션 두 루프를 동시에 띄우면 (조회와 표시 생성 사이 틈) 둘 다 통과하던 것 → 정확히 하나만 실행."""
    import os as _os
    import time as _t
    r, _ = _lease_kit(tmp_path)
    env = {**_os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1", "CLAUDE_CODE_SESSION_ID": "동시-세션"}
    cmd = [sys.executable, "-X", "utf8", str(SCRIPT), "wait", "--interval", "1"]
    ps = [subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           encoding="utf-8", errors="replace") for _ in range(2)]
    try:
        _t.sleep(4)
        rcs = [p.poll() for p in ps]
        assert rcs.count(5) == 1 and rcs.count(None) == 1, rcs        # 하나는 거부(5) · 하나는 실행 중
    finally:
        for p in ps:
            if p.poll() is None:
                p.kill()
            p.wait()


def test_r375_42_no_session_is_unknown_not_same_session(tmp_path, monkeypatch):
    """세션 식별자가 없으면 같은 세션 판정·계측을 하지 않음 (빈 sid 끼리 같은 세션으로 보지 않음) · read 증거도 기록 안 함."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    r, _ = _lease_kit(tmp_path)
    rd = _run(r, "read", ".ai-collab/reviews/R1.md")
    assert rd.returncode == 2 and "세션 식별자 없음" in rd.stderr
    mod = _load_module()
    assert mod._full_read_ok({"frr": True, "read_blob": "b", "read_sid": "", "sid": ""}, "b") is False


def test_r375_41_wait_records_follow_wait_dir_isolation(monkeypatch, tmp_path):
    """재대기 계측 파일은 WAIT_DIR 기준 — 시험이 WAIT_DIR 을 격리하면 실제 kit 기록을 건드리지 않는다
    (41차 게이트 1차에서 격리 안 된 시험이 실제 ai-collab-wait-exit.json·gaps 로그에 써서 계측이 오염됨)."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "격리-시험-세션")
    mod = _load_module()
    wd = tmp_path / ".claude" / "state" / "ai-collab-wait.d"
    monkeypatch.setattr(mod, "WAIT_DIR", wd)
    monkeypatch.setattr(mod, "cmd_poll", lambda: 0)
    monkeypatch.setattr("time.sleep", lambda s: None)
    tag = mod._session_tag()
    real_state = mod.ROOT / ".claude" / "state"
    before = sorted(p.name for p in real_state.glob("ai-collab-wait-exit*.json"))
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0
    assert (tmp_path / ".claude" / "state" / f"ai-collab-wait-exit.{tag}.json").exists()   # 42차: 세션별 파일
    assert sorted(p.name for p in real_state.glob("ai-collab-wait-exit*.json")) == before
    assert not (real_state / f"ai-collab-wait-exit.{tag}.json").exists()


# ---- R375 43차 검토 P0: 실행권 3분류 · 소유권 불명 = 보류 · 예외에도 잠금 반납 ----


def test_r375_43_wait_without_session_is_held_not_run(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / "s" / "ai-collab-wait.d")
    called = []
    monkeypatch.setattr(mod, "cmd_poll", lambda: called.append(1) or 0)
    assert mod.cmd_wait(interval=0.0, max_sec=5) == 6 and not called      # 자동 전달(poll) 자체를 하지 않음


def test_r375_43_lock_module_missing_or_lock_unknown_is_held(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "보류-시험")
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / "s" / "ai-collab-wait.d")
    monkeypatch.setattr(mod, "cmd_poll", lambda: 0)
    monkeypatch.setattr(mod, "_pl", lambda: None)                          # 모듈 로드 실패
    assert mod.cmd_wait(interval=0.0, max_sec=5) == 6
    real = _load_module()._pl()

    class Unknown:
        ACQUIRED, BUSY, UNKNOWN = real.ACQUIRED, real.BUSY, real.UNKNOWN

        def lock_state(self, p):
            return real.UNKNOWN, None                                      # 권한·경로 오류
    monkeypatch.setattr(mod, "_pl", lambda: Unknown())
    assert mod.cmd_wait(interval=0.0, max_sec=5) == 6


def test_r375_43_lock_released_even_when_gap_record_and_loop_raise(tmp_path, monkeypatch):
    """잠금을 잡은 뒤 계측·루프가 예외를 내도 finally 에서 실행권 반납 → 같은 세션이 곧바로 다시 실행권을 얻음."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "예외-시험")
    mod = _load_module()
    wd = tmp_path / "s" / "ai-collab-wait.d"
    monkeypatch.setattr(mod, "WAIT_DIR", wd)

    def boom(tag):
        raise RuntimeError("계측 실패")

    def loop_boom(*a):
        raise RuntimeError("루프 실패")
    monkeypatch.setattr(mod, "_wait_gap_record", boom)
    monkeypatch.setattr(mod, "_wait_loop", loop_boom)
    import pytest as _pt
    with _pt.raises(RuntimeError):
        mod.cmd_wait(interval=0.0, max_sec=5)
    pl = mod._pl()
    st, fd = pl.lock_state(wd / f"session-{mod._session_tag()}.lock")
    assert st == pl.ACQUIRED
    pl.release(fd)


def test_r375_43_lock_state_three_way(tmp_path):
    mod = _load_module()
    pl = mod._pl()
    p = tmp_path / "a.lock"
    st, fd = pl.lock_state(p)
    assert st == pl.ACQUIRED
    other = subprocess.run([sys.executable, "-c", (
        "import importlib.util, sys\n"
        "s = importlib.util.spec_from_file_location('pl', sys.argv[1]); pl = importlib.util.module_from_spec(s)\n"
        "s.loader.exec_module(pl); print(pl.lock_state(sys.argv[2])[0])\n"),
        str(ROOT / ".claude" / "scripts" / "lib" / "proc_lock.py"), str(p)], capture_output=True, text=True)
    assert other.stdout.strip() == pl.BUSY
    pl.release(fd)
    assert pl.lock_state(tmp_path)[0] == pl.UNKNOWN                        # 폴더 경로 = 열기 오류 = 판정 불가



# ---- R375 51·52차 (사용자 추가 지시 10 · 운영 관측성): 협업 단계 전달 단위 키 ----


def _tl_rows(r):
    p = r / ".claude" / "logs" / "ai-collab-timeline.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_r375_52_poll_records_attempt_then_delivered_with_full_key(tmp_path):
    """52차: 상태 저장·출력 전 = delivery-attempt · 출력 성공 뒤 = delivered · 키 = 경로·전체 blob·세션·attempt."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R8.md", '---\nrequest_id: "R8"\n---\n지시 A\n')
    assert _run(r, "poll").returncode == 0
    rows = _tl_rows(r)
    assert [x["step"] for x in rows] == ["delivery-attempt", "delivered"]
    assert rows[1]["path"] == ".ai-collab/requests/R8.md" and len(rows[1]["blob"]) == 40 and rows[1]["attempt"] == 0
    assert "collab:" in (r / ".claude" / "logs" / "trace-events.jsonl").read_text(encoding="utf-8")
    out = _run(r, "timeline", "R8")
    assert out.returncode == 0 and "전달→종료 판별 불가" in out.stdout


def test_r375_52_report_after_ack_keeps_received_version_and_push_is_separate(tmp_path):
    """52차 P0: 종전은 _ack·저장 뒤 inflight 에서 판을 읽어 ACK 로 빠진 판의 보고 단계가 누락됐다 ·
    원격 반영은 다음 확인에서 원격 reports blob 이 같을 때만 report-pushed."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _push_file(other, ".ai-collab/requests/R1.md", '---\nrequest_id: "R1"\n---\n지시\n')
    assert _run(r, "poll").returncode == 0
    subprocess.run(["git", "-C", str(r), "pull", "-q", "--no-rebase", "origin", "main"], check=True, capture_output=True)
    _commit(r, "c.txt", "작업")
    assert _run(r, "report", "R1").returncode == 0
    assert ".ai-collab/requests/R1.md" not in (_state(r).get("inflight") or {})      # ACK 로 빠짐
    gen = [x for x in _tl_rows(r) if x["step"] == "report-generated"]
    assert len(gen) == 1 and gen[0]["path"] == ".ai-collab/requests/R1.md"
    assert not [x for x in _tl_rows(r) if x["step"] == "report-pushed"]               # 아직 push 안 함
    subprocess.run(["git", "-C", str(r), "add", ".ai-collab"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "보고 (R1)"], check=True)
    subprocess.run(["git", "-C", str(r), "push", "-q", "origin", "main"], check=True)
    _run(r, "poll")
    pushed = [x for x in _tl_rows(r) if x["step"] == "report-pushed"]
    assert len(pushed) == 1 and pushed[0]["blob"] == gen[0]["blob"]
    _run(r, "poll")
    assert len([x for x in _tl_rows(r) if x["step"] == "report-pushed"]) == 1           # 1회만


def test_r375_52_timeline_summary_keys_order_and_invalid_rows():
    mod = _load_module()
    B = "b" * 40

    def ev(step, t, s="S1", a=0, path=".ai-collab/reviews/R1.md", blob=B):
        return {"at": f"2026-12-01T00:{t}+00:00", "step": step, "path": path, "blob": blob, "session": s, "attempt": a}
    rows = [ev("delivered", "00:00"), ev("exit", "00:05"), ev("rewait", "00:20"), ev("report-generated", "10:00"),
            ev("report-pushed", "11:00"),
            ev("exit", "00:00", a=1), ev("delivered", "00:10", a=1),                 # 순서 뒤섞임 (재전달 attempt 1)
            ev("delivered", "00:00", s="S2"), ev("report-generated", "05:00", s="S2"),  # 다른 세션 · 종료 누락
            ev("delivery-attempt", "00:00", s="S3"),                                    # 시도만
            {"at": "2026-12-01T00:00:00", "step": "delivered", "path": "x", "blob": B, "session": "S", "attempt": 0},  # naive
            {"at": "2026-12-01T00:00:00+00:00", "step": "이상한단계", "path": "x", "blob": B, "session": "S", "attempt": 0},
            {"at": "2026-12-01T00:00:00+00:00", "step": "exit", "path": "x", "blob": B, "session": "S", "attempt": "0"}]
    res, bad = mod.timeline_summary(rows)
    k = {(x["session"], x["attempt"]): x for x in res}
    assert bad == 3
    assert (k[("S1", 0)]["deliver_exit"], k[("S1", 0)]["exit_rewait"], k[("S1", 0)]["deliver_report"],
            k[("S1", 0)]["report_push"]) == (5.0, 15.0, 600.0, 60.0)
    assert k[("S1", 1)]["deliver_exit"] is None                                  # 종료가 전달보다 앞 = 판별 불가
    assert k[("S2", 0)]["deliver_exit"] is None and k[("S2", 0)]["deliver_report"] == 300.0
    assert k[("S3", 0)]["attempt_only"] is True


def test_r375_52_timeline_bounded_read_reports_incomplete(monkeypatch, tmp_path):
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / ".claude" / "state" / "ai-collab-wait.d")
    tp = mod._timeline_path()
    tp.parent.mkdir(parents=True)
    good = json.dumps({"at": "2026-12-01T00:00:00+00:00", "step": "delivered", "path": "p/R1.md", "blob": "c" * 40,
                       "session": "S", "attempt": 0})
    tp.write_text("깨진 줄\n" + (good + "\n") * 400, encoding="utf-8")
    rows, info = mod._read_timeline(max_bytes=4096)
    assert info["truncated"] and 0 < len(rows) < 400 and info["bad"] == 0
    rows, info = mod._read_timeline(max_bytes=10 ** 7)
    assert not info["truncated"] and info["bad"] == 1 and len(rows) == 400
    monkeypatch.setenv("AI_COLLAB_TIMELINE_MAX_BYTES", "4096")
    assert mod.cmd_timeline("R1") == 1                                            # 불완전 조회 = rc 1 (숨기지 않음)


def test_r375_52_wait_exit_rewait_and_reset_between_runs(monkeypatch, tmp_path, capsys):
    """종료 기록·재대기가 같은 전달 단위 키로 이어짐 · 실행 시작마다 _LAST_DELIVERED 초기화(이전 호출 혼입 X) · 격리 실행은 공용 trace X ·
    타임라인 쓰기 실패는 대기를 막지 않고 stderr 로 진단."""
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / ".claude" / "state" / "ai-collab-wait.d")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "상관-시험-세션")
    monkeypatch.setattr("time.sleep", lambda s: None)
    stale = mod._ep(".ai-collab/reviews/OLD.md", "d" * 40, "S", 0)
    mod._LAST_DELIVERED.append(stale)                                             # 이전 호출 잔여
    cur = mod._ep(".ai-collab/reviews/R9.md", "e" * 40, "상관-시험-세션", 0)

    def poll():
        mod._LAST_DELIVERED.append(cur)
        return 0
    monkeypatch.setattr(mod, "cmd_poll", poll)
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0
    gaps = [json.loads(x) for x in (tmp_path / ".claude" / "logs" / "ai-collab-wait-gaps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert gaps[-1]["eps"] == [cur]
    rows = _tl_rows(tmp_path)
    assert [x["step"] for x in rows][:3] == ["exit", "rewait", "exit"] and all(x["path"].endswith("R9.md") for x in rows)
    assert not (tmp_path / ".claude" / "logs" / "trace-events.jsonl").exists()
    real_open = open

    def bad_open(f, *a, **k):
        if str(f).endswith("ai-collab-timeline.jsonl"):
            raise PermissionError("쓰기 거부 주입")
        return real_open(f, *a, **k)
    monkeypatch.setattr("builtins.open", bad_open)
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0
    assert "타임라인 파일 기록 실패" in capsys.readouterr().err



def test_r375_i21_killed_loop_gap_is_recorded_and_only_own_dead_marker_removed(monkeypatch, tmp_path):
    """개선 21: 강제 종료된 루프는 종료 기록이 없어 재대기 공백이 측정되지 않았다 → 같은 세션의 죽은 표시로 하한 기록 · 다른 세션 표시는 보존."""
    import socket
    from datetime import datetime, timedelta, timezone
    mod = _load_module()
    wd = tmp_path / ".claude" / "state" / "ai-collab-wait.d"
    wd.mkdir(parents=True)
    monkeypatch.setattr(mod, "WAIT_DIR", wd)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "강제종료-시험-세션")
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(mod, "_pid_alive", lambda pid: False)
    beat = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat(timespec="seconds")
    base = {"host": socket.gethostname(), "root": str(mod.ROOT), "interval": 300, "beat": beat, "started": beat}
    (wd / "h-111.json").write_text(json.dumps({**base, "pid": 111, "session": "강제종료-시험-세션"}), encoding="utf-8")
    (wd / "h-222.json").write_text(json.dumps({**base, "pid": 222, "session": "다른-세션"}), encoding="utf-8")
    monkeypatch.setattr(mod, "cmd_poll", lambda: 0)
    assert mod.cmd_wait(interval=0.0, max_sec=60) == 0
    gaps = [json.loads(x) for x in (tmp_path / ".claude" / "logs" / "ai-collab-wait-gaps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(gaps) == 1 and gaps[0]["exit_rc"] == "killed" and gaps[0]["killed_pid"] == 111 and gaps[0]["gap_sec"] >= 600
    assert not (wd / "h-111.json").exists() and (wd / "h-222.json").exists()



# ---- R375 53차 P1 타임라인 읽기 상한 · 개선 18 회차 토큰 ----


def test_r375_53_timeline_read_caps_lines_bytes_and_long_line(monkeypatch, tmp_path):
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / ".claude" / "state" / "ai-collab-wait.d")
    tp = mod._timeline_path()
    tp.parent.mkdir(parents=True)
    good = json.dumps({"at": "2026-12-01T00:00:00+00:00", "step": "delivered", "path": "p/R1.md", "blob": "c" * 40,
                       "session": "S", "attempt": 0})
    tp.write_text("x" * (70 * 1024) + "\n" + (good + "\n") * 50, encoding="utf-8")   # 64KB 넘는 긴 줄 1개
    rows, info = mod._read_timeline(max_bytes=10 ** 7, max_lines=20)
    assert info["bad"] >= 1 and info["lines_capped"] and len(rows) == 20
    rows, info = mod._read_timeline(max_bytes=2048)
    assert info["truncated"] and info["first_line_dropped"] and info["read_bytes"] <= 2048 and rows
    monkeypatch.setenv("AI_COLLAB_TIMELINE_MAX_BYTES", str(10 ** 12))              # 상한 초과 값 = 64MB 로 제한
    assert mod._tl_env_int("AI_COLLAB_TIMELINE_MAX_BYTES", 1, 1024, mod._TL_MAX_BYTES_CAP) == mod._TL_MAX_BYTES_CAP


def test_r375_i18_session_tokens_between_dedupes_and_windows(tmp_path):
    mod = _load_module()
    t = tmp_path / "s.jsonl"
    rows = [
        {"timestamp": "2026-12-01T00:00:10Z", "message": {"id": "m1", "usage": {"input_tokens": 5, "output_tokens": 1}}},
        {"timestamp": "2026-12-01T00:00:11Z", "message": {"id": "m1", "usage": {"input_tokens": 5, "output_tokens": 7,
                                                                                    "cache_read_input_tokens": 100}}},
        {"timestamp": "2026-12-01T00:05:00Z", "message": {"id": "m2", "usage": {"input_tokens": 2, "output_tokens": 3,
                                                                                    "cache_creation_input_tokens": 9}}},
        {"timestamp": "2026-12-01T01:00:00Z", "message": {"id": "m3", "usage": {"input_tokens": 999}}},   # 구간 밖
        {"timestamp": "2026-12-01T00:01:00Z", "type": "user", "message": {"content": "질문"}},
    ]
    t.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n깨진 줄 \"usage\"\n", encoding="utf-8")
    from datetime import datetime, timezone
    got = mod.session_tokens_between(t, datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc), datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc))
    assert got == {"input": 7, "output": 10, "cache_read": 100, "cache_create": 9, "messages": 2}
    assert mod.session_tokens_between(tmp_path / "없음.jsonl", datetime.now(timezone.utc), datetime.now(timezone.utc)) == {}


def test_r375_i18_round_tokens_unmeasured_without_delivery_or_transcript(monkeypatch, tmp_path):
    mod = _load_module()
    monkeypatch.setattr(mod, "WAIT_DIR", tmp_path / ".claude" / "state" / "ai-collab-wait.d")
    e = mod._ep(".ai-collab/reviews/R1.md", "a" * 40, "S", 0)
    assert mod._round_tokens(e) is None                                          # 전달 기록 없음 = 미측정
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "nonexistent-session-0000")
    mod._timeline_ep("delivered", e)
    assert mod._round_tokens(e) is None                                          # 대화 기록 없음 = 미측정 (0 X)


def test_r375_i23_queue_refresh_runs_outside_state_lock(monkeypatch, capsys):
    """개선 23: 재개 큐 갱신(자식 프로세스 최대 30초)을 state 잠금 안에서 돌려 report·ack 가 기다렸다 → 잠금 밖에서 실행."""
    mod = _load_module()
    calls = []
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "", ""))
    monkeypatch.setattr(mod, "_remote_ref", lambda: "origin/main")
    # 12-15 CI 실측: fetch 는 12-14 부터 _run_net(Popen) 경유 — subprocess.run 만 바꾸면 실제 네트워크 fetch 가 돌아
    #   fetch 가 안 되는 CI 러너에서 2 (fetch 실패) 로 끝났다 → 네트워크 경로도 가짜로
    monkeypatch.setattr(mod, "_run_net", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "", ""))
    monkeypatch.setattr(mod, "_work_head", lambda *a, **k: "")

    def fake_apply():
        calls.append(("apply", mod._LOCK_DEPTH[0]))
        mod._POLL_POST["reported"] = ["R1"]
        mod._POLL_POST["busy"] = []
        return 3
    monkeypatch.setattr(mod, "_poll_apply", fake_apply)
    monkeypatch.setattr(mod, "cmd_queue", lambda quiet=False: calls.append(("queue", mod._LOCK_DEPTH[0])) or 2)
    assert mod.cmd_poll() == 3
    assert ("queue", 0) in calls                                               # 잠금 밖
    assert "남은 실행 가능 항목 2" in capsys.readouterr().out


def test_r375_i14_review_rounds_and_accuracy(monkeypatch):
    """개선 14: 판단 정확성 분모 = 독립 검토 회차(reviewed_commit 이 바뀐 커밋) · 표본 부족 = UNKNOWN."""
    mod = _load_module()
    bodies = {"c1": 'request_id: "R9"\nverdict: "changes_requested"\nreviewed_commit: "aaa"\n',
              "c2": 'request_id: "R9"\nverdict: "changes_requested"\nreviewed_commit: "aaa"\n',   # 같은 회차 재편집
              "c3": 'request_id: "R9"\nverdict: "approved"\nreviewed_commit: "bbb"\n'}

    def fake_git(*a):
        if a[0] == "log":
            return "c1\nc2\nc3\n"
        if a[0] == "show":
            return bodies[a[1].split(":", 1)[0]]
        return ""
    monkeypatch.setattr(mod, "_git", fake_git)
    rounds = mod.review_rounds("R9")
    assert [(r["round"], r["verdict"]) for r in rounds] == [(1, "changes_requested"), (2, "approved")]
    s = mod.accuracy_summary(rounds, min_n=5)
    assert s["rounds"] == 2 and s["first_pass_rate"] is None and s["status"].startswith("UNKNOWN")
    s2 = mod.accuracy_summary(rounds * 3, min_n=5)
    assert s2["first_pass_rate"] == 0.5 and s2["approved"] == 3


def test_r375_70_report_rerun_records_final_body_blob_without_regenerating(tmp_path):
    """R375 70차 P0-3: report 뒤 차수 절을 덧붙이고 같은 head·상태로 다시 report → 보고서 재생성 없이 state.report_blob 만 최종 본문 ·
    본문이 그대로면 «변경 없음» (중복 방지 유지)."""
    r = _repo(tmp_path)
    assert _run(r, "report", "R1").returncode == 0
    rpt = r / ".ai-collab" / "reports" / "R1.md"
    b0 = _state(r)["requests"]["R1"]["report_blob"]
    head0 = _state(r)["requests"]["R1"]["head_commit"]
    rpt.write_text(rpt.read_text(encoding="utf-8") + "\n## 1차\n- 절 추가\n", encoding="utf-8")
    body = rpt.read_text(encoding="utf-8")
    out = _run(r, "report", "R1")
    ent = _state(r)["requests"]["R1"]
    assert out.returncode == 0 and "본문 갱신 기록" in out.stdout, out.stdout
    assert ent["report_blob"] != b0 and ent["head_commit"] == head0 and "report_body_updated_at" in ent
    assert rpt.read_text(encoding="utf-8") == body                                   # 재생성 X (덧붙인 절 보존)
    same = subprocess.run(["git", "hash-object", str(rpt)], capture_output=True, text=True).stdout.strip()
    assert ent["report_blob"] == same
    again = _run(r, "report", "R1")
    assert again.returncode == 0 and "중복 생성 X" in again.stdout                   # 본문 그대로 = 변경 없음



def test_r375_75_body_update_not_approved_by_previous_review(tmp_path):
    """75차 P0: 같은 head 에서 본문을 고친 뒤 head 만 같은 이전 승인으로 새 본문을 정리(prune)하지 않는다 · reviewed=False ·
    새 본문 blob 을 명시한 승인만 정리."""
    import subprocess as _sp
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    rep = r / ".ai-collab" / "reports" / "R1.md"
    h = _state(r)["requests"]["R1"]["head_commit"]
    rev = r / ".ai-collab" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    with open(rep, "a", encoding="utf-8") as f:
        f.write("\n## 추가 절\n새 본문\n")
    out = _run(r, "report", "R1").stdout
    assert "본문 갱신 기록" in out
    ent = _state(r)["requests"]["R1"]
    new_blob = _sp.run(["git", "hash-object", str(rep)], capture_output=True, text=True).stdout.strip()
    assert ent["report_blob"] == new_blob and ent["reviewed"] is False
    for body in (f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n',                               # 이전 승인 (본문 blob 없음)
                 f'---\nverdict: "approved"\nreviewed_commit: "{h}"\nreviewed_report_blob: "0000000"\n---\n'):  # 다른 본문
        (rev / "R1.md").write_text(body, encoding="utf-8")
        assert "정리 0건" in _run(r, "prune").stdout and rep.exists(), body
    (rev / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\nreviewed_report_blob: "{new_blob}"\n---\n',
                               encoding="utf-8")
    assert "정리 1건: R1" in _run(r, "prune").stdout and not rep.exists()


def test_r375_77_prune_rechecks_actual_file_blob(tmp_path):
    """77차 P0: 같은 head 승인 뒤 report 재실행 없이 본문이 바뀌면(외부 쓰기) 정리하지 않는다 · 검토 머리 reviewed_report_blob 이 다르면 보존 ·
    blob 기록 없는 옛 항목 = 미확인 보존 · 정상(파일 = 기록 = 승인)만 정리 · 떼어 낸 임시 파일이 남지 않는다."""
    import json as _j
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    rep = r / ".ai-collab" / "reports" / "R1.md"
    h = _state(r)["requests"]["R1"]["head_commit"]
    rev = r / ".ai-collab" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    (rev / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    orig = rep.read_bytes()
    rep.write_bytes(orig + "\n외부 추가\n".encode("utf-8"))                     # report 재실행 없이 본문 변경
    out = _run(r, "prune")
    assert "정리 0건" in out.stdout and "정리 보류 R1" in out.stderr and rep.exists()
    rep.write_bytes(orig)
    (rev / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\nreviewed_report_blob: "deadbeef"\n---\n', encoding="utf-8")
    assert "정리 0건" in _run(r, "prune").stdout and rep.exists()              # 검토한 본문이 다름
    stf = r / ".ai-collab" / "state.json"
    st = _j.loads(stf.read_text(encoding="utf-8"))
    blob = st["requests"]["R1"].pop("report_blob")
    stf.write_text(_j.dumps(st, ensure_ascii=False), encoding="utf-8")
    (rev / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    assert "정리 0건" in _run(r, "prune").stdout and rep.exists()              # 기록 없음 = 미확인
    st["requests"]["R1"]["report_blob"] = blob
    stf.write_text(_j.dumps(st, ensure_ascii=False), encoding="utf-8")
    assert "정리 1건: R1" in _run(r, "prune").stdout and not rep.exists()      # 정상
    assert not list((r / ".ai-collab" / "reports").glob("*.prune.*"))


def test_r375_79_prune_keeps_ledger_when_file_missing_or_outside(tmp_path):
    """79차 P0: 파일이 없거나 reports 밖을 가리키면 정상 정리가 아니다 — 원장 report 를 비우지 않고 보류 사유."""
    import json as _j
    r = _repo(tmp_path)
    _run(r, "report", "R1")
    rep = r / ".ai-collab" / "reports" / "R1.md"
    h = _state(r)["requests"]["R1"]["head_commit"]
    rev = r / ".ai-collab" / "reviews"
    rev.mkdir(parents=True, exist_ok=True)
    (rev / "R1.md").write_text(f'---\nverdict: "approved"\nreviewed_commit: "{h}"\n---\n', encoding="utf-8")
    body = rep.read_bytes()
    rep.unlink()
    out = _run(r, "prune")
    assert "정리 0건" in out.stdout and "파일 없음" in out.stderr
    assert _state(r)["requests"]["R1"]["report"] == "reports/R1.md"             # 원장 보존
    stf = r / ".ai-collab" / "state.json"
    st = _j.loads(stf.read_text(encoding="utf-8"))
    st["requests"]["R1"]["report"] = "../outside.md"
    stf.write_text(_j.dumps(st, ensure_ascii=False), encoding="utf-8")
    (r / ".ai-collab" / "outside.md").write_bytes(body)
    out = _run(r, "prune")
    assert "정리 0건" in out.stdout and "reports 밖" in out.stderr and (r / ".ai-collab" / "outside.md").exists()
    assert _state(r)["requests"]["R1"]["report"] == "../outside.md"


def test_r377_every_subprocess_run_hides_console_from_consoleless_parent():
    """R377 (2026-12-04): pythonw(loop-runner) 가 refresh 를 띄우면 그 안의 git 호출마다 Windows Terminal 창이 0.3초 보였다.
    ai-collab-report.py 의 모든 subprocess.run/Popen 은 creationflags(정본 _child_creationflags · 콘솔 있으면 0) 를 넘겨야 한다."""
    import re as _re
    src = (ROOT / ".claude" / "scripts" / "ai-collab-report.py").read_text(encoding="utf-8")
    bad = []
    for m in _re.finditer(r"subprocess\.(run|Popen)\(", src):
        k = m.end(); depth = 1; q = None
        while depth:
            c = src[k]
            if q:
                if c == "\\":
                    k += 1
                elif c == q:
                    q = None
            elif c in "\"'":
                q = c
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            k += 1
        call = src[m.start():k]
        if "creationflags" not in call and "_cf()" not in call:
            bad.append(src[:m.start()].count("\n") + 1)
    assert not bad, f"creationflags 없는 subprocess 호출 줄: {bad}"


def _load_acr(name="acr_cf"):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_r375_cf_flags_behavior_kwargs_and_no_path_growth(monkeypatch):
    """R375 c7b3b9dc 검토: 정적 문자열 검색 대신 실제 값·전달 검증 —
    Windows 콘솔 있음(0)/없음(CREATE_NO_WINDOW)/정본 import 실패/옛 정본 시그니처 · 비Windows {} · subprocess.run 에 실제 kwargs 전달 ·
    _cf 경유 depth=2·직접 depth=1 · sys.path 누적 없음."""
    import types
    m = _load_acr()
    seen = []

    def fake(depth=0, val=[0]):
        seen.append(depth)
        return val[0]
    m._CF_FN["fn"] = fake
    if os.name == "nt":
        fake.__defaults__[1][0] = 0
        assert m._cf() == {"creationflags": 0} and seen[-1] == 2           # 콘솔 있음 = 상속(0) · _cf 경유 depth 2
        fake.__defaults__[1][0] = 0x08000000
        assert m._cf() == {"creationflags": 0x08000000}                     # 콘솔 없음
        assert m._child_creationflags() == 0x08000000 and seen[-1] == 1      # 직접 호출 depth 1
        cap = {}
        monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: (cap.update(k), types.SimpleNamespace(returncode=0, stdout="x\n"))[1])
        assert m._git("status") == "x" and cap.get("creationflags") == 0x08000000   # 실제 호출 kwargs 로 전달
        monkeypatch.undo()
        m._CF_FN["fn"] = None                                                # 정본 import 실패
        assert m._child_creationflags() == 0x08000000
        m._CF_FN["fn"] = lambda: 0                                           # depth 없는 옛 정본 (전파 혼재)
        assert m._child_creationflags() == 0
        m._CF_FN.clear()                                                     # 실제 정본 1회 로드 · 경로 원복
        p = str(ROOT / ".claude" / "hooks" / "prompt")
        before = sys.path.count(p)
        for _ in range(3):
            assert m._child_creationflags() in (0, 0x08000000)
        assert sys.path.count(p) == before and callable(m._CF_FN.get("fn"))
    real_os = m.os
    monkeypatch.setattr(m, "os", types.SimpleNamespace(name="posix", environ=real_os.environ))
    assert m._cf() == {} and m._child_creationflags() == 0                  # 비Windows = 플래그 없음


def test_r375_consoleless_log_records_real_caller_through_wrappers(tmp_path, monkeypatch):
    """래퍼(depth) 를 거쳐도 계측이 래퍼가 아니라 실제 호출 줄을 기록 (종전: _cf 한 곳으로 축약)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("common_cf", ROOT / ".claude" / "hooks" / "prompt" / "_common.py")
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    monkeypatch.setattr(c, "ROOT", tmp_path)
    c._CONSOLELESS_SEEN.clear()

    def flags_like():          # child_creationflags 자리 (frame 1)
        c._log_consoleless(1)

    def wrapper():             # 래퍼 1단 (frame 2)
        flags_like()
    import inspect
    line = inspect.currentframe().f_lineno + 1
    wrapper()                  # 실제 호출 위치 (frame 3)
    rec = json.loads((tmp_path / ".claude" / "logs" / "consoleless-spawn.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["caller"] == "test_r325_ai_collab.py:%d" % line, rec


def test_r375_report_blob_object_persisted_before_commit(tmp_path):
    """12-05: report_blob 이 해시만 기록되고 객체는 저장되지 않아, 보고서를 커밋하기 전에 다음 report 를 돌리면
    직전 원문을 못 읽고(빈 문자열) 과거 줄 전체를 다시 판정했다 -> 객체를 저장해 커밋 전에도 cat-file 로 읽힘."""
    r = _repo(tmp_path)
    assert _run(r, "report", "R1").returncode == 0
    b = _state(r)["requests"]["R1"].get("report_blob")
    assert b
    got = subprocess.run(["git", "-C", str(r), "cat-file", "-e", b], capture_output=True)
    assert got.returncode == 0                                              # 커밋 전에도 객체 존재


@pytest.mark.parametrize("same", [True, False])
def test_report_gate_note_compares_tree_with_head(tmp_path, same):
    """01-02 R795: 게이트 트리가 head 커밋의 트리와 같아도 늘 «이 요청 구현 SHA 의 시험 아님» 으로 적었다."""
    r = _repo(tmp_path)
    ref = "HEAD" if same else "HEAD~1"
    tree = subprocess.run(["git", "-C", str(r), "rev-parse", ref + "^{tree}"], capture_output=True, text=True, check=True).stdout.strip()
    (r / ".claude" / "state" / "regression-gate.json").write_text(json.dumps({"tree": tree, "status": "pass"}), encoding="utf-8")
    assert _run(r, "report", "R1").returncode == 0
    line = next(x for x in (r / ".ai-collab" / "reports" / "R1.md").read_text(encoding="utf-8").splitlines() if "회귀 게이트(" in x)
    assert ("head_commit 과 같은 트리의 시험" in line, "이 요청 구현 SHA 의 시험 아님" in line) == (same, not same), line


def test_c0f9_preamble_preserved_once_and_ambiguous_link_refused(tmp_path):
    """c0f93818 검토: 첫 «## » 앞 사람이 쓴 본문 보존(재실행해도 1번) · 시험 줄 = 등록 시점 트리 표기 · 명시 연결 중복 = 거부."""
    r = _repo(tmp_path)
    rp = r / ".ai-collab" / "reports"
    rp.mkdir(parents=True)
    (rp / "R1.md").write_text("# R1 작업 보고\n\n사람이 쓴 원문 줄 A\n| 표 | 값 |\n\n## 판정\n\n- 유지\n", encoding="utf-8")
    assert _run(r, "report", "R1").returncode == 0
    t = (rp / "R1.md").read_text(encoding="utf-8")
    assert t.count("## 기존 본문 (재등록 전 원문 보존)") == 1 and "사람이 쓴 원문 줄 A" in t and "| 표 | 값 |" in t
    assert "## 판정" in t and "이 요청 구현 SHA 의 시험 아님" in t
    _commit(r, "c.txt", "9")
    assert _run(r, "report", "R1").returncode == 0
    t2 = (rp / "R1.md").read_text(encoding="utf-8")
    assert t2.count("## 기존 본문 (재등록 전 원문 보존)") == 1 and t2.count("사람이 쓴 원문 줄 A") == 1
    led_p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"] += [{"id": "R7", "desc": "[L9] 하나", "status": "completed"}, {"id": "R8", "desc": "[L9] 둘", "status": "completed"}]
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    p = _run(r, "report", "L9")
    assert p.returncode == 2 and "모호" in p.stderr


def test_c0f9_commit_list_exclusion_only_generated_region(tmp_path):
    """c0f93818: 자동 생성 «## 커밋» 줄(커밋 제목 인용)은 진실 검사 제외 · 사람이 쓴 절에 같은 문자열을 복사하면 그대로 검사(위장 차단)."""
    r = _repo(tmp_path)
    (r / "c.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(r), "add", "c.txt"], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "-m", "CI 전부 성공 문구 인용 (R1)"], check=True)
    ok = _run(r, "report", "R1")
    assert ok.returncode == 0, ok.stderr                                   # 생성 구간 = 제외
    rp = r / ".ai-collab" / "reports" / "R1.md"
    line = next(ln for ln in rp.read_text(encoding="utf-8").splitlines() if "CI 전부 성공 문구 인용" in ln)
    rp.write_text(rp.read_text(encoding="utf-8") + "\n## 메모\n\n" + line + "\n", encoding="utf-8")
    _commit(r, "d.txt", "5")
    bad = _run(r, "report", "R1")
    assert bad.returncode != 0 and "CI 성공 주장" in (bad.stdout + bad.stderr)   # 사람 절 복사 = 검사


def test_282e_legacy_split_fence_dup_title_blank_lines_and_marker_idempotent(tmp_path):
    """282e2cce P1: 옛 판(표식 없음) — 코드펜스 안 «## » 는 경계 아님 · 생성 제목은 첫 번째만 생성 절 · 빈 줄·표 보존 ·
    생성 접두사와 같은 사용자 문장(머리 블록 밖) 보존 · 등록 뒤 표식 아래는 재등록해도 바이트 동일."""
    r = _repo(tmp_path)
    rp = r / ".ai-collab" / "reports"
    rp.mkdir(parents=True)
    legacy = ("# R1 작업 보고\n\n- 요청 요약: 옛\n- 상태: PARTIAL\n\n사람 첫 문단\n\n\n| a | b |\n|---|---|\n\n- 상태: 사람이 쓴 같은 접두사 문장\n\n"
              "## 커밋\n- 옛 생성\n\n## 판정\n\n```\n## 커밋\n코드 안 제목\n```\n\n## 커밋\n- 사람이 다시 쓴 같은 제목 절\n")
    (rp / "R1.md").write_text(legacy, encoding="utf-8")
    assert _run(r, "report", "R1").returncode == 0
    t = (rp / "R1.md").read_text(encoding="utf-8")
    keep = t.split("<!-- ai-collab:generated-end", 1)[1]
    assert "사람 첫 문단\n\n\n| a | b |" in keep and "- 상태: 사람이 쓴 같은 접두사 문장" in keep
    assert "```\n## 커밋\n코드 안 제목\n```" in keep and "- 사람이 다시 쓴 같은 제목 절" in keep
    assert "- 옛 생성" not in t and "- 요청 요약: 옛" not in keep
    _commit(r, "e.txt", "7")
    assert _run(r, "report", "R1").returncode == 0
    keep2 = (rp / "R1.md").read_text(encoding="utf-8").split("<!-- ai-collab:generated-end", 1)[1]
    assert keep2 == keep                                                   # 재등록 멱등 (표식 아래 그대로)


def test_282e_same_number_fallback_held_for_external_collab_request(tmp_path):
    """282e2cce P1: 외부 협업 요청 파일이 있는데 원장 명시 연결 없음 + 검증 매핑 없음 = 같은 번호 fallback 보류 · 명시 연결하면 등록."""
    r = _repo(tmp_path)
    (r / ".ai-collab" / "requests").mkdir(parents=True)
    (r / ".ai-collab" / "requests" / "R2.md").write_text("# R2 — 외부 요청\n", encoding="utf-8")
    led_p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"][1]["prompt_sha256"] = "ab" * 32                     # 원장 R2 = 사용자 프롬프트 자동 번호 (다른 일)
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    p = _run(r, "report", "R2")
    assert p.returncode == 2 and "명시 연결" in p.stderr
    led_p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R50", "desc": "[R2] 외부 요청 연결", "status": "verified", "verification": "PARTIAL"})
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    assert _run(r, "report", "R2").returncode == 0


def test_8397fe4c_ack_before_report_is_recorded_as_answered(tmp_path):
    """8397fe4c: 리뷰를 ACK 한 뒤 보고하면 inflight 에서 빠져 requests.<rid>.answered 가 비었다 (처리 확정 증거 없음) →
    ACK 기록(acked: 판·시각)을 남기고, 직전 보고 뒤 확정한 받은 판은 이 보고의 answered 로 기록 · 확정 전 보고는 기록 X."""
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    h = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _push_file(other, ".ai-collab/reviews/R1.md",
               f'---\nrequest_id: "R1"\nverdict: "changes_requested"\nreviewed_commit: "{h}"\n---\n판 A\n')
    assert _run(r, "poll").returncode == 0
    _merge_origin(r, work=False)
    ack = _run(r, "ack", ".ai-collab/reviews/R1.md")
    assert ack.returncode == 0, ack.stderr
    st = _state(r)
    blob = st["seen"][".ai-collab/reviews/R1.md"]
    assert st["acked"][".ai-collab/reviews/R1.md"]["blob"] == blob and st["acked"][".ai-collab/reviews/R1.md"]["at"]
    _commit_msg(r, "w.txt", "w", "fix: 리뷰 대응 R1")
    assert _run(r, "report", "R1").returncode == 0
    assert _state(r)["requests"]["R1"].get("answered", {}).get(".ai-collab/reviews/R1.md") == blob
    _commit_msg(r, "w2.txt", "w2", "fix: 추가 R1")             # 새 확정 없이 다시 보고 = 예전 확정을 다시 답으로 적지 않음
    _set_r1_partial(r)
    assert _run(r, "report", "R1").returncode == 0
    assert ".ai-collab/reviews/R1.md" not in (_state(r)["requests"]["R1"].get("answered") or {})


def test_3b9fedc3_report_sync_check_blocks_report_only_commit_after_extra_section(tmp_path):
    """3b9fedc3 P0 REPORT-SYNC (12-18 실측 31ff2eec ≠ 76000418): report 뒤 절을 덧붙인 보고서만 스테이징하면 커밋할 트리의
    보고 blob ≠ 같은 트리 state.report_blob → report-sync-check 2 (커밋 훅 차단) · report 재실행 + state 함께 스테이징 = 0 ·
    보고서를 바꾸지 않은 커밋 · 보고 기록 없는 요청 = 비교 안 함(0)."""
    import subprocess as _sp
    r = _repo(tmp_path)
    g = lambda *a: _sp.run(["git", "-C", str(r), *a], capture_output=True, text=True, encoding="utf-8")
    assert _run(r, "report", "R1").returncode == 0
    g("add", "-A")
    assert _run(r, "report-sync-check").returncode == 0                          # report 직후 = 일치
    g("commit", "-qm", "report")
    assert _run(r, "report-sync-check").returncode == 0                          # 보고서 미스테이징 = 비교 안 함
    rpt = r / ".ai-collab" / "reports" / "R1.md"
    rpt.write_text(rpt.read_text(encoding="utf-8") + "\n## 추가 절\n- 증거\n", encoding="utf-8")
    g("add", ".ai-collab/reports/R1.md")
    bad = _run(r, "report-sync-check")
    assert bad.returncode == 2 and "불일치" in bad.stderr and "R1" in bad.stderr, bad.stderr
    assert _run(r, "report", "R1").returncode == 0                               # 같은 head → 본문 blob 만 갱신
    assert _run(r, "report-sync-check").returncode == 2                          # state 를 아직 스테이징 안 함 = 같은 트리 아님
    g("add", ".ai-collab/state.json")
    assert _run(r, "report-sync-check").returncode == 0
    other = r / ".ai-collab" / "reports" / "R77.md"                              # 보고 기록 없는 요청
    other.write_text("# 메모\n", encoding="utf-8")
    g("add", ".ai-collab/reports/R77.md")
    assert _run(r, "report-sync-check").returncode == 0


def test_24445c34_report_sync_check_state_side_boundaries(tmp_path):
    """24445c34 독립 판정 경계 3건 (수정 전: 셋 다 0 또는 예외): ① state 만 스테이징해 report_blob 을 다른 SHA 로 바꿈 = 2 ·
    ② 참조된 보고 삭제 + state 유지 = 2 (조회 실패를 성공으로 보지 않음) · ③ 정상 JSON 이지만 배열인 state = 원인 명시 2 (예외 X) ·
    보존: 무관 state 변경(큐·ACK) = 0 · 참조 제거와 보고 삭제 함께(정식 정리) = 0 · 기존 보고 동기화 계약은 위 시험."""
    import subprocess as _sp
    r = _repo(tmp_path)
    g = lambda *a: _sp.run(["git", "-C", str(r), *a], capture_output=True, text=True, encoding="utf-8")
    assert _run(r, "report", "R1").returncode == 0
    g("add", "-A")
    g("commit", "-qm", "report")
    sp = r / ".ai-collab" / "state.json"
    base = sp.read_text(encoding="utf-8")
    st = json.loads(base)
    good = st["requests"]["R1"]["report_blob"]

    st["queue_note"] = "ack 1"                                                   # 무관 state 변경 (참조 그대로)
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    g("add", ".ai-collab/state.json")
    assert _run(r, "report-sync-check").returncode == 0

    st["requests"]["R1"]["report_blob"] = "0" * 40                               # ① state 만 · 참조를 다른 SHA 로
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    g("add", ".ai-collab/state.json")
    one = _run(r, "report-sync-check")
    assert one.returncode == 2 and "R1" in one.stderr and "불일치" in one.stderr, one.stderr

    st["requests"]["R1"]["report_blob"] = good                                   # ② 참조 유지 + 보고 삭제
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    g("add", ".ai-collab/state.json")
    g("rm", "-q", ".ai-collab/reports/R1.md")
    two = _run(r, "report-sync-check")
    assert two.returncode == 2 and "트리에 없음" in two.stderr, two.stderr

    st["requests"]["R1"].pop("report_blob")                                      # 정식 정리 = 참조 제거 + 보고 삭제
    sp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    g("add", ".ai-collab/state.json")
    assert _run(r, "report-sync-check").returncode == 0

    g("reset", "-q", "--", ".")
    g("checkout", "--", ".")
    rpt = r / ".ai-collab" / "reports" / "R1.md"                                 # ③ 보고 변경 + 배열 state 동시 스테이징
    rpt.write_text(rpt.read_text(encoding="utf-8") + "\n## 추가\n", encoding="utf-8")
    sp.write_text("[]", encoding="utf-8")
    g("add", ".ai-collab/reports/R1.md", ".ai-collab/state.json")
    three = _run(r, "report-sync-check")
    assert three.returncode == 2 and "Traceback" not in three.stderr and "객체 아님" in three.stderr, three.stderr
    sp.write_text(json.dumps({"requests": []}), encoding="utf-8")                # requests 만 배열
    g("add", ".ai-collab/state.json")
    four = _run(r, "report-sync-check")
    assert four.returncode == 2 and "Traceback" not in four.stderr and "requests" in four.stderr, four.stderr
