"""R375 12-15 정체 재발 방지 — 회귀 게이트 중 2.5·7·19분 대기 (보고 초안·증거 작업이 남았는데 Stop 허용).

원인 실측 (request-ledger.py):
 ① dispatch-start 가 --result blocked·--evidence 를 조용히 버리고 start 만 기록 → 그 후보가 BG_MAX_MIN 동안 «실행 중» 으로 숨겨짐
 ② 후보가 0 이 되면 이 세션이 만든 미커밋 증거·보고(후보 목록 밖 작업)를 보지 않고 백그라운드만으로 Stop 허용
실제 CLI(gate · dispatch-start) 경로로 재현한다 (Hook → 원장 → 후보 선택 → 안내)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import LEDGER_PY, _cli, _env, _prompt  # noqa: E402

SID = "s1215"
GATE_BG = [{"id": "g1", "type": "shell", "status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]


@pytest.fixture(autouse=True)
def _no_real_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("USAGE_RATE_CACHE", str(tmp_path / "rate.json"))
    monkeypatch.setenv("ORCH_MAX_COMMIT_PERCENT", "100")
    monkeypatch.setenv("ORCH_MIN_COMMIT_FREE_GB", "0")
    monkeypatch.setenv("ORCH_MIN_PHYS_FREE_GB", "0")
    monkeypatch.setenv("ORCH_TASK_EST_GB", "0")


def _git(tmp, *a):
    return subprocess.run(["git", "-C", str(tmp), *a], capture_output=True, text=True)


def _repo(tmp):
    _git(tmp, "init", "-q")
    _git(tmp, "config", "user.email", "t@t")
    _git(tmp, "config", "user.name", "t")
    (tmp / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    _git(tmp, "add", ".gitignore")
    _git(tmp, "commit", "-qm", "init")


def _state(tmp, **kw):
    d = tmp / ".ai-collab"
    d.mkdir(exist_ok=True)
    st = {"runnable": [{"id": "R9@aaaaaaaaaaaaaaaa", "text": "무거운 E2E"}], **kw}
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def _stop(tmp, active=False, bg=GATE_BG):
    return _cli(tmp, LEDGER_PY, "gate", stdin=json.dumps({"session_id": SID, "hook_event_name": "Stop",
                                                          "stop_hook_active": active, "background_tasks": bg}))


def _evidence(tmp, name="x_20261215.md", text="초안"):
    p = tmp / ".ai-collab" / "evidence" / "R9" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _all_candidates_done(tmp):
    _state(tmp, review_items_done={"aaaaaaaaaaaaaaaa": {}})


def test_dispatch_start_rejects_result_and_does_not_hide_candidate(tmp_path):
    """① 수정 전: rc 0 + start 기록 → 후보가 90분간 실행 중. 수정 후: 거부 + hold-next --blocked 안내 + 기록 없음."""
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    env = {**_env(tmp_path), "CLAUDE_CODE_SESSION_ID": SID}
    r = subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), "dispatch-start", "R9@aaaaaaaaaaaaaaaa", "--agent", "claude",
                        "--result", "blocked", "--evidence", "무거운 E2E 라 게이트 중 금지"], env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=str(tmp_path))
    assert r.returncode == 2 and "hold-next" in r.stderr and "--blocked" in r.stderr
    log = tmp_path / ".claude" / "state" / "dispatch-log.jsonl"
    assert not log.exists() or '"start"' not in log.read_text(encoding="utf-8")
    _state(tmp_path)
    g = _stop(tmp_path)
    assert g.returncode == 2 and "무거운 E2E" in g.stderr                              # 후보가 숨겨지지 않음


def test_gate_running_with_only_report_work_continues(tmp_path):
    """② 시험 2·3·11: 후보는 끝·보류인데 미커밋 증거(보고 초안 작업)가 남음 → 계속. 커밋 뒤엔 정당한 대기."""
    _repo(tmp_path)
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _all_candidates_done(tmp_path)
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}}, claims={"R9@aaaaaaaaaaaaaaaa": "2026-12-15T00:00:00+00:00"})
    _evidence(tmp_path)
    g = _stop(tmp_path)
    assert g.returncode == 2 and "미전달 작업 1건" in g.stderr and "x_20261215.md" in g.stderr and "게이트 뒤" in g.stderr
    _git(tmp_path, "add", ".ai-collab/evidence")
    _git(tmp_path, "commit", "-qm", "evidence")
    g = _stop(tmp_path)
    assert g.returncode == 0 and "Stop 허용" in g.stderr                                # 시험 5: 전부 실제로 끝 = 대기 허용


def test_undelivered_no_progress_is_bounded_and_edit_resumes(tmp_path):
    """시험 12: 손대지 않고 반복 = GATE_LOOP_MAX 뒤 멈춤 허용 · 실제 수정 = 진척으로 다시 이어감 · 새 턴 = 다시 셈."""
    _repo(tmp_path)
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}}, claims={"R9@aaaaaaaaaaaaaaaa": "2026-12-15T00:00:00+00:00"})
    p = _evidence(tmp_path)
    rcs = [_stop(tmp_path, active=i > 0).returncode for i in range(5)]
    assert rcs == [2, 2, 2, 0, 0]
    os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 5))
    assert _stop(tmp_path, active=True).returncode == 2                                 # 파일을 실제로 고침 = 진척
    assert _stop(tmp_path).returncode == 2                                              # 새 턴


def test_user_stop_unrelated_session_and_other_request_files(tmp_path):
    """시험 8: 사용자 «멈춰» 우선 · 무관 세션 강제 X · 후보 요청 폴더 밖 파일은 내 일로 보지 않음."""
    _repo(tmp_path)
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}})
    _evidence(tmp_path)
    other = [{"id": "t", "type": "shell", "status": "running", "command": "npm run build"}]
    assert _stop(tmp_path, bg=other).returncode == 0                                    # 원장 요청 없음 · 게이트 아님
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _state(tmp_path, runnable=[{"id": "R7@aaaaaaaaaaaaaaaa"}], review_items_done={"aaaaaaaaaaaaaaaa": {}})
    assert "미전달" not in _stop(tmp_path).stderr                                       # R9 파일은 R7 후보와 무관
    _prompt(tmp_path, "멈춰", SID)
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}})
    assert _stop(tmp_path).returncode == 0


def test_not_a_git_repo_or_git_failure_does_not_block(tmp_path):
    """시험 10: git 조회 실패 = 판정 근거 없음 → 막지 않음 (fail-open 은 미전달 안내에만 · 원장 손상 fail-closed 는 기존 그대로)."""
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}}, claims={"R9@aaaaaaaaaaaaaaaa": "2026-12-15T00:00:00+00:00"})
    _evidence(tmp_path)
    g = _stop(tmp_path)
    assert g.returncode == 0 and "미전달" not in g.stderr


def test_dev_backlog_beats_doc_work_and_is_bounded(tmp_path):
    """33097412 USER-URGENT: 후보가 모두 끝·보류여도 next-actions «미착수» 개발이 남으면 문서 정리보다 개발을 먼저 안내 ·
    지운(착수·완료) 뒤엔 종전 미전달 문서 안내 · 진척 없이 반복 = GATE_LOOP_MAX 뒤 멈춤 허용 (무한 반복 X)."""
    _repo(tmp_path)
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _all_candidates_done(tmp_path)
    _evidence(tmp_path)
    na = tmp_path / ".claude" / "state" / "next-actions.md"
    na.parent.mkdir(parents=True, exist_ok=True)
    na.write_text("- [18:4x] 남은 개발 · ① FANOUT 축소 미착수 · ③ 시간 민감 재수집(완료)\n", encoding="utf-8")
    g = _stop(tmp_path)
    assert g.returncode == 2 and "남은 개발 1건" in g.stderr and "FANOUT" in g.stderr and "미전달" not in g.stderr
    assert "시간 민감" not in g.stderr                                                   # 완료 조각은 후보 아님
    rcs = [_stop(tmp_path, active=True).returncode for _ in range(4)]
    assert rcs[-1] == 0                                                                # 진척 없이 반복 = 멈춤 허용
    na.write_text("- ① FANOUT 축소 완료\n", encoding="utf-8")
    g = _stop(tmp_path)
    assert g.returncode == 2 and "미전달 작업 1건" in g.stderr and "남은 개발" not in g.stderr


def test_all_held_tells_user_on_screen(tmp_path, monkeypatch):
    # 12-22: 자원 주장은 실측 대조 → 하위 프로세스에는 기존 임계 환경 변수로 «메모리 높음» 구간을 주입 (실제 PC 부하와 무관 · 기대값 그대로)
    monkeypatch.setenv("ORCH_MEM_CONSTRAINED_PERCENT", "1")
    """12-15 사용자 «다 보류면 안내라도 해 줘야 내가 지시하지»: 후보가 전부 보류라 멈출 때 systemMessage 로 화면에 보류 수·사유 안내."""
    _repo(tmp_path)
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _state(tmp_path)
    env = {**_env(tmp_path), "CLAUDE_CODE_SESSION_ID": SID}
    h = subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), "hold-next", "R9@aaaaaaaaaaaaaaaa", "--reason",
                        "메모리 85% · 무거운 실행 대기"], env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=str(tmp_path))
    assert h.returncode == 0, h.stderr
    g = _stop(tmp_path)
    assert g.returncode == 0 and "전부 보류" in g.stdout and "보류 1건" in g.stdout and "메모리 85%" in g.stdout
    assert json.loads(g.stdout.strip().splitlines()[-1])["systemMessage"]


def test_1b3ee34c_backlog_read_failure_is_unknown_not_normal_wait(tmp_path):
    """1b3ee34c-2·3: next-actions.md 읽기 실패(I/O) 를 «남은 개발 없음» 으로 보지 않음 → 화면 안내·반복 해제 기록이 UNKNOWN.
    파일이 아예 없으면 종전처럼 «없음» (막지 않음 · 무한 반복 방지 유지)."""
    _repo(tmp_path)
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    _all_candidates_done(tmp_path)
    na = tmp_path / ".claude" / "state" / "next-actions.md"
    na.mkdir(parents=True)                      # 같은 경로가 폴더 = 읽기 실패 (OSError · 파일 없음 아님)
    g = _stop(tmp_path)
    assert g.returncode == 0 and "UNKNOWN" in g.stdout and "정상 대기 아님" in g.stdout
    na.rmdir()                                  # 파일 없음 = 종전 «남은 것 없음» 안내
    g = _stop(tmp_path)
    assert g.returncode == 0 and "UNKNOWN" not in g.stdout and "남은 개발·미전달 문서 없음" in g.stdout
