"""ed50aa607f53fc60 (R375 · 단일 PC 범위 종결 · 다중 PC 실제 충돌 방지는 후속 전파 이관) 잔여 B(소):
같은 PC 의 두 작업본(clone)에서 ai-collab-report `claim` 동시 경합 — 실제 프로세스·실제 git (격리 임시 폴더 · 원격·운영 저장소 X).

리뷰 3192행 «다중 PC 실제 충돌방지는 후속 전파 · 기존 claim/lease/fencing 중복 방지 기능·시험 보존 · 실제 다른 PC 증거 전 다중 PC 보장 주장 금지»
리뷰 2424행 «현재 PC 내 다중 세션 모의와 실제 다중 PC 보장을 구분».
기존 test_review_queue_r375::test_0ba3_* 는 한 작업본·두 세션 «순차» 만 본다 → 이 파일은 겹치지 않는 세 경계만 확인:
  ① 한 작업본·4 세션 «동시» claim → 정확히 1개만 rc 0 (OS 잠금 직렬화) · 소유자 1명
  ② 두 작업본 동시 claim → 둘 다 rc 0 — claim 배제는 작업본(state.json·잠금 파일) 단위이고 작업본 사이엔 없다 [현재 동작 고정 · 다중 PC 보장 아님]
  ③ 작업본 A 의 claim 이 git 으로 B 에 전달된 뒤엔 B 의 다른 세션 claim 거부(rc 3) — 작업본 사이 보호는 state 동기화 뒤에만
"""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ai-collab-report.py"


def _git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _clone_pair(tmp: Path):
    a = tmp / "작업본 A"
    a.mkdir()
    _git(a, "init", "-q", "-b", "main")
    for kv in (("user.email", "t@t"), ("user.name", "t")):
        _git(a, "config", *kv)
    (a / "x.txt").write_text("1", encoding="utf-8")
    _git(a, "add", "x.txt")
    _git(a, "commit", "-qm", "init")
    b = tmp / "작업본 B"
    subprocess.run(["git", "clone", "-q", str(a), str(b)], check=True, capture_output=True)
    for kv in (("user.email", "t@t"), ("user.name", "t")):
        _git(b, "config", *kv)
    for c in (a, b):
        (c / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    return a, b


def _spawn(clone: Path, sid: str, cid: str):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(clone), "CLAUDE_CODE_SESSION_ID": sid, "PYTHONUTF8": "1"}
    return subprocess.Popen([sys.executable, "-X", "utf8", str(SCRIPT), "claim", cid], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")


def _wait(ps):
    out = []
    for p in ps:
        o, e = p.communicate(timeout=120)
        out.append((p.returncode, o, e))
    return out


def _owners(clone: Path) -> dict:
    st = json.loads((clone / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
    return {k: v.get("sid") for k, v in (st.get("claim_owner") or {}).items()}


def test_same_clone_concurrent_sessions_exactly_one_wins(tmp_path):
    a, _ = _clone_pair(tmp_path)
    cid = "R9701@aaaaaaaaaaaaaaaa"
    res = _wait([_spawn(a, f"sess-{i}", cid) for i in range(4)])
    rcs = sorted(r for r, _, _ in res)
    assert rcs == [0, 3, 3, 3], res                                       # 동시 4 세션 → 1 착수 · 3 거부
    winner = [f"sess-{i}" for i, (r, _, _) in enumerate(res) if r == 0]
    assert _owners(a) == {cid: winner[0]}                                 # 기록된 소유자 = 이긴 세션 1명
    assert all("다른 세션" in e for r, _, e in res if r == 3)


def test_two_clones_same_pc_claims_are_not_mutually_exclusive(tmp_path):
    """현재 동작 고정: 작업본마다 state.json·잠금(.claude/state/ai-collab-state.lock)이 따로라 같은 후보를 둘 다 잡는다.
    이 시험이 깨지면(한쪽 거부) 작업본 사이 배제가 새로 생긴 것 — 증거 문서·리뷰 판정을 갱신할 것."""
    a, b = _clone_pair(tmp_path)
    cid = "R9701@bbbbbbbbbbbbbbbb"
    res = _wait([_spawn(a, "sess-a", cid), _spawn(b, "sess-b", cid)])
    assert [r for r, _, _ in res] == [0, 0], res
    assert _owners(a) == {cid: "sess-a"} and _owners(b) == {cid: "sess-b"}
    assert (a / ".claude" / "state" / "ai-collab-state.lock").exists()
    assert (b / ".claude" / "state" / "ai-collab-state.lock").exists()   # 잠금 파일도 작업본별


def test_claim_synced_through_git_blocks_other_clone_session(tmp_path):
    a, b = _clone_pair(tmp_path)
    cid = "R9701@cccccccccccccccc"
    assert _wait([_spawn(a, "sess-a", cid)])[0][0] == 0
    _git(a, "add", ".ai-collab/state.json")
    _git(a, "commit", "-qm", "claim state")
    _git(b, "pull", "-q", str(a), "main")                                 # 원격 push 없이 A 작업본에서 직접 가져옴
    assert _owners(b) == {cid: "sess-a"}
    r, _, e = _wait([_spawn(b, "sess-b", cid)])[0]
    assert r == 3 and "다른 세션" in e                                     # 동기화 뒤엔 B 의 다른 세션 거부
    assert _owners(b) == {cid: "sess-a"}                                  # 소유권 그대로 (탈취 X)
    other = "R9701@dddddddddddddddd"
    assert _wait([_spawn(b, "sess-b", other)])[0][0] == 0                 # 다른 후보는 계속 잡을 수 있음
