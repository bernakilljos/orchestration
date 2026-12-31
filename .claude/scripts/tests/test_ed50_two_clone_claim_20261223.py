"""ed50aa607f53fc60 (R375 · 단일 PC 범위 종결 · 다중 PC 실제 충돌 방지는 후속 전파 이관) 잔여 B(소):
같은 PC 의 두 작업본(clone)에서 ai-collab-report `claim` 동시 경합 — 실제 프로세스·실제 git (격리 임시 폴더 · 원격·운영 저장소 X).

리뷰 3192행 «다중 PC 실제 충돌방지는 후속 전파 · 기존 claim/lease/fencing 중복 방지 기능·시험 보존 · 실제 다른 PC 증거 전 다중 PC 보장 주장 금지»
리뷰 2424행 «현재 PC 내 다중 세션 모의와 실제 다중 PC 보장을 구분».
기존 test_review_queue_r375::test_0ba3_* 는 한 작업본·두 세션 «순차» 만 본다 → 이 파일은 겹치지 않는 세 경계만 확인:
  ① 한 작업본·4 세션 «동시» claim → 정확히 1개만 rc 0 (OS 잠금 직렬화) · 소유자 1명
  ② 두 작업본 동시 claim → 정확히 1개만 rc 0 (12-31 수정 · 이 PC 공용 잠금 + 작업본 목록) [다중 PC 보장 아님]
  ③ 작업본 A 의 claim 이 git 으로 B 에 전달된 뒤엔 B 의 다른 세션 claim 거부(rc 3) — 작업본 사이 보호는 state 동기화 뒤에만
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(clone), "CLAUDE_CODE_SESSION_ID": sid, "PYTHONUTF8": "1",
           "AI_COLLAB_SHARED_DIR": str(clone.parent / "shared")}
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


def test_two_clones_same_pc_exactly_one_wins(tmp_path):
    """12-31: 예전엔 둘 다 rc 0 이었다 (R796 반례)."""
    a, b = _clone_pair(tmp_path)
    cid = "R9701@bbbbbbbbbbbbbbbb"
    res = _wait([_spawn(a, "sess-a", cid), _spawn(b, "sess-b", cid)])
    assert sorted(r for r, _, _ in res) == [0, 3], res
    won, lost = (a, b) if res[0][0] == 0 else (b, a)
    assert _owners(won) == {cid: "sess-a" if won is a else "sess-b"}
    assert not (lost / ".ai-collab" / "state.json").exists()              # 진 쪽은 아무 기록도 남기지 않음


def test_other_clone_stays_claimed_until_released_or_expired(tmp_path):
    a, b = _clone_pair(tmp_path)
    cid = "R9701@eeeeeeeeeeeeeeee"
    assert _wait([_spawn(a, "sess-a", cid)])[0][0] == 0
    assert _wait([_spawn(b, "sess-b", cid)])[0][0] == 3
    assert _wait([_spawn(b, "sess-a", cid)])[0][0] == 0                   # 같은 세션은 어느 작업본에서든 이어서 함
    (b / ".ai-collab" / "state.json").unlink()
    p = a / ".ai-collab" / "state.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    st["claims"][cid] = "2026-01-01T00:00:00+00:00"                       # 기한 지남
    p.write_text(json.dumps(st), encoding="utf-8")
    assert _wait([_spawn(b, "sess-b", cid)])[0][0] == 0


def test_state_file_does_not_leak_clone_path(tmp_path):
    a, _ = _clone_pair(tmp_path)
    assert _wait([_spawn(a, "sess-a", "R9701@ffffffffffffffff")])[0][0] == 0
    raw = (a / ".ai-collab" / "state.json").read_text(encoding="utf-8")
    assert tmp_path.name not in raw and '"clone"' in raw                  # git 에 올라가는 파일에 이 PC 경로 없음


@pytest.mark.parametrize("bad", ["{", '{"a": 1}', '[1, null, "없는 폴더"]'])
def test_broken_clone_list_is_rebuilt(tmp_path, bad):
    a, b = _clone_pair(tmp_path)
    cid = "R9701@abababababababab"
    assert _wait([_spawn(a, "sess-a", "R9701@cdcdcdcdcdcdcdcd")])[0][0] == 0
    reg = next((tmp_path / "shared").rglob("*.json"))
    reg.write_text(bad, encoding="utf-8")
    assert _wait([_spawn(a, "sess-a", cid)])[0][0] == 0                   # 깨진 목록 = 다시 만듦
    assert _wait([_spawn(b, "sess-b", cid)])[0][0] == 3


def test_deleted_clone_does_not_block(tmp_path):
    a, b = _clone_pair(tmp_path)
    cid = "R9701@acacacacacacacac"
    assert _wait([_spawn(a, "sess-a", cid)])[0][0] == 0
    a.rename(tmp_path / "옮긴 작업본")
    assert _wait([_spawn(b, "sess-b", cid)])[0][0] == 0


def test_shared_folder_unusable_falls_back_with_notice(tmp_path):
    a, _ = _clone_pair(tmp_path)
    (tmp_path / "shared").write_text("폴더가 아님", encoding="utf-8")
    r, _, e = _wait([_spawn(a, "sess-a", "R9701@adadadadadadadad")])[0]
    assert r == 0 and "다른 작업본 확인 못 함" in e


@pytest.mark.parametrize("case", ["no_commit", "bad_list", "not_a_list", "bad_peer_state"])
def test_unchecked_peer_is_announced(tmp_path, case):
    """01-01: 다른 작업본을 확인하지 못했는데 아무 말 없이 진행하던 것 (첫 커밋 모름·목록 깨짐·그 작업본 기록 깨짐)."""
    a, b = _clone_pair(tmp_path)
    if case == "no_commit":
        b = tmp_path / "빈 저장소"
        (b / ".claude" / "state").mkdir(parents=True)
        _git(b, "init", "-q")
    else:
        assert _wait([_spawn(a, "sess-a", "R9701@aeaeaeaeaeaeaeae")])[0][0] == 0
        bad = a / ".ai-collab" / "state.json" if case == "bad_peer_state" else next((tmp_path / "shared").rglob("*.json"))
        bad.write_text("{}" if case == "not_a_list" else "{", encoding="utf-8")
    r, _, e = _wait([_spawn(b, "sess-b", "R9701@afafafafafafafaf")])[0]
    assert (r, "확인 못 함" in e) == (0, True), e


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
